import os
import json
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
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100000).hex()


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
app = FastAPI(title="VyaparPlus Pro — Voice POS, OCR Scanner, PyTorch LSTM & Groq LLM")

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


class VoiceParseRequest(BaseModel):
    owner_id: int
    transcript: str


class OCRScanRequest(BaseModel):
    owner_id: int
    image_base64: str


class OCRScannedItem(BaseModel):
    product_id: Optional[int] = None
    name: str
    category: str = "Scanned Stock"
    unit: str = "Unit"
    price: float
    gst_rate: float = 5.0
    qty: int


class OCRApplyRequest(BaseModel):
    owner_id: int
    items: List[OCRScannedItem]


# ==============================================================================
# 6. AUTHENTICATION & 2FACTOR.IN REAL CALL/SMS OTP ENDPOINTS
# ==============================================================================
@app.get("/")
def serve_frontend():
    return FileResponse("index.html")


@app.post("/api/auth/send-otp")
def send_otp(payload: OTPRequest, db: Session = Depends(get_db)):
    try:
        Base.metadata.create_all(bind=engine)
        mobile = payload.mobile.strip()
        if not mobile.isdigit() or len(mobile) != 10:
            raise HTTPException(status_code=400, detail="Enter a valid 10-digit Indian mobile number.")

        existing = db.query(Owner).filter(Owner.mobile == mobile).first()
        if existing:
            raise HTTPException(status_code=400, detail="Mobile number already registered. Please sign in.")

        real_otp = dispatch_2factor_otp(mobile)
        if not real_otp:
            raise HTTPException(
                status_code=502,
                detail="2Factor.in OTP gateway could not dispatch the call/SMS. Check TWOFACTOR_API_KEY in Render.",
            )

        expires_at = datetime.utcnow() + timedelta(minutes=5)
        db.query(OTPVerification).filter(OTPVerification.mobile == mobile).delete()
        db.add(OTPVerification(mobile=mobile, otp_code=real_otp, expires_at=expires_at))
        db.commit()

        return {
            "status": "sent",
            "mode": "real_otp",
            "message": f"Real 6-digit OTP call/SMS dispatched to +91-{mobile} via 2Factor.in.",
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print("Send OTP Error:", repr(e))
        raise HTTPException(status_code=500, detail=f"OTP dispatch error: {str(e)}")


@app.post("/api/auth/register")
def register_owner(payload: RegisterRequest, db: Session = Depends(get_db)):
    try:
        Base.metadata.create_all(bind=engine)
        mobile = payload.mobile.strip()
        otp_record = (
            db.query(OTPVerification)
            .filter(OTPVerification.mobile == mobile, OTPVerification.otp_code == payload.otp.strip())
            .first()
        )
        if not otp_record or otp_record.expires_at < datetime.utcnow():
            raise HTTPException(status_code=400, detail="Invalid or expired 6-digit OTP.")

        if db.query(Owner).filter(Owner.mobile == mobile).first():
            raise HTTPException(status_code=400, detail="Account already exists for this mobile number.")

        owner = Owner(
            owner_name=payload.owner_name.strip(),
            business_name=payload.business_name.strip(),
            business_type=payload.business_type.strip(),
            mobile=mobile,
            password_hash=hash_password(payload.password),
        )
        db.add(owner)
        db.commit()
        db.refresh(owner)

        db.delete(otp_record)
        db.commit()

        seed_owner_inventory(db, owner.id, owner.business_type)

        return {
            "status": "success",
            "owner": {
                "id": owner.id,
                "owner_name": owner.owner_name,
                "business_name": owner.business_name,
                "business_type": owner.business_type,
                "mobile": owner.mobile,
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print("Register Error:", repr(e))
        raise HTTPException(status_code=500, detail=f"Registration error: {str(e)}")


@app.post("/api/auth/login")
def login_owner(payload: LoginRequest, db: Session = Depends(get_db)):
    owner = db.query(Owner).filter(Owner.mobile == payload.mobile.strip()).first()
    if not owner or owner.password_hash != hash_password(payload.password):
        raise HTTPException(status_code=401, detail="Invalid mobile number or password.")

    return {
        "status": "success",
        "owner": {
            "id": owner.id,
            "owner_name": owner.owner_name,
            "business_name": owner.business_name,
            "business_type": owner.business_type,
            "mobile": owner.mobile,
        },
    }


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
        summary_parts = []
        for j, prod in enumerate(picked):
            qty = 2 if j == 0 else 1
            line_base = round(prod.price * qty, 2)
            line_gst = round(line_base * (prod.gst_rate / 100.0), 2)
            subtotal += line_base
            total_gst += line_gst
            summary_parts.append(f"{prod.name} × {qty}")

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
            items_summary=", ".join(summary_parts),
            created_at=created_at,
        ))
    db.commit()


@app.post("/api/auth/demo-login")
def demo_login(payload: DemoLoginRequest, db: Session = Depends(get_db)):
    Base.metadata.create_all(bind=engine)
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
            password_hash=hash_password("demo1234"),
        )
        db.add(owner)
        db.commit()
        db.refresh(owner)
        seed_owner_inventory(db, owner.id, btype)

    seed_demo_invoices(db, owner.id, btype)

    return {
        "status": "success",
        "owner": {
            "id": owner.id,
            "owner_name": owner.owner_name,
            "business_name": owner.business_name,
            "business_type": owner.business_type,
            "mobile": owner.mobile,
        },
    }


