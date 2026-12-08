from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import views
from app.db import get_db
from app.idempotency import execute, idempotency_key
from app.models import GLEntry, Payment, PaymentAllocation
from app.routers.common import ERROR_RESPONSES, Pagination, paginate, pagination, schedule_credit_check
from app.schemas import GLEntryOut, Page, PaymentCreate, PaymentOut
from app.services import payments as svc

router = APIRouter(responses=ERROR_RESPONSES)


@router.post("/payments", response_model=PaymentOut, status_code=201, operation_id="create_payment", tags=["payments"])
def create_payment(
    body: PaymentCreate,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    key: Optional[str] = Depends(idempotency_key),
):
    """Pay one or more APPROVED / PARTIALLY_PAID invoices of one vendor in a single payment (this is how
    invoices are marked paid). Allocating an invoice's full balance_due marks it PAID; less marks it
    PARTIALLY_PAID. Over-allocating fails with OVERPAYMENT. Posts Dr AP Control / Cr Cash per allocation.
    A PO closes automatically once fully received, invoiced and paid. Only pay when the user asks."""
    return execute(
        db, request, key, body, lambda: views.payment_out(svc.create_payment(db, body)),
        status_code=201, after_commit=schedule_credit_check(background, request),
    )


@router.get("/payments/{payment_id}", response_model=PaymentOut, operation_id="get_payment", tags=["payments"])
def get_payment(payment_id: int, db: Session = Depends(get_db)):
    """Payment detail with its allocations and GL entries."""
    return views.payment_out(svc.get_payment(db, payment_id))


@router.get("/payments", response_model=Page[PaymentOut], operation_id="list_payments", tags=["payments"])
def list_payments(
    vendor_id: Optional[int] = Query(None, description="Only payments to this vendor."),
    invoice_id: Optional[int] = Query(None, description="Only payments applied to this invoice."),
    paid_from: Optional[date] = Query(None, description="Payment date on or after."),
    paid_to: Optional[date] = Query(None, description="Payment date on or before."),
    page: Pagination = Depends(pagination),
    db: Session = Depends(get_db),
):
    """List payments with their allocations."""
    stmt = select(Payment).order_by(Payment.id)
    if vendor_id is not None:
        stmt = stmt.where(Payment.vendor_id == vendor_id)
    if invoice_id is not None:
        stmt = stmt.where(
            Payment.id.in_(select(PaymentAllocation.payment_id).where(PaymentAllocation.invoice_id == invoice_id))
        )
    if paid_from is not None:
        stmt = stmt.where(Payment.payment_date >= paid_from)
    if paid_to is not None:
        stmt = stmt.where(Payment.payment_date <= paid_to)
    return paginate(db, stmt, page, views.payment_out)


@router.get("/gl-entries", response_model=Page[GLEntryOut], operation_id="list_gl_entries", tags=["gl"])
def list_gl_entries(
    invoice_id: Optional[int] = None,
    payment_id: Optional[int] = None,
    journal_id: Optional[str] = None,
    account_code: Optional[str] = None,
    posted_from: Optional[datetime] = None,
    posted_to: Optional[datetime] = None,
    page: Pagination = Depends(pagination),
    db: Session = Depends(get_db),
):
    """List general-ledger entries. Each journal (journal_id) balances: debits equal credits. Accounts:
    1000 Cash, 2000 AP Control, 51xx-53xx expense by vendor category."""
    stmt = select(GLEntry).order_by(GLEntry.id)
    if invoice_id is not None:
        stmt = stmt.where(GLEntry.invoice_id == invoice_id)
    if payment_id is not None:
        stmt = stmt.where(GLEntry.payment_id == payment_id)
    if journal_id is not None:
        stmt = stmt.where(GLEntry.journal_id == journal_id)
    if account_code is not None:
        stmt = stmt.where(GLEntry.account_code == account_code)
    if posted_from is not None:
        stmt = stmt.where(GLEntry.posted_at >= posted_from)
    if posted_to is not None:
        stmt = stmt.where(GLEntry.posted_at <= posted_to)
    return paginate(db, stmt, page, views.gl_entry_out)
