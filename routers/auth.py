"""Authentication, 2Factor OTP, demo login, PIN verification, and shop settings routes."""

import os
import logging
from datetime import datetime, timedelta
from typing import Optional

import requests
from fastapi import APIRouter, HTTPException, Depends, Header
from sqlalchemy.orm import Session

from database import get_db
from models import Owner, OTPVerification
from schemas import OTPRequest, RegisterRequest, LoginRequest, DemoLoginRequest, PinVerifyRequest, ShopSettingsUpdate
from security import hash_password, verify_password, sanitize_text, otp_send_limiter, otp_verify_limiter, login_limiter
from seeder import STARTER_CATALOGS, seed_owner_inventory, seed_demo_invoices, seed_demo_shop_extras

logger = logging.getLogger("vyaparplus.auth")
router = APIRouter()


def require_owner_role(x_shop_role: Optional[str] = Header(default="owner")):
    if (x_shop_role or "owner").lower() == "cashier":
        raise HTTPException(status_code=403, detail="Owner permission required for this action.")


def owner_dict(owner: Owner) -> dict:
    return {
        "id": owner.id,
        "owner_name": owner.owner_name,
        "business_name": owner.business_name,
        "business_type": owner.business_type,
        "mobile": owner.mobile,
        "gstin": owner.gstin or "",
        "address": owner.address or "",
    }


def dispatch_2factor_otp(mobile: str) -> Optional[str]:
    tf_key = os.getenv("TWOFACTOR_API_KEY", "").strip()
    if not tf_key:
        return None
    try:
        url = f"https://2factor.in/API/V1/{tf_key}/SMS/+91{mobile}/AUTOGEN2"
        resp = requests.get(url, timeout=10)
        data = resp.json()
        if resp.status_code == 200 and data.get("Status") == "Success" and data.get("OTP"):
            return str(data["OTP"]).strip()
    except Exception:
        logger.exception("2Factor OTP error")
    return None


@router.post("/api/auth/send-otp")
def send_otp(payload: OTPRequest, db: Session = Depends(get_db)):
    try:
        mobile = payload.mobile.strip()
        allowed, retry_sec = otp_send_limiter.check_allowed(mobile)
        if not allowed:
            raise HTTPException(status_code=429, detail=f"Too many OTP requests. Please try again in {max(1, retry_sec // 60)} minute(s).")

        if db.query(Owner).filter(Owner.mobile == mobile).first():
            raise HTTPException(status_code=400, detail="Mobile number already registered. Please sign in.")

        real_otp = dispatch_2factor_otp(mobile)
        if not real_otp:
            raise HTTPException(status_code=502, detail="OTP service could not send the verification code right now. Please try again shortly.")

        otp_send_limiter.record_attempt(mobile)
        expires_at = datetime.utcnow() + timedelta(minutes=5)
        db.query(OTPVerification).filter(OTPVerification.mobile == mobile).delete()
        db.add(OTPVerification(mobile=mobile, otp_code=real_otp, expires_at=expires_at, last_sent_at=datetime.utcnow()))
        db.commit()
        return {"status": "sent", "mode": "real_otp", "message": f"6-digit OTP call/SMS sent to +91-{mobile}."}
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        logger.exception("OTP send error")
        raise HTTPException(status_code=500, detail="Could not send OTP right now. Please try again.")


@router.post("/api/auth/register")
def register_owner(payload: RegisterRequest, db: Session = Depends(get_db)):
    try:
        mobile = payload.mobile.strip()
        allowed, retry_sec = otp_verify_limiter.check_allowed(mobile)
        if not allowed:
            raise HTTPException(status_code=429, detail=f"Too many wrong OTP attempts. Locked for {max(1, retry_sec // 60)} minute(s).")

        otp_record = db.query(OTPVerification).filter(OTPVerification.mobile == mobile, OTPVerification.otp_code == payload.otp.strip()).first()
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
        return {"status": "success", "owner": owner_dict(owner)}
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        logger.exception("Registration error")
        raise HTTPException(status_code=500, detail="Registration failed. Please try again.")


@router.post("/api/auth/login")
def login_owner(payload: LoginRequest, db: Session = Depends(get_db)):
    mobile = sanitize_text(payload.mobile, 10)
    allowed, retry_sec = login_limiter.check_allowed(mobile)
    if not allowed:
        raise HTTPException(status_code=429, detail=f"Too many failed sign-in attempts. Please wait {max(1, retry_sec // 60)} minute(s).")

    owner = db.query(Owner).filter(Owner.mobile == mobile).first()
    if not owner or not verify_password(payload.password, owner.password_hash):
        login_limiter.record_attempt(mobile)
        raise HTTPException(status_code=401, detail="Invalid mobile number or password.")

    login_limiter.reset(mobile)
    if not owner.password_hash.startswith(("$2a$", "$2b$", "$2y$")):
        owner.password_hash = hash_password(payload.password)
        db.commit()

    return {"status": "success", "owner": owner_dict(owner)}


@router.post("/api/auth/demo-login")
def demo_login(payload: DemoLoginRequest, db: Session = Depends(get_db)):
    btype = payload.business_type if payload.business_type in STARTER_CATALOGS else "Supermart"
    demo_mobile_map = {"Hotel / Cafe": "9000000001", "Supermart": "9000000002", "General Store": "9000000003"}
    demo_names_map = {"Hotel / Cafe": "Udupi Sagar Cafe (Demo)", "Supermart": "Annapurna Supermart (Demo)", "General Store": "Lakshmi Kirana Store (Demo)"}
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

    seed_demo_invoices(db, owner.id)
    seed_demo_shop_extras(db, owner.id)
    return {"status": "success", "owner": owner_dict(owner)}


@router.post("/api/auth/verify-pin")
def verify_role_pin(payload: PinVerifyRequest, db: Session = Depends(get_db)):
    owner = db.query(Owner).filter(Owner.id == payload.owner_id).first()
    if not owner:
        raise HTTPException(status_code=404, detail="Shop not found.")
    expected = owner.owner_pin if payload.target_role == "owner" else owner.cashier_pin
    if payload.pin.strip() != (expected or "0000"):
        raise HTTPException(status_code=401, detail="Incorrect PIN.")
    return {"status": "verified", "role": payload.target_role}


@router.post("/api/owners/{owner_id}/settings")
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
        owner.business_name = sanitize_text(payload.business_name, 120)
    if payload.gstin is not None:
        owner.gstin = payload.gstin.strip().upper()
    if payload.address is not None:
        owner.address = sanitize_text(payload.address, 200)
    if payload.cashier_pin and len(payload.cashier_pin.strip()) >= 4:
        owner.cashier_pin = payload.cashier_pin.strip()
    if payload.owner_pin and len(payload.owner_pin.strip()) >= 4:
        owner.owner_pin = payload.owner_pin.strip()
    db.commit()
    return {"status": "updated", "owner": owner_dict(owner)}
