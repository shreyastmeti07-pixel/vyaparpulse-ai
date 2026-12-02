"""Starter product catalogs and demo shop data seeders."""

import json
from datetime import datetime, timedelta, date
from sqlalchemy.orm import Session
from models import Product, Invoice, Customer, KhataTransaction, Supplier, PurchaseEntry, Expense


def _future_date(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


STARTER_CATALOGS = {
    "Hotel / Cafe": [
        {"name": "Filter Coffee Powder (1kg)", "category": "Beverages", "unit": "Pack", "price": 420.0, "cost_price": 340.0, "gst_rate": 5.0, "hsn_code": "0901", "barcode": "890100100101", "batch_no": "FC-26A", "expiry_date": _future_date(120), "stock_qty": 12, "reorder_level": 10, "sales_history": "6,7,8,7,9,11,10"},
        {"name": "Idli Rice (25kg Bag)", "category": "Staples", "unit": "Bag", "price": 1350.0, "cost_price": 1140.0, "gst_rate": 5.0, "hsn_code": "1006", "barcode": "890100100102", "batch_no": "IR-11", "expiry_date": _future_date(180), "stock_qty": 4, "reorder_level": 5, "sales_history": "2,2,3,2,3,4,3"},
        {"name": "Nandini Milk (1L)", "category": "Dairy", "unit": "Pouch", "price": 46.0, "cost_price": 40.0, "gst_rate": 0.0, "hsn_code": "0401", "barcode": "890100100103", "batch_no": "NM-02", "expiry_date": _future_date(3), "stock_qty": 18, "reorder_level": 25, "sales_history": "22,24,25,23,28,32,30"},
        {"name": "Refined Sunflower Oil (5L)", "category": "Cooking Oil", "unit": "Jar", "price": 680.0, "cost_price": 590.0, "gst_rate": 5.0, "hsn_code": "1512", "barcode": "890100100104", "batch_no": "SO-90", "expiry_date": _future_date(210), "stock_qty": 7, "reorder_level": 6, "sales_history": "2,3,2,3,4,4,3"},
        {"name": "Masala Dosa Batter (5kg)", "category": "Kitchen Prep", "unit": "Tub", "price": 240.0, "cost_price": 180.0, "gst_rate": 5.0, "hsn_code": "2106", "barcode": "890100100105", "batch_no": "DB-08", "expiry_date": _future_date(5), "stock_qty": 5, "reorder_level": 8, "sales_history": "6,7,6,8,9,11,10"},
        {"name": "Eco Paper Plates (100 pcs)", "category": "Packaging", "unit": "Bundle", "price": 160.0, "cost_price": 115.0, "gst_rate": 12.0, "hsn_code": "4823", "barcode": "890100100106", "batch_no": "", "expiry_date": "", "stock_qty": 20, "reorder_level": 10, "sales_history": "4,5,4,6,5,7,6"},
    ],
    "Supermart": [
        {"name": "Aashirvaad Atta (5kg)", "category": "Grains & Flour", "unit": "Bag", "price": 245.0, "cost_price": 205.0, "gst_rate": 5.0, "hsn_code": "1101", "barcode": "890172512345", "batch_no": "AA-44", "expiry_date": _future_date(75), "stock_qty": 8, "reorder_level": 15, "sales_history": "11,12,13,14,15,17,16"},
        {"name": "Sunpure Sunflower Oil (1L)", "category": "Edible Oils", "unit": "Pouch", "price": 132.0, "cost_price": 112.0, "gst_rate": 5.0, "hsn_code": "1512", "barcode": "890600123456", "batch_no": "SP-19", "expiry_date": _future_date(160), "stock_qty": 28, "reorder_level": 20, "sales_history": "14,15,16,15,18,20,19"},
        {"name": "Tata Salt (1kg)", "category": "Essentials", "unit": "Pack", "price": 28.0, "cost_price": 22.0, "gst_rate": 0.0, "hsn_code": "2501", "barcode": "890404390101", "batch_no": "TS-88", "expiry_date": _future_date(365), "stock_qty": 42, "reorder_level": 25, "sales_history": "20,22,21,23,25,26,25"},
        {"name": "Surf Excel Matic (2kg)", "category": "Home Care", "unit": "Pack", "price": 390.0, "cost_price": 325.0, "gst_rate": 18.0, "hsn_code": "3402", "barcode": "890103070011", "batch_no": "SE-22", "expiry_date": _future_date(300), "stock_qty": 6, "reorder_level": 10, "sales_history": "5,6,7,6,8,9,8"},
        {"name": "Sona Masoori Rice (10kg)", "category": "Grains & Flour", "unit": "Bag", "price": 560.0, "cost_price": 475.0, "gst_rate": 5.0, "hsn_code": "1006", "barcode": "890200100501", "batch_no": "SM-31", "expiry_date": _future_date(140), "stock_qty": 15, "reorder_level": 12, "sales_history": "8,9,10,9,11,12,12"},
        {"name": "Red Label Tea (500g)", "category": "Beverages", "unit": "Pack", "price": 265.0, "cost_price": 220.0, "gst_rate": 5.0, "hsn_code": "0902", "barcode": "890103051234", "batch_no": "RL-09", "expiry_date": _future_date(9), "stock_qty": 19, "reorder_level": 15, "sales_history": "10,11,12,11,13,14,14"},
    ],
    "General Store": [
        {"name": "Parle-G Gold Biscuits (1kg)", "category": "Snacks", "unit": "Pack", "price": 110.0, "cost_price": 88.0, "gst_rate": 18.0, "hsn_code": "1905", "barcode": "890171911001", "batch_no": "PG-12", "expiry_date": _future_date(90), "stock_qty": 14, "reorder_level": 15, "sales_history": "10,12,11,13,15,16,15"},
        {"name": "Colgate Strong Teeth (200g)", "category": "Personal Care", "unit": "Tube", "price": 115.0, "cost_price": 92.0, "gst_rate": 18.0, "hsn_code": "3306", "barcode": "890131401002", "batch_no": "CS-04", "expiry_date": _future_date(240), "stock_qty": 9, "reorder_level": 12, "sales_history": "6,7,8,7,9,10,9"},
        {"name": "Toor Dal Premium (1kg)", "category": "Pulses", "unit": "Pack", "price": 168.0, "cost_price": 142.0, "gst_rate": 5.0, "hsn_code": "0713", "barcode": "890200300103", "batch_no": "TD-15", "expiry_date": _future_date(180), "stock_qty": 22, "reorder_level": 15, "sales_history": "9,10,11,10,12,13,12"},
        {"name": "Amul Butter (500g)", "category": "Dairy", "unit": "Carton", "price": 275.0, "cost_price": 240.0, "gst_rate": 12.0, "hsn_code": "0405", "barcode": "890126201004", "batch_no": "AB-07", "expiry_date": _future_date(6), "stock_qty": 5, "reorder_level": 8, "sales_history": "4,5,5,6,7,8,7"},
        {"name": "Maggi Masala Noodles (12-Pack)", "category": "Instant Food", "unit": "Pack", "price": 168.0, "cost_price": 140.0, "gst_rate": 18.0, "hsn_code": "1902", "barcode": "890105885005", "batch_no": "MG-21", "expiry_date": _future_date(120), "stock_qty": 11, "reorder_level": 10, "sales_history": "7,8,9,8,10,11,10"},
        {"name": "Classmate Notebook (180 pgs)", "category": "Stationery", "unit": "Book", "price": 65.0, "cost_price": 48.0, "gst_rate": 12.0, "hsn_code": "4820", "barcode": "890251900106", "batch_no": "", "expiry_date": "", "stock_qty": 30, "reorder_level": 15, "sales_history": "6,8,7,9,11,10,9"},
    ],
}


def seed_owner_inventory(db: Session, owner_id: int, business_type: str) -> None:
    items = STARTER_CATALOGS.get(business_type, STARTER_CATALOGS["Supermart"])
    for item in items:
        db.add(Product(owner_id=owner_id, **item))
    db.commit()


def seed_demo_invoices(db: Session, owner_id: int) -> None:
    if db.query(Invoice).filter(Invoice.owner_id == owner_id).count() > 0:
        return
    products = db.query(Product).filter(Product.owner_id == owner_id).all()
    if not products:
        return

    sample_customers = [
        ("Ramesh Kulkarni", "9845012345", "UPI"),
        ("Priya Sharma", "9880123456", "Cash"),
        ("Anand Rao", "9740098765", "UPI"),
        ("Meena Devi", "9900112233", "Card"),
        ("Walk-in Customer", "", "Cash"),
    ]
    now = datetime.utcnow()
    for idx, (cname, cmobile, pmode) in enumerate(sample_customers):
        picked = [products[idx % len(products)], products[(idx + 2) % len(products)]]
        subtotal, total_gst, cost_total = 0.0, 0.0, 0.0
        summary_parts, items_detail = [], []
        for j, prod in enumerate(picked):
            qty = 2 if j == 0 else 1
            line_base = round(prod.price * qty, 2)
            line_gst = round(line_base * (prod.gst_rate / 100.0), 2)
            subtotal += line_base
            total_gst += line_gst
            unit_cost = prod.cost_price if prod.cost_price > 0 else round(prod.price * 0.82, 2)
            cost_total += round(unit_cost * qty, 2)
            summary_parts.append(f"{prod.name} × {qty}")
            items_detail.append({
                "product_id": prod.id,
                "name": prod.name,
                "hsn_code": prod.hsn_code or "",
                "qty": qty,
                "price": prod.price,
                "gst_rate": prod.gst_rate,
                "taxable": line_base,
                "gst": line_gst,
            })

        cgst = round(total_gst / 2.0, 2)
        sgst = round(total_gst / 2.0, 2)
        created_at = now - timedelta(days=idx, hours=idx * 2 + 1)
        inv_no = f"VP-{created_at.strftime('%y%m%d')}-{1001 + idx + owner_id * 10}"
        db.add(Invoice(
            invoice_no=inv_no,
            owner_id=owner_id,
            customer_name=cname,
            customer_mobile=cmobile,
            payment_mode=pmode,
            subtotal=round(subtotal, 2),
            cgst=cgst,
            sgst=sgst,
            grand_total=round(subtotal + cgst + sgst, 2),
            cost_total=round(cost_total, 2),
            items_summary=", ".join(summary_parts),
            items_json=json.dumps(items_detail),
            created_at=created_at,
        ))
    db.commit()


def seed_demo_shop_extras(db: Session, owner_id: int) -> None:
    if db.query(Customer).filter(Customer.owner_id == owner_id).count() == 0:
        c1 = Customer(owner_id=owner_id, name="Ramesh Kulkarni", mobile="9845012345", notes="Monthly kirana account")
        c2 = Customer(owner_id=owner_id, name="Suresh Patil", mobile="9845099887", notes="Pays every Sunday")
        db.add_all([c1, c2])
        db.commit()
        db.refresh(c1)
        db.refresh(c2)
        db.add_all([
            KhataTransaction(owner_id=owner_id, customer_id=c1.id, tx_type="credit", amount=1250.0, note="Monthly ration bill"),
            KhataTransaction(owner_id=owner_id, customer_id=c1.id, tx_type="payment", amount=500.0, note="Part UPI payment"),
            KhataTransaction(owner_id=owner_id, customer_id=c2.id, tx_type="credit", amount=480.0, note="Grocery items"),
        ])
        db.commit()

    if db.query(Supplier).filter(Supplier.owner_id == owner_id).count() == 0:
        s1 = Supplier(owner_id=owner_id, name="Metro Wholesale Distributors", mobile="9886011223", gstin="29AABCM1234F1Z5", category="Staples & FMCG")
        s2 = Supplier(owner_id=owner_id, name="Nandini Dairy Agency", mobile="9900223344", gstin="29AAACN5678G1Z2", category="Dairy")
        db.add_all([s1, s2])
        db.commit()
        db.refresh(s1)
        db.refresh(s2)
        db.add_all([
            PurchaseEntry(owner_id=owner_id, supplier_id=s1.id, supplier_name=s1.name, bill_no="MW-408", total_amount=8400.0, paid_amount=6000.0, items_summary="Atta, Oil, Rice restock"),
            PurchaseEntry(owner_id=owner_id, supplier_id=s2.id, supplier_name=s2.name, bill_no="ND-112", total_amount=2200.0, paid_amount=2200.0, items_summary="Milk & Butter crates"),
        ])
        db.commit()

    if db.query(Expense).filter(Expense.owner_id == owner_id).count() == 0:
        today_str = date.today().isoformat()
        week_str = (date.today() - timedelta(days=2)).isoformat()
        db.add_all([
            Expense(owner_id=owner_id, title="Shop Electricity Bill", category="Electricity", amount=950.0, payment_mode="UPI", expense_date=today_str, notes="BESCOM meter"),
            Expense(owner_id=owner_id, title="Delivery & Tempo Charges", category="Transport", amount=320.0, payment_mode="Cash", expense_date=week_str, notes="Wholesale market pickup"),
        ])
        db.commit()
