"""Purchase order lifecycle: create, submit, receive, totals, auto-close."""

from dataclasses import dataclass
from datetime import timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ApiError, invalid_state, not_found, validation_error
from app.models import (
    MATCHED_STATUSES,
    SKU,
    GoodsReceipt,
    GoodsReceiptLine,
    InvoiceStatus,
    POLineItem,
    POStatus,
    PurchaseOrder,
    Vendor,
    utcnow,
)
from app.money import ZERO, fmt
from app.schemas import POCreate, POLineIn, ReceiveIn
from app.services.exposure import credit_position

INVOICEABLE_PO_STATUSES = {POStatus.SUBMITTED, POStatus.PARTIALLY_RECEIVED, POStatus.RECEIVED}
RECEIVABLE_PO_STATUSES = {POStatus.SUBMITTED, POStatus.PARTIALLY_RECEIVED}


# --- Lookups ---------------------------------------------------------------------


def get_vendor(db: Session, vendor_id: int) -> Vendor:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise not_found("vendor", vendor_id)
    return vendor


def get_po(db: Session, po_id: int) -> PurchaseOrder:
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise not_found("purchase_order", po_id)
    return po


def _vendor_inactive(vendor: Vendor) -> ApiError:
    return ApiError(
        422,
        "VENDOR_INACTIVE",
        f"Vendor {vendor.id} ({vendor.name}) is inactive and cannot have new purchase orders.",
        {"vendor_id": vendor.id},
    )


def _check_vendor_can_order(db: Session, vendor: Vendor) -> None:
    """Inactive vendors and vendors over their credit limit can't get new or submitted POs."""
    if not vendor.is_active:
        raise _vendor_inactive(vendor)
    pos = credit_position(db, vendor)  # live check, independent of the async flags
    if pos.over_limit:
        raise ApiError(
            422,
            "VENDOR_CREDIT_LIMIT_EXCEEDED",
            f"Vendor {vendor.id} ({vendor.name}) open AP {fmt(pos.open_ap)} exceeds its credit limit "
            f"{fmt(pos.credit_limit)} by {fmt(pos.over_by)}; purchase orders are blocked until AP is paid down.",
            {
                "vendor_id": vendor.id,
                "credit_limit": fmt(pos.credit_limit),
                "open_ap": fmt(pos.open_ap),
                "over_by": fmt(pos.over_by),
            },
            retryable=True,
            suggested_actions=["get_vendor_exposure", "create_payment"],
        )


# --- Derived state ---------------------------------------------------------------


def allowed_actions(po: PurchaseOrder) -> list[str]:
    actions: list[str] = []
    if po.status == POStatus.DRAFT:
        actions.append("submit_purchase_order")
    if po.status in RECEIVABLE_PO_STATUSES:
        actions.append("receive_purchase_order")
    if po.status in INVOICEABLE_PO_STATUSES:
        actions.append("create_invoice")
    return actions


def line_receipt_status(line: POLineItem) -> str:
    if line.qty_received == 0:
        return "NONE"
    return "FULL" if line.qty_received >= line.qty_ordered else "PARTIAL"


@dataclass
class POTotals:
    ordered_value: Decimal
    received_value: Decimal
    invoiced_value: Decimal
    matched_value: Decimal
    paid_value: Decimal


def totals(po: PurchaseOrder) -> POTotals:
    return POTotals(
        ordered_value=sum((l.line_total for l in po.lines), ZERO),
        received_value=sum((l.received_value for l in po.lines), ZERO),
        invoiced_value=sum((i.amount for i in po.invoices), ZERO),
        matched_value=sum((i.amount for i in po.invoices if i.status in MATCHED_STATUSES), ZERO),
        paid_value=sum((i.amount_paid for i in po.invoices), ZERO),
    )


def _recompute_receipt_status(po: PurchaseOrder) -> None:
    if all(l.qty_received >= l.qty_ordered for l in po.lines):
        po.status = POStatus.RECEIVED
    elif any(l.qty_received > 0 for l in po.lines):
        po.status = POStatus.PARTIALLY_RECEIVED


def maybe_close(po: PurchaseOrder) -> None:
    """Close when fully received, fully invoiced and every invoice is paid."""
    if po.status != POStatus.RECEIVED or not po.invoices:
        return
    t = totals(po)
    if t.invoiced_value == t.received_value and all(i.status == InvoiceStatus.PAID for i in po.invoices):
        po.status = POStatus.CLOSED
        po.closed_at = utcnow()


