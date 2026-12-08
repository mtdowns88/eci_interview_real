"""The only writer of GL entries. Every posting is a balanced journal."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models import GLEntry, utcnow
from app.money import ZERO, q2

CASH = "1000"
AP_CONTROL = "2000"


class UnbalancedJournalError(RuntimeError):
    pass


@dataclass
class JournalLine:
    account_code: str
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    invoice_id: Optional[int] = None
    payment_id: Optional[int] = None
    memo: Optional[str] = None


def post_journal(db: Session, lines: list[JournalLine]) -> list[GLEntry]:
    total_dr = sum((q2(l.debit) for l in lines), ZERO)
    total_cr = sum((q2(l.credit) for l in lines), ZERO)
    if not lines or total_dr != total_cr or total_dr == ZERO:
        raise UnbalancedJournalError(f"Unbalanced journal: debits {total_dr} != credits {total_cr}")

    journal_id = str(uuid4())
    now = utcnow()
    entries = [
        GLEntry(
            journal_id=journal_id,
            invoice_id=l.invoice_id,
            payment_id=l.payment_id,
            account_code=l.account_code,
            debit=q2(l.debit),
            credit=q2(l.credit),
            memo=l.memo,
            posted_at=now,
        )
        for l in lines
    ]
    db.add_all(entries)
    db.flush()
    return entries
