from dataclasses import dataclass
from typing import Callable, TypeVar

from fastapi import BackgroundTasks, Query, Request
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.services.credit import check_vendor_credit

T = TypeVar("T")


@dataclass
class Pagination:
    limit: int
    offset: int


def pagination(
    limit: int = Query(50, ge=1, le=200, description="Page size (max 200)."),
    offset: int = Query(0, ge=0),
) -> Pagination:
    return Pagination(limit, offset)


def paginate(db: Session, stmt: Select, page: Pagination, to_out: Callable) -> dict:
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = db.scalars(stmt.limit(page.limit).offset(page.offset)).unique().all()
    return {"items": [to_out(r) for r in rows], "total": total, "limit": page.limit, "offset": page.offset}


def schedule_credit_check(background: BackgroundTasks, request: Request) -> Callable[[dict], None]:
    """after_commit hook: queue the vendor credit check once the response is sent."""

    def _after(content: dict) -> None:
        background.add_task(check_vendor_credit, request.app.state.SessionLocal, content["vendor_id"])

    return _after


#: Error responses documented on every route, so the OpenAPI tool catalogue shows them.
ERROR_RESPONSES = {
    400: {"description": "VALIDATION_ERROR"},
    404: {"description": "NOT_FOUND"},
    409: {"description": "INVALID_STATE / conflict"},
    422: {"description": "Business rule violation"},
}
