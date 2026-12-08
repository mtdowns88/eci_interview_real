"""Payments: one payment may be allocated across several invoices of one vendor."""

from sqlalchemy.orm import Session

from app.errors import ApiError, not_found, validation_error
from app.models import Invoice, InvoiceStatus, Payment, PaymentAllocation, utcnow
from app.money import ZERO, fmt, q2
from app.schemas import PaymentCreate
from app.services import purchase_orders as po_svc
from app.services.gl import AP_CONTROL, CASH, JournalLine, post_journal
from app.services.invoices import PAYABLE_STATUSES


def get_payment(db: Session, payment_id: int) -> Payment:
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise not_found("payment", payment_id)
    return payment


def create_payment(db: Session, data: PaymentCreate) -> Payment:
    vendor = po_svc.get_vendor(db, data.vendor_id)

    ids = [a.invoice_id for a in data.allocations]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise validation_error("Each invoice may appear only once per payment.", {"duplicate_invoice_ids": dupes})

    total = sum((q2(a.amount) for a in data.allocations), ZERO)
    if data.amount is not None and q2(data.amount) != total:
        raise validation_error(
            "Payment amount must equal the sum of allocations.",
            {"amount": fmt(data.amount), "allocations_total": fmt(total)},
        )

    invoices: dict[int, Invoice] = {}
    for alloc in data.allocations:
        inv = db.get(Invoice, alloc.invoice_id)
        if inv is None:
            raise not_found("invoice", alloc.invoice_id)
        invoices[inv.id] = inv

    # Validate everything before writing anything.
    wrong_vendor = [
        {"invoice_id": i.id, "invoice_vendor_id": i.vendor_id} for i in invoices.values() if i.vendor_id != vendor.id
    ]
    if wrong_vendor:
        raise ApiError(
            422,
            "VENDOR_MISMATCH",
            f"All allocated invoices must belong to vendor {vendor.id}.",
            {"vendor_id": vendor.id, "invoices": wrong_vendor},
        )

    not_payable = [
        {"invoice_id": i.id, "current_status": i.status.value}
        for i in invoices.values()
        if i.status not in PAYABLE_STATUSES
    ]
    if not_payable:
        raise ApiError(
            422,
            "INVOICE_NOT_PAYABLE",
            "Only APPROVED or PARTIALLY_PAID invoices can be paid.",
            {"invoices": not_payable},
        )

    over = [
        {"invoice_id": a.invoice_id, "amount": fmt(a.amount), "balance_due": fmt(invoices[a.invoice_id].balance_due)}
        for a in data.allocations
        if q2(a.amount) > invoices[a.invoice_id].balance_due
    ]
    if over:
        raise ApiError(422, "OVERPAYMENT", "Allocation exceeds the invoice balance due.", {"invoices": over})

    payment = Payment(
        vendor_id=vendor.id,
        amount=total,
        payment_date=data.payment_date or utcnow().date(),
        method=data.method,
        reference=data.reference,
        created_at=utcnow(),
    )
    db.add(payment)
    db.flush()

    journal: list[JournalLine] = []
    now = utcnow()
    for alloc in data.allocations:
        inv = invoices[alloc.invoice_id]
        amount = q2(alloc.amount)
        payment.allocations.append(PaymentAllocation(invoice=inv, amount=amount))
        inv.amount_paid = inv.amount_paid + amount
        if inv.balance_due == ZERO:
            inv.status = InvoiceStatus.PAID
            inv.paid_at = now
        else:
            inv.status = InvoiceStatus.PARTIALLY_PAID
        memo = f"Payment {payment.id} applied to invoice {inv.invoice_number}"
        journal.append(JournalLine(AP_CONTROL, debit=amount, invoice_id=inv.id, payment_id=payment.id, memo=memo))
        journal.append(JournalLine(CASH, credit=amount, invoice_id=inv.id, payment_id=payment.id, memo=memo))
    db.flush()
    post_journal(db, journal)

    for po in {inv.po for inv in invoices.values()}:
        po_svc.maybe_close(po)
    db.flush()
    db.expire(payment, ["gl_entries"])
    for inv in invoices.values():
        db.expire(inv, ["gl_entries"])
    return payment
