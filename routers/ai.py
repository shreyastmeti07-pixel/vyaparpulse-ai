"""AI routes: Voice POS parser (with fuzzy matching), Supplier Bill OCR, and Multilingual Copilot."""

import os
import json
import random
import logging
from typing import Optional

import requests
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.orm import Session

from database import get_db
from models import Product, Supplier, PurchaseEntry
from schemas import VoiceParseRequest, OCRScanRequest, OCRApplyRequest, AIChatRequest
from routers.pos import get_dashboard
from ai_utils import match_item_to_catalog, fallback_parse_voice_command

logger = logging.getLogger("vyaparplus.ai")
router = APIRouter()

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


@router.post("/api/voice/parse")
def parse_voice_command(payload: VoiceParseRequest, db: Session = Depends(get_db)):
    products = db.query(Product).filter(Product.owner_id == payload.owner_id).all()
    if not products:
        raise HTTPException(status_code=404, detail="No products found in this shop.")

    catalog_json = json.dumps([
        {"product_id": p.id, "name": p.name, "unit": p.unit, "price": p.price, "gst_rate": p.gst_rate, "stock_qty": p.stock_qty}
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
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": "openai/gpt-oss-120b",
                    "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": payload.transcript}],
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
                            "product_id": p.id, "name": p.name, "spoken_name": spoken, "unit": p.unit,
                            "qty": qty, "price": p.price, "gst_rate": p.gst_rate, "stock_qty": p.stock_qty,
                            "match_confidence": conf, "needs_review": conf < 75.0, "candidates": fuzzy["candidates"],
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
            logger.warning("Groq Voice fallback triggered: %s", e)

    fb = fallback_parse_voice_command(payload.transcript, products)
    if not fb["items"]:
        raise HTTPException(status_code=400, detail="Could not match any shop items in that voice command. Try mentioning the item name clearly.")
    fb["needs_review"] = any(it["needs_review"] for it in fb["items"])
    return fb


@router.post("/api/ocr/scan-invoice")
def scan_supplier_invoice(payload: OCRScanRequest, db: Session = Depends(get_db)):
    products = db.query(Product).filter(Product.owner_id == payload.owner_id).all()
    catalog_hint = "\n".join(f"- ID {p.id}: {p.name} (₹{p.price}, GST {p.gst_rate}%)" for p in products)

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(status_code=500, detail="Bill OCR service is not configured on the server.")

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
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": "meta-llama/llama-4-scout-17b-16e-instruct",
                "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": payload.image_base64}}]}],
                "response_format": {"type": "json_object"},
                "temperature": 0.1,
                "max_tokens": 800,
            },
            timeout=25,
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail="Could not read the bill image. Please try a clearer photo.")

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

            enriched.append({**it, "product_id": matched_id, "match_confidence": conf, "needs_review": needs_rev, "candidates": fuzzy["candidates"]})

        return {"status": "scanned", "items": enriched}
    except HTTPException:
        raise
    except Exception:
        logger.exception("OCR scan error")
        raise HTTPException(status_code=500, detail="Could not process the bill image. Please try again.")


@router.post("/api/ocr/apply-inventory")
def apply_scanned_inventory(payload: OCRApplyRequest, db: Session = Depends(get_db)):
    updated_count, created_count, total_bill = 0, 0, 0.0
    summary_parts = []

    for item in payload.items:
        qty = max(1, item.qty)
        total_bill += max(0.0, item.price) * qty
        summary_parts.append(f"{item.name.strip()} × {qty}")

        existing = None
        if item.product_id:
            existing = db.query(Product).filter(Product.id == item.product_id, Product.owner_id == payload.owner_id).first()
        if not existing:
            existing = db.query(Product).filter(Product.owner_id == payload.owner_id, Product.name.ilike(f"%{item.name.strip()}%")).first()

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
                owner_id=payload.owner_id, name=item.name.strip(),
                category=item.category.strip() or "Scanned Stock", unit=item.unit.strip() or "Unit",
                price=max(1.0, item.price),
                cost_price=item.cost_price if item.cost_price > 0 else round(max(1.0, item.price) * 0.82, 2),
                gst_rate=item.gst_rate if item.gst_rate in [0, 5, 12, 18] else 5.0,
                hsn_code=item.hsn_code.strip(), batch_no=item.batch_no.strip(), expiry_date=item.expiry_date.strip(),
                stock_qty=qty, reorder_level=10, sales_history="",
            ))
            created_count += 1

    if payload.supplier_id or payload.bill_no:
        sup_name = "Supplier Purchase"
        if payload.supplier_id:
            sup = db.query(Supplier).filter(Supplier.id == payload.supplier_id, Supplier.owner_id == payload.owner_id).first()
            if sup:
                sup_name = sup.name
        paid = payload.paid_amount if payload.paid_amount is not None else total_bill
        db.add(PurchaseEntry(
            owner_id=payload.owner_id, supplier_id=payload.supplier_id, supplier_name=sup_name,
            bill_no=payload.bill_no.strip() or f"OCR-{random.randint(100,999)}",
            total_amount=round(total_bill, 2), paid_amount=round(min(total_bill, max(0.0, paid)), 2),
            items_summary=", ".join(summary_parts[:8]),
        ))

    db.commit()
    return {"status": "applied", "updated_count": updated_count, "created_count": created_count}


