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
# 2. REAL SMS OTP GATEWAY DISPATCHER (2Factor.in AUTOGEN3 SMS-Only)
# ==============================================================================
def dispatch_2factor_sms_otp(mobile: str) -> Optional[str]:
    tf_key = os.getenv("TWOFACTOR_API_KEY", "").strip()
    if not tf_key:
        return None

    try:
        # AUTOGEN3 enforces SMS-only delivery (disables Voice Call fallback)
        url = f"https://2factor.in/API/V1/{tf_key}/SMS/+91{mobile}/AUTOGEN3"
        resp = requests.get(url, timeout=8)
        data = resp.json()
        print("2Factor AUTOGEN3 Response:", resp.status_code, data)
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
    try:
        Base.metadata.create_all(bind=engine)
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
                "message": f"Real 6-digit SMS OTP sent to +91-{mobile} via 2Factor.in.",
            }
        return {
            "status": "sent",
            "mode": "demo_fallback",
            "demo_otp": otp_code,
            "message": f"SMS gateway fallback active. Use Demo OTP: {otp_code}",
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


@app.post("/api/auth/demo-login")
def demo_login(payload: DemoLoginRequest, db: Session = Depends(get_db)):
    Base.metadata.create_all(bind=engine)
    btype = payload.business_type if payload.business_type in STARTER_CATALOGS else "Supermart"
    demo_mobile_map = {
        "Hotel / Cafe": "9000000001",
        "Supermart": "9000000002",
        "General Store": "9000000003",
    }
    mobile = demo_mobile_map[btype]
    owner = db.query(Owner).filter(Owner.mobile == mobile).first()

    if not owner:
        owner = Owner(
            owner_name="Demo Shop Owner",
            business_name=f"VyaparPlus Demo {btype}",
            business_type=btype,
            mobile=mobile,
            password_hash=hash_password("demo1234"),
        )
        db.add(owner)
        db.commit()
        db.refresh(owner)
        seed_owner_inventory(db, owner.id, btype)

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
# 8. HYBRID LLM + PYTORCH LSTM COPILOT ENDPOINT (Groq GPT-OSS-120B)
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
