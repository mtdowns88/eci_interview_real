"""Run a P2P walkthrough against a live server and record every request/response.

Usage: .venv/bin/python scripts/demo.py [base_url]   (default http://localhost:8001)
Writes docs/demo_run.md and prints a one-line summary per call.
"""

import json
import sys
import time
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8001"
RUN = time.strftime("%H%M%S")  # keeps invoice numbers / idempotency keys unique across runs
OUT = Path(__file__).resolve().parent.parent / "docs" / "demo_run.md"

client = httpx.Client(base_url=BASE, timeout=10)
log: list[str] = [f"# P2P API demo run\n\nServer: `{BASE}` · run id `{RUN}`\n"]
step = 0


def call(title, method, path, body=None, params=None, headers=None, expect=None):
    global step
    step += 1
    r = client.request(method, path, json=body, params=params, headers=headers)
    data = r.json()
    ok = expect is None or r.status_code == expect
    mark = "✅" if ok else "❌"
    req = f"{method} {path}" + (f"?{httpx.QueryParams(params)}" if params else "")
    print(f"{mark} {step:>2}. {title:<58} {req:<45} -> {r.status_code}")
    log.append(f"## {step}. {title} {mark}\n")
    log.append(f"**Request** `{req}`" + (f" · headers `{headers}`" if headers else "") + "\n")
    if body is not None:
        log.append(f"```json\n{json.dumps(body, indent=2)}\n```\n")
    replay = r.headers.get("Idempotent-Replayed")
    log.append(f"**Response** `{r.status_code}`" + (f" · `Idempotent-Replayed: {replay}`" if replay else "") + "\n")
    log.append(f"```json\n{json.dumps(data, indent=2)}\n```\n")
    return data


# --- Master data ---------------------------------------------------------------------------
call("List active vendors", "GET", "/vendors", params={"is_active": "true"}, expect=200)
call("Search SKUs for 'stud'", "GET", "/skus", params={"q": "stud"}, expect=200)

# --- PO lifecycle -----------------------------------------------------------------------------
call("Reject PO for inactive vendor", "POST", "/purchase-orders",
     {"vendor_id": 3, "line_items": [{"sku": "SKU-3002", "qty_ordered": 10}]}, expect=422)

po = call("Create draft PO (50 studs @12.50 + 10 plywood @default)", "POST", "/purchase-orders",
          {"vendor_id": 1, "line_items": [
              {"sku": "SKU-9234", "qty_ordered": 50, "unit_cost": "12.50"},
              {"sku": "SKU-1001", "qty_ordered": 10}]}, expect=201)
po_id = po["id"]
stud, ply = po["line_items"][0]["id"], po["line_items"][1]["id"]


def receive(qtys):
    return {"received_by": "jdoe", "line_items": [{"po_line_id": l, "qty_received": q} for l, q in qtys]}


call("Reject receipt on a DRAFT PO", "POST", f"/purchase-orders/{po_id}/receive", receive([(stud, 5)]), expect=409)
call("Submit PO", "POST", f"/purchase-orders/{po_id}/submit", expect=200)
call("Reject over-receipt (60 of 50 studs)", "POST", f"/purchase-orders/{po_id}/receive",
     receive([(stud, 60)]), expect=422)
call("Partial receipt: 20 studs", "POST", f"/purchase-orders/{po_id}/receive", receive([(stud, 20)]), expect=200)

# --- Invoice matching ---------------------------------------------------------------------------
inv1 = call("Create invoice 1 for 300.00", "POST", "/invoices",
            {"vendor_id": 1, "po_id": po_id, "invoice_number": f"INV-{RUN}-1", "amount": "300.00"}, expect=201)
call("Match fails: 300.00 > 250.00 received (stays PENDING)", "POST", f"/invoices/{inv1['id']}/match", expect=422)
call("Reject approval of unmatched invoice", "POST", f"/invoices/{inv1['id']}/approve", expect=422)
call("Receive 4 more studs (300.00 received)", "POST", f"/purchase-orders/{po_id}/receive",
     receive([(stud, 4)]), expect=200)
call("Match succeeds, warns PARTIAL_RECEIPT_PENDING", "POST", f"/invoices/{inv1['id']}/match", expect=200)

# --- GL posting -------------------------------------------------------------------------------------
call("Approve invoice 1 -> Dr 5100 Expense / Cr 2000 AP", "POST", f"/invoices/{inv1['id']}/approve", expect=200)

call("Receive the rest (26 studs, 10 plywood)", "POST", f"/purchase-orders/{po_id}/receive",
     receive([(stud, 26), (ply, 10)]), expect=200)
inv2 = call("Create invoice 2 for remaining 805.00", "POST", "/invoices",
            {"vendor_id": 1, "po_id": po_id, "invoice_number": f"INV-{RUN}-2", "amount": "805.00"}, expect=201)
call("Match invoice 2 (no warnings)", "POST", f"/invoices/{inv2['id']}/match", expect=200)
call("Approve invoice 2", "POST", f"/invoices/{inv2['id']}/approve", expect=200)

# --- Payments --------------------------------------------------------------------------------------------
pay_body = {"vendor_id": 1, "method": "ACH", "reference": f"ACH-{RUN}", "allocations": [
    {"invoice_id": inv1["id"], "amount": "300.00"},
    {"invoice_id": inv2["id"], "amount": "400.00"}]}
key = {"Idempotency-Key": f"pay-{RUN}"}
call("One payment: inv1 in full, inv2 partial (idempotent)", "POST", "/payments", pay_body, headers=key, expect=201)
call("Replay same Idempotency-Key -> same response, no new payment", "POST", "/payments", pay_body,
     headers=key, expect=201)
call("Reject overpayment (500.00 > 405.00 due)", "POST", "/payments",
     {"vendor_id": 1, "allocations": [{"invoice_id": inv2["id"], "amount": "500.00"}]}, expect=422)
call("Pay remaining 405.00 on invoice 2", "POST", "/payments",
     {"vendor_id": 1, "allocations": [{"invoice_id": inv2["id"], "amount": "405.00"}]}, expect=201)

# --- Read back ------------------------------------------------------------------------------------------
call("PO detail: auto-CLOSED, totals per line", "GET", f"/purchase-orders/{po_id}", expect=200)
call("Payments for invoice 2", "GET", "/payments", params={"invoice_id": inv2["id"]}, expect=200)
call("AP Control GL entries for this run's invoices", "GET", "/gl-entries",
     params={"account_code": "2000", "invoice_id": inv2["id"]}, expect=200)

OUT.write_text("\n".join(log))
print(f"\nFull requests/responses: {OUT}")
