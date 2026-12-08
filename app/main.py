"""FastAPI app factory. Run: uvicorn app.main:app --reload"""

import logging
import os
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI
from fastapi_mcp import FastApiMCP

from app.agent_guide import AGENT_GUIDE
from app.db import DEFAULT_DATABASE_URL, make_engine, make_sessionmaker
from app.errors import register_error_handlers
from app.models import Base
from app.routers import invoices, master_data, payments, purchase_orders
from app.seed import seed_if_empty


def _configure_logging() -> None:
    """Show app logs (e.g. the background credit check) alongside uvicorn's."""
    logger = logging.getLogger("p2p")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False


def create_app(database_url: Optional[str] = None) -> FastAPI:
    _configure_logging()
    engine = make_engine(database_url or os.getenv("P2P_DATABASE_URL", DEFAULT_DATABASE_URL))
    SessionLocal = make_sessionmaker(engine)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        Base.metadata.create_all(engine)
        with SessionLocal() as db:
            seed_if_empty(db)
        yield
        engine.dispose()

    app = FastAPI(
        title="P2P API",
        version="1.0.0",
        description=(
            "Purchase-to-Pay API designed for agent tool-calling. Errors share one envelope "
            "{error: {code, message, details, retryable, suggested_actions}}; resources expose "
            "allowed_actions naming the next valid operation_ids. Money is a 2dp string. "
            "All POSTs accept an optional Idempotency-Key header."
        ),
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.SessionLocal = SessionLocal
    register_error_handlers(app)
    app.include_router(master_data.router)
    app.include_router(purchase_orders.router)
    app.include_router(invoices.router)
    app.include_router(payments.router)

    # MCP server over the same API: every operation_id becomes a tool, served at /mcp
    # (streamable HTTP). Tool calls run in-process against this app.
    mcp = FastApiMCP(app, name="p2p", describe_all_responses=True)
    # fastapi-mcp 0.4.0 passes `description` into mcp's Server(name, version) slot, so set the
    # version and the client-facing instructions explicitly.
    mcp.server.version = app.version
    mcp.server.instructions = AGENT_GUIDE
    mcp.mount_http(mount_path="/mcp")
    app.state.mcp = mcp
    return app


app = create_app()
