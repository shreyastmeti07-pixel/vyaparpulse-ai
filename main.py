import os
import io
import csv
import json
import random
import logging
from datetime import datetime, timedelta, date
from typing import List, Optional

import requests
from fastapi import FastAPI, HTTPException, Depends, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, text
from sqlalchemy.orm import Session

from database import Base, engine, get_db
from security import (
    hash_password,
    verify_password,
    sanitize_text,
    is_valid_gstin,
    otp_send_limiter,
    otp_verify_limiter,
    login_limiter,
)
from lstm_engine import lstm_forecaster
from pdf_utils import build_text_pdf
from ai_utils import match_item_to_catalog, fallback_parse_voice_command

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("vyaparplus")


# ==============================================================================
# 2. REAL OTP GATEWAY DISPATCHER (2Factor.in AUTOGEN2 Call + SMS OTP)
# ==============================================================================
def dispatch_2factor_otp(mobile: str) -> Optional[str]:
    tf_key = os.getenv("TWOFACTOR_API_KEY", "").strip()
    if not tf_key:
        return None

    try:
        url = f"https://2factor.in/API/V1/{tf_key}/SMS/+91{mobile}/AUTOGEN2"
        resp = requests.get(url, timeout=10)
        data = resp.json()
        print("2Factor AUTOGEN2 Response:", resp.status_code, data)
        if resp.status_code == 200 and data.get("Status") == "Success" and data.get("OTP"):
            return str(data["OTP"]).strip()
    except Exception as e:
        print("2Factor OTP Error:", e)

    return None


# ==============================================================================
# 3. RELATIONAL DATABASE MODELS
# ==============================================================================
class Owner(Base):
    __tablename__ = "owners"
    id = Column(Integer, primary_key=True, index=True)
    owner_name = Column(String, nullable=False)
    business_name = Column(String, nullable=False)
    business_type = Column(String, nullable=False)
    mobile = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    gstin = Column(String, default="")
    address = Column(String, default="")
    cashier_pin = Column(String, default="1234")
    owner_pin = Column(String, default="0000")
    created_at = Column(DateTime, default=datetime.utcnow)


class Product(Base):
    __tablename__ = "products"
    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), index=True)
    name = Column(String, nullable=False)
    category = Column(String, default="General")
    unit = Column(String, default="Unit")
    price = Column(Float, nullable=False)
    cost_price = Column(Float, default=0.0)
    gst_rate = Column(Float, default=5.0)
    hsn_code = Column(String, default="")
    barcode = Column(String, default="", index=True)
    batch_no = Column(String, default="")
    expiry_date = Column(String, default="")
    stock_qty = Column(Integer, default=0)
    reorder_level = Column(Integer, default=10)
    sales_history = Column(String, default="5,6,7,6,8,9,8")


class Invoice(Base):
    __tablename__ = "invoices"
    id = Column(Integer, primary_key=True, index=True)
    invoice_no = Column(String, unique=True, index=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), index=True)
    customer_id = Column(Integer, nullable=True)
    customer_name = Column(String, default="Walk-in Customer")
    customer_mobile = Column(String, default="")
    payment_mode = Column(String, default="UPI")
    subtotal = Column(Float, nullable=False)
    cgst = Column(Float, nullable=False)
    sgst = Column(Float, nullable=False)
    grand_total = Column(Float, nullable=False)
    cost_total = Column(Float, default=0.0)
    items_summary = Column(String, nullable=False)
    items_json = Column(String, default="[]")
    created_at = Column(DateTime, default=datetime.utcnow)


class OTPVerification(Base):
    __tablename__ = "otp_verifications"
    id = Column(Integer, primary_key=True, index=True)
    mobile = Column(String, index=True, nullable=False)
    otp_code = Column(String, nullable=False)
    expires_at = Column(DateTime, nullable=False)


class Customer(Base):
    __tablename__ = "customers"
    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), index=True, nullable=False)
    name = Column(String, nullable=False)
    mobile = Column(String, default="")
    notes = Column(String, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class KhataTransaction(Base):
    __tablename__ = "khata_transactions"
    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), index=True, nullable=False)
    customer_id = Column(Integer, ForeignKey("customers.id"), index=True, nullable=False)
    tx_type = Column(String, nullable=False)  # "credit" or "payment"
    amount = Column(Float, nullable=False)
    note = Column(String, default="")
    invoice_no = Column(String, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class Supplier(Base):
    __tablename__ = "suppliers"
    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), index=True, nullable=False)
    name = Column(String, nullable=False)
    mobile = Column(String, default="")
    gstin = Column(String, default="")
    category = Column(String, default="Wholesale")
    notes = Column(String, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class PurchaseEntry(Base):
    __tablename__ = "purchase_entries"
    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), index=True, nullable=False)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), index=True, nullable=True)
    supplier_name = Column(String, default="Direct Purchase")
    bill_no = Column(String, default="")
    total_amount = Column(Float, nullable=False)
    paid_amount = Column(Float, default=0.0)
    items_summary = Column(String, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class Expense(Base):
    __tablename__ = "expenses"
    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), index=True, nullable=False)
    title = Column(String, nullable=False)
    category = Column(String, default="General")
    amount = Column(Float, nullable=False)
    payment_mode = Column(String, default="Cash")
    expense_date = Column(String, default="")
    notes = Column(String, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


from migrations import run_migrations

run_migrations()


def require_owner_role(x_shop_role: Optional[str] = Header(default="owner")):
    if (x_shop_role or "owner").lower() == "cashier":
        raise HTTPException(status_code=403, detail="Owner permission required for this action.")


# ==============================================================================
# 4. DOMAIN-SPECIFIC STARTER CATALOG & DEMO SEEDER
# ==============================================================================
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


def seed_owner_inventory(db: Session, owner_id: int, business_type: str):
    items = STARTER_CATALOGS.get(business_type, STARTER_CATALOGS["Supermart"])
    for item in items:
        db.add(Product(owner_id=owner_id, **item))
    db.commit()


def seed_demo_invoices(db: Session, owner_id: int, business_type: str):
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
        subtotal = 0.0
        total_gst = 0.0
        cost_total = 0.0
        summary_parts = []
        items_detail = []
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
        grand_total = round(subtotal + cgst + sgst, 2)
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
            grand_total=grand_total,
            cost_total=round(cost_total, 2),
            items_summary=", ".join(summary_parts),
            items_json=json.dumps(items_detail),
            created_at=created_at,
        ))
    db.commit()


