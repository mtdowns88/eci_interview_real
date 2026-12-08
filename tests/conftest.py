from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.main import create_app
from app.models import GLEntry

ACME = 1  # NET30, LUMBER -> 5100
GRANITE = 2  # NET60, CONCRETE -> 5200
OLD_MILL = 3  # inactive


@pytest.fixture
def app():
    return create_app("sqlite://")


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def assert_gl_balanced(app):
    def _check():
        with app.state.SessionLocal() as db:
            dr = db.scalar(select(func.coalesce(func.sum(GLEntry.debit), 0)))
            cr = db.scalar(select(func.coalesce(func.sum(GLEntry.credit), 0)))
            assert dr == cr

    return _check


class Api:
    """Thin helper that asserts status codes so tests read as workflows."""

    def __init__(self, client: TestClient):
        self.c = client

    def post(self, path, json=None, status=200, headers=None):
        r = self.c.post(path, json=json, headers=headers)
        assert r.status_code == status, r.text
        return r.json()

    def get(self, path, status=200, params=None):
        r = self.c.get(path, params=params)
        assert r.status_code == status, r.text
        return r.json()

    def create_po(self, vendor_id=ACME, lines=None, status=201):
        lines = lines or [{"sku": "SKU-9234", "qty_ordered": 50, "unit_cost": "12.50"}]
        return self.post("/purchase-orders", {"vendor_id": vendor_id, "line_items": lines}, status)

    def submitted_po(self, **kw):
        po = self.create_po(**kw)
        return self.post(f"/purchase-orders/{po['id']}/submit")

    def receive(self, po, qtys, status=200):
        lines = [{"po_line_id": po["line_items"][i]["id"], "qty_received": q} for i, q in enumerate(qtys) if q]
        return self.post(f"/purchase-orders/{po['id']}/receive", {"received_by": "jdoe", "line_items": lines}, status)

    def invoice(self, po, amount, number, vendor_id=ACME, status=201):
        body = {"vendor_id": vendor_id, "po_id": po["id"], "invoice_number": number, "amount": amount}
        return self.post("/invoices", body, status)


@pytest.fixture
def api(client):
    return Api(client)


def D(s: str) -> Decimal:
    return Decimal(s)
