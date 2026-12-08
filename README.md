# P2P API

Purchase-to-Pay REST API (FastAPI + SQLAlchemy + SQLite) built for agent tool-calling. Design: [docs/design_spec.md](docs/design_spec.md).

## Run

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt && .venv/bin/uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs. The database (`p2p.db`) is created and seeded with 3 vendors (with credit limits) and 8 SKUs on first start; delete the file to reset (required after upgrading from a version without credit limits). Set `P2P_DATABASE_URL` to use another database.

## Test

```bash
.venv/bin/python -m pytest -q
```

## Quick tour

```bash
curl -s -XPOST localhost:8000/purchase-orders -H 'content-type: application/json' \
  -d '{"vendor_id":1,"line_items":[{"sku":"SKU-9234","qty_ordered":50,"unit_cost":"12.50"}]}'
curl -s -XPOST localhost:8000/purchase-orders/1/submit
curl -s -XPOST localhost:8000/purchase-orders/1/receive -H 'content-type: application/json' \
  -d '{"received_by":"jdoe","line_items":[{"po_line_id":1,"qty_received":20}]}'
curl -s -XPOST localhost:8000/invoices -H 'content-type: application/json' \
  -d '{"vendor_id":1,"po_id":1,"invoice_number":"INV-1","amount":"250.00"}'
curl -s -XPOST localhost:8000/invoices/1/match
curl -s -XPOST localhost:8000/invoices/1/approve
curl -s -XPOST localhost:8000/payments -H 'content-type: application/json' \
  -d '{"vendor_id":1,"allocations":[{"invoice_id":1,"amount":"250.00"}]}'
```

## Conventions

- Money is a 2-decimal string (`"1250.00"`); stored as integer cents.
- Errors: `{"error": {"code", "message", "details", "retryable", "suggested_actions"}}`.
- POs and invoices return `allowed_actions` (operation ids of valid next calls).
- Every `POST` accepts an `Idempotency-Key` header; replays return the original response with `Idempotent-Replayed: true`.

## Use from Claude Code (MCP)

The app also serves an MCP server at `/mcp` (via `fastapi-mcp`): every API operation is a tool named after its operation id. Start the server, then either open Claude Code in this folder (the project's `.mcp.json` points at `http://localhost:8001/mcp`; change the port to match your server) or register it yourself:

```bash
claude mcp add --transport http p2p http://localhost:8001/mcp
```

Try:

- "Create a PO for 50 units of SKU-9234 from vendor ACME at $12.50/unit."
- "Submit that PO, receive everything, invoice INV-77 for the full amount, then match and approve it."
- "What's our exposure to ACME? Pay their oldest invoice in full."

Claude Code asks before each tool call unless you allow it; keep approvals and payments on ask.

## Stretch features

- `GET /vendors/{id}/exposure`: open AP (approved, unpaid), aging, per-PO and per-invoice breakdown, credit headroom, GL cross-check.
- Credit limit: after invoice create/approve and payments, a background task flags all unpaid invoices of a vendor whose open AP exceeds its limit (`GET /invoice-flags`), and POs for that vendor are blocked (`VENDOR_CREDIT_LIMIT_EXCEEDED`) until AP is paid down.
- POSTs accept `?idempotency_key=` as well as the `Idempotency-Key` header (MCP tools can't set headers).

Specs: [core](docs/design_spec.md), [stretch](docs/stretch_spec.md).
