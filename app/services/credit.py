"""Credit-limit check, run as a background task after writes that change a vendor's AP.

Idempotent: flags every unpaid invoice of a vendor whose open AP exceeds its
credit limit, and resolves flags once the vendor is back within the limit (or
an invoice is paid). Never raises: a failed run is logged and corrected by the
next relevant write for that vendor. The PO block does its own live check, so
it never depends on this task having run.
"""

import logging
from typing import Callable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import FlagCode, Invoice, InvoiceFlag, Vendor, utcnow
from app.money import fmt
from app.services.exposure import UNPAID_STATUSES, credit_position

logger = logging.getLogger("p2p.credit_check")


def check_vendor_credit(session_factory: Callable[[], Session], vendor_id: int) -> None:
    try:
        with session_factory() as db:
            result = _check(db, vendor_id)
            db.commit()
    except IntegrityError:
        # Another run inserted the same active flag first; that run's result stands.
        logger.info("credit_check vendor_id=%s raced with a concurrent run; skipped", vendor_id)
        return
    except Exception:
        logger.exception("credit_check vendor_id=%s failed", vendor_id)
        return
    if result is not None:
        logger.info(
            "credit_check vendor_id=%s open_ap=%s credit_limit=%s over_limit=%s flagged=%s resolved=%s",
            vendor_id, *result,
        )


def _check(db: Session, vendor_id: int):
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        logger.warning("credit_check vendor_id=%s not found", vendor_id)
        return None

    pos = credit_position(db, vendor)
    unpaid = db.scalars(
        select(Invoice).where(Invoice.vendor_id == vendor_id, Invoice.status.in_(UNPAID_STATUSES))
    ).all()
    unpaid_ids = {i.id for i in unpaid}
    active = db.scalars(
        select(InvoiceFlag).where(
            InvoiceFlag.vendor_id == vendor_id,
            InvoiceFlag.code == FlagCode.CREDIT_LIMIT_EXCEEDED,
            InvoiceFlag.resolved_at.is_(None),
        )
    ).all()
    flagged_ids = {f.invoice_id for f in active}
    now = utcnow()

    flagged = resolved = 0
    for flag in active:
        if not pos.over_limit or flag.invoice_id not in unpaid_ids:
            flag.resolved_at = now
            resolved += 1

    if pos.over_limit:
        details = {
            "open_ap": fmt(pos.open_ap),
            "credit_limit": fmt(pos.credit_limit),
            "over_by": fmt(pos.over_by),
        }
        for inv in unpaid:
            if inv.id not in flagged_ids:
                db.add(
                    InvoiceFlag(
                        invoice_id=inv.id,
                        vendor_id=vendor_id,
                        code=FlagCode.CREDIT_LIMIT_EXCEEDED,
                        details=details,
                        created_at=now,
                    )
                )
                flagged += 1
    db.flush()
    limit = fmt(pos.credit_limit) if pos.has_limit else None
    return fmt(pos.open_ap), limit, pos.over_limit, flagged, resolved
