from datetime import date
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import views
from app.db import get_db
from app.idempotency import execute, idempotency_key
from app.models import FlagCode, Invoice, InvoiceFlag, InvoiceStatus
from app.routers.common import ERROR_RESPONSES, Pagination, paginate, pagination, schedule_credit_check
from app.schemas import InvoiceCreate, InvoiceFlagOut, InvoiceOut, Page
from app.services import invoices as svc

router = APIRouter(tags=["invoices"], responses=ERROR_RESPONSES)


@router.post("/invoices", response_model=InvoiceOut, status_code=201, operation_id="create_invoice")
def create_invoice(
    body: InvoiceCreate,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    key: Optional[str] = Depends(idempotency_key),
):
    """Record a vendor invoice against a SUBMITTED, PARTIALLY_RECEIVED or RECEIVED purchase order.
    `vendor_id` must be the PO's vendor; `invoice_number` must be unique per vendor. The invoice starts
    PENDING. Next: match_invoice."""
    return execute(
        db, request, key, body, lambda: views.invoice_out(svc.create_invoice(db, body)),
        status_code=201, after_commit=schedule_credit_check(background, request),
    )


@router.post("/invoices/{invoice_id}/match", response_model=InvoiceOut, operation_id="match_invoice")
def match_invoice(
    invoice_id: int, request: Request, db: Session = Depends(get_db), key: Optional[str] = Depends(idempotency_key)
):
    """3-way match a PENDING invoice. It passes when this invoice plus the PO's other matched invoices
    don't exceed the received value (PO unit cost x received qty). On failure
    (MATCH_EXCEEDS_RECEIVED_VALUE) the invoice stays PENDING. If `retryable` is true, receive more goods
    and match again; if false, the vendor must send a corrected invoice. Success with unreceived goods
    still on the PO adds a PARTIAL_RECEIPT_PENDING warning. Next: approve_invoice."""

    def action():
        inv, outcome, warnings = svc.match_invoice(db, invoice_id)
        return views.invoice_out(inv, outcome, warnings)

    return execute(db, request, key, None, action)


@router.post("/invoices/{invoice_id}/approve", response_model=InvoiceOut, operation_id="approve_invoice")
def approve_invoice(
    invoice_id: int,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    key: Optional[str] = Depends(idempotency_key),
):
    """Approve a MATCHED invoice and post it to the GL (Dr the vendor category's expense account,
    Cr AP Control). This creates AP liability. Only do it when the user asks for approval. Fails with
    INVOICE_NOT_MATCHED otherwise. Next: create_payment."""
    return execute(
        db, request, key, None, lambda: views.invoice_out(svc.approve_invoice(db, invoice_id)),
        after_commit=schedule_credit_check(background, request),
    )


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut, operation_id="get_invoice")
def get_invoice(invoice_id: int, db: Session = Depends(get_db)):
    """Invoice detail: status, amount, amount_paid, balance_due, match flags, active flags (e.g.
    CREDIT_LIMIT_EXCEEDED), payments applied, GL entries and allowed_actions."""
    return views.invoice_out(svc.get_invoice(db, invoice_id))


@router.get("/invoices", response_model=Page[InvoiceOut], operation_id="list_invoices")
def list_invoices(
    vendor_id: Optional[int] = Query(None, description="Only invoices for this vendor."),
    po_id: Optional[int] = Query(None, description="Only invoices on this purchase order."),
    status: Optional[InvoiceStatus] = Query(None, description="Only invoices in this status."),
    due_before: Optional[date] = Query(None, description="Only invoices due on or before this date."),
    page: Pagination = Depends(pagination),
    db: Session = Depends(get_db),
):
    """List invoices with filters."""
    stmt = select(Invoice).order_by(Invoice.id)
    if vendor_id is not None:
        stmt = stmt.where(Invoice.vendor_id == vendor_id)
    if po_id is not None:
        stmt = stmt.where(Invoice.po_id == po_id)
    if status is not None:
        stmt = stmt.where(Invoice.status == status)
    if due_before is not None:
        stmt = stmt.where(Invoice.due_date <= due_before)
    return paginate(db, stmt, page, views.invoice_out)


@router.get("/invoice-flags", response_model=Page[InvoiceFlagOut], operation_id="list_invoice_flags")
def list_invoice_flags(
    vendor_id: Optional[int] = Query(None, description="Only flags for this vendor."),
    invoice_id: Optional[int] = Query(None, description="Only flags on this invoice."),
    code: Optional[FlagCode] = Query(None, description="Flag type, e.g. CREDIT_LIMIT_EXCEEDED."),
    active: Optional[bool] = Query(True, description="true = unresolved only (default), false = resolved only."),
    page: Pagination = Depends(pagination),
    db: Session = Depends(get_db),
):
    """Invoice flags raised by the background credit check. CREDIT_LIMIT_EXCEEDED is set on every unpaid
    invoice of a vendor whose open AP exceeds its credit limit, and is resolved once AP is back within
    the limit."""
    stmt = select(InvoiceFlag).order_by(InvoiceFlag.id)
    if vendor_id is not None:
        stmt = stmt.where(InvoiceFlag.vendor_id == vendor_id)
    if invoice_id is not None:
        stmt = stmt.where(InvoiceFlag.invoice_id == invoice_id)
    if code is not None:
        stmt = stmt.where(InvoiceFlag.code == code)
    if active is not None:
        stmt = stmt.where(InvoiceFlag.resolved_at.is_(None) if active else InvoiceFlag.resolved_at.is_not(None))
    return paginate(db, stmt, page, views.invoice_flag_out)