def seed_demo_shop_extras(db: Session, owner_id: int):
    # Customers & Udhaar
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

    # Suppliers & Purchases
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

    # Expenses
    if db.query(Expense).filter(Expense.owner_id == owner_id).count() == 0:
        today_str = date.today().isoformat()
        week_str = (date.today() - timedelta(days=2)).isoformat()
        db.add_all([
            Expense(owner_id=owner_id, title="Shop Electricity Bill", category="Electricity", amount=950.0, payment_mode="UPI", expense_date=today_str, notes="BESCOM meter"),
            Expense(owner_id=owner_id, title="Delivery & Tempo Charges", category="Transport", amount=320.0, payment_mode="Cash", expense_date=week_str, notes="Wholesale market pickup"),
        ])
        db.commit()


# ==============================================================================
# 5. FASTAPI APP, SECURITY MIDDLEWARE & PYDANTIC SCHEMAS
# ==============================================================================
app = FastAPI(title="VyaparPlus Pro — Smart Billing, Khata, Inventory & Forecast")

_raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "https://vyaparpulse-ai-1.onrender.com,http://localhost:8000,http://127.0.0.1:8000",
)
ALLOWED_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Shop-Role", "Authorization"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "microphone=(self), camera=(self)"
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errs = exc.errors()
    first = errs[0] if errs else {}
    field = ".".join(str(x) for x in first.get("loc", []) if x != "body")
    msg = first.get("msg", "Invalid input.")
    friendly = f"{field}: {msg}" if field else msg
    return JSONResponse(status_code=422, content={"detail": friendly})


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Something went wrong on the server. Please try again."},
    )


if os.path.isdir("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")


class OTPRequest(BaseModel):
    mobile: str = Field(..., min_length=10, max_length=10)

    @field_validator("mobile")
    @classmethod
    def check_mobile(cls, v: str) -> str:
        v = sanitize_text(v, 10)
        if not v.isdigit() or len(v) != 10:
            raise ValueError("Enter a valid 10-digit mobile number.")
        return v


class RegisterRequest(BaseModel):
    owner_name: str = Field(..., min_length=2, max_length=100)
    business_name: str = Field(..., min_length=2, max_length=120)
    business_type: str = Field(..., min_length=2, max_length=60)
    mobile: str = Field(..., min_length=10, max_length=10)
    password: str = Field(..., min_length=4, max_length=128)
    otp: str = Field(..., min_length=6, max_length=6)

    @field_validator("owner_name", "business_name", "business_type")
    @classmethod
    def clean_strings(cls, v: str) -> str:
        return sanitize_text(v, 120)

    @field_validator("mobile")
    @classmethod
    def check_mobile(cls, v: str) -> str:
        v = sanitize_text(v, 10)
        if not v.isdigit() or len(v) != 10:
            raise ValueError("Enter a valid 10-digit mobile number.")
        return v


class LoginRequest(BaseModel):
    mobile: str = Field(..., min_length=10, max_length=10)
    password: str = Field(..., min_length=1, max_length=128)


class DemoLoginRequest(BaseModel):
    business_type: str = "Supermart"


class PinVerifyRequest(BaseModel):
    owner_id: int
    pin: str = Field(..., min_length=4, max_length=6)
    target_role: str = "owner"


