"""End-to-end P2P workflow and rule checks."""

from tests.conftest import ACME, GRANITE, OLD_MILL


def test_seed_data(api):
    vendors = api.get("/vendors")
    assert vendors["total"] == 3
    assert vendors["items"][0]["category"]["expense_account_code"] == "5100"
    assert api.get("/vendors", params={"is_active": False})["items"][0]["id"] == OLD_MILL
    assert api.get("/skus")["total"] == 8
    assert api.get("/skus", params={"code": "SKU-9234"})["items"][0]["default_unit_cost"] == "12.50"


def test_full_happy_path(api, assert_gl_balanced):
    # PO: 50 studs @12.50 = 625.00, 10 sheets plywood @ default 48.00 = 480.00
    po = api.create_po(lines=[
        {"sku": "SKU-9234", "qty_ordered": 50, "unit_cost": "12.50"},
        {"sku": "SKU-1001", "qty_ordered": 10},
    ])
    assert po["status"] == "DRAFT"
    assert po["totals"]["ordered_value"] == "1105.00"
    assert po["line_items"][1]["unit_cost"] == "48.00"
    assert po["allowed_actions"] == ["submit_purchase_order"]

    po = api.post(f"/purchase-orders/{po['id']}/submit")
    assert po["status"] == "SUBMITTED"

    # Partial receipt: 20 studs
    po = api.receive(po, [20, 0])
    assert po["status"] == "PARTIALLY_RECEIVED"
    assert po["line_items"][0]["receipt_status"] == "PARTIAL"
    assert po["line_items"][1]["receipt_status"] == "NONE"
    assert po["totals"]["received_value"] == "250.00"

    # Invoice 1 for what was received
    inv1 = api.invoice(po, "250.00", "INV-1")
    assert inv1["status"] == "PENDING"
    assert inv1["due_date"] > inv1["invoice_date"]
    inv1 = api.post(f"/invoices/{inv1['id']}/match")
    assert inv1["status"] == "MATCHED"
    assert inv1["warnings"][0]["code"] == "PARTIAL_RECEIPT_PENDING"
    assert inv1["warnings"][0]["details"]["unreceived_value"] == "855.00"
    assert inv1["match"]["available_to_match"] == "250.00"
    assert inv1["match"]["remaining_after_match"] == "0.00"

    inv1 = api.post(f"/invoices/{inv1['id']}/approve")
    assert inv1["status"] == "APPROVED"
    gl = {(e["account_code"], e["debit"], e["credit"]) for e in inv1["gl_entries"]}
    assert gl == {("5100", "250.00", "0.00"), ("2000", "0.00", "250.00")}

    # Receive the rest, invoice the rest
    po = api.receive(po, [30, 10])
    assert po["status"] == "RECEIVED"
    inv2 = api.invoice(po, "855.00", "INV-2")
    inv2 = api.post(f"/invoices/{inv2['id']}/match")
    assert inv2["warnings"] == []
    assert inv2["match"]["already_matched"] == "250.00"
    api.post(f"/invoices/{inv2['id']}/approve")

    # One payment covering both invoices, inv2 partially first
    pay1 = api.post("/payments", {"vendor_id": ACME, "reference": "ACH-1", "allocations": [
        {"invoice_id": inv1["id"], "amount": "250.00"},
        {"invoice_id": inv2["id"], "amount": "500.00"},
    ]}, status=201)
    assert pay1["amount"] == "750.00"
    statuses = {a["invoice_id"]: (a["invoice_status"], a["invoice_balance_due"]) for a in pay1["allocations"]}
    assert statuses == {inv1["id"]: ("PAID", "0.00"), inv2["id"]: ("PARTIALLY_PAID", "355.00")}
    assert len(pay1["gl_entries"]) == 4
    assert api.get(f"/purchase-orders/{po['id']}")["status"] == "RECEIVED"

    api.post("/payments", {"vendor_id": ACME, "allocations": [{"invoice_id": inv2["id"], "amount": "355.00"}]}, status=201)
    po = api.get(f"/purchase-orders/{po['id']}")
    assert po["status"] == "CLOSED"
    assert po["totals"]["paid_value"] == "1105.00"
    assert po["allowed_actions"] == []

    # AP Control nets to zero once everything is paid
    ap = api.get("/gl-entries", params={"account_code": "2000", "limit": 200})["items"]
    assert sum(float(e["credit"]) - float(e["debit"]) for e in ap) == 0
    assert_gl_balanced()

    inv2_detail = api.get(f"/invoices/{inv2['id']}")
    assert inv2_detail["status"] == "PAID"
    assert len(inv2_detail["allocations"]) == 2
    assert api.get("/payments", params={"invoice_id": inv2["id"]})["total"] == 2


