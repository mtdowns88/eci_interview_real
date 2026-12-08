"""Pydantic request/response contracts."""

from datetime import date, datetime
from typing import Any, Generic, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models import AccountType, FlagCode, InvoiceStatus, PaymentMethod, PaymentTerms, POStatus
from app.money import MoneyNonNegative, MoneyOut, MoneyPositive

T = TypeVar("T")


class InputModel(BaseModel):
    # Reject unknown fields so a typo from an agent fails loudly instead of being ignored.
    model_config = ConfigDict(extra="forbid")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class Warning(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = {}


# --- Master data ---------------------------------------------------------------


class CategoryOut(BaseModel):
    code: str
    name: str
    expense_account_code: str


class VendorOut(BaseModel):
    id: int
    name: str
    payment_terms: PaymentTerms
    is_active: bool
    category: CategoryOut
    credit_limit: Optional[MoneyOut] = Field(description="Max open AP allowed before new POs are blocked; null = no limit.")
    created_at: datetime


class SkuOut(BaseModel):
    id: int
    code: str
    description: str
    unit_of_measure: str
    default_unit_cost: MoneyOut
    is_active: bool


# --- Purchase orders ----------------------------------------------------------------


class POLineIn(InputModel):
    sku: Optional[str] = Field(None, description="SKU code, e.g. SKU-9234. Give this or sku_id.")
    sku_id: Optional[int] = Field(None, description="SKU id. Give this or sku.")
    qty_ordered: int = Field(gt=0)
    unit_cost: Optional[MoneyNonNegative] = Field(None, description="Defaults to the SKU's default_unit_cost.")
    description: Optional[str] = Field(None, max_length=255, description="Defaults to the SKU description.")

    @model_validator(mode="after")
    def _one_sku_ref(self):
        if (self.sku is None) == (self.sku_id is None):
            raise ValueError("Provide exactly one of 'sku' or 'sku_id'.")
        return self


class POCreate(InputModel):
    vendor_id: int
    line_items: list[POLineIn] = Field(min_length=1)


class ReceiptLineIn(InputModel):
    po_line_id: int
    qty_received: int = Field(gt=0)


class ReceiveIn(InputModel):
    received_by: str = Field(min_length=1, max_length=100)
    received_at: Optional[datetime] = Field(None, description="Defaults to now (UTC).")
    notes: Optional[str] = Field(None, max_length=500)
    line_items: list[ReceiptLineIn] = Field(min_length=1)


class POLineOut(BaseModel):
    id: int
    line_number: int
    sku_id: int
    sku: str
    description: str
    qty_ordered: int
    qty_received: int
    qty_outstanding: int
    unit_cost: MoneyOut
    line_total: MoneyOut
    received_value: MoneyOut
    receipt_status: str = Field(description="NONE | PARTIAL | FULL")


class ReceiptLineOut(BaseModel):
    po_line_id: int
    qty_received: int


class ReceiptOut(BaseModel):
    id: int
    received_by: str
    received_at: datetime
    notes: Optional[str]
    line_items: list[ReceiptLineOut]


class POTotals(BaseModel):
    ordered_value: MoneyOut
    received_value: MoneyOut
    invoiced_value: MoneyOut
    matched_value: MoneyOut
    paid_value: MoneyOut


class POSummaryOut(BaseModel):
    id: int
    vendor_id: int
    vendor_name: str
    status: POStatus
    created_at: datetime
    submitted_at: Optional[datetime]
    closed_at: Optional[datetime]
    totals: POTotals
    allowed_actions: list[str]


class POOut(POSummaryOut):
    line_items: list[POLineOut]
    receipts: list[ReceiptOut]
    invoice_ids: list[int]
    warnings: list[Warning] = []


# --- GL ----------------------------------------------------------------------------


class GLEntryOut(BaseModel):
    id: int
    journal_id: str
    invoice_id: Optional[int]
    payment_id: Optional[int]
    account_code: str
    account_name: str
    account_type: AccountType
    debit: MoneyOut
    credit: MoneyOut
    memo: Optional[str]
    posted_at: datetime


# --- Invoices --------------------------------------------------------------------------


class InvoiceCreate(InputModel):
    vendor_id: int
    po_id: int
    invoice_number: str = Field(min_length=1, max_length=50)
    invoice_date: Optional[date] = Field(None, description="Defaults to today (UTC).")
    amount: MoneyPositive


class MatchResult(BaseModel):
    invoice_amount: MoneyOut
    received_value: MoneyOut
    already_matched: MoneyOut
    available_to_match: MoneyOut
    remaining_after_match: MoneyOut


class InvoiceAllocationOut(BaseModel):
    payment_id: int
    amount: MoneyOut
    payment_date: date


class FlagOut(BaseModel):
    code: FlagCode
    details: dict[str, Any]
    created_at: datetime


class InvoiceFlagOut(FlagOut):
    id: int
    invoice_id: int
    vendor_id: int
    resolved_at: Optional[datetime]
    active: bool


class InvoiceOut(BaseModel):
    id: int
    vendor_id: int
    po_id: int
    invoice_number: str
    invoice_date: date
    due_date: date
    amount: MoneyOut
    amount_paid: MoneyOut
    balance_due: MoneyOut
    status: InvoiceStatus
    match_flags: Optional[list[Warning]]
    matched_at: Optional[datetime]
    approved_at: Optional[datetime]
    paid_at: Optional[datetime]
    created_at: datetime
    allowed_actions: list[str]
    flags: list["FlagOut"] = Field(description="Active flags, e.g. CREDIT_LIMIT_EXCEEDED.")
    allocations: list[InvoiceAllocationOut]
    gl_entries: list[GLEntryOut]
    match: Optional[MatchResult] = Field(None, description="Present on the match_invoice response.")
    warnings: list[Warning] = []


# --- Payments ------------------------------------------------------------------------


class AllocationIn(InputModel):
    invoice_id: int
    amount: MoneyPositive


class PaymentCreate(InputModel):
    vendor_id: int
    payment_date: Optional[date] = Field(None, description="Defaults to today (UTC).")
    method: PaymentMethod = PaymentMethod.ACH
    reference: Optional[str] = Field(None, max_length=100)
    amount: Optional[MoneyPositive] = Field(None, description="Optional; if given must equal the sum of allocations.")
    allocations: list[AllocationIn] = Field(min_length=1)


class PaymentAllocationOut(BaseModel):
    invoice_id: int
    amount: MoneyOut
    invoice_status: InvoiceStatus
    invoice_balance_due: MoneyOut


class PaymentOut(BaseModel):
    id: int
    vendor_id: int
    amount: MoneyOut
    payment_date: date
    method: PaymentMethod
    reference: Optional[str]
    created_at: datetime
    allocations: list[PaymentAllocationOut]
    gl_entries: list[GLEntryOut]


# --- Exposure ------------------------------------------------------------------------------


class CreditOut(BaseModel):
    credit_limit: MoneyOut
    available_credit: MoneyOut = Field(description="credit_limit - open_ap; negative when over the limit.")
    over_limit: bool = Field(description="True when open_ap > credit_limit; new POs are blocked.")
    over_by: MoneyOut
    utilization_pct: Optional[MoneyOut]


class ExposurePOOut(BaseModel):
    po_id: int
    po_status: POStatus
    open_ap: MoneyOut
    open_invoice_count: int


class ExposureInvoiceOut(BaseModel):
    invoice_id: int
    invoice_number: str
    po_id: int
    status: InvoiceStatus
    amount: MoneyOut
    amount_paid: MoneyOut
    balance_due: MoneyOut
    invoice_date: date
    due_date: date
    days_past_due: int
    aging_bucket: str
    active_flags: list[FlagCode]


class ExposureOut(BaseModel):
    vendor_id: int
    vendor_name: str
    as_of: date
    open_ap: MoneyOut = Field(description="Posted AP: unpaid balance of APPROVED and PARTIALLY_PAID invoices.")
    open_invoice_count: int
    ap_control_balance: MoneyOut = Field(description="Same figure computed from the GL (AP Control 2000); equals open_ap.")
    credit: Optional[CreditOut] = Field(description="Null when the vendor has no credit limit.")
    aging: dict[str, MoneyOut] = Field(description="Open AP by days past due: current (not yet due), 1_30, 31_60, 61_90, 90_plus.")
    by_po: list[ExposurePOOut]
    invoices: list[ExposureInvoiceOut] = Field(description="Open invoices, oldest due date first.")
    active_flag_count: int
