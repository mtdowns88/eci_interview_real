"""Idempotency-Key support for POST endpoints.

The record is written in the same transaction as the business change, so the
side effects and the stored response commit (or roll back) together. Only 2xx
responses are stored: a rejected call (e.g. a failed match) can be retried with
the same key once the blocking state has changed.
"""

import hashlib
import json
from typing import Callable, Optional

from fastapi import Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import IdempotencyRecord

REPLAY_HEADER = "Idempotent-Replayed"


def idempotency_key(
    header_key: Optional[str] = Header(
        None,
        alias="Idempotency-Key",
        max_length=255,
        description="Optional. Repeating a request with the same key returns the original response without re-executing it.",
    ),
    query_key: Optional[str] = Query(
        None,
        alias="idempotency_key",
        max_length=255,
        description=(
            "Optional unique key for safe retries (alternative to the Idempotency-Key header). "
            "Repeating the call with the same key returns the original response and does not act twice."
        ),
    ),
) -> Optional[str]:
    if header_key and query_key and header_key != query_key:
        raise ApiError(
            400,
            "VALIDATION_ERROR",
            "Idempotency-Key header and idempotency_key query parameter differ; send one.",
            {"header": header_key, "query": query_key},
        )
    return header_key or query_key


def _hash(method: str, path: str, payload: Optional[BaseModel]) -> str:
    body = payload.model_dump(mode="json") if payload is not None else None
    raw = json.dumps({"method": method, "path": path, "body": body}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def execute(
    db: Session,
    request: Request,
    key: Optional[str],
    payload: Optional[BaseModel],
    action: Callable[[], BaseModel],
    status_code: int = 200,
    after_commit: Optional[Callable[[dict], None]] = None,
) -> JSONResponse:
    """Run ``action`` in one transaction. ``after_commit(content)`` runs only when the action
    actually executed and committed (not on errors, not on idempotent replays)."""
    method, path = request.method, request.url.path
    request_hash = _hash(method, path, payload)

    if key:
        record = db.get(IdempotencyRecord, key)
        if record is not None:
            if record.request_hash != request_hash:
                raise ApiError(
                    409,
                    "IDEMPOTENCY_KEY_REUSED",
                    "This Idempotency-Key was already used for a different request.",
                    {"idempotency_key": key, "original_method": record.method, "original_path": record.path},
                )
            db.rollback()
            return JSONResponse(record.response_body, status_code=record.status_code, headers={REPLAY_HEADER: "true"})

    try:
        content = action().model_dump(mode="json")
        if key:
            db.add(
                IdempotencyRecord(
                    key=key,
                    method=method,
                    path=path,
                    request_hash=request_hash,
                    status_code=status_code,
                    response_body=content,
                )
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    if after_commit is not None:
        after_commit(content)
    return JSONResponse(content, status_code=status_code)
