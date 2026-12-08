"""SQLAlchemy models for the P2P domain."""

import enum
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import JSON, Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.db import MoneyType, UTCDateTime
from app.money import ZERO


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


def _enum(e: type[enum.Enum]) -> SAEnum:
    return SAEnum(e, native_enum=False, length=30, validate_strings=True)


# --- Enums -------------------------------------------------------------------


class PaymentTerms(str, enum.Enum):
    NET30 = "NET30"
    NET60 = "NET60"


TERMS_DAYS = {PaymentTerms.NET30: 30, PaymentTerms.NET60: 60}


class AccountType(str, enum.Enum):
    ASSET = "ASSET"
    LIABILITY = "LIABILITY"
    EXPENSE = "EXPENSE"


class POStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    RECEIVED = "RECEIVED"
    CLOSED = "CLOSED"


class InvoiceStatus(str, enum.Enum):
    PENDING = "PENDING"
    MATCHED = "MATCHED"
    APPROVED = "APPROVED"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    PAID = "PAID"


#: Invoices that count against a PO's received value during matching.
MATCHED_STATUSES = {
    InvoiceStatus.MATCHED,
    InvoiceStatus.APPROVED,
    InvoiceStatus.PARTIALLY_PAID,
    InvoiceStatus.PAID,
}


class PaymentMethod(str, enum.Enum):
    ACH = "ACH"
    CHECK = "CHECK"
    WIRE = "WIRE"


# --- Reference data ----------------------------------------------------------


class GLAccount(Base):
    __tablename__ = "gl_account"

    code: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    type: Mapped[AccountType] = mapped_column(_enum(AccountType))


class VendorCategory(Base):
    __tablename__ = "vendor_category"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    expense_account_code: Mapped[str] = mapped_column(ForeignKey("gl_account.code"))

    expense_account: Mapped[GLAccount] = relationship(lazy="joined")


# --- Master data -------------------------------------------------------------


class Vendor(Base):
    __tablename__ = "vendor"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    payment_terms: Mapped[PaymentTerms] = mapped_column(_enum(PaymentTerms))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("vendor_category.id"))
    credit_limit: Mapped[Optional[Decimal]] = mapped_column(MoneyType)  # None = no limit
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    category: Mapped[VendorCategory] = relationship(lazy="joined")


class SKU(Base):
    __tablename__ = "sku"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    description: Mapped[str] = mapped_column(String(255))
    unit_of_measure: Mapped[str] = mapped_column(String(10))
    default_unit_cost: Mapped[Decimal] = mapped_column(MoneyType)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


# --- Purchasing --------------------------------------------------------------


class PurchaseOrder(Base):
    __tablename__ = "purchase_order"

    id: Mapped[int] = mapped_column(primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendor.id"))
    status: Mapped[POStatus] = mapped_column(_enum(POStatus), default=POStatus.DRAFT)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    closed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)

    vendor: Mapped[Vendor] = relationship(lazy="joined")
    lines: Mapped[list["POLineItem"]] = relationship(
        back_populates="po", order_by="POLineItem.line_number", cascade="all, delete-orphan"
    )
    receipts: Mapped[list["GoodsReceipt"]] = relationship(back_populates="po", order_by="GoodsReceipt.id")
    invoices: Mapped[list["Invoice"]] = relationship(back_populates="po", order_by="Invoice.id")


