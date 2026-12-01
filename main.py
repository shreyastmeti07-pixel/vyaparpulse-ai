import os
import random
import hashlib
from datetime import datetime, timedelta
from typing import List, Optional

import requests
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, ForeignKey
from sqlalchemy.orm import sessionmaker, declarative_base, Session

from lstm_engine import lstm_forecaster

# ==============================================================================
# 1. DATABASE CONFIGURATION (SQLite + SQLAlchemy ORM)
# ==============================================================================
DATABASE_URL = "sqlite:///./vyaparplus.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def hash_password(password: str) -> str:
    salt = "vyaparplus_2026_salt"
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100000).hexdigest()


# ==============================================================================
# 2. REAL SMS OTP GATEWAY DISPATCHER (2Factor.in AUTOGEN2 Pre-Approved DLT SMS)
# ==============================================================================
def dispatch_2factor_sms_otp(mobile: str) -> Optional[str]:
    tf_key = os.getenv("TWOFACTOR_API_KEY", "").strip()
    if not tf_key:
        return None

    try:
        # 1. Try 2Factor AUTOGEN2 (Direct Text SMS OTP)
        url = f"https://2factor.in/API/V1/{tf_key}/SMS/+91{mobile}/AUTOGEN2"
        resp = requests.get(url, timeout=8)
        data = resp.json()
        print("2Factor AUTOGEN2 Response:", resp.status_code, data)
        if resp.status_code == 200 and data.get("Status") == "Success" and data.get("OTP"):
            return str(data["OTP"]).strip()
    except Exception as e:
        print("2Factor SMS Error:", e)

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
    created_at = Column(DateTime, default=datetime.utcnow)


class Product(Base):
    __tablename__ = "products"
    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), index=True)
    name = Column(String, nullable=False)
    category = Column(String, default="General")
    unit = Column(String, default="Unit")
    price = Column(Float, nullable=False)
    gst_rate = Column(Float, default=5.0)
    stock_qty = Column(Integer, default=0)
    reorder_level = Column(Integer, default=10)
    sales_history = Column(String, default="5,6,7,6,8,9,8")


class Invoice(Base):
    __tablename__ = "invoices"
    id = Column(Integer, primary_key=True, index=True)
    invoice_no = Column(String, unique=True, index=True)
    owner_id = Column(Integer, ForeignKey("owners.id"), index=True)
    customer_name = Column(String, default="Walk-in Customer")
    customer_mobile = Column(String, default="")
    payment_mode = Column(String, default="UPI")
    subtotal = Column(Float, nullable=False)
    cgst = Column(Float, nullable=False)
    sgst = Column(Float, nullable=False)
    grand_total = Column(Float, nullable=False)
    items_summary = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class OTPVerification(Base):
    __tablename__ = "otp_verifications"
    id = Column(Integer, primary_key=True, index=True)
    mobile = Column(String, index=True, nullable=False)
    otp_code = Column(String, nullable=False)
    expires_at = Column(DateTime, nullable=False)


Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ==============================================================================
# 4. DOMAIN-SPECIFIC STARTER CATALOG SEEDER
# ==============================================================================
STARTER_CATALOGS = {
    "Hotel / Cafe": [
        {"name": "Filter Coffee Powder (1kg)", "category": "Beverages", "unit": "Pack", "price": 420.0, "gst_rate": 5.0, "stock_qty": 12, "reorder_level": 10, "sales_history": "6,7,8,7,9,11,10"},
        {"name": "Idli Rice (25kg Bag)", "category": "Staples", "unit": "Bag", "price": 1350.0, "gst_rate": 5.0, "stock_qty": 4, "reorder_level": 5, "sales_history": "2,2,3,2,3,4,3"},
        {"name": "Nandini Milk (1L)", "category": "Dairy", "unit": "Pouch", "price": 46.0, "gst_rate": 0.0, "stock_qty": 18, "reorder_level": 25, "sales_history": "22,24,25,23,28,32,30"},
        {"name": "Refined Sunflower Oil (5L)", "category": "Cooking Oil", "unit": "Jar", "price": 680.0, "gst_rate": 5.0, "stock_qty": 7, "reorder_level": 6, "sales_history": "2,3,2,3,4,4,3"},
        {"name": "Masala Dosa Batter (5kg)", "category": "Kitchen Prep", "unit": "Tub", "price": 240.0, "gst_rate": 5.0, "stock_qty": 5, "reorder_level": 8, "sales_history": "6,7,6,8,9,11,10"},
        {"name": "Eco Paper Plates (100 pcs)", "category": "Packaging", "unit": "Bundle", "price": 160.0, "gst_rate": 12.0, "stock_qty": 20, "reorder_level": 10, "sales_history": "4,5,4,6,5,7,6"},
    ],
    "Supermart": [
        {"name": "Aashirvaad Atta (5kg)", "category": "Grains & Flour", "unit": "Bag", "price": 245.0, "gst_rate": 5.0, "stock_qty": 8, "reorder_level": 15, "sales_history": "11,12,13,14,15,17,16"},
        {"name": "Sunpure Sunflower Oil (1L)", "category": "Edible Oils", "unit": "Pouch", "price": 132.0, "gst_rate": 5.0, "stock_qty": 28, "reorder_level": 20, "sales_history": "14,15,16,15,18,20,19"},
        {"name": "Tata Salt (1kg)", "category": "Essentials", "unit": "Pack", "price": 28.0, "gst_rate": 0.0, "stock_qty": 42, "reorder_level": 25, "sales_history": "20,22,21,23,25,26,25"},
        {"name": "Surf Excel Matic (2kg)", "category": "Home Care", "unit": "Pack", "price": 390.0, "gst_rate": 18.0, "stock_qty": 6, "reorder_level": 10, "sales_history": "5,6,7,6,8,9,8"},
        {"name": "Sona Masoori Rice (10kg)", "category": "Grains & Flour", "unit": "Bag", "price": 560.0, "gst_rate": 5.0, "stock_qty": 15, "reorder_level": 12, "sales_history": "8,9,10,9,11,12,12"},
        {"name": "Red Label Tea (500g)", "category": "Beverages", "unit": "Pack", "price": 265.0, "gst_rate": 5.0, "stock_qty": 19, "reorder_level": 15, "sales_history": "10,11,12,11,13,14,14"},
    ],
    "General Store": [
        {"name": "Parle-G Gold Biscuits (1kg)", "category": "Snacks", "unit": "Pack", "price": 110.0, "gst_rate": 18.0, "stock_qty": 14, "reorder_level": 15, "sales_history": "10,12,11,13,15,16,15"},
        {"name": "Colgate Strong Teeth (200g)", "category": "Personal Care", "unit": "Tube", "price": 115.0, "gst_rate": 18.0, "stock_qty": 9, "reorder_level": 12, "sales_history": "6,7,8,7,9,10,9"},
        {"name": "Toor Dal Premium (1kg)", "category": "Pulses", "unit": "Pack", "price": 168.0, "gst_rate": 5.0, "stock_qty": 22, "reorder_level": 15, "sales_history": "9,10,11,10,12,13,12"},
        {"name": "Amul Butter (500g)", "category": "Dairy", "unit": "Carton", "price": 275.0, "gst_rate": 12.0, "stock_qty": 5, "reorder_level": 8, "sales_history": "4,5,5,6,7,8,7"},
        {"name": "Maggi Masala Noodles (12-Pack)", "category": "Instant Food", "unit": "Pack", "price": 168.0, "gst_rate": 18.0, "stock_qty": 11, "reorder_level": 10, "sales_history": "7,8,9,8,10,11,10"},
        {"name": "Classmate Notebook (180 pgs)", "category": "Stationery", "unit": "Book", "price": 65.0, "gst_rate": 12.0, "stock_qty": 30, "reorder_level": 15, "sales_history": "6,8,7,9,11,10,9"},
    ],
}