@router.post("/api/ai/chat")
def ask_shop_llm(payload: AIChatRequest, db: Session = Depends(get_db)):
    dash = get_dashboard(payload.owner_id, db)
    owner, kpis, products = dash["owner"], dash["kpis"], dash["products"]
    suppliers = db.query(Supplier).filter(Supplier.owner_id == payload.owner_id).all()

    lang_code = (payload.language or "en").lower()
    lang_name = LANG_NAME_MAP.get(lang_code, "English")

    item_lines = "\n".join(
        f"- {p['name']} ({p['category']}): Stock={p['stock_qty']} {p['unit']}, Price=₹{p['price']}, "
        f"Tomorrow Demand={p['predicted_tomorrow']} {p['unit']} (Confidence: {p['confidence_label']} {p['confidence_pct']}% via {p['forecast_method']}), "
        f"Runs out in ~{p['days_until_stockout']}d, Suggested Reorder=+{p['recommended_reorder']} {p['unit']}"
        for p in products
    )
    supplier_lines = "\n".join(f"- {s.name} (Category: {s.category}, Mobile: {s.mobile or 'N/A'})" for s in suppliers) or "- No suppliers saved yet"

    shop_context = (
        f"Shop Name: {owner['business_name']} ({owner['business_type']})\n"
        f"Total Sales: ₹{kpis['total_revenue']} across {kpis['invoice_count']} bills | "
        f"Stock Value: ₹{kpis['inventory_value']} | Low Stock Alerts: {kpis['stockout_warnings']} | "
        f"Udhaar Receivable: ₹{kpis['khata_receivable']} | Supplier Payable: ₹{kpis['supplier_payable']}\n"
        f"Suppliers:\n{supplier_lines}\nLive Inventory & Forecast:\n{item_lines}"
    )

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if api_key:
        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": "openai/gpt-oss-120b",
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                f"You are VyaparPlus Pro Shop Assistant for Indian shopkeepers. Answer ONLY in {lang_name}. "
                                "Be practical and concrete: state exact items to reorder, how many units to order, and which supplier from the supplier list to call. "
                                "Use ₹ (INR) and clear bullet points based on the live shop data below.\n\n" + shop_context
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
            logger.warning("Groq AI chat fallback triggered: %s", e)

    low_items = [p for p in products if p["status"] != "Healthy"]
    action_lines = []
    for p in low_items:
        sup = _best_supplier_for_product(p, suppliers)
        sup_txt = f" — Supplier: {sup.name} ({sup.mobile})" if sup else ""
        qty_rec = max(5, p["recommended_reorder"])
        if lang_code == "hi":
            action_lines.append(f"• {p['name']}: केवल {p['stock_qty']} {p['unit']} बचा है (~{p['days_until_stockout']} दिन)। +{qty_rec} {p['unit']} ऑर्डर करें{sup_txt}।")
        else:
            action_lines.append(f"• {p['name']}: {p['stock_qty']} {p['unit']} left (~{p['days_until_stockout']} days). Reorder +{qty_rec} {p['unit']}{sup_txt}.")

    if not action_lines:
        action_lines.append("• अभी सभी सामान का स्टॉक सही मात्रा में है।" if lang_code == "hi" else "• All items currently have healthy stock levels.")

    header = (
        f"{owner['business_name']} की रिपोर्ट (कुल बिक्री: ₹{kpis['total_revenue']}):"
        if lang_code == "hi"
        else f"Action plan for {owner['business_name']} (Sales: ₹{kpis['total_revenue']}):"
    )
    return {"reply": header + "\n\n" + "\n".join(action_lines), "engine": f"Local Shop Assistant ({lang_name})"}