# --- Commands ------------------------------------------------------------------------


def _resolve_sku(db: Session, line: POLineIn, index: int) -> SKU:
    if line.sku_id is not None:
        sku = db.get(SKU, line.sku_id)
        ref = {"sku_id": line.sku_id}
    else:
        sku = db.scalar(select(SKU).where(SKU.code == line.sku))
        ref = {"sku": line.sku}
    if sku is None:
        raise ApiError(422, "SKU_NOT_FOUND", f"SKU {next(iter(ref.values()))} does not exist.", {**ref, "line_index": index})
    if not sku.is_active:
        raise ApiError(422, "SKU_INACTIVE", f"SKU {sku.code} is inactive.", {"sku": sku.code, "line_index": index})
    return sku


def create_po(db: Session, data: POCreate) -> PurchaseOrder:
    vendor = get_vendor(db, data.vendor_id)
    _check_vendor_can_order(db, vendor)

    po = PurchaseOrder(vendor=vendor, status=POStatus.DRAFT, created_at=utcnow())
    seen: set[int] = set()
    for index, line in enumerate(data.line_items):
        sku = _resolve_sku(db, line, index)
        if sku.id in seen:
            raise ApiError(
                422,
                "DUPLICATE_SKU_ON_PO",
                f"SKU {sku.code} appears more than once; combine the quantities into one line.",
                {"sku": sku.code, "line_index": index},
            )
        seen.add(sku.id)
        po.lines.append(
            POLineItem(
                line_number=index + 1,
                sku_id=sku.id,
                sku_code=sku.code,
                description=line.description or sku.description,
                qty_ordered=line.qty_ordered,
                qty_received=0,
                unit_cost=line.unit_cost if line.unit_cost is not None else sku.default_unit_cost,
            )
        )
    db.add(po)
    db.flush()
    return po


def submit_po(db: Session, po_id: int) -> PurchaseOrder:
    po = get_po(db, po_id)
    if po.status != POStatus.DRAFT:
        raise invalid_state("purchase_order", po.id, "submit", po.status.value, allowed_actions(po))
    _check_vendor_can_order(db, po.vendor)
    po.status = POStatus.SUBMITTED
    po.submitted_at = utcnow()
    db.flush()
    return po


def receive_po(db: Session, po_id: int, data: ReceiveIn) -> PurchaseOrder:
    po = get_po(db, po_id)
    if po.status not in RECEIVABLE_PO_STATUSES:
        raise invalid_state("purchase_order", po.id, "receive", po.status.value, allowed_actions(po))

    ids = [l.po_line_id for l in data.line_items]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise validation_error("Each po_line_id may appear only once per receipt.", {"duplicate_po_line_ids": dupes})

    lines_by_id = {l.id: l for l in po.lines}
    unknown = [i for i in ids if i not in lines_by_id]
    if unknown:
        raise ApiError(
            422,
            "PO_LINE_NOT_ON_PO",
            f"Line(s) {unknown} do not belong to purchase order {po.id}.",
            {"po_line_ids": unknown, "valid_po_line_ids": sorted(lines_by_id)},
        )

    over = []
    for item in data.line_items:
        line = lines_by_id[item.po_line_id]
        if line.qty_received + item.qty_received > line.qty_ordered:
            over.append(
                {
                    "po_line_id": line.id,
                    "sku": line.sku_code,
                    "qty_ordered": line.qty_ordered,
                    "qty_already_received": line.qty_received,
                    "qty_attempted": item.qty_received,
                    "qty_outstanding": line.qty_outstanding,
                }
            )
    if over:
        raise ApiError(
            422,
            "OVER_RECEIPT",
            "Receipt would exceed ordered quantity; nothing was received.",
            {"lines": over},
        )

    received_at = data.received_at or utcnow()
    if received_at.tzinfo is None:
        received_at = received_at.replace(tzinfo=timezone.utc)
    receipt = GoodsReceipt(po=po, received_by=data.received_by, received_at=received_at, notes=data.notes)
    for item in data.line_items:
        receipt.lines.append(GoodsReceiptLine(po_line_id=item.po_line_id, qty_received=item.qty_received))
        lines_by_id[item.po_line_id].qty_received += item.qty_received
    db.add(receipt)
    _recompute_receipt_status(po)
    db.flush()
    return po
