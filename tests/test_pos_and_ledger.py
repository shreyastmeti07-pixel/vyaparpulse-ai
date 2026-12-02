"""Pytest suite covering GST billing calculation, stock deduction, credit ledger, roles, and forecasts."""

import os
import tempfile
import pytest
from fastapi.testclient import TestClient

# Point database to an isolated temporary SQLite file before importing app
_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
os.environ["DB_PATH"] = _tmp_db.name

import main  # noqa: E402
from database import Base, engine  # noqa: E402
from migrations import run_migrations  # noqa: E402


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    run_migrations()
    yield


client = TestClient(main.app)


def _create_demo_shop():
    res = client.post("/api/auth/demo-login", json={"business_type": "Supermart"})
    assert res.status_code == 200
    return res.json()["owner"]["id"]


def test_gst_billing_calculation_and_stock_deduction():
    owner_id = _create_demo_shop()

    # Add two products with distinct GST slabs (5% and 18%)
    p1 = client.post("/api/products", json={
        "owner_id": owner_id, "name": "Test Rice 5kg", "price": 200.0,
        "gst_rate": 5.0, "hsn_code": "1006", "stock_qty": 10,
    }).json()["product_id"]
    p2 = client.post("/api/products", json={
        "owner_id": owner_id, "name": "Test Detergent", "price": 100.0,
        "gst_rate": 18.0, "hsn_code": "3402", "stock_qty": 5,
    }).json()["product_id"]

    # Bill 2x p1 (400 + 20 GST) and 1x p2 (100 + 18 GST) => subtotal 500, total GST 38 (CGST 19, SGST 19), grand total 538
    bill_res = client.post("/api/invoices", json={
        "owner_id": owner_id,
        "customer_name": "Asha Devi",
        "payment_mode": "UPI",
        "items": [{"product_id": p1, "qty": 2}, {"product_id": p2, "qty": 1}],
    })
    assert bill_res.status_code == 200
    inv = bill_res.json()["invoice"]
    assert inv["subtotal"] == 500.0
    assert inv["cgst"] == 19.0
    assert inv["sgst"] == 19.0
    assert inv["grand_total"] == 538.0

    # Verify stock deduction
    dash = client.get(f"/api/dashboard/{owner_id}").json()
    prod_map = {p["id"]: p for p in dash["products"]}
    assert prod_map[p1]["stock_qty"] == 8
    assert prod_map[p2]["stock_qty"] == 4

    # Verify insufficient stock fails cleanly
    over_res = client.post("/api/invoices", json={
        "owner_id": owner_id,
        "payment_mode": "Cash",
        "items": [{"product_id": p2, "qty": 99}],
    })
    assert over_res.status_code == 400


def test_udhaar_credit_ledger_and_payments():
    owner_id = _create_demo_shop()
    p_res = client.post("/api/products", json={
        "owner_id": owner_id, "name": "Test Dal", "price": 150.0,
        "gst_rate": 0.0, "stock_qty": 20,
    })
    pid = p_res.json()["product_id"]

    # Add customer
    cust = client.post("/api/khata/customers", json={
        "owner_id": owner_id, "name": "Vikram Shetty", "mobile": "9845001122",
    }).json()["customer"]
    cid = cust["id"]

    # Create Udhaar invoice for 2 units = Rs 300
    bill = client.post("/api/invoices", json={
        "owner_id": owner_id,
        "customer_id": cid,
        "payment_mode": "Udhaar",
        "items": [{"product_id": pid, "qty": 2}],
    })
    assert bill.status_code == 200

    khata_1 = client.get(f"/api/khata/{owner_id}").json()
    vikram = [c for c in khata_1["customers"] if c["id"] == cid][0]
    assert vikram["balance"] == 300.0

    # Record Rs 120 payment
    pay = client.post("/api/khata/transactions", json={
        "owner_id": owner_id, "customer_id": cid, "tx_type": "payment", "amount": 120.0, "note": "Cash received",
    })
    assert pay.status_code == 200

    khata_2 = client.get(f"/api/khata/{owner_id}").json()
    vikram_after = [c for c in khata_2["customers"] if c["id"] == cid][0]
    assert vikram_after["balance"] == 180.0


def test_role_permissions_and_honest_forecast_fallback():
    owner_id = _create_demo_shop()

    # New product with no sales history uses honest fallback
    pid = client.post("/api/products", json={
        "owner_id": owner_id, "name": "Brand New Spice", "price": 50.0, "stock_qty": 12,
    }).json()["product_id"]
    dash = client.get(f"/api/dashboard/{owner_id}").json()
    prod = [p for p in dash["products"] if p["id"] == pid][0]
    assert prod["is_fallback"] is True
    assert prod["confidence_label"] == "Low"

    # Cashier blocked from profit, reports, and product deletion
    assert client.get(f"/api/expenses/{owner_id}", headers={"X-Shop-Role": "cashier"}).status_code == 403
    assert client.get(f"/api/reports/{owner_id}", headers={"X-Shop-Role": "cashier"}).status_code == 403
    assert client.delete(f"/api/products/{pid}", headers={"X-Shop-Role": "cashier"}).status_code == 403

    # Owner allowed
    assert client.get(f"/api/expenses/{owner_id}", headers={"X-Shop-Role": "owner"}).status_code == 200
    assert client.get(f"/api/reports/{owner_id}", headers={"X-Shop-Role": "owner"}).status_code == 200
    assert client.get("/api/health").status_code == 200


def test_exports_static_assets_and_hinglish_voice():
    owner_id = _create_demo_shop()
    for path in ["/", "/manifest.json", "/sw.js", "/static/js/core.js", "/static/js/auth.js", "/static/js/pos.js", "/static/js/business.js", "/static/js/ai.js"]:
        assert client.get(path).status_code == 200

    # Hinglish fuzzy voice fallback
    voice_res = client.post("/api/voice/parse", json={
        "owner_id": owner_id,
        "transcript": "Ramesh ko do atta aur ek namak ka bill banao udhaar pe",
        "language": "hi",
    })
    assert voice_res.status_code == 200
    vdata = voice_res.json()
    assert vdata["action"] == "create_bill"
    assert vdata["payment_mode"] == "Udhaar"
    assert len(vdata["items"]) == 2

    # GST CSV & PDF exports
    csv_res = client.get(f"/api/reports/{owner_id}/gst-csv", headers={"X-Shop-Role": "owner"})
    assert csv_res.status_code == 200
    assert "HSN Code" in csv_res.text

    pdf_res = client.get(f"/api/reports/{owner_id}/gst-pdf", headers={"X-Shop-Role": "owner"})
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-1.4")