class POLineItem(Base):
    __tablename__ = "po_line_item"
    __table_args__ = (
        CheckConstraint("qty_ordered > 0", name="ck_po_line_qty_ordered_pos"),
        CheckConstraint("qty_received >= 0", name="ck_po_line_qty_received_nonneg"),
        CheckConstraint("qty_received <= qty_ordered", name="ck_po_line_no_over_receipt"),
        CheckConstraint("unit_cost >= 0", name="ck_po_line_unit_cost_nonneg"),
        UniqueConstraint("po_id", "sku_id", name="uq_po_line_sku"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_order.id"))
    line_number: Mapped[int] = mapped_column(Integer)
    sku_id: Mapped[int] = mapped_column(ForeignKey("sku.id"))
    sku_code: Mapped[str] = mapped_column("sku", String(50))  # snapshot of SKU code
    description: Mapped[str] = mapped_column(String(255))
    qty_ordered: Mapped[int] = mapped_column(Integer)
    qty_received: Mapped[int] = mapped_column(Integer, default=0)
    unit_cost: Mapped[Decimal] = mapped_column(MoneyType)

    po: Mapped[PurchaseOrder] = relationship(back_populates="lines")

    @property
    def qty_outstanding(self) -> int:
        return self.qty_ordered - self.qty_received

    @property
    def line_total(self) -> Decimal:
        return self.unit_cost * self.qty_ordered

    @property
    def received_value(self) -> Decimal:
        return self.unit_cost * self.qty_received


class GoodsReceipt(Base):
    __tablename__ = "goods_receipt"

    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_order.id"))
    received_by: Mapped[str] = mapped_column(String(100))
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    notes: Mapped[Optional[str]] = mapped_column(String(500))

    po: Mapped[PurchaseOrder] = relationship(back_populates="receipts")
    lines: Mapped[list["GoodsReceiptLine"]] = relationship(
        back_populates="receipt", order_by="GoodsReceiptLine.id", cascade="all, delete-orphan"
    )


class GoodsReceiptLine(Base):
    __tablename__ = "goods_receipt_line"
    __table_args__ = (CheckConstraint("qty_received > 0", name="ck_receipt_line_qty_pos"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    receipt_id: Mapped[int] = mapped_column(ForeignKey("goods_receipt.id"))
    po_line_id: Mapped[int] = mapped_column(ForeignKey("po_line_item.id"))
    qty_received: Mapped[int] = mapped_column(Integer)

    receipt: Mapped[GoodsReceipt] = relationship(back_populates="lines")


# --- Payables ----------------------------------------------------------------


class Invoice(Base):
    __tablename__ = "invoice"
    __table_args__ = (
        UniqueConstraint("vendor_id", "invoice_number", name="uq_invoice_vendor_number"),
        CheckConstraint("amount > 0", name="ck_invoice_amount_pos"),
        CheckConstraint("amount_paid >= 0 AND amount_paid <= amount", name="ck_invoice_paid_le_amount"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendor.id"))
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_order.id"))
    invoice_number: Mapped[str] = mapped_column(String(50))
    invoice_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MoneyType)
    amount_paid: Mapped[Decimal] = mapped_column(MoneyType, default=ZERO)
    status: Mapped[InvoiceStatus] = mapped_column(_enum(InvoiceStatus), default=InvoiceStatus.PENDING)
    match_flags: Mapped[Optional[list]] = mapped_column(JSON)
    matched_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    approved_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    paid_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    vendor: Mapped[Vendor] = relationship(lazy="joined")
    po: Mapped[PurchaseOrder] = relationship(back_populates="invoices")
    allocations: Mapped[list["PaymentAllocation"]] = relationship(
        back_populates="invoice", order_by="PaymentAllocation.id"
    )
    gl_entries: Mapped[list["GLEntry"]] = relationship(
        back_populates="invoice", order_by="GLEntry.id", foreign_keys="GLEntry.invoice_id"
    )
    flags: Mapped[list["InvoiceFlag"]] = relationship(back_populates="invoice", order_by="InvoiceFlag.id")

    @property
    def balance_due(self) -> Decimal:
        return self.amount - self.amount_paid

    @property
    def active_flags(self) -> list["InvoiceFlag"]:
        return [f for f in self.flags if f.resolved_at is None]


class FlagCode(str, enum.Enum):
    CREDIT_LIMIT_EXCEEDED = "CREDIT_LIMIT_EXCEEDED"


class InvoiceFlag(Base):
    __tablename__ = "invoice_flag"
    __table_args__ = (
        # At most one active flag per (invoice, code).
        Index(
            "uq_invoice_flag_active",
            "invoice_id",
            "code",
            unique=True,
            sqlite_where=text("resolved_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice.id"))
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendor.id"), index=True)
    code: Mapped[FlagCode] = mapped_column(_enum(FlagCode))
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)

    invoice: Mapped[Invoice] = relationship(back_populates="flags")


class Payment(Base):
    __tablename__ = "payment"
    __table_args__ = (CheckConstraint("amount > 0", name="ck_payment_amount_pos"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendor.id"))
    amount: Mapped[Decimal] = mapped_column(MoneyType)
    payment_date: Mapped[date] = mapped_column(Date)
    method: Mapped[PaymentMethod] = mapped_column(_enum(PaymentMethod))
    reference: Mapped[Optional[str]] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    allocations: Mapped[list["PaymentAllocation"]] = relationship(
        back_populates="payment", order_by="PaymentAllocation.id", cascade="all, delete-orphan"
    )
    gl_entries: Mapped[list["GLEntry"]] = relationship(
        back_populates="payment", order_by="GLEntry.id", foreign_keys="GLEntry.payment_id"
    )


class PaymentAllocation(Base):
    __tablename__ = "payment_allocation"
    __table_args__ = (
        UniqueConstraint("payment_id", "invoice_id", name="uq_allocation_payment_invoice"),
        CheckConstraint("amount > 0", name="ck_allocation_amount_pos"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payment.id"))
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice.id"))
    amount: Mapped[Decimal] = mapped_column(MoneyType)

    payment: Mapped[Payment] = relationship(back_populates="allocations")
    invoice: Mapped[Invoice] = relationship(back_populates="allocations")


class GLEntry(Base):
    __tablename__ = "gl_entry"
    __table_args__ = (
        CheckConstraint(
            "(debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)", name="ck_gl_one_sided"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    journal_id: Mapped[str] = mapped_column(String(36), index=True)
    invoice_id: Mapped[Optional[int]] = mapped_column(ForeignKey("invoice.id"))
    payment_id: Mapped[Optional[int]] = mapped_column(ForeignKey("payment.id"))
    account_code: Mapped[str] = mapped_column(ForeignKey("gl_account.code"))
    debit: Mapped[Decimal] = mapped_column(MoneyType, default=ZERO)
    credit: Mapped[Decimal] = mapped_column(MoneyType, default=ZERO)
    memo: Mapped[Optional[str]] = mapped_column(String(255))
    posted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    account: Mapped[GLAccount] = relationship(lazy="joined")
    invoice: Mapped[Optional[Invoice]] = relationship(back_populates="gl_entries", foreign_keys=[invoice_id])
    payment: Mapped[Optional[Payment]] = relationship(back_populates="gl_entries", foreign_keys=[payment_id])


# --- Infrastructure ------------------------------------------------------------


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_record"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(255))
    request_hash: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int] = mapped_column(Integer)
    response_body: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
