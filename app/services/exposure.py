"""Vendor AP exposure and credit position.

One source of truth for "open AP" used by the exposure endpoint, the PO
credit block and the background credit check.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GLEntry, Invoice, InvoiceFlag, InvoiceStatus, Vendor
from app.money import ZERO, q2
from app.services.gl import AP_CONTROL

#: Posted (approved) and not fully paid: this is the AP liability.
OPEN_AP_STATUSES = {InvoiceStatus.APPROVED, InvoiceStatus.PARTIALLY_PAID}
#: Every invoice not yet fully paid: the set flagged when a vendor is over its limit.
UNPAID_STATUSES = set(InvoiceStatus) - {InvoiceStatus.PAID}

AGING_BUCKETS = ("current", "1_30", "31_60", "61_90", "90_plus")


def open_ap_invoices(db: Session, vendor_id: int) -> list[Invoice]:
    return list(
        db.scalars(
            select(Invoice)
            .where(Invoice.vendor_id == vendor_id, Invoice.status.in_(OPEN_AP_STATUSES))
            .order_by(Invoice.due_date, Invoice.id)
        )
    )


def open_ap(db: Session, vendor_id: int) -> Decimal:
    return sum((i.balance_due for i in open_ap_invoices(db, vendor_id)), ZERO)


@dataclass
class CreditPosition:
    credit_limit: Optional[Decimal]
    open_ap: Decimal

    @property
    def has_limit(self) -> bool:
        return self.credit_limit is not None

    @property
    def over_limit(self) -> bool:
        return self.has_limit and self.open_ap > self.credit_limit  # strictly greater

    @property
    def over_by(self) -> Decimal:
        return max(self.open_ap - self.credit_limit, ZERO) if self.has_limit else ZERO

    @property
    def available_credit(self) -> Optional[Decimal]:
        return self.credit_limit - self.open_ap if self.has_limit else None

    @property
    def utilization_pct(self) -> Optional[Decimal]:
        if not self.has_limit or self.credit_limit == ZERO:
            return None
        return q2(self.open_ap / self.credit_limit * 100)


def credit_position(db: Session, vendor: Vendor) -> CreditPosition:
    return CreditPosition(credit_limit=vendor.credit_limit, open_ap=open_ap(db, vendor.id))


def aging_bucket(days_past_due: int) -> str:
    if days_past_due <= 0:
        return "current"
    if days_past_due <= 30:
        return "1_30"
    if days_past_due <= 60:
        return "31_60"
    if days_past_due <= 90:
        return "61_90"
    return "90_plus"


def ap_control_balance(db: Session, vendor_id: int) -> Decimal:
    """Net credit on AP Control for this vendor's invoices (from the GL, independently of invoices)."""
    entries = db.scalars(
        select(GLEntry)
        .join(Invoice, GLEntry.invoice_id == Invoice.id)
        .where(Invoice.vendor_id == vendor_id, GLEntry.account_code == AP_CONTROL)
    )
    return sum((e.credit - e.debit for e in entries), ZERO)


@dataclass
class ExposureInvoice:
    invoice: Invoice
    days_past_due: int
    aging_bucket: str


@dataclass
class ExposurePO:
    po_id: int
    po_status: str
    open_ap: Decimal = ZERO
    open_invoice_count: int = 0


@dataclass
class Exposure:
    vendor: Vendor
    as_of: date
    position: CreditPosition
    ap_control_balance: Decimal
    invoices: list[ExposureInvoice]
    aging: dict[str, Decimal]
    by_po: list[ExposurePO]
    active_flag_count: int = 0


def exposure(db: Session, vendor: Vendor, as_of: date) -> Exposure:
    invoices = open_ap_invoices(db, vendor.id)
    aging = {b: ZERO for b in AGING_BUCKETS}
    by_po: dict[int, ExposurePO] = {}
    rows: list[ExposureInvoice] = []
    for inv in invoices:
        days = (as_of - inv.due_date).days
        bucket = aging_bucket(days)
        aging[bucket] += inv.balance_due
        rows.append(ExposureInvoice(invoice=inv, days_past_due=days, aging_bucket=bucket))
        po = by_po.setdefault(inv.po_id, ExposurePO(po_id=inv.po_id, po_status=inv.po.status.value))
        po.open_ap += inv.balance_due
        po.open_invoice_count += 1

    # Active flags across all of the vendor's invoices (flags also sit on PENDING/MATCHED invoices).
    active_flags = db.scalars(
        select(InvoiceFlag.id).where(InvoiceFlag.vendor_id == vendor.id, InvoiceFlag.resolved_at.is_(None))
    ).all()

    return Exposure(
        vendor=vendor,
        as_of=as_of,
        position=CreditPosition(credit_limit=vendor.credit_limit, open_ap=sum((i.balance_due for i in invoices), ZERO)),
        ap_control_balance=ap_control_balance(db, vendor.id),
        invoices=rows,
        aging=aging,
        by_po=sorted(by_po.values(), key=lambda p: p.po_id),
        active_flag_count=len(active_flags),
    )
