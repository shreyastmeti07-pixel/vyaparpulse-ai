"""Udhaar/Khata, Suppliers & Purchases, Expenses & Profit, and GST/Closing Reports routes."""

import io
import csv
import json
import random
from datetime import datetime, timedelta, date
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from database import get_db
from models import Owner, Product, Invoice, Customer, KhataTransaction, Supplier, PurchaseEntry, Expense
from schemas import CustomerCreate, KhataTxCreate, SupplierCreate, PurchaseCreate, PurchasePayRequest, ExpenseCreate
from routers.auth import require_owner_role
from pdf_utils import build_text_pdf

router = APIRouter()


@router.get("/api/khata/{owner_id}")
def get_khata(owner_id: int, db: Session = Depends(get_db)):
    customers = db.query(Customer).filter(Customer.owner_id == owner_id).order_by(Customer.name.asc()).all()
    txs = db.query(KhataTransaction).filter(KhataTransaction.owner_id == owner_id).order_by(KhataTransaction.created_at.desc()).all()

    bal_map = {}
    for t in txs:
        bal_map.setdefault(t.customer_id, 0.0)
        bal_map[t.customer_id] += t.amount if t.tx_type == "credit" else -t.amount

    cust_list = [
        {"id": c.id, "name": c.name, "mobile": c.mobile, "notes": c.notes, "balance": round(bal_map.get(c.id, 0.0), 2)}
        for c in customers
    ]
    cust_name_map = {c.id: c.name for c in customers}

    return {
        "total_receivable": round(sum(max(0.0, c["balance"]) for c in cust_list), 2),
        "customers": cust_list,
        "transactions": [
            {
                "id": t.id,
                "customer_id": t.customer_id,
                "customer_name": cust_name_map.get(t.customer_id, "Customer"),
                "tx_type": t.tx_type,
                "amount": t.amount,
                "note": t.note,
                "invoice_no": t.invoice_no,
                "created_at": t.created_at.strftime("%d %b %Y, %I:%M %p"),
            }
            for t in txs[:50]
        ],
    }


@router.post("/api/khata/customers")
def add_khata_customer(payload: CustomerCreate, db: Session = Depends(get_db)):
    c = Customer(owner_id=payload.owner_id, name=payload.name.strip(), mobile=payload.mobile.strip(), notes=payload.notes.strip())
    db.add(c)
    db.commit()
    db.refresh(c)
    return {"status": "created", "customer": {"id": c.id, "name": c.name, "mobile": c.mobile, "balance": 0.0}}


@router.post("/api/khata/transactions")
def add_khata_transaction(payload: KhataTxCreate, db: Session = Depends(get_db)):
    if payload.tx_type not in ("credit", "payment"):
        raise HTTPException(status_code=400, detail="Transaction type must be credit or payment.")
    cust = db.query(Customer).filter(Customer.id == payload.customer_id, Customer.owner_id == payload.owner_id).first()
    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found.")
    db.add(KhataTransaction(owner_id=payload.owner_id, customer_id=payload.customer_id, tx_type=payload.tx_type, amount=round(payload.amount, 2), note=payload.note.strip()))
    db.commit()
    return {"status": "recorded"}