# ==============================================================================
# 7. INVENTORY, PYTORCH LSTM FORECASTING & GST POS ENDPOINTS
# ==============================================================================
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
    total_inventory_value = 0.0

    for p in products:
        history = [float(x) for x in p.sales_history.split(",") if x.strip()]
        if len(history) < 7:
            history = ([5.0] * (7 - len(history))) + history

        forecast = lstm_forecaster.predict_item_demand(
            product_id=p.id,
            history=history[-7:],
            current_stock=p.stock_qty,
        )

        is_low = p.stock_qty <= p.reorder_level or forecast["days_until_stockout"] <= 2.0
        if is_low:
            stockout_warnings += 1

        total_inventory_value += round(p.price * p.stock_qty, 2)

        enriched_products.append({
            "id": p.id,
            "name": p.name,
            "category": p.category,
            "unit": p.unit,
            "price": p.price,
            "gst_rate": p.gst_rate,
            "stock_qty": p.stock_qty,
            "reorder_level": p.reorder_level,
            "sales_history": history[-7:],
            "predicted_tomorrow": forecast["predicted_tomorrow"],
            "days_until_stockout": forecast["days_until_stockout"],
            "recommended_reorder": forecast["recommended_reorder"],
            "confidence_pct": forecast["confidence_pct"],
            "status": "Critical / Low" if is_low else "Healthy",
        })

    total_revenue = round(sum(inv.grand_total for inv in invoices), 2)
    total_gst_collected = round(sum(inv.cgst + inv.sgst for inv in invoices), 2)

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
            "created_at": inv.created_at.strftime("%d %b %Y, %I:%M %p"),
        }
        for inv in invoices
    ]

    return {
        "owner": {
            "id": owner.id,
            "owner_name": owner.owner_name,
            "business_name": owner.business_name,
            "business_type": owner.business_type,
            "mobile": owner.mobile,
        },
        "kpis": {
            "total_revenue": total_revenue,
            "total_gst_collected": total_gst_collected,
            "invoice_count": len(invoices),
            "inventory_value": round(total_inventory_value, 2),
            "total_skus": len(products),
            "stockout_warnings": stockout_warnings,
        },
        "products": enriched_products,
        "invoices": invoice_list,
    }


