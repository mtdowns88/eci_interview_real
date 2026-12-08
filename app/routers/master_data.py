from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import views
from app.db import get_db
from app.errors import not_found
from app.models import SKU, Vendor, VendorCategory, utcnow
from app.routers.common import ERROR_RESPONSES, Pagination, paginate, pagination
from app.schemas import ExposureOut, Page, SkuOut, VendorOut
from app.services.exposure import exposure

router = APIRouter(responses=ERROR_RESPONSES)


@router.get("/vendors", response_model=Page[VendorOut], operation_id="list_vendors", tags=["vendors"])
def list_vendors(
    is_active: Optional[bool] = Query(None, description="Only active (true) or inactive (false) vendors."),
    category_code: Optional[str] = Query(None, description="Vendor category code, e.g. LUMBER, CONCRETE, HARDWARE."),
    name: Optional[str] = Query(
        None, description="Case-insensitive substring of the vendor name. Use this to resolve a name like 'ACME' to a vendor id."
    ),
    page: Pagination = Depends(pagination),
    db: Session = Depends(get_db),
):
    """List vendors with payment terms, category (which sets the expense GL account) and credit limit.
    Use `name` to find a vendor's id before creating POs, invoices or payments. If several vendors match,
    ask the user which one they mean."""
    stmt = select(Vendor).order_by(Vendor.id)
    if is_active is not None:
        stmt = stmt.where(Vendor.is_active == is_active)
    if category_code:
        stmt = stmt.where(Vendor.category_id.in_(select(VendorCategory.id).where(VendorCategory.code == category_code)))
    if name:
        stmt = stmt.where(Vendor.name.ilike(f"%{name}%"))
    return paginate(db, stmt, page, views.vendor_out)


@router.get("/vendors/{vendor_id}", response_model=VendorOut, operation_id="get_vendor", tags=["vendors"])
def get_vendor(vendor_id: int, db: Session = Depends(get_db)):
    """Get one vendor by id."""
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise not_found("vendor", vendor_id)
    return views.vendor_out(vendor)


@router.get(
    "/vendors/{vendor_id}/exposure",
    response_model=ExposureOut,
    operation_id="get_vendor_exposure",
    tags=["vendors"],
)
def get_vendor_exposure(
    vendor_id: int,
    as_of: Optional[date] = Query(None, description="Date for aging (defaults to today, UTC)."),
    db: Session = Depends(get_db),
):
    """Outstanding AP liability for a vendor: the unpaid balance of APPROVED and PARTIALLY_PAID invoices.
    Includes aging buckets, a per-PO breakdown, open invoices (oldest due date first, so `invoices[0]`
    is the oldest), credit-limit headroom (`credit.over_limit` true means new POs are blocked), and
    `ap_control_balance` from the GL as a cross-check. Use it before paying a vendor or when a PO is
    rejected with VENDOR_CREDIT_LIMIT_EXCEEDED."""
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise not_found("vendor", vendor_id)
    return views.exposure_out(exposure(db, vendor, as_of or utcnow().date()))


@router.get("/skus", response_model=Page[SkuOut], operation_id="list_skus", tags=["skus"])
def list_skus(
    is_active: Optional[bool] = Query(None, description="Only active (true) or inactive (false) SKUs."),
    code: Optional[str] = Query(None, description="Exact SKU code, e.g. SKU-9234."),
    q: Optional[str] = Query(None, description="Case-insensitive substring of SKU code or description, e.g. 'cement'."),
    page: Pagination = Depends(pagination),
    db: Session = Depends(get_db),
):
    """List SKUs with unit of measure and default unit cost. Use `code` or `q` to resolve a product the
    user describes ('2x4 studs', 'cement') to a SKU code before creating a PO."""
    stmt = select(SKU).order_by(SKU.id)
    if is_active is not None:
        stmt = stmt.where(SKU.is_active == is_active)
    if code:
        stmt = stmt.where(SKU.code == code)
    if q:
        stmt = stmt.where(or_(SKU.code.ilike(f"%{q}%"), SKU.description.ilike(f"%{q}%")))
    return paginate(db, stmt, page, views.sku_out)


@router.get("/skus/{sku_id}", response_model=SkuOut, operation_id="get_sku", tags=["skus"])
def get_sku(sku_id: int, db: Session = Depends(get_db)):
    """Get one SKU by id."""
    sku = db.get(SKU, sku_id)
    if sku is None:
        raise not_found("sku", sku_id)
    return views.sku_out(sku)
