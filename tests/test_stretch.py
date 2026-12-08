"""Stretch goals: vendor exposure, credit-limit check/PO block, idempotency query param, MCP tools."""

import asyncio

import pytest

import app.routers.common as routes_common
from app.services.credit import check_vendor_credit
from tests.conftest import ACME, GRANITE

GRANITE_LIMIT = "2000.00"


def approved(api, po, amount, number, vendor_id=ACME, invoice_date=None):
    body = {"vendor_id": vendor_id, "po_id": po["id"], "invoice_number": number, "amount": amount}
    if invoice_date:
        body["invoice_date"] = invoice_date
    inv = api.post("/invoices", body, status=201)
    api.post(f"/invoices/{inv['id']}/match")
    return api.post(f"/invoices/{inv['id']}/approve")


def received_po(api, vendor_id, sku, qty, unit_cost):
    po = api.submitted_po(vendor_id=vendor_id, lines=[{"sku": sku, "qty_ordered": qty, "unit_cost": unit_cost}])
    return api.receive(po, [qty])


def pay(api, vendor_id, invoice_id, amount, status=201):
    return api.post("/payments", {"vendor_id": vendor_id, "allocations": [{"invoice_id": invoice_id, "amount": amount}]}, status)


def active_flags(api, vendor_id):
    return api.get("/invoice-flags", params={"vendor_id": vendor_id, "limit": 200})["items"]


# --- Exposure ---------------------------------------------------------------------------


def test_exposure_counts_posted_unpaid_only_with_aging(api):
    po = received_po(api, ACME, "SKU-9234", 100, "10.00")  # 1000.00 received
    old = approved(api, po, "300.00", "E-OLD", invoice_date="2026-09-01")  # NET30 -> due 2026-10-01
    new = approved(api, po, "200.00", "E-NEW", invoice_date="2026-11-10")  # due 2026-12-10
    paid = approved(api, po, "100.00", "E-PAID", invoice_date="2026-11-01")
    pay(api, ACME, paid["id"], "100.00")
    pay(api, ACME, old["id"], "50.00")  # old -> PARTIALLY_PAID, balance 250.00
    api.post("/invoices", {"vendor_id": ACME, "po_id": po["id"], "invoice_number": "E-PENDING", "amount": "75.00"}, status=201)

    exp = api.get(f"/vendors/{ACME}/exposure", params={"as_of": "2026-11-15"})
    assert exp["open_ap"] == "450.00"  # 250 + 200; pending and paid excluded
    assert exp["ap_control_balance"] == exp["open_ap"]
    assert exp["open_invoice_count"] == 2
    assert exp["aging"] == {"current": "200.00", "1_30": "0.00", "31_60": "250.00", "61_90": "0.00", "90_plus": "0.00"}
    assert [i["invoice_number"] for i in exp["invoices"]] == ["E-OLD", "E-NEW"]  # oldest due first
    assert exp["invoices"][0]["days_past_due"] == 45
    assert exp["invoices"][0]["status"] == "PARTIALLY_PAID"
    assert exp["by_po"] == [{"po_id": po["id"], "po_status": "RECEIVED", "open_ap": "450.00", "open_invoice_count": 2}]
    assert exp["credit"] == {
        "credit_limit": "5000.00", "available_credit": "4550.00", "over_limit": False,
        "over_by": "0.00", "utilization_pct": "9.00",
    }
    assert new["status"] == "APPROVED"


def test_exposure_unknown_vendor(api):
    assert api.get("/vendors/999/exposure", status=404)["error"]["code"] == "NOT_FOUND"


def test_exposure_without_credit_limit(api, app):
    from app.models import Vendor

    with app.state.SessionLocal() as db:
        db.get(Vendor, ACME).credit_limit = None
        db.commit()
    exp = api.get(f"/vendors/{ACME}/exposure")
    assert exp["credit"] is None
    assert api.get(f"/vendors/{ACME}")["credit_limit"] is None