def test_category_drives_expense_account(api):
    po = api.submitted_po(vendor_id=GRANITE, lines=[{"sku": "SKU-2001", "qty_ordered": 4}])
    po = api.receive(po, [4])
    inv = api.invoice(po, "63.00", "G-1", vendor_id=GRANITE)
    api.post(f"/invoices/{inv['id']}/match")
    inv = api.post(f"/invoices/{inv['id']}/approve")
    assert {e["account_code"] for e in inv["gl_entries"] if e["debit"] != "0.00"} == {"5200"}


# --- PO rules ----------------------------------------------------------------


def test_inactive_vendor_cannot_get_po(api):
    err = api.create_po(vendor_id=OLD_MILL, status=422)["error"]
    assert err["code"] == "VENDOR_INACTIVE"


def test_unknown_sku_and_duplicate_sku(api):
    assert api.create_po(lines=[{"sku": "NOPE", "qty_ordered": 1}], status=422)["error"]["code"] == "SKU_NOT_FOUND"
    dup = [{"sku": "SKU-9234", "qty_ordered": 1}, {"sku_id": 1, "qty_ordered": 2}]
    assert api.create_po(lines=dup, status=422)["error"]["code"] == "DUPLICATE_SKU_ON_PO"


def test_validation_errors_use_envelope(api):
    err = api.post("/purchase-orders", {"vendor_id": ACME, "line_items": []}, status=400)["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["errors"]
    err = api.post("/purchase-orders", {"vendor_id": ACME, "line_items": [{"sku": "SKU-9234", "qty": 1}]}, status=400)
    assert err["error"]["code"] == "VALIDATION_ERROR"
    assert api.get("/purchase-orders/999", status=404)["error"]["code"] == "NOT_FOUND"


def test_cannot_receive_draft_or_submit_twice(api):
    po = api.create_po()
    err = api.receive(po, [1], status=409)["error"]
    assert err["code"] == "INVALID_STATE"
    assert err["suggested_actions"] == ["submit_purchase_order"]
    api.post(f"/purchase-orders/{po['id']}/submit")
    assert api.post(f"/purchase-orders/{po['id']}/submit", status=409)["error"]["code"] == "INVALID_STATE"


def test_over_receipt_is_rejected_atomically(api):
    po = api.submitted_po(lines=[{"sku": "SKU-9234", "qty_ordered": 10}, {"sku": "SKU-1001", "qty_ordered": 5}])
    api.receive(po, [8, 0])
    err = api.receive(po, [3, 5], status=422)["error"]  # line 1 over by 1, line 2 fine
    assert err["code"] == "OVER_RECEIPT"
    assert err["details"]["lines"][0]["qty_outstanding"] == 2
    po = api.get(f"/purchase-orders/{po['id']}")
    assert [l["qty_received"] for l in po["line_items"]] == [8, 0]  # nothing from the failed receipt
    assert len(po["receipts"]) == 1


def test_receipt_line_from_other_po(api):
    po1 = api.submitted_po()
    po2 = api.submitted_po()
    body = {"received_by": "x", "line_items": [{"po_line_id": po2["line_items"][0]["id"], "qty_received": 1}]}
    err = api.post(f"/purchase-orders/{po1['id']}/receive", body, status=422)["error"]
    assert err["code"] == "PO_LINE_NOT_ON_PO"


# --- Invoice rules -------------------------------------------------------------


def test_invoice_against_draft_po_or_wrong_vendor(api):
    po = api.create_po()
    assert api.invoice(po, "10.00", "X-1", status=422)["error"]["code"] == "PO_NOT_INVOICEABLE"
    po = api.post(f"/purchase-orders/{po['id']}/submit")
    assert api.invoice(po, "10.00", "X-1", vendor_id=GRANITE, status=422)["error"]["code"] == "VENDOR_MISMATCH"


def test_duplicate_invoice_number(api):
    po = api.submitted_po()
    api.invoice(po, "10.00", "DUP")
    assert api.invoice(po, "10.00", "DUP", status=409)["error"]["code"] == "DUPLICATE_INVOICE_NUMBER"


def test_match_rejects_over_received_value_then_succeeds_after_receipt(api):
    po = api.submitted_po()  # 50 @ 12.50 = 625.00
    api.receive(po, [10])  # 125.00 received
    inv = api.invoice(po, "250.00", "INV-A")
    err = api.post(f"/invoices/{inv['id']}/match", status=422)["error"]
    assert err["code"] == "MATCH_EXCEEDS_RECEIVED_VALUE"
    assert err["retryable"] is True
    assert err["details"]["shortfall"] == "125.00"
    assert err["suggested_actions"] == ["receive_purchase_order", "match_invoice"]
    assert api.get(f"/invoices/{inv['id']}")["status"] == "PENDING"

    api.receive(po, [10])
    assert api.post(f"/invoices/{inv['id']}/match")["status"] == "MATCHED"


def test_match_not_retryable_when_fully_received(api):
    po = api.submitted_po(lines=[{"sku": "SKU-9234", "qty_ordered": 2}])
    api.receive(po, [2])  # 25.00
    inv = api.invoice(po, "30.00", "INV-B")
    err = api.post(f"/invoices/{inv['id']}/match", status=422)["error"]
    assert err["retryable"] is False
    assert err["suggested_actions"] == []


def test_cumulative_match_across_invoices(api):
    po = api.submitted_po()
    api.receive(po, [20])  # 250.00
    a = api.invoice(po, "200.00", "C-1")
    b = api.invoice(po, "100.00", "C-2")
    api.post(f"/invoices/{a['id']}/match")
    err = api.post(f"/invoices/{b['id']}/match", status=422)["error"]
    assert err["details"]["already_matched"] == "200.00"
    assert err["details"]["available_to_match"] == "50.00"


def test_cannot_approve_unmatched_invoice(api):
    po = api.submitted_po()
    inv = api.invoice(po, "10.00", "U-1")
    err = api.post(f"/invoices/{inv['id']}/approve", status=422)["error"]
    assert err["code"] == "INVOICE_NOT_MATCHED"
    assert err["suggested_actions"] == ["match_invoice"]


# --- Payment rules ------------------------------------------------------------------


def _approved_invoice(api, amount="125.00", number="P-1", vendor_id=ACME):
    sku = "SKU-9234" if vendor_id == ACME else "SKU-2002"
    po = api.submitted_po(vendor_id=vendor_id, lines=[{"sku": sku, "qty_ordered": 10, "unit_cost": "12.50"}])
    api.receive(po, [10])
    inv = api.invoice(po, amount, number, vendor_id=vendor_id)
    api.post(f"/invoices/{inv['id']}/match")
    return api.post(f"/invoices/{inv['id']}/approve")


def test_overpayment_and_unpayable(api, assert_gl_balanced):
    inv = _approved_invoice(api)
    err = api.post("/payments", {"vendor_id": ACME, "allocations": [{"invoice_id": inv["id"], "amount": "125.01"}]}, status=422)
    assert err["error"]["code"] == "OVERPAYMENT"

    po = api.submitted_po()
    pending = api.invoice(po, "1.00", "P-PENDING")
    err = api.post("/payments", {"vendor_id": ACME, "allocations": [{"invoice_id": pending["id"], "amount": "1.00"}]}, status=422)
    assert err["error"]["code"] == "INVOICE_NOT_PAYABLE"

    api.post("/payments", {"vendor_id": ACME, "allocations": [{"invoice_id": inv["id"], "amount": "100.00"}]}, status=201)
    detail = api.get(f"/invoices/{inv['id']}")
    assert detail["status"] == "PARTIALLY_PAID"
    assert detail["balance_due"] == "25.00"
    assert detail["allowed_actions"] == ["create_payment"]
    assert_gl_balanced()


def test_payment_vendor_mismatch_and_amount_check(api):
    inv = _approved_invoice(api, vendor_id=GRANITE, number="G-9")
    err = api.post("/payments", {"vendor_id": ACME, "allocations": [{"invoice_id": inv["id"], "amount": "1.00"}]}, status=422)
    assert err["error"]["code"] == "VENDOR_MISMATCH"
    err = api.post(
        "/payments",
        {"vendor_id": GRANITE, "amount": "2.00", "allocations": [{"invoice_id": inv["id"], "amount": "1.00"}]},
        status=400,
    )
    assert err["error"]["code"] == "VALIDATION_ERROR"


# --- Idempotency ----------------------------------------------------------------


def test_idempotent_replay_and_key_reuse(api, assert_gl_balanced):
    po = api.submitted_po()
    api.receive(po, [50])
    inv = api.invoice(po, "625.00", "I-1")
    api.post(f"/invoices/{inv['id']}/match")
    h = {"Idempotency-Key": "approve-I-1"}

    first = api.c.post(f"/invoices/{inv['id']}/approve", headers=h)
    second = api.c.post(f"/invoices/{inv['id']}/approve", headers=h)
    assert first.status_code == second.status_code == 200
    assert second.headers.get("Idempotent-Replayed") == "true"
    assert first.json() == second.json()
    assert api.get("/gl-entries", params={"invoice_id": inv["id"]})["total"] == 2  # no double posting

    # Same key, different request -> 409
    r = api.c.post(f"/invoices/{inv['id']}/match", headers=h)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"

    # Idempotent create: same body twice creates one PO
    body = {"vendor_id": ACME, "line_items": [{"sku": "SKU-3002", "qty_ordered": 5}]}
    k = {"Idempotency-Key": "po-create-1"}
    a = api.c.post("/purchase-orders", json=body, headers=k).json()
    b = api.c.post("/purchase-orders", json=body, headers=k).json()
    assert a["id"] == b["id"]
    assert_gl_balanced()


def test_failed_call_not_cached_for_idempotency(api):
    po = api.submitted_po()
    api.receive(po, [1])
    inv = api.invoice(po, "25.00", "R-1")
    h = {"Idempotency-Key": "match-R-1"}
    assert api.c.post(f"/invoices/{inv['id']}/match", headers=h).status_code == 422
    api.receive(po, [1])
    r = api.c.post(f"/invoices/{inv['id']}/match", headers=h)
    assert r.status_code == 200
    assert r.json()["status"] == "MATCHED"


# --- Lists ------------------------------------------------------------------------


def test_list_filters_and_pagination(api):
    for _ in range(3):
        api.create_po()
    api.submitted_po(vendor_id=GRANITE, lines=[{"sku": "SKU-2001", "qty_ordered": 1}])
    page = api.get("/purchase-orders", params={"limit": 2, "offset": 0})
    assert page["total"] == 4 and len(page["items"]) == 2
    assert api.get("/purchase-orders", params={"status": "DRAFT"})["total"] == 3
    assert api.get("/purchase-orders", params={"vendor_id": GRANITE})["total"] == 1
    assert api.get("/purchase-orders", params={"limit": 500}, status=400)["error"]["code"] == "VALIDATION_ERROR"
