"""Dashboard, inventory, expiry tracking, GST billing, and invoice PDF routes."""

import json
import random
from datetime import datetime, date
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from database import get_db
from models import Owner, Product, Invoice, Customer, KhataTransaction, PurchaseEntry
from schemas import ProductCreate, RestockRequest, InvoiceCreate
from routers.auth import owner_dict, require_owner_role
from lstm_engine import lstm_forecaster
from pdf_utils import build_text_pdf

router = APIRouter()


def _expiry_meta(expiry_str: str) -> tuple[Optional[int], str]:
    if not expiry_str:
        return None, "none"
    try:
        exp = date.fromisoformat(expiry_str.strip())
        days = (exp - date.today()).days
        if days < 0:
            return days, "expired"
        if days <= 14:
            return days, "expiring_soon"
        return days, "ok"
    except ValueError:
        return None, "none"


@router.get("/api/dashboard/{owner_id}")
def get_dashboard(owner_id: int, db: Session = Depends(get_db)):
    owner = db.query(Owner).filter(Owner.id == owner_id).first()
    if not owner:
        raise HTTPException(status_code=404, detail="Shop owner not found.")

    products = db.query(Product).filter(Product.owner_id == owner_id).all()
    invoices = db.query(Invoice).filter(Invoice.owner_id == owner_id).order_by(Invoice.created_at.desc()).all()

    enriched_products = []
    stockout_warnings = 0
    expiring_soon_count = 0
    total_inventory_value = 0.0

    for p in products:
        history = [float(x) for x in (p.sales_history or "").split(",") if x.strip()]
        forecast = lstm_forecaster.predict_item_demand(product_id=p.id, history=history[-14:], current_stock=p.stock_qty)

        is_low = p.stock_qty <= p.reorder_level or forecast["days_until_stockout"] <= 2.0
        if is_low:
            stockout_warnings += 1

        days_to_exp, exp_status = _expiry_meta(p.expiry_date or "")
        if exp_status in ("expired", "expiring_soon"):
            expiring_soon_count += 1

        total_inventory_value += round(p.price * p.stock_qty, 2)

        enriched_products.append({
            "id": p.id,
            "name": p.name,
            "category": p.category,
            "unit": p.unit,
            "price": p.price,
            "cost_price": p.cost_price if p.cost_price > 0 else round(p.price * 0.82, 2),
            "gst_rate": p.gst_rate,
            "hsn_code": p.hsn_code or "",
            "barcode": p.barcode or "",
            "batch_no": p.batch_no or "",
            "expiry_date": p.expiry_date or "",
            "days_to_expiry": days_to_exp,
            "expiry_status": exp_status,
            "stock_qty": p.stock_qty,
            "reorder_level": p.reorder_level,
            "sales_history": history[-7:],
            "predicted_tomorrow": forecast["predicted_tomorrow"],
            "days_until_stockout": forecast["days_until_stockout"],
            "recommended_reorder": forecast["recommended_reorder"],
            "confidence_pct": forecast["confidence_pct"],
            "confidence_label": forecast["confidence_label"],
            "forecast_method": forecast["forecast_method"],
            "is_fallback": forecast["is_fallback"],
            "status": "Critical / Low" if is_low else "Healthy",
        })

    total_revenue = round(sum(inv.grand_total for inv in invoices), 2)
    total_gst_collected = round(sum(inv.cgst + inv.sgst for inv in invoices), 2)

    khata_txs = db.query(KhataTransaction).filter(KhataTransaction.owner_id == owner_id).all()
    khata_receivable = round(
        sum(t.amount for t in khata_txs if t.tx_type == "credit")
        - sum(t.amount for t in khata_txs if t.tx_type == "payment"),
        2,
    )
    purchases = db.query(PurchaseEntry).filter(PurchaseEntry.owner_id == owner_id).all()
    supplier_payable = round(sum(max(0.0, p.total_amount - p.paid_amount) for p in purchases), 2)

    invoice_list = [
        {
            "id": inv.id,
            "invoice_no": inv.invoice_no,
            "customer_name": inv.customer_name,
            "customer_mobile": inv.customer_mobile,
            "payment_mode": inv.payment_mode,
            "subtotal": inv.subtotal,
            "cgst": inv.cgst,
            "sgst": inv.sgst,
            "grand_total": inv.grand_total,
            "items_summary": inv.items_summary,
            "items": json.loads(inv.items_json or "[]"),
            "created_at": inv.created_at.strftime("%d %b %Y, %I:%M %p"),
        }
        for inv in invoices
    ]

    return {
        "owner": owner_dict(owner),
        "kpis": {
            "total_revenue": total_revenue,
            "total_gst_collected": total_gst_collected,
            "invoice_count": len(invoices),
            "inventory_value": round(total_inventory_value, 2),
            "total_skus": len(products),
            "stockout_warnings": stockout_warnings,
            "expiring_soon_count": expiring_soon_count,
            "khata_receivable": max(0.0, khata_receivable),
            "supplier_payable": max(0.0, supplier_payable),
        },
        "products": enriched_products,
        "invoices": invoice_list,
    }