def seed_owner_inventory(db: Session, owner_id: int, business_type: str):
    items = STARTER_CATALOGS.get(business_type, STARTER_CATALOGS["Supermart"])
    for item in items:
        db.add(Product(owner_id=owner_id, **item))
    db.commit()


# ==============================================================================
# 5. FASTAPI APP & PYDANTIC SCHEMAS
# ==============================================================================
app = FastAPI(title="VyaparPlus Pro — Digital Inventory, GST POS & PyTorch LSTM + Groq LLM")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class OTPRequest(BaseModel):
    mobile: str = Field(..., min_length=10, max_length=10)


class RegisterRequest(BaseModel):
    owner_name: str
    business_name: str
    business_type: str
    mobile: str = Field(..., min_length=10, max_length=10)
    password: str = Field(..., min_length=4)
    otp: str = Field(..., min_length=6, max_length=6)


class LoginRequest(BaseModel):
    mobile: str = Field(..., min_length=10, max_length=10)
    password: str


class DemoLoginRequest(BaseModel):
    business_type: str = "Supermart"


class ProductCreate(BaseModel):
    owner_id: int
    name: str
    category: str = "General"
    unit: str = "Unit"
    price: float
    gst_rate: float = 5.0
    stock_qty: int
    reorder_level: int = 10


class RestockRequest(BaseModel):
    add_qty: int = Field(..., gt=0)


class BillItemInput(BaseModel):
    product_id: int
    qty: int = Field(..., gt=0)


class InvoiceCreate(BaseModel):
    owner_id: int
    customer_name: str = "Walk-in Customer"
    customer_mobile: str = ""
    payment_mode: str = "UPI"
    items: List[BillItemInput]


class AIChatRequest(BaseModel):
    owner_id: int
    message: str


# ==============================================================================
# 6. AUTHENTICATION & 2FACTOR.IN SMS OTP ENDPOINTS
# ==============================================================================
@app.get("/")
def serve_frontend():
    return FileResponse("index.html")


@app.post("/api/auth/send-otp")
def send_otp(payload: OTPRequest, db: Session = Depends(get_db)):
    mobile = payload.mobile.strip()
    if not mobile.isdigit() or len(mobile) != 10:
        raise HTTPException(status_code=400, detail="Enter a valid 10-digit Indian mobile number.")

    existing = db.query(Owner).filter(Owner.mobile == mobile).first()
    if existing:
        raise HTTPException(status_code=400, detail="Mobile number already registered. Please sign in.")

    real_sms_otp = dispatch_2factor_sms_otp(mobile)
    otp_code = real_sms_otp if real_sms_otp else f"{random.randint(100000, 999999)}"
    expires_at = datetime.utcnow() + timedelta(minutes=5)

    db.query(OTPVerification).filter(OTPVerification.mobile == mobile).delete()
    db.add(OTPVerification(mobile=mobile, otp_code=otp_code, expires_at=expires_at))
    db.commit()

    if real_sms_otp:
        return {
            "status": "sent",
            "mode": "real_sms",
            "message": f"Real text SMS OTP sent to +91-{mobile} via 2Factor.in.",
        }
    return {
        "status": "sent",
        "mode": "demo_fallback",
        "demo_otp": otp_code,
        "message": f"SMS gateway fallback active. Use Demo OTP: {otp_code}",
    }