class ShopSettingsUpdate(BaseModel):
    business_name: Optional[str] = None
    gstin: Optional[str] = None
    address: Optional[str] = None
    cashier_pin: Optional[str] = None
    owner_pin: Optional[str] = None

    @field_validator("gstin")
    @classmethod
    def validate_gstin(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = sanitize_text(v, 15).upper()
        if cleaned and not is_valid_gstin(cleaned):
            raise ValueError("Invalid GSTIN format (expected 15-character Indian GSTIN, e.g. 29ABCDE1234F1Z5).")
        return cleaned


class ProductCreate(BaseModel):
    owner_id: int
    name: str = Field(..., min_length=1, max_length=120)
    category: str = "General"
    unit: str = "Unit"
    price: float = Field(..., gt=0, le=1000000)
    cost_price: float = Field(0.0, ge=0, le=1000000)
    gst_rate: float = 5.0
    hsn_code: str = ""
    barcode: str = ""
    batch_no: str = ""
    expiry_date: str = ""
    stock_qty: int = Field(..., ge=0, le=1000000)
    reorder_level: int = Field(10, ge=0, le=100000)

    @field_validator("gst_rate")
    @classmethod
    def validate_gst_slab(cls, v: float) -> float:
        if v not in (0, 5, 12, 18, 28):
            raise ValueError("GST slab must be 0, 5, 12, 18, or 28.")
        return v

    @field_validator("expiry_date")
    @classmethod
    def validate_expiry(cls, v: str) -> str:
        v = sanitize_text(v, 20)
        if v:
            date.fromisoformat(v)
        return v


class RestockRequest(BaseModel):
    add_qty: int = Field(..., gt=0, le=100000)
    batch_no: Optional[str] = None
    expiry_date: Optional[str] = None


class BillItemInput(BaseModel):
    product_id: int
    qty: int = Field(..., gt=0, le=10000)


class InvoiceCreate(BaseModel):
    owner_id: int
    customer_id: Optional[int] = None
    customer_name: str = "Walk-in Customer"
    customer_mobile: str = ""
    payment_mode: str = "UPI"
    items: List[BillItemInput]


class CustomerCreate(BaseModel):
    owner_id: int
    name: str = Field(..., min_length=1, max_length=100)
    mobile: str = ""
    notes: str = ""


class KhataTxCreate(BaseModel):
    owner_id: int
    customer_id: int
    tx_type: str  # "credit" | "payment"
    amount: float = Field(..., gt=0, le=10000000)
    note: str = ""


class SupplierCreate(BaseModel):
    owner_id: int
    name: str = Field(..., min_length=1, max_length=120)
    mobile: str = ""
    gstin: str = ""
    category: str = "Wholesale"
    notes: str = ""


class PurchaseCreate(BaseModel):
    owner_id: int
    supplier_id: Optional[int] = None
    supplier_name: str = "Direct Purchase"
    bill_no: str = ""
    total_amount: float = Field(..., gt=0)
    paid_amount: float = Field(0.0, ge=0)
    items_summary: str = ""


class PurchasePayRequest(BaseModel):
    amount: float = Field(..., gt=0)


class ExpenseCreate(BaseModel):
    owner_id: int
    title: str = Field(..., min_length=1, max_length=120)
    category: str = "General"
    amount: float = Field(..., gt=0)
    payment_mode: str = "Cash"
    expense_date: str = ""
    notes: str = ""


class AIChatRequest(BaseModel):
    owner_id: int
    message: str = Field(..., min_length=1, max_length=1000)
    language: str = "en"


class VoiceParseRequest(BaseModel):
    owner_id: int
    transcript: str = Field(..., min_length=1, max_length=1000)
    language: str = "en"


class OCRScanRequest(BaseModel):
    owner_id: int
    image_base64: str = Field(..., min_length=20, max_length=10_000_000)


class OCRScannedItem(BaseModel):
    product_id: Optional[int] = None
    name: str
    category: str = "Scanned Stock"
    unit: str = "Unit"
    price: float
    cost_price: float = 0.0
    gst_rate: float = 5.0
    hsn_code: str = ""
    batch_no: str = ""
    expiry_date: str = ""
    qty: int


class OCRApplyRequest(BaseModel):
    owner_id: int
    items: List[OCRScannedItem]
    supplier_id: Optional[int] = None
    bill_no: str = ""
    paid_amount: Optional[float] = None


# ==============================================================================
# 6. STATIC PWA & AUTHENTICATION ENDPOINTS
# ==============================================================================
@app.get("/")
def serve_frontend():
    return FileResponse("index.html")


@app.get("/manifest.json")
def serve_manifest():
    return FileResponse("static/manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
def serve_sw():
    return FileResponse("static/sw.js", media_type="application/javascript")


def _owner_dict(owner: Owner) -> dict:
    return {
        "id": owner.id,
        "owner_name": owner.owner_name,
        "business_name": owner.business_name,
        "business_type": owner.business_type,
        "mobile": owner.mobile,
        "gstin": owner.gstin or "",
        "address": owner.address or "",
    }


@app.get("/api/health")
@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    """Lightweight health check for Render and keep-warm pings."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "db": "connected", "timestamp": datetime.utcnow().isoformat()}


@app.post("/api/auth/send-otp")
def send_otp(payload: OTPRequest, db: Session = Depends(get_db)):
    try:
        mobile = payload.mobile.strip()
        allowed, retry_sec = otp_send_limiter.check_allowed(mobile)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=f"Too many OTP requests. Please try again in {max(1, retry_sec // 60)} minute(s).",
            )

        existing = db.query(Owner).filter(Owner.mobile == mobile).first()
        if existing:
            raise HTTPException(status_code=400, detail="Mobile number already registered. Please sign in.")

        real_otp = dispatch_2factor_otp(mobile)
        if not real_otp:
            raise HTTPException(
                status_code=502,
                detail="OTP service could not send the verification code right now. Please try again shortly.",
            )

        otp_send_limiter.record_attempt(mobile)
        expires_at = datetime.utcnow() + timedelta(minutes=5)
        db.query(OTPVerification).filter(OTPVerification.mobile == mobile).delete()
        db.add(OTPVerification(mobile=mobile, otp_code=real_otp, expires_at=expires_at))
        db.commit()

        return {
            "status": "sent",
            "mode": "real_otp",
            "message": f"6-digit OTP call/SMS sent to +91-{mobile}.",
        }
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        logger.exception("OTP send error")
        raise HTTPException(status_code=500, detail="Could not send OTP right now. Please try again.")


@app.post("/api/auth/register")
def register_owner(payload: RegisterRequest, db: Session = Depends(get_db)):
    try:
        mobile = payload.mobile.strip()
        allowed, retry_sec = otp_verify_limiter.check_allowed(mobile)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=f"Too many wrong OTP attempts. Locked for {max(1, retry_sec // 60)} minute(s).",
            )

        otp_record = (
            db.query(OTPVerification)
            .filter(OTPVerification.mobile == mobile, OTPVerification.otp_code == payload.otp.strip())
            .first()
        )
        if not otp_record or otp_record.expires_at < datetime.utcnow():
            otp_verify_limiter.record_attempt(mobile)
            raise HTTPException(status_code=400, detail="Invalid or expired 6-digit OTP.")

        if db.query(Owner).filter(Owner.mobile == mobile).first():
            raise HTTPException(status_code=400, detail="Account already exists for this mobile number.")

        otp_verify_limiter.reset(mobile)
        otp_send_limiter.reset(mobile)

        owner = Owner(
            owner_name=payload.owner_name,
            business_name=payload.business_name,
            business_type=payload.business_type,
            mobile=mobile,
            password_hash=hash_password(payload.password),
        )
        db.add(owner)
        db.commit()
        db.refresh(owner)

        db.delete(otp_record)
        db.commit()

        seed_owner_inventory(db, owner.id, owner.business_type)
        logger.info("Registered new shop owner id=%s business=%s", owner.id, owner.business_name)
        return {"status": "success", "owner": _owner_dict(owner)}
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        logger.exception("Registration error")
        raise HTTPException(status_code=500, detail="Registration failed. Please try again.")


@app.post("/api/auth/login")
def login_owner(payload: LoginRequest, db: Session = Depends(get_db)):
    mobile = sanitize_text(payload.mobile, 10)
    allowed, retry_sec = login_limiter.check_allowed(mobile)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed sign-in attempts. Please wait {max(1, retry_sec // 60)} minute(s).",
        )

    owner = db.query(Owner).filter(Owner.mobile == mobile).first()
    if not owner or not verify_password(payload.password, owner.password_hash):
        login_limiter.record_attempt(mobile)
        raise HTTPException(status_code=401, detail="Invalid mobile number or password.")

    login_limiter.reset(mobile)
    # Auto-upgrade legacy PBKDF2 hash to bcrypt upon successful login
    if not owner.password_hash.startswith(("$2a$", "$2b$", "$2y$")):
        owner.password_hash = hash_password(payload.password)
        db.commit()

    return {"status": "success", "owner": _owner_dict(owner)}


@app.post("/api/auth/demo-login")
def demo_login(payload: DemoLoginRequest, db: Session = Depends(get_db)):
    btype = payload.business_type if payload.business_type in STARTER_CATALOGS else "Supermart"
    demo_mobile_map = {
        "Hotel / Cafe": "9000000001",
        "Supermart": "9000000002",
        "General Store": "9000000003",
    }
    demo_names_map = {
        "Hotel / Cafe": "Udupi Sagar Cafe (Demo)",
        "Supermart": "Annapurna Supermart (Demo)",
        "General Store": "Lakshmi Kirana Store (Demo)",
    }
    mobile = demo_mobile_map[btype]
    owner = db.query(Owner).filter(Owner.mobile == mobile).first()

    if not owner:
        owner = Owner(
            owner_name="Demo Shop Owner",
            business_name=demo_names_map[btype],
            business_type=btype,
            mobile=mobile,
            gstin="29ABCDE1234F1Z5",
            address="MG Road, Bengaluru, Karnataka",
            password_hash=hash_password("demo1234"),
        )
        db.add(owner)
        db.commit()
        db.refresh(owner)
        seed_owner_inventory(db, owner.id, btype)

    seed_demo_invoices(db, owner.id, btype)
    seed_demo_shop_extras(db, owner.id)

    return {"status": "success", "owner": _owner_dict(owner)}


@app.post("/api/auth/verify-pin")
def verify_role_pin(payload: PinVerifyRequest, db: Session = Depends(get_db)):
    owner = db.query(Owner).filter(Owner.id == payload.owner_id).first()
    if not owner:
        raise HTTPException(status_code=404, detail="Shop not found.")
    expected = owner.owner_pin if payload.target_role == "owner" else owner.cashier_pin
    if payload.pin.strip() != (expected or "0000"):
        raise HTTPException(status_code=401, detail="Incorrect PIN.")
    return {"status": "verified", "role": payload.target_role}


@app.post("/api/owners/{owner_id}/settings")
def update_owner_settings(
    owner_id: int,
    payload: ShopSettingsUpdate,
    db: Session = Depends(get_db),
    _: None = Depends(require_owner_role),
):
    owner = db.query(Owner).filter(Owner.id == owner_id).first()
    if not owner:
        raise HTTPException(status_code=404, detail="Shop not found.")
    if payload.business_name is not None and payload.business_name.strip():
        owner.business_name = payload.business_name.strip()
    if payload.gstin is not None:
        owner.gstin = payload.gstin.strip().upper()
    if payload.address is not None:
        owner.address = payload.address.strip()
    if payload.cashier_pin and len(payload.cashier_pin.strip()) >= 4:
        owner.cashier_pin = payload.cashier_pin.strip()
    if payload.owner_pin and len(payload.owner_pin.strip()) >= 4:
        owner.owner_pin = payload.owner_pin.strip()
    db.commit()
    return {"status": "updated", "owner": _owner_dict(owner)}


# ==============================================================================
# 7. INVENTORY, EXPIRY, PYTORCH LSTM FORECASTING & GST POS ENDPOINTS
# ==============================================================================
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


@app.get("/api/dashboard/{owner_id}")
def get_dashboard(owner_id: int, db: Session = Depends(get_db)):
    owner = db.query(Owner).filter(Owner.id == owner_id).first()
    if not owner:
        raise HTTPException(status_code=404, detail="Shop owner not found.")

    products = db.query(Product).filter(Product.owner_id == owner_id).all()
    invoices = (
        db.query(Invoice)
        .filter(Invoice.owner_id == owner_id)
        .order_by(Invoice.created_at.desc())
        .all()
    )

    enriched_products = []
    stockout_warnings = 0
    expiring_soon_count = 0
    total_inventory_value = 0.0

    for p in products:
        history = [float(x) for x in (p.sales_history or "").split(",") if x.strip()]

        forecast = lstm_forecaster.predict_item_demand(
            product_id=p.id,
            history=history[-14:],
            current_stock=p.stock_qty,
        )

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
        "owner": _owner_dict(owner),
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


@app.post("/api/products")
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


@app.delete("/api/products/{product_id}")
def delete_product(product_id: int, db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")
    db.delete(product)
    db.commit()
    return {"status": "deleted"}


@app.post("/api/products/{product_id}/restock")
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


@app.post("/api/invoices")
def create_invoice(payload: InvoiceCreate, db: Session = Depends(get_db)):
    if not payload.items:
        raise HTTPException(status_code=400, detail="Add at least one item to generate a GST bill.")

    subtotal = 0.0
    total_gst = 0.0
    cost_total = 0.0
    summary_parts = []
    items_detail = []

    for item in payload.items:
        product = db.query(Product).filter(Product.id == item.product_id).first()
        if not product:
            raise HTTPException(status_code=404, detail=f"Product ID {item.product_id} not found.")
        if product.stock_qty < item.qty:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient stock for {product.name} (Available: {product.stock_qty}).",
            )

        line_base = round(product.price * item.qty, 2)
        line_gst = round(line_base * (product.gst_rate / 100.0), 2)
        unit_cost = product.cost_price if product.cost_price > 0 else round(product.price * 0.82, 2)
        subtotal += line_base
        total_gst += line_gst
        cost_total += round(unit_cost * item.qty, 2)

        product.stock_qty -= item.qty
        hist = [float(x) for x in (product.sales_history or "").split(",") if x.strip()]
        hist.append(float(item.qty))
        product.sales_history = ",".join(str(round(x, 1)) for x in hist[-7:])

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

    # Record Udhaar / Khata credit automatically if payment mode is Udhaar
    if payload.payment_mode.lower() in ("udhaar", "credit"):
        if not cust_id:
            existing_c = (
                db.query(Customer)
                .filter(Customer.owner_id == payload.owner_id, Customer.name.ilike(cust_name))
                .first()
            )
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


@app.get("/api/invoices/{invoice_id}/pdf")
def download_invoice_pdf(invoice_id: int, db: Session = Depends(get_db)):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    owner = db.query(Owner).filter(Owner.id == inv.owner_id).first()
    lines = [
        (f"Shop: {owner.business_name if owner else 'VyaparPlus Shop'}", True),
    ]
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
    pdf_bytes = build_text_pdf(
        f"GST Tax Invoice - {inv.invoice_no}",
        f"{owner.business_name if owner else 'VyaparPlus Pro'}",
        lines,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{inv.invoice_no}.pdf"'},
    )


# ==============================================================================
# 8. UDHAAR / KHATA (CUSTOMER CREDIT LEDGER)
# ==============================================================================
@app.get("/api/khata/{owner_id}")
def get_khata(owner_id: int, db: Session = Depends(get_db)):
    customers = db.query(Customer).filter(Customer.owner_id == owner_id).order_by(Customer.name.asc()).all()
    txs = db.query(KhataTransaction).filter(KhataTransaction.owner_id == owner_id).order_by(KhataTransaction.created_at.desc()).all()

    bal_map = {}
    for t in txs:
        bal_map.setdefault(t.customer_id, 0.0)
        bal_map[t.customer_id] += t.amount if t.tx_type == "credit" else -t.amount

    cust_list = [
        {
            "id": c.id,
            "name": c.name,
            "mobile": c.mobile,
            "notes": c.notes,
            "balance": round(bal_map.get(c.id, 0.0), 2),
        }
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


@app.post("/api/khata/customers")
def add_khata_customer(payload: CustomerCreate, db: Session = Depends(get_db)):
    c = Customer(
        owner_id=payload.owner_id,
        name=payload.name.strip(),
        mobile=payload.mobile.strip(),
        notes=payload.notes.strip(),
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return {"status": "created", "customer": {"id": c.id, "name": c.name, "mobile": c.mobile, "balance": 0.0}}


@app.post("/api/khata/transactions")
def add_khata_transaction(payload: KhataTxCreate, db: Session = Depends(get_db)):
    if payload.tx_type not in ("credit", "payment"):
        raise HTTPException(status_code=400, detail="Transaction type must be credit or payment.")
    cust = db.query(Customer).filter(Customer.id == payload.customer_id, Customer.owner_id == payload.owner_id).first()
    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found.")
    tx = KhataTransaction(
        owner_id=payload.owner_id,
        customer_id=payload.customer_id,
        tx_type=payload.tx_type,
        amount=round(payload.amount, 2),
        note=payload.note.strip(),
    )
    db.add(tx)
    db.commit()
    return {"status": "recorded"}


@app.delete("/api/khata/customers/{customer_id}")
def delete_khata_customer(customer_id: int, db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    cust = db.query(Customer).filter(Customer.id == customer_id).first()
    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found.")
    db.query(KhataTransaction).filter(KhataTransaction.customer_id == customer_id).delete()
    db.delete(cust)
    db.commit()
    return {"status": "deleted"}


# ==============================================================================
# 9. SUPPLIERS & PURCHASE ENTRIES
# ==============================================================================
@app.get("/api/suppliers/{owner_id}")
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
            {
                "id": s.id,
                "name": s.name,
                "mobile": s.mobile,
                "gstin": s.gstin,
                "category": s.category,
                "notes": s.notes,
                "payable_balance": round(payable_by_sup.get(s.id, 0.0), 2),
            }
            for s in suppliers
        ],
        "purchases": [
            {
                "id": p.id,
                "supplier_id": p.supplier_id,
                "supplier_name": p.supplier_name,
                "bill_no": p.bill_no,
                "total_amount": p.total_amount,
                "paid_amount": p.paid_amount,
                "balance": round(max(0.0, p.total_amount - p.paid_amount), 2),
                "items_summary": p.items_summary,
                "created_at": p.created_at.strftime("%d %b %Y"),
            }
            for p in purchases
        ],
    }


@app.post("/api/suppliers")
def add_supplier(payload: SupplierCreate, db: Session = Depends(get_db)):
    sup = Supplier(
        owner_id=payload.owner_id,
        name=payload.name.strip(),
        mobile=payload.mobile.strip(),
        gstin=payload.gstin.strip().upper(),
        category=payload.category.strip() or "Wholesale",
        notes=payload.notes.strip(),
    )
    db.add(sup)
    db.commit()
    db.refresh(sup)
    return {"status": "created", "supplier": {"id": sup.id, "name": sup.name}}


@app.post("/api/purchases")
def add_purchase(payload: PurchaseCreate, db: Session = Depends(get_db)):
    sname = payload.supplier_name.strip() or "Direct Purchase"
    if payload.supplier_id:
        sup = db.query(Supplier).filter(Supplier.id == payload.supplier_id, Supplier.owner_id == payload.owner_id).first()
        if sup:
            sname = sup.name
    entry = PurchaseEntry(
        owner_id=payload.owner_id,
        supplier_id=payload.supplier_id,
        supplier_name=sname,
        bill_no=payload.bill_no.strip() or f"PUR-{random.randint(100,999)}",
        total_amount=round(payload.total_amount, 2),
        paid_amount=round(min(payload.total_amount, max(0.0, payload.paid_amount)), 2),
        items_summary=payload.items_summary.strip(),
    )
    db.add(entry)
    db.commit()
    return {"status": "created", "id": entry.id}


@app.post("/api/purchases/{purchase_id}/pay")
def pay_purchase(purchase_id: int, payload: PurchasePayRequest, db: Session = Depends(get_db)):
    entry = db.query(PurchaseEntry).filter(PurchaseEntry.id == purchase_id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Purchase entry not found.")
    entry.paid_amount = round(min(entry.total_amount, entry.paid_amount + payload.amount), 2)
    db.commit()
    return {"status": "paid", "paid_amount": entry.paid_amount, "balance": round(entry.total_amount - entry.paid_amount, 2)}


# ==============================================================================
# 10. EXPENSES & PROFIT VIEW
# ==============================================================================
@app.get("/api/expenses/{owner_id}")
def get_expenses_and_profit(
    owner_id: int,
    period: str = "monthly",
    db: Session = Depends(get_db),
    _: None = Depends(require_owner_role),
):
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
    filtered_expenses = [
        e for e in all_expenses
        if (e.expense_date or e.created_at.date().isoformat()) >= cutoff_date_str
    ]

    revenue = round(sum(inv.grand_total for inv in invoices), 2)
    cogs = round(sum((inv.cost_total if inv.cost_total > 0 else inv.subtotal * 0.82) for inv in invoices), 2)
    total_expenses = round(sum(e.amount for e in filtered_expenses), 2)
    net_profit = round(revenue - cogs - total_expenses, 2)

    return {
        "period": period,
        "summary": {
            "revenue": revenue,
            "cogs": cogs,
            "gross_profit": round(revenue - cogs, 2),
            "expenses": total_expenses,
            "net_profit": net_profit,
        },
        "expenses": [
            {
                "id": e.id,
                "title": e.title,
                "category": e.category,
                "amount": e.amount,
                "payment_mode": e.payment_mode,
                "expense_date": e.expense_date or e.created_at.date().isoformat(),
                "notes": e.notes,
            }
            for e in filtered_expenses
        ],
    }


@app.post("/api/expenses")
def add_expense(payload: ExpenseCreate, db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    exp = Expense(
        owner_id=payload.owner_id,
        title=payload.title.strip(),
        category=payload.category.strip() or "General",
        amount=round(payload.amount, 2),
        payment_mode=payload.payment_mode,
        expense_date=payload.expense_date.strip() or date.today().isoformat(),
        notes=payload.notes.strip(),
    )
    db.add(exp)
    db.commit()
    return {"status": "created", "id": exp.id}


@app.delete("/api/expenses/{expense_id}")
def delete_expense(expense_id: int, db: Session = Depends(get_db), _: None = Depends(require_owner_role)):
    exp = db.query(Expense).filter(Expense.id == expense_id).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Expense not found.")
    db.delete(exp)
    db.commit()
    return {"status": "deleted"}


# ==============================================================================
# 11. REPORTS (DAILY CLOSING, TOP/SLOW ITEMS, GSTR-1 SUMMARY & EXPORTS)
# ==============================================================================
def _build_gst_summary(invoices: list[Invoice]) -> list[dict]:
    buckets = {}
    for inv in invoices:
        items = json.loads(inv.items_json or "[]")
        if not items:
            key = ("9999", 5.0)
            b = buckets.setdefault(key, {"hsn_code": "9999", "gst_rate": 5.0, "taxable": 0.0, "cgst": 0.0, "sgst": 0.0})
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

    rows = []
    for b in buckets.values():
        rows.append({
            "hsn_code": b["hsn_code"],
            "gst_rate": b["gst_rate"],
            "taxable_value": round(b["taxable"], 2),
            "cgst": round(b["cgst"], 2),
            "sgst": round(b["sgst"], 2),
            "total_tax": round(b["cgst"] + b["sgst"], 2),
            "invoice_value": round(b["taxable"] + b["cgst"] + b["sgst"], 2),
        })
    return sorted(rows, key=lambda r: r["gst_rate"])


@app.get("/api/reports/{owner_id}")
def get_reports(
    owner_id: int,
    report_date: Optional[str] = None,
    db: Session = Depends(get_db),
    _: None = Depends(require_owner_role),
):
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

    day_sales = round(sum(inv.grand_total for inv in day_invoices), 2)
    day_exp_total = round(sum(e.amount for e in day_expenses), 2)

    # Top-selling and slow-moving items across recorded invoices + sales_history
    sold_qty = {p.name: 0 for p in products}
    sold_rev = {p.name: 0.0 for p in products}
    for inv in invoices:
        for it in json.loads(inv.items_json or "[]"):
            nm = it.get("name", "")
            if nm in sold_qty:
                sold_qty[nm] += int(it.get("qty", 0))
                sold_rev[nm] += float(it.get("taxable", 0.0))

    ranked = sorted(
        [
            {
                "name": p.name,
                "category": p.category,
                "units_sold": sold_qty.get(p.name, 0),
                "revenue": round(sold_rev.get(p.name, 0.0), 2),
                "stock_qty": p.stock_qty,
            }
            for p in products
        ],
        key=lambda x: (x["units_sold"], x["revenue"]),
        reverse=True,
    )

    return {
        "date": target_date,
        "daily_closing": {
            "bill_count": len(day_invoices),
            "total_sales": day_sales,
            "cash_sales": round(mode_totals["Cash"], 2),
            "upi_sales": round(mode_totals["UPI"], 2),
            "card_sales": round(mode_totals["Card"], 2),
            "udhaar_sales": round(mode_totals["Udhaar"], 2),
            "expenses_today": day_exp_total,
            "net_cash_in_drawer": round(mode_totals["Cash"] - sum(e.amount for e in day_expenses if e.payment_mode == "Cash"), 2),
        },
        "top_selling": ranked[:5],
        "slow_moving": list(reversed(ranked))[:5],
        "gstr1_summary": _build_gst_summary(invoices),
    }


@app.get("/api/reports/{owner_id}/gst-csv")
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

    csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="vyaparplus-gstr1-summary.csv"'},
    )


@app.get("/api/reports/{owner_id}/gst-pdf")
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
        lines.append((
            f"{str(r['hsn_code'])[:9].ljust(9)} {str(r['gst_rate']).rjust(4)}% {r['taxable_value']:10.2f} {r['cgst']:10.2f} {r['sgst']:10.2f} {r['invoice_value']:10.2f}",
            False,
        ))
    pdf_bytes = build_text_pdf("GSTR-1 Style GST Summary Report", owner.business_name if owner else "VyaparPlus Pro", lines)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="vyaparplus-gstr1-summary.pdf"'},
    )


# ==============================================================================
# 12. VOICE COMMAND PARSER (English + Hindi + Hinglish + Fuzzy Match)
# ==============================================================================
@app.post("/api/voice/parse")
def parse_voice_command(payload: VoiceParseRequest, db: Session = Depends(get_db)):
    products = db.query(Product).filter(Product.owner_id == payload.owner_id).all()
    if not products:
        raise HTTPException(status_code=404, detail="No products found in this shop.")

    catalog_json = json.dumps([
        {
            "product_id": p.id,
            "name": p.name,
            "unit": p.unit,
            "price": p.price,
            "gst_rate": p.gst_rate,
            "stock_qty": p.stock_qty,
        }
        for p in products
    ])

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    prod_map = {p.id: p for p in products}

    if api_key:
        system_prompt = (
            "You are an Indian retail POS & inventory voice parser. Commands may be in English, Hindi, or Hinglish "
            "(e.g., 'Ramesh ko 2 packet atta aur 1 tata salt ka bill banao udhaar pe', '10 surf excel stock mein add karo'). "
            "Given a spoken command and the shop's product catalog, return ONLY valid JSON with this exact schema:\n"
            '{"action": "create_bill" or "restock", "customer_name": "Walk-in Customer", "payment_mode": "UPI" or "Cash" or "Card" or "Udhaar", '
            '"items": [{"product_id": int or null, "spoken_name": str, "name": str, "qty": int}]}\n'
            "Rules:\n"
            "- If the user says restock, add stock, purchase, stock mein daalo, or received inventory, set action='restock'.\n"
            "- Otherwise (bill, sell, order, invoice, bill banao, customer bought), set action='create_bill'.\n"
            "- If user says udhaar/khata/credit, set payment_mode='Udhaar'.\n"
            "- Match spoken item names to the closest product_id in the catalog. Convert Hindi number words (ek=1, do=2, teen=3, char=4, paanch=5, das=10) to integers. Default qty=1 if omitted.\n"
            f"Catalog:\n{catalog_json}"
        )

        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "openai/gpt-oss-120b",
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": payload.transcript},
                    ],
                    "response_format": {"type": "json_object"},
                    "temperature": 0.1,
                    "max_tokens": 500,
                },
                timeout=15,
            )
            if resp.status_code == 200:
                parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
                clean_items = []
                for item in parsed.get("items", []):
                    spoken = item.get("spoken_name") or item.get("name") or ""
                    pid = item.get("product_id")
                    fuzzy = match_item_to_catalog(spoken, products)
                    p = prod_map.get(int(pid)) if pid and str(pid).isdigit() and int(pid) in prod_map else fuzzy["product"]
                    if not p and fuzzy["candidates"]:
                        p = prod_map.get(fuzzy["candidates"][0]["product_id"])
                    if p:
                        qty = max(1, int(item.get("qty", 1)))
                        conf = fuzzy["confidence"] if spoken else 90.0
                        clean_items.append({
                            "product_id": p.id,
                            "name": p.name,
                            "spoken_name": spoken,
                            "unit": p.unit,
                            "qty": qty,
                            "price": p.price,
                            "gst_rate": p.gst_rate,
                            "stock_qty": p.stock_qty,
                            "match_confidence": conf,
                            "needs_review": conf < 75.0,
                            "candidates": fuzzy["candidates"],
                        })
                if clean_items:
                    pm = parsed.get("payment_mode")
                    return {
                        "action": parsed.get("action", "create_bill"),
                        "customer_name": parsed.get("customer_name") or "Walk-in Customer",
                        "payment_mode": pm if pm in ["UPI", "Cash", "Card", "Udhaar"] else "UPI",
                        "items": clean_items,
                        "needs_review": any(it["needs_review"] for it in clean_items),
                    }
        except Exception as e:
            print("Groq Voice fallback:", e)

    # Local Hinglish/English fuzzy parser fallback
    fb = fallback_parse_voice_command(payload.transcript, products)
    if not fb["items"]:
        raise HTTPException(
            status_code=400,
            detail="Could not match any shop items in that voice command. Try mentioning the item name clearly.",
        )
    fb["needs_review"] = any(it["needs_review"] for it in fb["items"])
    return fb


# ==============================================================================
# 13. AI SUPPLIER BILL / INVOICE OCR SCANNER (Groq Vision OCR + Fuzzy Match)
# ==============================================================================
@app.post("/api/ocr/scan-invoice")
def scan_supplier_invoice(payload: OCRScanRequest, db: Session = Depends(get_db)):
    products = db.query(Product).filter(Product.owner_id == payload.owner_id).all()
    catalog_hint = "\n".join(f"- ID {p.id}: {p.name} (₹{p.price}, GST {p.gst_rate}%)" for p in products)

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY not configured on server.")

    prompt = (
        "Extract all purchased retail/grocery line items from this supplier invoice or handwritten stock list image. "
        "Match each line item to an existing catalog product_id if it matches, otherwise set product_id to null. "
        "Return ONLY valid JSON with this exact schema:\n"
        '{"items": [{"product_id": int or null, "name": str, "category": str, "unit": str, "price": float, "gst_rate": float, "hsn_code": str, "qty": int}]}\n'
        f"Existing Shop Catalog:\n{catalog_hint}"
    )

    try:
        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": "meta-llama/llama-4-scout-17b-16e-instruct",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": payload.image_base64}},
                        ],
                    }
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.1,
                "max_tokens": 800,
            },
            timeout=25,
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"Groq Vision OCR Error: {resp.text}")

        data = json.loads(resp.json()["choices"][0]["message"]["content"])
        extracted = data.get("items", [])
        if not extracted:
            raise HTTPException(status_code=400, detail="No readable product lines found in the uploaded bill image.")

        prod_map = {p.id: p for p in products}
        enriched = []
        for it in extracted:
            fuzzy = match_item_to_catalog(it.get("name", ""), products)
            pid = it.get("product_id")
            if pid and str(pid).isdigit() and int(pid) in prod_map:
                matched_id = int(pid)
                conf = max(fuzzy["confidence"], 80.0)
                needs_rev = conf < 75.0
            elif fuzzy["product"]:
                matched_id = fuzzy["product"].id
                conf = fuzzy["confidence"]
                needs_rev = fuzzy["needs_review"]
            else:
                matched_id = None
                conf = fuzzy["confidence"]
                needs_rev = True

            enriched.append({
                **it,
                "product_id": matched_id,
                "match_confidence": conf,
                "needs_review": needs_rev,
                "candidates": fuzzy["candidates"],
            })

        return {"status": "scanned", "items": enriched}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"OCR scan error: {str(e)}")


@app.post("/api/ocr/apply-inventory")
def apply_scanned_inventory(payload: OCRApplyRequest, db: Session = Depends(get_db)):
    updated_count = 0
    created_count = 0
    total_bill = 0.0
    summary_parts = []

    for item in payload.items:
        qty = max(1, item.qty)
        total_bill += max(0.0, item.price) * qty
        summary_parts.append(f"{item.name.strip()} × {qty}")

        existing = None
        if item.product_id:
            existing = db.query(Product).filter(
                Product.id == item.product_id, Product.owner_id == payload.owner_id
            ).first()

        if not existing:
            existing = db.query(Product).filter(
                Product.owner_id == payload.owner_id,
                Product.name.ilike(f"%{item.name.strip()}%")
            ).first()

        if existing:
            existing.stock_qty += qty
            if item.price > 0:
                existing.price = item.price
            if item.cost_price > 0:
                existing.cost_price = item.cost_price
            if item.batch_no:
                existing.batch_no = item.batch_no
            if item.expiry_date:
                existing.expiry_date = item.expiry_date
            updated_count += 1
        else:
            db.add(Product(
                owner_id=payload.owner_id,
                name=item.name.strip(),
                category=item.category.strip() or "Scanned Stock",
                unit=item.unit.strip() or "Unit",
                price=max(1.0, item.price),
                cost_price=item.cost_price if item.cost_price > 0 else round(max(1.0, item.price) * 0.82, 2),
                gst_rate=item.gst_rate if item.gst_rate in [0, 5, 12, 18] else 5.0,
                hsn_code=item.hsn_code.strip(),
                batch_no=item.batch_no.strip(),
                expiry_date=item.expiry_date.strip(),
                stock_qty=qty,
                reorder_level=10,
                sales_history="",
            ))
            created_count += 1

    # Optionally link purchase entry to supplier
    if payload.supplier_id or payload.bill_no:
        sup_name = "Supplier Purchase"
        if payload.supplier_id:
            sup = db.query(Supplier).filter(Supplier.id == payload.supplier_id, Supplier.owner_id == payload.owner_id).first()
            if sup:
                sup_name = sup.name
        paid = payload.paid_amount if payload.paid_amount is not None else total_bill
        db.add(PurchaseEntry(
            owner_id=payload.owner_id,
            supplier_id=payload.supplier_id,
            supplier_name=sup_name,
            bill_no=payload.bill_no.strip() or f"OCR-{random.randint(100,999)}",
            total_amount=round(total_bill, 2),
            paid_amount=round(min(total_bill, max(0.0, paid)), 2),
            items_summary=", ".join(summary_parts[:8]),
        ))

    db.commit()
    return {
        "status": "applied",
        "updated_count": updated_count,
        "created_count": created_count,
    }


# ==============================================================================
# 14. HYBRID LLM + PYTORCH LSTM COPILOT ENDPOINT (Multilingual + Actionable)
# ==============================================================================
LANG_NAME_MAP = {
    "en": "English",
    "hi": "Hindi (Devanagari script or clear Hinglish)",
    "kn": "Kannada",
    "ta": "Tamil",
    "te": "Telugu",
    "mr": "Marathi",
}


def _best_supplier_for_product(product: dict, suppliers: list[Supplier]) -> Optional[Supplier]:
    if not suppliers:
        return None
    cat = (product.get("category") or "").lower()
    for s in suppliers:
        if any(tok in (s.category or "").lower() for tok in cat.split() if len(tok) > 2):
            return s
    return suppliers[0]


@app.post("/api/ai/chat")
def ask_shop_llm(payload: AIChatRequest, db: Session = Depends(get_db)):
    dash = get_dashboard(payload.owner_id, db)
    owner = dash["owner"]
    kpis = dash["kpis"]
    products = dash["products"]
    suppliers = db.query(Supplier).filter(Supplier.owner_id == payload.owner_id).all()

    lang_code = (payload.language or "en").lower()
    lang_name = LANG_NAME_MAP.get(lang_code, "English")

    item_lines = "\n".join(
        f"- {p['name']} ({p['category']}): Stock={p['stock_qty']} {p['unit']}, Price=₹{p['price']}, "
        f"Tomorrow Demand={p['predicted_tomorrow']} {p['unit']} (Confidence: {p['confidence_label']} {p['confidence_pct']}% via {p['forecast_method']}), "
        f"Runs out in ~{p['days_until_stockout']}d, Suggested Reorder=+{p['recommended_reorder']} {p['unit']}"
        for p in products
    )
    supplier_lines = "\n".join(
        f"- {s.name} (Category: {s.category}, Mobile: {s.mobile or 'N/A'})" for s in suppliers
    ) or "- No suppliers saved yet"

    shop_context = (
        f"Shop Name: {owner['business_name']} ({owner['business_type']})\n"
        f"Total Sales: ₹{kpis['total_revenue']} across {kpis['invoice_count']} bills | "
        f"Stock Value: ₹{kpis['inventory_value']} | Low Stock Alerts: {kpis['stockout_warnings']} | "
        f"Udhaar Receivable: ₹{kpis['khata_receivable']} | Supplier Payable: ₹{kpis['supplier_payable']}\n"
        f"Suppliers:\n{supplier_lines}\n"
        f"Live Inventory & Forecast:\n{item_lines}"
    )

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if api_key:
        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "openai/gpt-oss-120b",
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                f"You are VyaparPlus Pro Shop Assistant for Indian shopkeepers. Answer ONLY in {lang_name}. "
                                "Be practical and concrete: state exact items to reorder, how many units to order, and which supplier from the supplier list to call. "
                                "Use ₹ (INR) and clear bullet points based on the live shop data below.\n\n"
                                + shop_context
                            ),
                        },
                        {"role": "user", "content": payload.message},
                    ],
                    "temperature": 0.4,
                    "max_tokens": 450,
                },
                timeout=15,
            )
            if resp.status_code == 200:
                reply = resp.json()["choices"][0]["message"]["content"].strip()
                return {"reply": reply, "engine": f"Groq Assistant ({lang_name})"}
        except Exception as e:
            print("Groq Exception:", e)

    low_items = [p for p in products if p["status"] != "Healthy"]
    action_lines = []
    for p in low_items:
        sup = _best_supplier_for_product(p, suppliers)
        sup_txt = f" — Supplier: {sup.name} ({sup.mobile})" if sup else ""
        qty_rec = max(5, p["recommended_reorder"])
        if lang_code == "hi":
            action_lines.append(
                f"• {p['name']}: केवल {p['stock_qty']} {p['unit']} बचा है (~{p['days_until_stockout']} दिन)। "
                f"+{qty_rec} {p['unit']} ऑर्डर करें{sup_txt}।"
            )
        else:
            action_lines.append(
                f"• {p['name']}: {p['stock_qty']} {p['unit']} left (~{p['days_until_stockout']} days). "
                f"Reorder +{qty_rec} {p['unit']}{sup_txt}."
            )

    if not action_lines:
        msg_ok = "• अभी सभी सामान का स्टॉक सही मात्रा में है।" if lang_code == "hi" else "• All items currently have healthy stock levels."
        action_lines.append(msg_ok)

    header = (
        f"{owner['business_name']} की रिपोर्ट (कुल बिक्री: ₹{kpis['total_revenue']}):"
        if lang_code == "hi"
        else f"Action plan for {owner['business_name']} (Sales: ₹{kpis['total_revenue']}):"
    )
    return {"reply": header + "\n\n" + "\n".join(action_lines), "engine": f"Local Shop Assistant ({lang_name})"}
