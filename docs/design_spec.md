# P2P API — Design Spec (Core Scope)

Source: [interview_challenge_dev.md](../interview_challenge_dev.md). This spec covers the **core** workflows plus these additions: a SKU table, list APIs, payments (multiple invoices per PO, partial payments, one payment across many invoices), one category per vendor, and idempotent POSTs. Stretch goals (exposure, NL agent wrapper, credit-limit background job) are out of scope.

---

## 1. Decisions (confirmed)

| # | Topic | Decision |
|---|---|---|
| D1 | Vendor category | Each vendor has **one** category; the category maps to one expense GL account. |
| D2 | GL on approval | **Dr Expense (vendor's category account) / Cr AP Control.** This is the reverse of the challenge text ("Debit AP Control, Credit Expense"), which is backwards for an accrual. Raise it with the interviewer. |
| D3 | Match with partial receipt | Invoice becomes `MATCHED` if within received value; the response carries the flag `PARTIAL_RECEIPT_PENDING` with unreceived qty/value. |
| D4 | Match basis | **Cumulative header amount**: this invoice + all other already-matched invoices on the PO ≤ total received value. |
| D5 | Match rejection | `422`, invoice **stays `PENDING`** and can be matched again after more goods arrive. |
| D6 | Payments | `Payment` + `PaymentAllocation`; one payment can pay several invoices of the same vendor. New invoice status `PARTIALLY_PAID`. |
| D7 | GL on payment | **Dr AP Control / Cr Cash**, one balanced pair per allocation. |
| D8 | PO status | Add `PARTIALLY_RECEIVED`. PO auto-closes when fully received and fully invoiced and every invoice is `PAID`. |
| D9 | SKU | Global SKU catalog (any vendor can supply any SKU). PO line `unit_cost` defaults from `sku.default_unit_cost` and can be overridden. |
| D10 | List APIs | All entities, with `limit`/`offset` pagination and filters. |
| D11 | Master data | Vendors and SKUs are seeded only; API exposes list and get-by-id, no create/update. |
| D12 | Money | Python `Decimal`, stored as **integer cents** (SQLite's `Numeric` round-trips through float, so cents keep amounts exact); serialized as JSON **strings** (`"1250.00"`). Rounding `ROUND_HALF_UP` to 2dp. |
| D13 | Invoice creation gate | PO must be `SUBMITTED`, `PARTIALLY_RECEIVED` or `RECEIVED`. |
| D14 | Idempotency | `Idempotency-Key` header supported on every `POST` (core, not deferred). |

## 2. Assumptions to confirm

Small calls made while writing the spec; each is cheap to change.

- **A1** Quantities are positive **integers** (units). Building materials sold by length/weight would need `Decimal` qty.
- **A2** A SKU may appear **at most once** per PO (keeps receipt lines unambiguous).
- **A3** Receipts reference PO lines by `po_line_id`.
- **A4** `invoice.vendor_id` is required and must equal the PO's vendor (checked, not derived).
- **A5** Invoices may be **less** than the available received value (no lower tolerance). No price/qty tolerance band.
- **A6** Submitting a PO re-checks that the vendor is still active.
- **A7** `due_date = invoice_date + 30/60 days` from vendor payment terms; informational only.
- **A8** No auth, no taxes, freight or currency (single currency, USD).
- **A9** Only successful (2xx) responses are stored for idempotent replay; failed calls can be retried with the same key (needed for D5).

---

## 3. Stack & project layout

Python 3.12, FastAPI, SQLAlchemy 2.0 (typed `Mapped[]` ORM), Pydantic v2, SQLite file `p2p.db` (tables created and seeded on startup if empty; delete the file to reset), pytest + `httpx`/`TestClient`.

```
app/
  main.py            # FastAPI app, lifespan: create_all + seed, routers, exception handlers
  db.py              # engine, SessionLocal, get_db dependency, SQLite pragmas (foreign_keys=ON)
  models.py          # SQLAlchemy models + enums
  schemas.py         # Pydantic request/response models
  errors.py          # ApiError + error codes + handlers
  idempotency.py     # Idempotency-Key handling
  money.py           # Decimal helpers (q2(), Money type for Pydantic)
  seed.py
  services/
    purchase_orders.py   # create, submit, receive, status recompute
    invoices.py          # create, match, approve
    payments.py          # create payment + allocations
    gl.py                # post_journal() — the only writer of GLEntry; asserts balance
  routers/
    vendors.py  skus.py  purchase_orders.py  invoices.py  payments.py  gl_entries.py
tests/
README.md            # `pip install -r requirements.txt && uvicorn app.main:app --reload`
```

Routers are thin: parse, call a service, return a schema. All business rules live in `services/`. Each mutating request runs in one transaction (all-or-nothing).

---

## 4. Data model

### 4.1 Reference tables (seeded)

**`gl_account`**: `code` (PK, str), `name`, `type` (`ASSET|LIABILITY|EXPENSE`)

| code | name | type |
|---|---|---|
| 1000 | Cash | ASSET |
| 2000 | AP Control | LIABILITY |
| 5100 | Expense – Lumber | EXPENSE |
| 5200 | Expense – Concrete & Masonry | EXPENSE |
| 5300 | Expense – Hardware & Fasteners | EXPENSE |

**`vendor_category`**: `id`, `code` (unique, e.g. `LUMBER`), `name`, `expense_account_code` (FK → gl_account)

### 4.2 Master data

**`vendor`**: `id`, `name` (unique), `payment_terms` (`NET30|NET60`), `is_active` (bool), `category_id` (FK, not null), `created_at`

**`sku`**: `id`, `code` (unique, e.g. `SKU-9234`), `description`, `unit_of_measure` (e.g. `EA`, `BAG`, `BOX`), `default_unit_cost` (Numeric 12,2), `is_active`

### 4.3 Purchasing

**`purchase_order`**: `id`, `vendor_id` (FK), `status` (`DRAFT|SUBMITTED|PARTIALLY_RECEIVED|RECEIVED|CLOSED`), `created_at`, `submitted_at`, `closed_at`

**`po_line_item`**: `id`, `po_id` (FK), `line_number`, `sku_id` (FK), `sku` (code snapshot), `description` (defaults from SKU), `qty_ordered` (int > 0), `qty_received` (int ≥ 0, default 0), `unit_cost` (Numeric 12,2, ≥ 0)
- Constraints: `CHECK (qty_received <= qty_ordered)`, `UNIQUE (po_id, sku_id)`
- Derived (not stored): `line_total = qty_ordered × unit_cost`, `received_value = qty_received × unit_cost`, `qty_outstanding`

**`goods_receipt`**: `id`, `po_id` (FK), `received_by` (str), `received_at`, `notes`

**`goods_receipt_line`**: `id`, `receipt_id` (FK), `po_line_id` (FK), `qty_received` (int > 0)

`po_line_item.qty_received` is a denormalized running total, updated in the same transaction as the receipt line insert. Σ receipt lines must always equal it (asserted in tests).

### 4.4 Payables

**`invoice`**: `id`, `vendor_id` (FK), `po_id` (FK), `invoice_number`, `invoice_date`, `due_date`, `amount` (Numeric 12,2, > 0), `amount_paid` (Numeric 12,2, default 0), `status` (`PENDING|MATCHED|APPROVED|PARTIALLY_PAID|PAID`), `match_flags` (JSON list, nullable), `matched_at`, `approved_at`, `paid_at`, `created_at`
- Constraints: `UNIQUE (vendor_id, invoice_number)`, `CHECK (amount_paid <= amount)`
- Derived: `balance_due = amount − amount_paid`

**`payment`**: `id`, `vendor_id` (FK), `amount` (= Σ allocations), `payment_date`, `method` (`ACH|CHECK|WIRE`), `reference` (str, nullable), `created_at`

**`payment_allocation`**: `id`, `payment_id` (FK), `invoice_id` (FK), `amount` (> 0). `UNIQUE (payment_id, invoice_id)`

**`gl_entry`**: `id`, `journal_id` (UUID string grouping one balanced posting), `invoice_id` (FK, nullable), `payment_id` (FK, nullable), `account_code` (FK → gl_account), `debit` (Numeric, default 0), `credit` (Numeric, default 0), `memo`, `posted_at`
- Constraint: `CHECK ((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0))`
- Invariant enforced in `gl.post_journal()`: Σ debit = Σ credit per `journal_id`, else raise (500, a bug).

### 4.5 Infrastructure

**`idempotency_record`**: `key` (PK), `method`, `path`, `request_hash` (sha256 of canonical JSON body), `status_code`, `response_body` (JSON), `created_at`

---

## 5. State machines

**Purchase order**

```
DRAFT --submit--> SUBMITTED --receive(partial)--> PARTIALLY_RECEIVED --receive(rest)--> RECEIVED --(auto)--> CLOSED
                       \_____________________receive(all)______________________________/
```

- After each receipt: all lines fully received → `RECEIVED`; else any received → `PARTIALLY_RECEIVED`.
- Auto-close check runs after each payment: PO is `RECEIVED` **and** Σ invoice amounts on the PO = PO received value **and** every invoice on the PO is `PAID` → `CLOSED`, `closed_at` set.

**Invoice**

```
PENDING --match ok--> MATCHED --approve--> APPROVED --pay(part)--> PARTIALLY_PAID --pay(rest)--> PAID
   ^  |                                         \____________________pay(all)______________________/
   |__| match rejected (stays PENDING)
```

Each PO and invoice response includes **`allowed_actions`**, listing the `operation_id`s of valid next calls (e.g. `["submit_purchase_order"]`, `["receive_purchase_order", "create_invoice"]`, `["match_invoice"]`, `["approve_invoice"]`, `["create_payment"]`, `[]`), so an agent can plan its next call without knowing the state machine.

---

## 6. API

### 6.1 Conventions

- JSON only, `snake_case`, IDs are integers, timestamps ISO-8601 UTC, money and unit costs are strings with 2dp.
- **Single resource** → the resource object. **List** → `{"items": [...], "total": int, "limit": int, "offset": int}`. Default `limit=50`, max `200`; ordered by `id` ascending.
- **Action endpoints** (`submit`, `receive`, `match`, `approve`) return the updated resource, and `200`. Creates return `201`.
- **Warnings** (non-fatal, e.g. D3) are returned in a `warnings` array on the resource response: `[{"code": "PARTIAL_RECEIPT_PENDING", "message": "...", "details": {...}}]`.
- FastAPI is configured with explicit `response_model`s, `operation_id`s (`create_purchase_order`, `match_invoice`, …) and field descriptions, so `/openapi.json` reads well as a tool catalogue.

### 6.2 Error envelope

Every non-2xx response, including FastAPI's request-validation errors (remapped from the default shape):

```json
{
  "error": {
    "code": "MATCH_EXCEEDS_RECEIVED_VALUE",
    "message": "Invoice amount 1500.00 exceeds available received value 1250.00 on PO 7.",
    "details": { "invoice_amount": "1500.00", "received_value": "1250.00",
                 "already_matched": "0.00", "available_to_match": "1250.00" },
    "retryable": true,
    "suggested_actions": ["receive_purchase_order", "match_invoice"]
  }
}
```

`retryable` = "the same call may succeed later after some other state change". `suggested_actions` uses `operation_id`s.

| HTTP | code | When |
|---|---|---|
| 400 | `VALIDATION_ERROR` | Schema/type errors; `details.errors` lists field paths |
| 404 | `NOT_FOUND` | Unknown id (`details.resource`, `details.id`) |
| 409 | `INVALID_STATE` | Action not allowed in current status (`details.current_status`, `details.allowed_actions`) |
| 409 | `DUPLICATE_INVOICE_NUMBER` | Same `invoice_number` for vendor |
| 409 | `IDEMPOTENCY_KEY_REUSED` | Same key, different method/path/body |
| 422 | `VENDOR_INACTIVE` | PO create/submit for inactive vendor |
| 422 | `SKU_NOT_FOUND` / `SKU_INACTIVE` | Bad SKU on a PO line |
| 422 | `DUPLICATE_SKU_ON_PO` | A2 |
| 422 | `OVER_RECEIPT` | Receipt would exceed `qty_ordered` (`details.lines` with ordered/received/attempted) |
| 422 | `PO_LINE_NOT_ON_PO` | Receipt references a line from another PO |
| 422 | `VENDOR_MISMATCH` | Invoice vendor ≠ PO vendor; payment allocation invoice from another vendor |
| 422 | `PO_NOT_INVOICEABLE` | Invoice against `DRAFT`/`CLOSED` PO |
| 422 | `MATCH_EXCEEDS_RECEIVED_VALUE` | D4/D5 |
| 422 | `INVOICE_NOT_MATCHED` | Approve on non-`MATCHED` invoice (challenge's "cannot approve an unmatched invoice") |
| 422 | `INVOICE_NOT_PAYABLE` | Allocation to invoice not `APPROVED`/`PARTIALLY_PAID` |
| 422 | `OVERPAYMENT` | Allocation > `balance_due` |

### 6.3 Endpoints

#### Vendors & SKUs (read-only)

| Method | Path | Filters |
|---|---|---|
| GET | `/vendors` | `is_active`, `category_code`, `name` (substring) |
| GET | `/vendors/{id}` | |
| GET | `/skus` | `is_active`, `code`, `q` (substring on code/description) |
| GET | `/skus/{id}` | |

Vendor response embeds `category: {code, name, expense_account_code}`.

#### Purchase orders

**`POST /purchase-orders`** → 201

```json
{ "vendor_id": 1,
  "line_items": [ { "sku": "SKU-9234", "qty_ordered": 50, "unit_cost": "12.50" },
                  { "sku_id": 3, "qty_ordered": 10 } ] }
```

- Each line gives `sku` (code) **or** `sku_id`. `unit_cost` optional → SKU default. `description` optional → SKU description.
- Rules: vendor exists and active; ≥ 1 line; SKU exists and active; no duplicate SKU; `qty_ordered > 0`; `unit_cost ≥ 0`.

**`POST /purchase-orders/{id}/submit`** → 200. Requires `DRAFT`; vendor still active (A6).

**`POST /purchase-orders/{id}/receive`** → 200

```json
{ "received_by": "jdoe", "received_at": "2026-12-07T15:00:00Z",
  "line_items": [ { "po_line_id": 11, "qty_received": 20 } ] }
```

- Requires `SUBMITTED` or `PARTIALLY_RECEIVED`. `received_at` optional (defaults to now).
- Each `qty_received > 0`; the line belongs to this PO; no line repeated; `line.qty_received + qty ≤ qty_ordered`. All lines are checked first, and **any** failure rejects the whole receipt.
- Creates `goods_receipt` + lines, bumps `qty_received`, recomputes PO status.

**`GET /purchase-orders/{id}`** → full detail:

```json
{ "id": 7, "vendor_id": 1, "vendor_name": "ACME Building Supply", "status": "PARTIALLY_RECEIVED",
  "created_at": "...", "submitted_at": "...", "closed_at": null,
  "line_items": [ { "id": 11, "line_number": 1, "sku": "SKU-9234", "description": "...",
                    "qty_ordered": 50, "qty_received": 20, "qty_outstanding": 30,
                    "unit_cost": "12.50", "line_total": "625.00", "received_value": "250.00",
                    "receipt_status": "PARTIAL" } ],
  "totals": { "ordered_value": "625.00", "received_value": "250.00",
              "invoiced_value": "250.00", "matched_value": "250.00", "paid_value": "0.00" },
  "receipts": [ { "id": 3, "received_by": "jdoe", "received_at": "...",
                  "line_items": [ { "po_line_id": 11, "qty_received": 20 } ] } ],
  "invoice_ids": [4],
  "allowed_actions": ["receive"] }
```

`receipt_status` per line: `NONE | PARTIAL | FULL`. `matched_value` = Σ amounts of invoices in `MATCHED|APPROVED|PARTIALLY_PAID|PAID`.

**`GET /purchase-orders`**: filters `vendor_id`, `status`, `created_from`, `created_to`. Items are a summary (no receipts), with `totals`.

#### Invoices

**`POST /invoices`** → 201

```json
{ "vendor_id": 1, "po_id": 7, "invoice_number": "INV-1001",
  "invoice_date": "2026-12-07", "amount": "250.00" }
```

- PO exists and is invoiceable (D13); vendor matches PO (A4); `amount > 0`; `(vendor_id, invoice_number)` unique.
- Created `PENDING`, with `due_date` from terms. No amount check here. That happens at match.

**`POST /invoices/{id}/match`** → 200 (3-way match)

1. Requires `PENDING`, else `409 INVALID_STATE`.
2. `received_value` = Σ over PO lines (`qty_received × unit_cost`). This is the PO ↔ receipt leg; price comes from the PO.
3. `already_matched` = Σ `amount` of **other** invoices on the PO with status in `MATCHED|APPROVED|PARTIALLY_PAID|PAID`.
4. `available_to_match = received_value − already_matched`.
5. If `invoice.amount > available_to_match` → `422 MATCH_EXCEEDS_RECEIVED_VALUE`, `retryable: true` if the PO still has unreceived qty (else `false`, with `suggested_actions: []`, meaning vendor must issue a corrected invoice). Invoice stays `PENDING`.
6. Otherwise → `MATCHED`, `matched_at` set. If any PO line has `qty_received < qty_ordered`, add warning and persist in `match_flags`:
   `{"code": "PARTIAL_RECEIPT_PENDING", "details": {"unreceived_value": "375.00", "lines": [{"po_line_id": 11, "qty_outstanding": 30}]}}`

Response = invoice resource plus a `match` block: `{received_value, already_matched, available_to_match, invoice_amount, remaining_after_match}`.

Because invoices are counted cumulatively, two invoices on the same PO can never together exceed what was received. Overpayment is also guarded at payment time (allocation ≤ balance_due).

**`POST /invoices/{id}/approve`** → 200

- Requires `MATCHED`, else `422 INVOICE_NOT_MATCHED` (with `details.current_status`).
- Posts one journal via `gl.post_journal()`:

| account | debit | credit |
|---|---|---|
| vendor.category.expense_account_code (e.g. 5100) | amount | |
| 2000 AP Control | | amount |

- Status → `APPROVED`, `approved_at` set. Response includes `gl_entries`.

**`GET /invoices/{id}`**: invoice incl. `balance_due`, `match_flags`, `allowed_actions`, `allocations` (payment_id, amount, payment_date), `gl_entries`.

**`GET /invoices`**: filters `vendor_id`, `po_id`, `status`, `due_before`.

#### Payments

**`POST /payments`** → 201

```json
{ "vendor_id": 1, "payment_date": "2026-12-20", "method": "ACH", "reference": "ACH-55812",
  "allocations": [ { "invoice_id": 4, "amount": "250.00" },
                   { "invoice_id": 9, "amount": "100.00" } ] }
```

- ≥ 1 allocation; no repeated invoice; each `amount > 0`.
- Each invoice belongs to `vendor_id` (`VENDOR_MISMATCH`), is `APPROVED|PARTIALLY_PAID` (`INVOICE_NOT_PAYABLE`), and `amount ≤ balance_due` (`OVERPAYMENT`). Every allocation is checked before any write, and the payment is all-or-nothing.
- `payment.amount` = Σ allocations (server-computed; if the client sends `amount` it must equal the sum, else `400`).
- Per allocation: `amount_paid += amount`; status → `PAID` (balance 0, `paid_at` set) or `PARTIALLY_PAID`.
- One journal per payment, one pair per allocation (both rows carry `invoice_id` and `payment_id`):

| account | debit | credit |
|---|---|---|
| 2000 AP Control | alloc amount | |
| 1000 Cash | | alloc amount |

- Then run the PO auto-close check for each affected PO.
- Response: payment with allocations (each with the invoice's new `status` and `balance_due`) and `gl_entries`.

This is the "mark invoices as paid" API: paying the full `balance_due` marks an invoice `PAID`.

**`GET /payments/{id}`**, **`GET /payments`**: filters `vendor_id`, `invoice_id`, `paid_from`, `paid_to`.

#### GL entries

**`GET /gl-entries`**: filters `invoice_id`, `payment_id`, `journal_id`, `account_code`, `posted_from`, `posted_to`. Read-only, no get-by-id.

### 6.4 Idempotency (all `POST`s)

- Optional header `Idempotency-Key` (≤ 255 chars). Without it, behaviour is unchanged.
- First call: the handler runs; on 2xx, an `idempotency_record` is inserted **in the same transaction** as the business writes, so side effects and the record commit together.
- Repeat with same key + same method/path + same body hash → stored status/body returned unchanged, header `Idempotent-Replayed: true`, no side effects.
- Same key with different method/path/body → `409 IDEMPOTENCY_KEY_REUSED`.
- Non-2xx responses are not stored (A9), so a rejected match can be retried with the same key after more receipts.
- Implemented as a helper the routers call (`idempotency.execute(db, request, key, body, action)`) instead of middleware, so it shares the request's DB session.
- SQLite serializes writers. Mutating services open the transaction with `BEGIN IMMEDIATE` so the read-check-write in match/pay can't interleave.

---

## 7. Seed data (on startup)

- GL accounts and categories from §4.1: `LUMBER→5100`, `CONCRETE→5200`, `HARDWARE→5300`.
- Vendors:
  1. ACME Building Supply: NET30, active, LUMBER
  2. Granite Ridge Concrete: NET60, active, CONCRETE
  3. Old Mill Hardware: NET30, **inactive**, HARDWARE (to show the validation)
- SKUs (8), e.g. `SKU-9234` 2x4x8 SPF stud $12.50 EA; `SKU-1001` 3/4" CDX plywood 4x8 $48.00 EA; `SKU-2001` Portland cement 94 lb $15.75 BAG; `SKU-2002` concrete mix 80 lb $6.25 BAG; `SKU-2003` rebar #4 20ft $11.40 EA; `SKU-3001` 3" deck screws 5 lb $34.99 BOX; `SKU-3002` joist hanger 2x8 $2.15 EA; `SKU-3003` 16d framing nails 50 lb $89.00 BOX.

---

## 8. Test plan (pytest, in-memory SQLite per test)

Happy path: create PO → submit → partial receive → invoice → match (with `PARTIAL_RECEIPT_PENDING`) → approve (GL balanced, Dr 5100 / Cr 2000) → receive rest → 2nd invoice → match → approve → one payment covering both → both `PAID`, PO `CLOSED`, AP Control nets to 0.

Rules:
- PO for inactive vendor → `VENDOR_INACTIVE`
- Over-receipt (single and across two receipts) → `OVER_RECEIPT`; nothing persisted
- Receive on `DRAFT` → `INVALID_STATE`
- Invoice > received value → `MATCH_EXCEEDS_RECEIVED_VALUE`, stays `PENDING`; succeeds after more receipt
- Two invoices whose sum > received value → second rejected
- Approve `PENDING` invoice → `INVOICE_NOT_MATCHED`
- Partial payment → `PARTIALLY_PAID`, `balance_due` correct; overpayment → `OVERPAYMENT`
- Payment allocating to another vendor's invoice → `VENDOR_MISMATCH`
- Duplicate invoice number → `409`
- Idempotency: replay returns same body and no second GL journal; same key with different body → `409`
- Invariant: Σ debit = Σ credit over all `gl_entry` rows after every scenario

---

## 9. Suggested build order (≈60 min)

1. Skeleton, `db.py`, models, seed, `GET /vendors` & `/skus` (10 min)
2. Error envelope + money helpers (5)
3. PO create/submit/receive/get + list (15)
4. Invoice create/match/approve + `gl.post_journal` (15)
5. Payments + auto-close (10)
6. Idempotency helper wired into POSTs, README, happy-path test (5)

## 10. Out of scope / later

Stretch goals from the challenge; vendor/SKU CRUD; auth; tolerance bands; invoice line items; credit memos and voids/reversals; multi-currency; tax/freight; observability (request IDs plus `journal_id`/`agent_run_id` tracing headers are a natural next step for the "trace what an agent did" discussion).