@router.post("/api/products")
def add_product(payload: ProductCreate, db: Session = Depends(get_db)):
    cost = payload.cost_price if payload.cost_price > 0 else round(payload.price * 0.82, 2)
    product = Product(
        owner_id=payload.owner_id,
        name=payload.name.strip(),
        category=payload.category.strip() or "General",
        unit=payload.unit.strip() or "Unit",
        price=payload.price,
        cost_price=cost,
        gst_rate=payload.gst_rate,
        hsn_code=payload.hsn_code.strip(),
        barcode=payload.barcode.strip(),
        batch_no=payload.batch_no.strip(),
        expiry_date=payload.expiry_date.strip(),
        stock_qty=payload.stock_qty,
        reorder_level=payload.reorder_level,
        sales_history="",
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return {"status": "created", "product_id": product.id}


@router.delete("/api/products/{product_id}")
def delete_product(product_id: int, db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")
    db.delete(product)
    db.commit()
    return {"status": "deleted"}


@router.post("/api/products/{product_id}/restock")
def restock_product(product_id: int, payload: RestockRequest, db: Session = Depends(get_db)):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")
    product.stock_qty += payload.add_qty
    if payload.batch_no:
        product.batch_no = payload.batch_no.strip()
    if payload.expiry_date:
        product.expiry_date = payload.expiry_date.strip()
    db.commit()
    return {"status": "restocked", "new_stock": product.stock_qty}


@router.post("/api/invoices")
def create_invoice(payload: InvoiceCreate, db: Session = Depends(get_db)):
    if not payload.items:
        raise HTTPException(status_code=400, detail="Add at least one item to generate a GST bill.")

    subtotal, total_gst, cost_total = 0.0, 0.0, 0.0
    summary_parts, items_detail = [], []

    for item in payload.items:
        product = db.query(Product).filter(Product.id == item.product_id).first()
        if not product:
            raise HTTPException(status_code=404, detail=f"Product ID {item.product_id} not found.")
        if product.stock_qty < item.qty:
            raise HTTPException(status_code=400, detail=f"Insufficient stock for {product.name} (Available: {product.stock_qty}).")

        line_base = round(product.price * item.qty, 2)
        line_gst = round(line_base * (product.gst_rate / 100.0), 2)
        unit_cost = product.cost_price if product.cost_price > 0 else round(product.price * 0.82, 2)
        subtotal += line_base
        total_gst += line_gst
        cost_total += round(unit_cost * item.qty, 2)

        product.stock_qty -= item.qty
        hist = [float(x) for x in (product.sales_history or "").split(",") if x.strip()]
        hist.append(float(item.qty))
        product.sales_history = ",".join(str(round(x, 1)) for x in hist[-14:])

        summary_parts.append(f"{product.name} × {item.qty}")
        items_detail.append({
            "product_id": product.id,
            "name": product.name,
            "hsn_code": product.hsn_code or "",
            "qty": item.qty,
            "price": product.price,
            "gst_rate": product.gst_rate,
            "taxable": line_base,
            "gst": line_gst,
        })

    cgst = round(total_gst / 2.0, 2)
    sgst = round(total_gst / 2.0, 2)
    grand_total = round(subtotal + cgst + sgst, 2)
    invoice_no = f"VP-{datetime.utcnow().strftime('%y%m%d')}-{random.randint(1000, 9999)}"

    cust_id = payload.customer_id
    cust_name = payload.customer_name.strip() or "Walk-in Customer"
    cust_mobile = payload.customer_mobile.strip()

    if cust_id:
        c = db.query(Customer).filter(Customer.id == cust_id, Customer.owner_id == payload.owner_id).first()
        if c:
            cust_name = c.name
            cust_mobile = cust_mobile or c.mobile

    invoice = Invoice(
        invoice_no=invoice_no,
        owner_id=payload.owner_id,
        customer_id=cust_id,
        customer_name=cust_name,
        customer_mobile=cust_mobile,
        payment_mode=payload.payment_mode,
        subtotal=round(subtotal, 2),
        cgst=cgst,
        sgst=sgst,
        grand_total=grand_total,
        cost_total=round(cost_total, 2),
        items_summary=", ".join(summary_parts),
        items_json=json.dumps(items_detail),
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)

    if payload.payment_mode.lower() in ("udhaar", "credit"):
        if not cust_id:
            existing_c = db.query(Customer).filter(Customer.owner_id == payload.owner_id, Customer.name.ilike(cust_name)).first()
            if not existing_c:
                existing_c = Customer(owner_id=payload.owner_id, name=cust_name, mobile=cust_mobile)
                db.add(existing_c)
                db.commit()
                db.refresh(existing_c)
            cust_id = existing_c.id
            invoice.customer_id = cust_id
            db.commit()

        db.add(KhataTransaction(
            owner_id=payload.owner_id,
            customer_id=cust_id,
            tx_type="credit",
            amount=grand_total,
            note=f"Bill {invoice_no}: {', '.join(summary_parts)}",
            invoice_no=invoice_no,
        ))
        db.commit()

    return {
        "status": "billed",
        "invoice": {
            "id": invoice.id,
            "invoice_no": invoice.invoice_no,
            "customer_name": invoice.customer_name,
            "customer_mobile": invoice.customer_mobile,
            "payment_mode": invoice.payment_mode,
            "subtotal": invoice.subtotal,
            "cgst": invoice.cgst,
            "sgst": invoice.sgst,
            "grand_total": invoice.grand_total,
            "items_summary": invoice.items_summary,
            "items": items_detail,
            "created_at": invoice.created_at.strftime("%d %b %Y, %I:%M %p"),
        },
    }


@router.get("/api/invoices/{invoice_id}/pdf")
def download_invoice_pdf(invoice_id: int, db: Session = Depends(get_db)):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    owner = db.query(Owner).filter(Owner.id == inv.owner_id).first()
    lines = [(f"Shop: {owner.business_name if owner else 'VyaparPlus Shop'}", True)]
    if owner and owner.gstin:
        lines.append((f"GSTIN: {owner.gstin}", False))
    if owner and owner.address:
        lines.append((f"Address: {owner.address}", False))
    lines.extend([
        (f"Bill No: {inv.invoice_no}   |   Date: {inv.created_at.strftime('%d %b %Y %I:%M %p')}", False),
        (f"Customer: {inv.customer_name}   |   Payment: {inv.payment_mode}", False),
        ("---", False),
        ("Item                          Qty    Rate     GST     Total", True),
        ("---", False),
    ])
    items = json.loads(inv.items_json or "[]")
    if items:
        for it in items:
            hsn = f" [HSN {it.get('hsn_code')}]" if it.get("hsn_code") else ""
            name = (it.get("name", "") + hsn)[:28].ljust(29)
            qty = str(it.get("qty", 1)).rjust(3)
            rate = f"{it.get('price', 0):.0f}".rjust(7)
            gst_amt = f"{it.get('gst', 0):.2f}".rjust(7)
            tot = f"{(it.get('taxable', 0) + it.get('gst', 0)):.2f}".rjust(9)
            lines.append((f"{name} {qty} {rate} {gst_amt} {tot}", False))
    else:
        lines.append((inv.items_summary, False))

    lines.extend([
        ("---", False),
        (f"Taxable Subtotal: Rs. {inv.subtotal:.2f}", False),
        (f"CGST:             Rs. {inv.cgst:.2f}", False),
        (f"SGST:             Rs. {inv.sgst:.2f}", False),
        (f"Grand Total:      Rs. {inv.grand_total:.2f}", True),
        ("---", False),
        ("Thank you for shopping with us!", False),
    ])
    pdf_bytes = build_text_pdf(f"GST Tax Invoice - {inv.invoice_no}", owner.business_name if owner else "VyaparPlus Pro", lines)
    return Response(content=pdf_bytes, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{inv.invoice_no}.pdf"'})
