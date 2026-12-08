# P2P API — Stretch Goals Spec

Builds on the core API in [design_spec.md](design_spec.md). It covers the three stretch goals from [interview_challenge_dev.md](../interview_challenge_dev.md):

1. **Vendor exposure**: `GET /vendors/{id}/exposure`
2. **Agent wrapper**: an MCP server over the existing API (via `fastapi-mcp`), driven from Claude Code
3. **Credit-limit background task**: flags invoices when a vendor's open AP exceeds its credit limit, and blocks new POs for that vendor

---

## 1. Decisions (confirmed)

| # | Topic | Decision |
|---|---|---|
| S1 | Exposure definition | **Posted AP only**: Σ `balance_due` of the vendor's `APPROVED` and `PARTIALLY_PAID` invoices. This equals the vendor's AP Control (2000) balance. |
| S2 | Exposure detail | Aging buckets by due date, per-invoice list, credit-limit headroom, per-PO breakdown. |
| S3 | Agent wrapper | **MCP server** generated from the FastAPI app with `fastapi-mcp`, mounted on the same app. The user drives it from **Claude Code**. No Anthropic SDK code in this repo. |
| S4 | Agent scope | Any P2P step, multi-step instructions allowed. Claude chains tool calls itself. |
| S5 | Agent retries | Every `POST` also accepts an optional `idempotency_key` **query parameter** (MCP tool calls can't set headers). |
| S6 | Credit limit | New `vendor.credit_limit` (nullable = no limit). "Open AP" for the credit check is the same figure as S1. |
| S7 | What gets flagged | When open AP > credit limit, **all open invoices** of the vendor (every status except `PAID`) get a `CREDIT_LIMIT_EXCEEDED` flag. |
| S8 | Flag effect | **Blocks `create_purchase_order` and `submit_purchase_order`** for that vendor. Invoices themselves aren't blocked; the flag is informational on them. |
| S9 | Block source | The PO block uses a **live check at request time** (recomputes open AP), not the async flag state, so it is never stale. |
| S10 | Trigger | Credit check runs **after relevant writes only**, as a FastAPI background task after the response is sent. No periodic sweep and no manual endpoint. |
| S11 | Clearing | When open AP falls back to or under the limit, the next check **auto-resolves** flags (`resolved_at` set; rows kept for audit). |

## 2. Assumptions to confirm

- **B1** "Exceeds" is strict: open AP **>** credit_limit. Exactly at the limit is allowed.
- **B2** The PO block looks only at posted AP. The new PO's own value and other open POs (commitments) don't count toward the limit.
- **B3** Seeded limits: ACME `5000.00`, Granite Ridge `2000.00`, Old Mill `1000.00`. Credit limits are seeded only, with no endpoint to change them (consistent with D11 in the core spec).
- **B4** Exposure `as_of` defaults to today (UTC). Aging buckets: `current` (not yet due), `1_30`, `31_60`, `61_90`, `90_plus` days past due.
- **B5** All existing operations, plus the new ones below, are exposed as MCP tools. Claude Code's own per-tool permission prompts are the human-in-the-loop for approvals and payments.
- **B6** The flag check only runs after writes (S10). If a background run fails, the vendor's flags stay stale until the next relevant write for that vendor. The PO block (S9) is unaffected.

---

## 3. Data model changes

**`vendor`**: add `credit_limit` (`MoneyType`, nullable).

**`invoice_flag`** (new):

| column | type | notes |
|---|---|---|
| `id` | int PK | |
| `invoice_id` | FK → invoice | |
| `vendor_id` | FK → vendor | denormalized for filtering |
| `code` | str | `CREDIT_LIMIT_EXCEEDED` (open set for future flag types) |
| `details` | JSON | snapshot: `{open_ap, credit_limit, over_by}` at flag time |
| `created_at` | UTC datetime | |
| `resolved_at` | UTC datetime, nullable | null = active |

- A partial unique index on `(invoice_id, code) WHERE resolved_at IS NULL` (`sqlite_where`) allows at most one active flag per code per invoice. This also makes concurrent checks safe.
- `Invoice.flags` relationship. Invoice responses gain `flags: [{code, details, created_at}]` (active only).

The new table and column come from `create_all`. An existing `p2p.db` must be deleted to pick up the new vendor column (the README already says how to reset). No migration tool.

---

## 4. Shared service: `app/services/exposure.py`

```python
OPEN_AP_STATUSES = {APPROVED, PARTIALLY_PAID}            # posted, unpaid
UNPAID_STATUSES  = all InvoiceStatus except PAID         # "open invoices" for flagging (S7)

def open_ap(db, vendor_id) -> Decimal                    # Σ balance_due over OPEN_AP_STATUSES
def credit_position(db, vendor) -> CreditPosition        # credit_limit, open_ap, available_credit, over_limit, over_by
def exposure(db, vendor, as_of: date) -> Exposure        # everything in §5
```

One function feeds all three features, so the exposure endpoint, the PO block and the background task can't disagree.

---

## 5. Stretch 1: `GET /vendors/{vendor_id}/exposure`

`operation_id`: `get_vendor_exposure`. Query: `as_of` (date, optional).

```json
{
  "vendor_id": 1,
  "vendor_name": "ACME Building Supply",
  "as_of": "2026-12-07",
  "open_ap": "3105.00",
  "open_invoice_count": 3,
  "ap_control_balance": "3105.00",
  "credit": {
    "credit_limit": "5000.00",
    "available_credit": "1895.00",
    "over_limit": false,
    "over_by": "0.00",
    "utilization_pct": "62.10"
  },
  "aging": { "current": "2000.00", "1_30": "1105.00", "31_60": "0.00", "61_90": "0.00", "90_plus": "0.00" },
  "by_po": [
    { "po_id": 1, "po_status": "RECEIVED", "open_ap": "1105.00", "open_invoice_count": 1 }
  ],
  "invoices": [
    { "invoice_id": 4, "invoice_number": "INV-9", "po_id": 1, "status": "PARTIALLY_PAID",
      "amount": "1500.00", "amount_paid": "395.00", "balance_due": "1105.00",
      "invoice_date": "2026-10-20", "due_date": "2026-11-19", "days_past_due": 18,
      "aging_bucket": "1_30", "active_flags": ["CREDIT_LIMIT_EXCEEDED"] }
  ],
  "active_flag_count": 0
}
```

- `credit` is `null` when the vendor has no limit.
- `ap_control_balance` = Σ(credit − debit) on account 2000 over GL entries whose invoice belongs to the vendor. It must equal `open_ap`. It's returned as a built-in reconciliation check, and the tests assert they match.
- `invoices` is sorted by `due_date` ascending (oldest first), so an agent asked to "pay the oldest invoice" can take `invoices[0]`.
- `404 NOT_FOUND` for an unknown vendor.

---

## 6. Stretch 3: credit-limit check and PO block

### 6.1 Background task: `app/services/credit.py`

```python
def check_vendor_credit(session_factory, vendor_id: int) -> None:
    """Idempotent. Own session + transaction. Never raises (logs and returns)."""
    with session_factory() as db:
        vendor = db.get(Vendor, vendor_id)
        pos = credit_position(db, vendor)
        open_invoices = invoices of vendor with status in UNPAID_STATUSES
        active = active CREDIT_LIMIT_EXCEEDED flags for vendor
        if pos.over_limit:
            add a flag for each open invoice lacking an active one (details snapshot)
            resolve active flags on invoices no longer open (e.g. now PAID)
        else:
            resolve all active flags
        db.commit()
        log one structured line: vendor_id, open_ap, credit_limit, flagged, resolved
```

- **Triggers (S10):** routes schedule it with FastAPI `BackgroundTasks` after a write that changes a vendor's open AP or set of open invoices:
  - `create_invoice` (a new open invoice may need a flag)
  - `approve_invoice` (open AP goes up)
  - `create_payment` (open AP goes down, invoices may become PAID)
- It's scheduled only after `idempotency.execute` returns successfully. Errors raise before scheduling, and Starlette doesn't run background tasks on error responses. Idempotent replays also skip scheduling.
- Starlette runs the sync function in its threadpool after the response is sent. That's the "async background task" in the challenge: the caller never waits for it.
- Concurrency: each run is one `BEGIN IMMEDIATE` transaction (SQLite serializes them). A race on inserting the same flag hits the partial unique index. The task catches `IntegrityError` and treats it as already flagged.
- Failures are logged with `logger.exception` and swallowed, so a failed check never affects the API response (see B6).

### 6.2 PO block (synchronous)

In `create_po` and `submit_po`, after the inactive-vendor check:

```python
pos = credit_position(db, vendor)
if pos.over_limit:
    raise ApiError(422, "VENDOR_CREDIT_LIMIT_EXCEEDED",
        f"Vendor {id} open AP {open_ap} exceeds credit limit {limit} by {over_by}; new purchase orders are blocked.",
        {"vendor_id", "credit_limit", "open_ap", "over_by"},
        suggested_actions=["get_vendor_exposure", "create_payment"])
```

`retryable: true`, because paying down AP lifts the block. The PO's `allowed_actions` is unchanged. The block is a vendor condition, not a PO state, so it comes back as an error rather than in the PO's state.

### 6.3 Read endpoints

- **`GET /invoice-flags`** (`list_invoice_flags`): filters `vendor_id`, `invoice_id`, `code`, `active` (bool, default `true`), plus the usual pagination.
- Invoice responses gain `flags` (active).
- Exposure gains `active_flag_count` and per-invoice `active_flags`.

---

## 7. Stretch 2: MCP agent wrapper

### 7.1 Server

- Add `fastapi-mcp==0.4.0` to requirements, **with `mcp>=1.12,<2`**. fastapi-mcp 0.4.0 crashes at startup with `mcp` 2.x, which pip resolves by default. The interface is `FastApiMCP(app, name, description, describe_all_responses, describe_full_response_schema, include_operations / exclude_operations, include_tags / exclude_tags, headers, …)` with `.mount_http(mount_path=…)`.
- fastapi-mcp passes `description` into mcp's `version` slot, so `AGENT_GUIDE` is set directly as `mcp.server.instructions`. That makes it reach clients as the MCP server instructions.
- In `create_app()`, after all routers are included:

```python
mcp = FastApiMCP(
    app,
    name="p2p",
    description=AGENT_GUIDE,          # see 7.3
    describe_all_responses=True,       # tool descriptions list error responses too
)
mcp.mount_http()                       # streamable HTTP at /mcp
```

- Tool name = `operation_id` (already stable and snake_case). That's 18 core tools plus `get_vendor_exposure` and `list_invoice_flags`.
- fastapi-mcp calls the app in-process over ASGI. Validation, error envelopes and idempotency behave exactly as over HTTP.
- At implementation, confirm the `mount_http` path argument name and that non-2xx responses reach the agent with the JSON error body intact. The agent depends on `code`, `retryable` and `suggested_actions`.

### 7.2 `idempotency_key` query parameter (S5)

The `idempotency_key` dependency accepts either the `Idempotency-Key` header or `?idempotency_key=` (≤ 255 chars). If both are given and differ, it returns `400 VALIDATION_ERROR`. The query parameter appears as an optional argument on every POST tool.

### 7.3 Making the tools agent-friendly

Tool descriptions come from each route's docstring, parameter descriptions and response schemas. So:

- **Every route gets a docstring** written for the agent: what it does, its preconditions (status, vendor active/under limit), what it returns, and the usual next step. For example: *"Record goods received against a SUBMITTED or PARTIALLY_RECEIVED PO. Use `po_line_id` values from `get_purchase_order`. All lines succeed or none do. Next: `create_invoice` / `match_invoice`."*
- Add `description=` to filter params, e.g. `list_vendors.name`: *"case-insensitive substring; use this to resolve a vendor name like 'ACME' to an id"*.
- **`AGENT_GUIDE`** (the MCP server description), roughly:
  - Resolve names first: vendors via `list_vendors(name=…)`, SKUs via `list_skus(code=…)` or `q=`. If more than one match comes back, ask the user instead of guessing.
  - Money values are strings with 2 decimals, e.g. `"12.50"`.
  - After each call, check `allowed_actions` for the valid next steps.
  - On errors, read `error.code`, `retryable` and `suggested_actions`. Retryable errors (e.g. `MATCH_EXCEEDS_RECEIVED_VALUE`) mean another step must happen first.
  - Pass a unique `idempotency_key` on every POST so a retry never double-posts.
  - Don't approve invoices or create payments unless the instruction asks for it.

### 7.4 Claude Code setup

Add a project-scoped `.mcp.json` (committed; port must match the running server):

```json
{ "mcpServers": { "p2p": { "type": "http", "url": "http://localhost:8001/mcp" } } }
```

Or run `claude mcp add --transport http p2p http://localhost:8001/mcp`. The README gets a short "Use from Claude Code" section with these instructions and the example prompts below.

### 7.5 Example instructions (manual acceptance)

1. *"Create a PO for 50 units of SKU-9234 from vendor ACME at $12.50/unit."* (the challenge example) → `list_vendors(name="ACME")`, then `create_purchase_order`.
2. *"Submit PO 2, receive everything on it, then invoice INV-77 for the full received value, match and approve it."* → a chain of 5 or more calls that follows `allowed_actions`.
3. *"Invoice INV-78 for $900 on PO 3 and match it."* when only $250 has been received → the agent hits `MATCH_EXCEEDS_RECEIVED_VALUE` and reports the shortfall and the suggested next step instead of retrying blindly.
4. *"What's our exposure to Granite Ridge? Pay their oldest invoice in full."* → `get_vendor_exposure`, then `create_payment` for `invoices[0].balance_due`.
5. *"Create a PO for 10 bags of cement from Granite Ridge"* while Granite is over its limit → `VENDOR_CREDIT_LIMIT_EXCEEDED`, and the agent explains how to lift it.

---

## 8. Test plan (pytest)

**Exposure**
- Open AP counts only APPROVED and PARTIALLY_PAID balances. PENDING, MATCHED and PAID are excluded.
- `ap_control_balance == open_ap` after approvals and partial payments.
- Aging buckets with a fixed `as_of` (due today → current; due 45 days ago → `31_60`).
- `by_po` sums equal `open_ap`. `credit` is `null` for a vendor without a limit. Unknown vendor → 404.

**Credit check and block**
- Approve invoices past Granite's 2000.00 limit → after the request, all of Granite's unpaid invoices (including a PENDING one) have an active flag. `TestClient` runs background tasks before returning, so tests can assert right away.
- `create_purchase_order` and `submit_purchase_order` for Granite → `422 VENDOR_CREDIT_LIMIT_EXCEEDED`, `retryable: true`.
- Pay down to ≤ the limit → flags resolved (`resolved_at` set, still listed with `active=false`), and PO create succeeds again.
- Exactly at the limit → not over (B1).
- Running the check twice creates no duplicate flags. Calling `check_vendor_credit` directly with an unknown vendor logs and returns.
- An idempotent replay doesn't schedule a check, and a failed request doesn't either.

**MCP**
- In-process, the MCP tool list contains every `operation_id`, including the two new ones. Use fastapi-mcp's tool registry, or an MCP client session over the mounted app if that's simple with `mcp` 2.3.
- One tool call through MCP (`list_vendors`) returns the same JSON as the HTTP route.
- One failing tool call (`approve_invoice` on a PENDING invoice) surfaces the `INVOICE_NOT_MATCHED` envelope.
- `idempotency_key` query parameter: replay returns the original, and a key that conflicts with the header → 400.
- The §7.5 prompts are run by hand in Claude Code and recorded in `docs/agent_demo.md`.

---

## 9. Build order

1. `credit_limit` + seed values, `exposure.py`, exposure endpoint + tests
2. `InvoiceFlag` model, `credit.py`, background-task wiring on the 3 routes, PO block, `list_invoice_flags`, invoice `flags` + tests
3. `idempotency_key` query parameter + test
4. Agent-oriented docstrings and parameter descriptions on all routes, `AGENT_GUIDE`
5. `fastapi-mcp` mount + MCP tests, `.mcp.json`, README section
6. Manual Claude Code run of §7.5 → `docs/agent_demo.md`

## 10. Out of scope

Periodic sweeps or a scheduler (S10 chose after-write only), an endpoint to edit credit limits, MCP auth, multi-currency limits, and blocking invoice approval on the credit limit (S8 chose blocking POs only).
