"""Pydantic request validation schemas and shared helpers."""

from datetime import date
from typing import List, Optional
from pydantic import BaseModel, Field, field_validator
from security import sanitize_text, is_valid_gstin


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
    tx_type: str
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