# --- Credit limit: flags and PO block ----------------------------------------------------------


def test_credit_limit_flags_block_and_resolve(api):
    po = received_po(api, GRANITE, "SKU-2002", 128, "25.00")  # 3200.00 received
    draft = api.create_po(vendor_id=GRANITE, lines=[{"sku": "SKU-2001", "qty_ordered": 1}])  # created while under limit

    a = approved(api, po, "1500.00", "G-A", vendor_id=GRANITE)
    assert active_flags(api, GRANITE) == []
    pending = api.post("/invoices", {"vendor_id": GRANITE, "po_id": po["id"], "invoice_number": "G-PENDING", "amount": "1.00"}, status=201)
    b = approved(api, po, "1000.00", "G-B", vendor_id=GRANITE)  # open AP 2500 > 2000
    d = approved(api, po, "600.00", "G-D", vendor_id=GRANITE)  # open AP 3100

    # Background task (run by TestClient before returning) flagged every unpaid invoice, PENDING included.
    flags = active_flags(api, GRANITE)
    assert sorted(f["invoice_id"] for f in flags) == sorted([a["id"], b["id"], d["id"], pending["id"]])
    assert flags[-1]["details"]["credit_limit"] == GRANITE_LIMIT
    assert api.get(f"/invoices/{pending['id']}")["flags"][0]["code"] == "CREDIT_LIMIT_EXCEEDED"

    # New POs and submits are blocked; the error tells the agent how to lift it.
    err = api.create_po(vendor_id=GRANITE, lines=[{"sku": "SKU-2001", "qty_ordered": 1}], status=422)["error"]
    assert err["code"] == "VENDOR_CREDIT_LIMIT_EXCEEDED"
    assert err["retryable"] is True
    assert err["details"]["over_by"] == "1100.00"
    assert err["suggested_actions"] == ["get_vendor_exposure", "create_payment"]
    assert api.post(f"/purchase-orders/{draft['id']}/submit", status=422)["error"]["code"] == "VENDOR_CREDIT_LIMIT_EXCEEDED"
    api.create_po(vendor_id=ACME)  # other vendors unaffected

    exp = api.get(f"/vendors/{GRANITE}/exposure")
    assert exp["credit"]["over_limit"] is True and exp["credit"]["available_credit"] == "-1100.00"
    assert exp["active_flag_count"] == 4

    # Paying D in full: still over (2500), so D's flag resolves but the others stay.
    pay(api, GRANITE, d["id"], "600.00")
    assert sorted(f["invoice_id"] for f in active_flags(api, GRANITE)) == sorted([a["id"], b["id"], pending["id"]])

    # Pay down to exactly the limit (2000): not over (strict >), all flags resolved, POs allowed again.
    pay(api, GRANITE, a["id"], "500.00")
    assert active_flags(api, GRANITE) == []
    resolved = api.get("/invoice-flags", params={"vendor_id": GRANITE, "active": False})
    assert resolved["total"] == 4 and all(f["resolved_at"] for f in resolved["items"])
    api.create_po(vendor_id=GRANITE, lines=[{"sku": "SKU-2001", "qty_ordered": 1}])
    assert api.post(f"/purchase-orders/{draft['id']}/submit")["status"] == "SUBMITTED"


def test_credit_check_is_idempotent_and_never_raises(api, app):
    po = received_po(api, GRANITE, "SKU-2002", 100, "25.00")
    approved(api, po, "2500.00", "G-1", vendor_id=GRANITE)
    assert len(active_flags(api, GRANITE)) == 1
    check_vendor_credit(app.state.SessionLocal, GRANITE)
    check_vendor_credit(app.state.SessionLocal, GRANITE)
    assert len(active_flags(api, GRANITE)) == 1
    check_vendor_credit(app.state.SessionLocal, 999)  # unknown vendor: logs, no exception


