"""SQLAlchemy ORM models for VyaparPlus Pro."""

from datetime import datetime
from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey
from database import Base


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
    sales_history = Column(String, default="")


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
    attempts = Column(Integer, default=0)
    last_sent_at = Column(DateTime, nullable=True)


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
    tx_type = Column(String, nullable=False)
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
