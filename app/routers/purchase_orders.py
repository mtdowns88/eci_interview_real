from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import views
from app.db import get_db
from app.idempotency import execute, idempotency_key
from app.models import POStatus, PurchaseOrder
from app.routers.common import ERROR_RESPONSES, Pagination, paginate, pagination
from app.schemas import POCreate, POOut, POSummaryOut, Page, ReceiveIn
from app.services import purchase_orders as svc

router = APIRouter(prefix="/purchase-orders", tags=["purchase-orders"], responses=ERROR_RESPONSES)


@router.post("", response_model=POOut, status_code=201, operation_id="create_purchase_order")
def create_purchase_order(
    body: POCreate, request: Request, db: Session = Depends(get_db), key: Optional[str] = Depends(idempotency_key)
):
    """Create a DRAFT purchase order. Look up `vendor_id` with list_vendors and SKU codes with list_skus
    first. `unit_cost` defaults to the SKU's default cost. Fails with VENDOR_INACTIVE for inactive vendors
    and VENDOR_CREDIT_LIMIT_EXCEEDED when the vendor's open AP is over its credit limit.
    Next: submit_purchase_order."""
    return execute(db, request, key, body, lambda: views.po_out(svc.create_po(db, body)), status_code=201)


@router.post("/{po_id}/submit", response_model=POOut, operation_id="submit_purchase_order")
def submit_purchase_order(
    po_id: int, request: Request, db: Session = Depends(get_db), key: Optional[str] = Depends(idempotency_key)
):
    """Submit a DRAFT purchase order for fulfillment (DRAFT -> SUBMITTED). Re-checks that the vendor is
    active and within its credit limit. Next: receive_purchase_order as goods arrive."""
    return execute(db, request, key, None, lambda: views.po_out(svc.submit_po(db, po_id)))


@router.post("/{po_id}/receive", response_model=POOut, operation_id="receive_purchase_order")
def receive_purchase_order(
    po_id: int,
    body: ReceiveIn,
    request: Request,
    db: Session = Depends(get_db),
    key: Optional[str] = Depends(idempotency_key),
):
    """Record a goods receipt against a SUBMITTED or PARTIALLY_RECEIVED PO. Partial receipts are fine.
    Use the `po_line_id` values (line_items[].id) from get_purchase_order. Quantity can't exceed what is
    still outstanding (OVER_RECEIPT); all lines are accepted or none are. Status becomes
    PARTIALLY_RECEIVED or RECEIVED. Next: create_invoice / match_invoice."""
    return execute(db, request, key, body, lambda: views.po_out(svc.receive_po(db, po_id, body)))


@router.get("/{po_id}", response_model=POOut, operation_id="get_purchase_order")
def get_purchase_order(po_id: int, db: Session = Depends(get_db)):
    """Full PO detail: lines with ordered/received/outstanding qty and receipt_status, receipts, money
    totals (ordered, received, invoiced, matched, paid), invoice ids and allowed_actions."""
    return views.po_out(svc.get_po(db, po_id))


@router.get("", response_model=Page[POSummaryOut], operation_id="list_purchase_orders")
def list_purchase_orders(
    vendor_id: Optional[int] = Query(None, description="Only POs for this vendor."),
    status: Optional[POStatus] = Query(None, description="Only POs in this status."),
    created_from: Optional[datetime] = Query(None, description="Created at or after (ISO-8601)."),
    created_to: Optional[datetime] = Query(None, description="Created at or before (ISO-8601)."),
    page: Pagination = Depends(pagination),
    db: Session = Depends(get_db),
):
    """List purchase orders (summary with totals and allowed_actions; use get_purchase_order for lines)."""
    stmt = select(PurchaseOrder).order_by(PurchaseOrder.id)
    if vendor_id is not None:
        stmt = stmt.where(PurchaseOrder.vendor_id == vendor_id)
    if status is not None:
        stmt = stmt.where(PurchaseOrder.status == status)
    if created_from is not None:
        stmt = stmt.where(PurchaseOrder.created_at >= created_from)
    if created_to is not None:
        stmt = stmt.where(PurchaseOrder.created_at <= created_to)
    return paginate(db, stmt, page, views.po_summary_out)