def test_credit_check_scheduled_only_on_executed_writes(api, monkeypatch):
    calls = []
    monkeypatch.setattr(routes_common, "check_vendor_credit", lambda _sf, vid: calls.append(vid))
    po = received_po(api, ACME, "SKU-9234", 10, "10.00")
    inv = api.post("/invoices", {"vendor_id": ACME, "po_id": po["id"], "invoice_number": "S-1", "amount": "100.00"}, status=201)
    assert calls == [ACME]
    api.post(f"/invoices/{inv['id']}/approve", status=422)  # failed write: no check
    assert calls == [ACME]
    api.post(f"/invoices/{inv['id']}/match")  # match doesn't change AP: no check
    assert calls == [ACME]
    api.post(f"/invoices/{inv['id']}/approve", headers={"Idempotency-Key": "ap-S-1"})
    api.post(f"/invoices/{inv['id']}/approve", headers={"Idempotency-Key": "ap-S-1"})  # replay: no check
    assert calls == [ACME, ACME]


# --- idempotency_key query parameter -------------------------------------------------------------


def test_idempotency_key_query_param(api):
    body = {"vendor_id": ACME, "line_items": [{"sku": "SKU-3002", "qty_ordered": 5}]}
    a = api.c.post("/purchase-orders", json=body, params={"idempotency_key": "q-1"})
    b = api.c.post("/purchase-orders", json=body, params={"idempotency_key": "q-1"})
    assert a.status_code == b.status_code == 201
    assert b.headers["Idempotent-Replayed"] == "true" and a.json()["id"] == b.json()["id"]
    # Same key via the header is the same key.
    c = api.c.post("/purchase-orders", json=body, headers={"Idempotency-Key": "q-1"})
    assert c.json()["id"] == a.json()["id"]
    r = api.c.post("/purchase-orders", json=body, params={"idempotency_key": "q-2"}, headers={"Idempotency-Key": "q-3"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"


# --- MCP ------------------------------------------------------------------------------------


def run_tool(app, name, args):
    mcp = app.state.mcp
    return asyncio.run(mcp._execute_api_tool(mcp._http_client, name, args, mcp.operation_map))


def test_mcp_exposes_every_operation(app, client):
    tools = {t.name for t in app.state.mcp.tools}
    operation_ids = {
        op["operationId"] for path in app.openapi()["paths"].values() for op in path.values() if "operationId" in op
    }
    assert tools == operation_ids
    assert {"get_vendor_exposure", "list_invoice_flags", "create_payment"} <= tools
    assert "idempotency_key" in app.state.mcp.server.instructions  # agent guide reaches MCP clients
    create_po = next(t for t in app.state.mcp.tools if t.name == "create_purchase_order")
    assert "idempotency_key" in create_po.inputSchema["properties"]


def test_mcp_tool_calls_hit_the_api(app, client, api):
    import json

    out = run_tool(app, "list_vendors", {"name": "acme"})
    assert json.loads(out[0].text)["items"][0]["id"] == ACME

    created = json.loads(run_tool(app, "create_purchase_order", {
        "vendor_id": ACME, "line_items": [{"sku": "SKU-9234", "qty_ordered": 50, "unit_cost": "12.50"}],
        "idempotency_key": "mcp-po-1",
    })[0].text)
    assert created["totals"]["ordered_value"] == "625.00"
    again = json.loads(run_tool(app, "create_purchase_order", {
        "vendor_id": ACME, "line_items": [{"sku": "SKU-9234", "qty_ordered": 50, "unit_cost": "12.50"}],
        "idempotency_key": "mcp-po-1",
    })[0].text)
    assert again["id"] == created["id"]

    po = api.post(f"/purchase-orders/{created['id']}/submit")
    inv = api.invoice(po, "10.00", "MCP-1")
    with pytest.raises(Exception) as exc:
        run_tool(app, "approve_invoice", {"invoice_id": inv["id"]})
    assert "INVOICE_NOT_MATCHED" in str(exc.value)
    assert '"suggested_actions":["match_invoice"]' in str(exc.value).replace(" ", "")