@app.post("/api/products")
def add_product(payload: ProductCreate, db: Session = Depends(get_db)):
    product = Product(
        owner_id=payload.owner_id,
        name=payload.name.strip(),
        category=payload.category.strip() or "General",
        unit=payload.unit.strip() or "Unit",
        price=payload.price,
        gst_rate=payload.gst_rate,
        stock_qty=payload.stock_qty,
        reorder_level=payload.reorder_level,
        sales_history="4,5,6,5,7,6,7",
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return {"status": "created", "product_id": product.id}


@app.post("/api/products/{product_id}/restock")
def restock_product(product_id: int, payload: RestockRequest, db: Session = Depends(get_db)):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")
    product.stock_qty += payload.add_qty
    db.commit()
    return {"status": "restocked", "new_stock": product.stock_qty}


@app.post("/api/invoices")
def create_invoice(payload: InvoiceCreate, db: Session = Depends(get_db)):
    if not payload.items:
        raise HTTPException(status_code=400, detail="Add at least one item to generate a GST bill.")

    subtotal = 0.0
    total_gst = 0.0
    summary_parts = []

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
        subtotal += line_base
        total_gst += line_gst

        product.stock_qty -= item.qty
        hist = [float(x) for x in product.sales_history.split(",") if x.strip()]
        hist.append(float(item.qty))
        product.sales_history = ",".join(str(round(x, 1)) for x in hist[-7:])

        summary_parts.append(f"{product.name} × {item.qty}")

    cgst = round(total_gst / 2.0, 2)
    sgst = round(total_gst / 2.0, 2)
    grand_total = round(subtotal + cgst + sgst, 2)
    invoice_no = f"VP-{datetime.utcnow().strftime('%y%m%d')}-{random.randint(1000, 9999)}"

    invoice = Invoice(
        invoice_no=invoice_no,
        owner_id=payload.owner_id,
        customer_name=payload.customer_name.strip() or "Walk-in Customer",
        customer_mobile=payload.customer_mobile.strip(),
        payment_mode=payload.payment_mode,
        subtotal=round(subtotal, 2),
        cgst=cgst,
        sgst=sgst,
        grand_total=grand_total,
        items_summary=", ".join(summary_parts),
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)

    return {
        "status": "billed",
        "invoice": {
            "invoice_no": invoice.invoice_no,
            "customer_name": invoice.customer_name,
            "payment_mode": invoice.payment_mode,
            "subtotal": invoice.subtotal,
            "cgst": invoice.cgst,
            "sgst": invoice.sgst,
            "grand_total": invoice.grand_total,
            "items_summary": invoice.items_summary,
            "created_at": invoice.created_at.strftime("%d %b %Y, %I:%M %p"),
        },
    }


# ==============================================================================
# 8. VOICE COMMAND PARSER (Option 1: Voice POS Billing & Stock Restock)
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
    if not api_key:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY not configured on server.")

    system_prompt = (
        "You are an Indian retail POS & inventory voice parser. Given a spoken command and the shop's product catalog, "
        "return ONLY valid JSON with this exact schema:\n"
        '{"action": "create_bill" or "restock", "customer_name": "Walk-in Customer", "payment_mode": "UPI" or "Cash" or "Card", '
        '"items": [{"product_id": int, "name": str, "qty": int, "price": float, "gst_rate": float}]}\n'
        "Rules:\n"
        "- If the user says restock, add stock, purchase, or received inventory, set action='restock'.\n"
        "- Otherwise (bill, sell, order, invoice, customer bought), set action='create_bill'.\n"
        "- Match spoken item names to the closest product_id in the catalog. Default qty=1 if omitted.\n"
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
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"Groq Voice Parser Error: {resp.text}")

        parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
        prod_map = {p.id: p for p in products}
        clean_items = []
        for item in parsed.get("items", []):
            pid = int(item.get("product_id", 0))
            if pid in prod_map:
                p = prod_map[pid]
                qty = max(1, int(item.get("qty", 1)))
                clean_items.append({
                    "product_id": p.id,
                    "name": p.name,
                    "unit": p.unit,
                    "qty": qty,
                    "price": p.price,
                    "gst_rate": p.gst_rate,
                    "stock_qty": p.stock_qty,
                })

        if not clean_items:
            raise HTTPException(status_code=400, detail="Could not match any shop items in that voice command. Try mentioning the item name clearly.")

        return {
            "action": parsed.get("action", "create_bill"),
            "customer_name": parsed.get("customer_name") or "Walk-in Customer",
            "payment_mode": parsed.get("payment_mode") if parsed.get("payment_mode") in ["UPI", "Cash", "Card"] else "UPI",
            "items": clean_items,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Voice parse failed: {str(e)}")


# ==============================================================================
# 9. AI SUPPLIER BILL / INVOICE OCR SCANNER (Option 3: Groq Vision OCR)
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
        '{"items": [{"product_id": int or null, "name": str, "category": str, "unit": str, "price": float, "gst_rate": float, "qty": int}]}\n'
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

        return {"status": "scanned", "items": extracted}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"OCR scan error: {str(e)}")


@app.post("/api/ocr/apply-inventory")
def apply_scanned_inventory(payload: OCRApplyRequest, db: Session = Depends(get_db)):
    updated_count = 0
    created_count = 0

    for item in payload.items:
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
            existing.stock_qty += max(1, item.qty)
            if item.price > 0:
                existing.price = item.price
            updated_count += 1
        else:
            db.add(Product(
                owner_id=payload.owner_id,
                name=item.name.strip(),
                category=item.category.strip() or "Scanned Stock",
                unit=item.unit.strip() or "Unit",
                price=max(1.0, item.price),
                gst_rate=item.gst_rate if item.gst_rate in [0, 5, 12, 18] else 5.0,
                stock_qty=max(1, item.qty),
                reorder_level=10,
                sales_history="4,5,5,6,6,7,6",
            ))
            created_count += 1

    db.commit()
    return {
        "status": "applied",
        "updated_count": updated_count,
        "created_count": created_count,
    }


# ==============================================================================
# 10. HYBRID LLM + PYTORCH LSTM COPILOT ENDPOINT (Groq GPT-OSS-120B)
# ==============================================================================
@app.post("/api/ai/chat")
def ask_shop_llm(payload: AIChatRequest, db: Session = Depends(get_db)):
    dash = get_dashboard(payload.owner_id, db)
    owner = dash["owner"]
    kpis = dash["kpis"]
    products = dash["products"]

    item_lines = "\n".join(
        f"- {p['name']} ({p['category']}): Stock={p['stock_qty']} {p['unit']}, Price=₹{p['price']}, "
        f"GST={p['gst_rate']}%, LSTM Tomorrow Demand={p['predicted_tomorrow']} {p['unit']}, "
        f"Days Left={p['days_until_stockout']}d, Reorder Rec=+{p['recommended_reorder']} {p['unit']}"
        for p in products
    )

    shop_context = (
        f"Shop Name: {owner['business_name']} ({owner['business_type']})\n"
        f"Total Revenue: ₹{kpis['total_revenue']} across {kpis['invoice_count']} GST bills | "
        f"Inventory Value: ₹{kpis['inventory_value']} | Low Stock Alerts: {kpis['stockout_warnings']}\n"
        f"Live Inventory & PyTorch LSTM Forecast Matrix:\n{item_lines}"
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
                                "You are VyaparPlus Pro AI Copilot, a smart retail assistant for Indian shop owners and workers. "
                                "Answer the user's specific question directly in clear bullet points using ₹ (INR) and the live shop data below.\n\n"
                                + shop_context
                            ),
                        },
                        {"role": "user", "content": payload.message},
                    ],
                    "temperature": 0.4,
                    "max_tokens": 400,
                },
                timeout=15,
            )
            if resp.status_code == 200:
                reply = resp.json()["choices"][0]["message"]["content"].strip()
                return {"reply": reply, "engine": "Groq GPT-OSS-120B LLM + PyTorch LSTM"}
            else:
                print("Groq API Error:", resp.status_code, resp.text)
        except Exception as e:
            print("Groq Exception:", e)

    low_items = [p for p in products if p["status"] != "Healthy"]
    low_summary = (
        "\n".join(
            f"• **{p['name']}**: Only {p['stock_qty']} {p['unit']} left (~{p['days_until_stockout']}d). "
            f"PyTorch LSTM predicts {p['predicted_tomorrow']} {p['unit']} tomorrow — reorder +{p['recommended_reorder']} {p['unit']}."
            for p in low_items
        )
        if low_items
        else "• All items currently have healthy stock levels."
    )
    fallback_reply = (
        f"Here is your live status for **{owner['business_name']}** (Revenue: ₹{kpis['total_revenue']}):\n\n"
        f"{low_summary}"
    )
    return {"reply": fallback_reply, "engine": "VyaparPlus Local AI Fallback"}
