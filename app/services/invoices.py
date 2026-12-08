"""Invoice creation, 3-way match and approval (GL posting)."""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ApiError, invalid_state, not_found
from app.models import MATCHED_STATUSES, TERMS_DAYS, Invoice, InvoiceStatus, POStatus, utcnow
from app.money import ZERO, fmt
from app.schemas import InvoiceCreate
from app.services import purchase_orders as po_svc
from app.services.gl import AP_CONTROL, JournalLine, post_journal

PAYABLE_STATUSES = {InvoiceStatus.APPROVED, InvoiceStatus.PARTIALLY_PAID}

PARTIAL_RECEIPT_PENDING = "PARTIAL_RECEIPT_PENDING"


def get_invoice(db: Session, invoice_id: int) -> Invoice:
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        raise not_found("invoice", invoice_id)
    return inv


def allowed_actions(inv: Invoice) -> list[str]:
    if inv.status == InvoiceStatus.PENDING:
        return ["match_invoice"]
    if inv.status == InvoiceStatus.MATCHED:
        return ["approve_invoice"]
    if inv.status in PAYABLE_STATUSES:
        return ["create_payment"]
    return []


def create_invoice(db: Session, data: InvoiceCreate) -> Invoice:
    po = po_svc.get_po(db, data.po_id)
    vendor = po_svc.get_vendor(db, data.vendor_id)

    if po.status not in po_svc.INVOICEABLE_PO_STATUSES:
        raise ApiError(
            422,
            "PO_NOT_INVOICEABLE",
            f"Purchase order {po.id} is {po.status.value}; invoices can only be created for "
            "SUBMITTED, PARTIALLY_RECEIVED or RECEIVED purchase orders.",
            {"po_id": po.id, "current_status": po.status.value},
            suggested_actions=po_svc.allowed_actions(po),
        )
    if po.vendor_id != vendor.id:
        raise ApiError(
            422,
            "VENDOR_MISMATCH",
            f"Purchase order {po.id} belongs to vendor {po.vendor_id}, not vendor {vendor.id}.",
            {"po_id": po.id, "po_vendor_id": po.vendor_id, "vendor_id": vendor.id},
        )
    existing = db.scalar(
        select(Invoice.id).where(Invoice.vendor_id == vendor.id, Invoice.invoice_number == data.invoice_number)
    )
    if existing is not None:
        raise ApiError(
            409,
            "DUPLICATE_INVOICE_NUMBER",
            f"Vendor {vendor.id} already has invoice number {data.invoice_number}.",
            {"vendor_id": vendor.id, "invoice_number": data.invoice_number, "existing_invoice_id": existing},
        )

    invoice_date = data.invoice_date or utcnow().date()
    inv = Invoice(
        vendor=vendor,
        po=po,
        invoice_number=data.invoice_number,
        invoice_date=invoice_date,
        due_date=invoice_date + timedelta(days=TERMS_DAYS[vendor.payment_terms]),
        amount=data.amount,
        amount_paid=ZERO,
        status=InvoiceStatus.PENDING,
        created_at=utcnow(),
    )
    db.add(inv)
    db.flush()
    return inv


@dataclass
class MatchOutcome:
    invoice_amount: Decimal
    received_value: Decimal
    already_matched: Decimal
    available_to_match: Decimal
    remaining_after_match: Decimal


def match_invoice(db: Session, invoice_id: int) -> tuple[Invoice, MatchOutcome, list[dict]]:
    """3-way match: PO price x received qty must cover this + all prior matched invoices."""
    inv = get_invoice(db, invoice_id)
    if inv.status != InvoiceStatus.PENDING:
        raise invalid_state("invoice", inv.id, "match", inv.status.value, allowed_actions(inv))

    po = inv.po
    received_value = po_svc.totals(po).received_value
    already_matched = sum(
        (o.amount for o in po.invoices if o.id != inv.id and o.status in MATCHED_STATUSES), ZERO
    )
    available = received_value - already_matched
    outcome = MatchOutcome(
        invoice_amount=inv.amount,
        received_value=received_value,
        already_matched=already_matched,
        available_to_match=available,
        remaining_after_match=available - inv.amount,
    )
    outstanding = [l for l in po.lines if l.qty_outstanding > 0]
    unreceived_value = sum((l.unit_cost * l.qty_outstanding for l in outstanding), ZERO)

    if inv.amount > available:
        retryable = bool(outstanding) and po.status != POStatus.CLOSED
        message = (
            f"Invoice amount {fmt(inv.amount)} exceeds available received value {fmt(available)} "
            f"on purchase order {po.id}. Invoice remains PENDING."
        )
        message += (
            " Receive more goods, then match again."
            if retryable
            else " All goods are received; the vendor must issue a corrected invoice."
        )
        raise ApiError(
            422,
            "MATCH_EXCEEDS_RECEIVED_VALUE",
            message,
            {
                "invoice_id": inv.id,
                "po_id": po.id,
                "invoice_amount": fmt(inv.amount),
                "received_value": fmt(received_value),
                "already_matched": fmt(already_matched),
                "available_to_match": fmt(available),
                "shortfall": fmt(inv.amount - available),
                "unreceived_value": fmt(unreceived_value),
            },
            retryable=retryable,
            suggested_actions=["receive_purchase_order", "match_invoice"] if retryable else [],
        )

    warnings: list[dict] = []
    if outstanding:
        warnings.append(
            {
                "code": PARTIAL_RECEIPT_PENDING,
                "message": f"Purchase order {po.id} still has unreceived goods worth {fmt(unreceived_value)}.",
                "details": {
                    "unreceived_value": fmt(unreceived_value),
                    "lines": [
                        {"po_line_id": l.id, "sku": l.sku_code, "qty_outstanding": l.qty_outstanding}
                        for l in outstanding
                    ],
                },
            }
        )

    inv.status = InvoiceStatus.MATCHED
    inv.matched_at = utcnow()
    inv.match_flags = warnings or None
    db.flush()
    return inv, outcome, warnings


def approve_invoice(db: Session, invoice_id: int) -> Invoice:
    inv = get_invoice(db, invoice_id)
    if inv.status != InvoiceStatus.MATCHED:
        actions = allowed_actions(inv)
        raise ApiError(
            422,
            "INVOICE_NOT_MATCHED",
            f"Invoice {inv.id} is {inv.status.value}; only MATCHED invoices can be approved.",
            {"invoice_id": inv.id, "current_status": inv.status.value, "allowed_actions": actions},
            suggested_actions=actions,
        )

    expense_account = inv.vendor.category.expense_account_code
    memo = f"Invoice {inv.invoice_number} (PO {inv.po_id}) approved"
    post_journal(
        db,
        [
            JournalLine(expense_account, debit=inv.amount, invoice_id=inv.id, memo=memo),
            JournalLine(AP_CONTROL, credit=inv.amount, invoice_id=inv.id, memo=memo),
        ],
    )
    inv.status = InvoiceStatus.APPROVED
    inv.approved_at = utcnow()
    db.flush()
    db.expire(inv, ["gl_entries"])
    return inv
