"""Seed reference and master data so endpoints work immediately."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SKU, AccountType, GLAccount, PaymentTerms, Vendor, VendorCategory

GL_ACCOUNTS = [
    ("1000", "Cash", AccountType.ASSET),
    ("2000", "AP Control", AccountType.LIABILITY),
    ("5100", "Expense - Lumber", AccountType.EXPENSE),
    ("5200", "Expense - Concrete & Masonry", AccountType.EXPENSE),
    ("5300", "Expense - Hardware & Fasteners", AccountType.EXPENSE),
]

CATEGORIES = [
    ("LUMBER", "Lumber & Sheet Goods", "5100"),
    ("CONCRETE", "Concrete & Masonry", "5200"),
    ("HARDWARE", "Hardware & Fasteners", "5300"),
]

VENDORS = [  # name, terms, active, category, credit limit
    ("ACME Building Supply", PaymentTerms.NET30, True, "LUMBER", "5000.00"),
    ("Granite Ridge Concrete", PaymentTerms.NET60, True, "CONCRETE", "2000.00"),
    ("Old Mill Hardware", PaymentTerms.NET30, False, "HARDWARE", "1000.00"),
]

SKUS = [
    ("SKU-9234", "2x4x8 SPF stud", "EA", "12.50"),
    ("SKU-1001", '3/4" CDX plywood 4x8', "EA", "48.00"),
    ("SKU-2001", "Portland cement 94 lb", "BAG", "15.75"),
    ("SKU-2002", "Concrete mix 80 lb", "BAG", "6.25"),
    ("SKU-2003", "Rebar #4 20 ft", "EA", "11.40"),
    ("SKU-3001", '3" deck screws 5 lb', "BOX", "34.99"),
    ("SKU-3002", "Joist hanger 2x8", "EA", "2.15"),
    ("SKU-3003", "16d framing nails 50 lb", "BOX", "89.00"),
]


def seed_if_empty(db: Session) -> None:
    if db.scalar(select(Vendor.id).limit(1)) is not None:
        return
    db.add_all(GLAccount(code=c, name=n, type=t) for c, n, t in GL_ACCOUNTS)
    db.flush()
    cats = {code: VendorCategory(code=code, name=name, expense_account_code=acct) for code, name, acct in CATEGORIES}
    db.add_all(cats.values())
    db.flush()
    db.add_all(
        Vendor(name=n, payment_terms=t, is_active=a, category_id=cats[c].id, credit_limit=Decimal(lim))
        for n, t, a, c, lim in VENDORS
    )
    db.add_all(
        SKU(code=c, description=d, unit_of_measure=u, default_unit_cost=Decimal(p), is_active=True)
        for c, d, u, p in SKUS
    )
    db.commit()