@router.delete("/api/khata/customers/{customer_id}")
def delete_khata_customer(customer_id: int, db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    cust = db.query(Customer).filter(Customer.id == customer_id).first()
    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found.")
    db.query(KhataTransaction).filter(KhataTransaction.customer_id == customer_id).delete()
    db.delete(cust)
    db.commit()
    return {"status": "deleted"}


@router.get("/api/suppliers/{owner_id}")
def get_suppliers(owner_id: int, db: Session = Depends(get_db)):
    suppliers = db.query(Supplier).filter(Supplier.owner_id == owner_id).order_by(Supplier.name.asc()).all()
    purchases = db.query(PurchaseEntry).filter(PurchaseEntry.owner_id == owner_id).order_by(PurchaseEntry.created_at.desc()).all()

    payable_by_sup = {}
    for p in purchases:
        if p.supplier_id:
            payable_by_sup[p.supplier_id] = payable_by_sup.get(p.supplier_id, 0.0) + max(0.0, p.total_amount - p.paid_amount)

    return {
        "total_payable": round(sum(max(0.0, p.total_amount - p.paid_amount) for p in purchases), 2),
        "suppliers": [
            {"id": s.id, "name": s.name, "mobile": s.mobile, "gstin": s.gstin, "category": s.category, "notes": s.notes, "payable_balance": round(payable_by_sup.get(s.id, 0.0), 2)}
            for s in suppliers
        ],
        "purchases": [
            {
                "id": p.id, "supplier_id": p.supplier_id, "supplier_name": p.supplier_name, "bill_no": p.bill_no,
                "total_amount": p.total_amount, "paid_amount": p.paid_amount,
                "balance": round(max(0.0, p.total_amount - p.paid_amount), 2),
                "items_summary": p.items_summary, "created_at": p.created_at.strftime("%d %b %Y"),
            }
            for p in purchases
        ],
    }


@router.post("/api/suppliers")
def add_supplier(payload: SupplierCreate, db: Session = Depends(get_db)):
    sup = Supplier(owner_id=payload.owner_id, name=payload.name.strip(), mobile=payload.mobile.strip(), gstin=payload.gstin.strip().upper(), category=payload.category.strip() or "Wholesale", notes=payload.notes.strip())
    db.add(sup)
    db.commit()
    db.refresh(sup)
    return {"status": "created", "supplier": {"id": sup.id, "name": sup.name}}


@router.post("/api/purchases")
def add_purchase(payload: PurchaseCreate, db: Session = Depends(get_db)):
    sname = payload.supplier_name.strip() or "Direct Purchase"
    if payload.supplier_id:
        sup = db.query(Supplier).filter(Supplier.id == payload.supplier_id, Supplier.owner_id == payload.owner_id).first()
        if sup:
            sname = sup.name
    entry = PurchaseEntry(
        owner_id=payload.owner_id, supplier_id=payload.supplier_id, supplier_name=sname,
        bill_no=payload.bill_no.strip() or f"PUR-{random.randint(100,999)}",
        total_amount=round(payload.total_amount, 2),
        paid_amount=round(min(payload.total_amount, max(0.0, payload.paid_amount)), 2),
        items_summary=payload.items_summary.strip(),
    )
    db.add(entry)
    db.commit()
    return {"status": "created", "id": entry.id}


@router.post("/api/purchases/{purchase_id}/pay")
def pay_purchase(purchase_id: int, payload: PurchasePayRequest, db: Session = Depends(get_db)):
    entry = db.query(PurchaseEntry).filter(PurchaseEntry.id == purchase_id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Purchase entry not found.")
    entry.paid_amount = round(min(entry.total_amount, entry.paid_amount + payload.amount), 2)
    db.commit()
    return {"status": "paid", "paid_amount": entry.paid_amount, "balance": round(entry.total_amount - entry.paid_amount, 2)}


@router.get("/api/expenses/{owner_id}")
def get_expenses_and_profit(owner_id: int, period: str = "monthly", db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    now = datetime.utcnow()
    if period == "daily":
        cutoff = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "weekly":
        cutoff = now - timedelta(days=7)
    else:
        cutoff = now - timedelta(days=30)

    invoices = db.query(Invoice).filter(Invoice.owner_id == owner_id, Invoice.created_at >= cutoff).all()
    all_expenses = db.query(Expense).filter(Expense.owner_id == owner_id).order_by(Expense.created_at.desc()).all()

    cutoff_date_str = cutoff.date().isoformat()
    filtered_expenses = [e for e in all_expenses if (e.expense_date or e.created_at.date().isoformat()) >= cutoff_date_str]

    revenue = round(sum(inv.grand_total for inv in invoices), 2)
    cogs = round(sum((inv.cost_total if inv.cost_total > 0 else inv.subtotal * 0.82) for inv in invoices), 2)
    total_expenses = round(sum(e.amount for e in filtered_expenses), 2)

    return {
        "period": period,
        "summary": {
            "revenue": revenue,
            "cogs": cogs,
            "gross_profit": round(revenue - cogs, 2),
            "expenses": total_expenses,
            "net_profit": round(revenue - cogs - total_expenses, 2),
        },
        "expenses": [
            {"id": e.id, "title": e.title, "category": e.category, "amount": e.amount, "payment_mode": e.payment_mode, "expense_date": e.expense_date or e.created_at.date().isoformat(), "notes": e.notes}
            for e in filtered_expenses
        ],
    }


@router.post("/api/expenses")
def add_expense(payload: ExpenseCreate, db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    exp = Expense(
        owner_id=payload.owner_id, title=payload.title.strip(), category=payload.category.strip() or "General",
        amount=round(payload.amount, 2), payment_mode=payload.payment_mode,
        expense_date=payload.expense_date.strip() or date.today().isoformat(), notes=payload.notes.strip(),
    )
    db.add(exp)
    db.commit()
    return {"status": "created", "id": exp.id}


@router.delete("/api/expenses/{expense_id}")
def delete_expense(expense_id: int, db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    exp = db.query(Expense).filter(Expense.id == expense_id).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Expense not found.")
    db.delete(exp)
    db.commit()
    return {"status": "deleted"}


def _build_gst_summary(invoices: list[Invoice]) -> list[dict]:
    buckets = {}
    for inv in invoices:
        items = json.loads(inv.items_json or "[]")
        if not items:
            b = buckets.setdefault(("9999", 5.0), {"hsn_code": "9999", "gst_rate": 5.0, "taxable": 0.0, "cgst": 0.0, "sgst": 0.0})
            b["taxable"] += inv.subtotal
            b["cgst"] += inv.cgst
            b["sgst"] += inv.sgst
        else:
            for it in items:
                hsn = it.get("hsn_code") or "General"
                rate = float(it.get("gst_rate", 0.0))
                taxable = float(it.get("taxable", 0.0))
                gst_amt = float(it.get("gst", 0.0))
                b = buckets.setdefault((hsn, rate), {"hsn_code": hsn, "gst_rate": rate, "taxable": 0.0, "cgst": 0.0, "sgst": 0.0})
                b["taxable"] += taxable
                b["cgst"] += gst_amt / 2.0
                b["sgst"] += gst_amt / 2.0

    return sorted(
        [
            {
                "hsn_code": b["hsn_code"], "gst_rate": b["gst_rate"],
                "taxable_value": round(b["taxable"], 2), "cgst": round(b["cgst"], 2), "sgst": round(b["sgst"], 2),
                "total_tax": round(b["cgst"] + b["sgst"], 2), "invoice_value": round(b["taxable"] + b["cgst"] + b["sgst"], 2),
            }
            for b in buckets.values()
        ],
        key=lambda r: r["gst_rate"],
    )


@router.get("/api/reports/{owner_id}")
def get_reports(owner_id: int, report_date: Optional[str] = None, db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    target_date = report_date or date.today().isoformat()
    invoices = db.query(Invoice).filter(Invoice.owner_id == owner_id).order_by(Invoice.created_at.desc()).all()
    products = db.query(Product).filter(Product.owner_id == owner_id).all()
    expenses = db.query(Expense).filter(Expense.owner_id == owner_id).all()

    day_invoices = [inv for inv in invoices if inv.created_at.date().isoformat() == target_date]
    day_expenses = [e for e in expenses if (e.expense_date or e.created_at.date().isoformat()) == target_date]

    mode_totals = {"Cash": 0.0, "UPI": 0.0, "Card": 0.0, "Udhaar": 0.0}
    for inv in day_invoices:
        mode = inv.payment_mode if inv.payment_mode in mode_totals else "UPI"
        mode_totals[mode] += inv.grand_total

    sold_qty = {p.name: 0 for p in products}
    sold_rev = {p.name: 0.0 for p in products}
    for inv in invoices:
        for it in json.loads(inv.items_json or "[]"):
            nm = it.get("name", "")
            if nm in sold_qty:
                sold_qty[nm] += int(it.get("qty", 0))
                sold_rev[nm] += float(it.get("taxable", 0.0))

    ranked = sorted(
        [{"name": p.name, "category": p.category, "units_sold": sold_qty.get(p.name, 0), "revenue": round(sold_rev.get(p.name, 0.0), 2), "stock_qty": p.stock_qty} for p in products],
        key=lambda x: (x["units_sold"], x["revenue"]),
        reverse=True,
    )

    return {
        "date": target_date,
        "daily_closing": {
            "bill_count": len(day_invoices),
            "total_sales": round(sum(inv.grand_total for inv in day_invoices), 2),
            "cash_sales": round(mode_totals["Cash"], 2),
            "upi_sales": round(mode_totals["UPI"], 2),
            "card_sales": round(mode_totals["Card"], 2),
            "udhaar_sales": round(mode_totals["Udhaar"], 2),
            "expenses_today": round(sum(e.amount for e in day_expenses), 2),
            "net_cash_in_drawer": round(mode_totals["Cash"] - sum(e.amount for e in day_expenses if e.payment_mode == "Cash"), 2),
        },
        "top_selling": ranked[:5],
        "slow_moving": list(reversed(ranked))[:5],
        "gstr1_summary": _build_gst_summary(invoices),
    }


@router.get("/api/reports/{owner_id}/gst-csv")
def export_gst_csv(owner_id: int, db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    owner = db.query(Owner).filter(Owner.id == owner_id).first()
    invoices = db.query(Invoice).filter(Invoice.owner_id == owner_id).order_by(Invoice.created_at.desc()).all()
    gstr1 = _build_gst_summary(invoices)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["VyaparPlus Pro - GSTR-1 Style GST Summary"])
    writer.writerow(["Business Name", owner.business_name if owner else "", "GSTIN", owner.gstin if owner else ""])
    writer.writerow([])
    writer.writerow(["HSN Code", "GST Rate (%)", "Taxable Value (INR)", "CGST (INR)", "SGST (INR)", "Total Tax (INR)", "Total Value (INR)"])
    for row in gstr1:
        writer.writerow([row["hsn_code"], row["gst_rate"], row["taxable_value"], row["cgst"], row["sgst"], row["total_tax"], row["invoice_value"]])
    writer.writerow([])
    writer.writerow(["Invoice No", "Date", "Customer", "Payment Mode", "Subtotal", "CGST", "SGST", "Grand Total"])
    for inv in invoices:
        writer.writerow([inv.invoice_no, inv.created_at.strftime("%Y-%m-%d"), inv.customer_name, inv.payment_mode, inv.subtotal, inv.cgst, inv.sgst, inv.grand_total])

    return Response(content=("\ufeff" + buf.getvalue()).encode("utf-8"), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="vyaparplus-gstr1-summary.csv"'})


@router.get("/api/reports/{owner_id}/gst-pdf")
def export_gst_pdf(owner_id: int, db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    owner = db.query(Owner).filter(Owner.id == owner_id).first()
    invoices = db.query(Invoice).filter(Invoice.owner_id == owner_id).order_by(Invoice.created_at.desc()).all()
    gstr1 = _build_gst_summary(invoices)

    lines = [
        (f"Business: {owner.business_name if owner else 'Shop'}  |  GSTIN: {(owner.gstin if owner and owner.gstin else 'Not Set')}", True),
        (f"Total Invoices: {len(invoices)}  |  Generated: {date.today().isoformat()}", False),
        ("---", False),
        ("HSN       Rate    Taxable       CGST       SGST      Total", True),
        ("---", False),
    ]
    for r in gstr1:
        lines.append((f"{str(r['hsn_code'])[:9].ljust(9)} {str(r['gst_rate']).rjust(4)}% {r['taxable_value']:10.2f} {r['cgst']:10.2f} {r['sgst']:10.2f} {r['invoice_value']:10.2f}", False))
    pdf_bytes = build_text_pdf("GSTR-1 Style GST Summary Report", owner.business_name if owner else "VyaparPlus Pro", lines)
    return Response(content=pdf_bytes, media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="vyaparplus-gstr1-summary.pdf"'})
