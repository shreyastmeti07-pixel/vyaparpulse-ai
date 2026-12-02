"""Fuzzy item matching and Hinglish/regional normalization for Voice POS and Bill OCR."""

import re
from difflib import SequenceMatcher

HINGLISH_SYNONYMS = {
    "atta": "atta",
    "aata": "atta",
    "flour": "atta",
    "gehu": "atta",
    "tel": "oil",
    "oil": "oil",
    "namak": "salt",
    "salt": "salt",
    "doodh": "milk",
    "dudh": "milk",
    "milk": "milk",
    "chawal": "rice",
    "rice": "rice",
    "chai": "tea",
    "chay": "tea",
    "tea": "tea",
    "patti": "tea",
    "makhan": "butter",
    "butter": "butter",
    "biscuit": "biscuits",
    "biskut": "biscuits",
    "noodles": "noodles",
    "maggi": "maggi",
    "maggie": "maggi",
    "paste": "colgate",
    "toothbrush": "colgate",
    "dal": "dal",
    "daal": "dal",
    "surf": "surf",
    "detergent": "surf",
    "sabun": "surf",
    "copy": "notebook",
    "kitab": "notebook",
    "coffee": "coffee",
    "kafi": "coffee",
    "batter": "batter",
    "plates": "plates",
    "plate": "plates",
}

HINDI_NUMBERS = {
    "ek": 1, "one": 1, "a": 1,
    "do": 2, "two": 2,
    "teen": 3, "three": 3,
    "char": 4, "chaar": 4, "four": 4,
    "paanch": 5, "panch": 5, "five": 5,
    "chhe": 6, "six": 6,
    "saat": 7, "seven": 7,
    "aath": 8, "eight": 8,
    "nau": 9, "nine": 9,
    "das": 10, "ten": 10,
    "bees": 20, "twenty": 20,
}


def _normalize(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", (text or "").lower())
    tokens = [HINGLISH_SYNONYMS.get(tok, tok) for tok in cleaned.split() if tok]
    return " ".join(tokens)


def score_match(query: str, target: str) -> float:
    nq = _normalize(query)
    nt = _normalize(target)
    if not nq or not nt:
        return 0.0
    if nq == nt:
        return 100.0
    if nq in nt or nt in nq:
        ratio = min(len(nq), len(nt)) / max(len(nq), len(nt))
        return round(78.0 + 20.0 * ratio, 1)

    seq_score = SequenceMatcher(None, nq, nt).ratio() * 100.0
    q_tokens = set(nq.split())
    t_tokens = set(nt.split())
    overlap = len(q_tokens & t_tokens) / max(len(q_tokens), 1) * 100.0
    return round(max(seq_score, 0.55 * seq_score + 0.45 * overlap), 1)


def match_item_to_catalog(query_name: str, products: list, top_k: int = 3) -> dict:
    """Return best inventory match, confidence score (0-100), review flag, and top candidates."""
    scored = []
    for p in products:
        sc = score_match(query_name, p.name)
        scored.append((sc, p))
    scored.sort(key=lambda x: x[0], reverse=True)

    candidates = [
        {"product_id": p.id, "name": p.name, "score": sc}
        for sc, p in scored[:top_k]
        if sc >= 25.0
    ]

    if not scored:
        return {"product": None, "confidence": 0.0, "needs_review": True, "candidates": []}

    best_score, best_prod = scored[0]
    if best_score < 45.0:
        return {"product": None, "confidence": best_score, "needs_review": True, "candidates": candidates}

    return {
        "product": best_prod,
        "confidence": best_score,
        "needs_review": best_score < 75.0,
        "candidates": candidates,
    }


def fallback_parse_voice_command(transcript: str, products: list) -> dict:
    """Offline/no-API-key Hinglish & English rule-based voice command parser."""
    low = (transcript or "").lower()
    is_restock = any(w in low for w in ["restock", "add stock", "purchase", "stock mein", "daalo", "kharid", "received"])
    action = "restock" if is_restock else "create_bill"

    payment_mode = "UPI"
    if any(w in low for w in ["udhaar", "udhar", "khata", "credit"]):
        payment_mode = "Udhaar"
    elif "cash" in low or "nakad" in low:
        payment_mode = "Cash"
    elif "card" in low:
        payment_mode = "Card"

    # Extract customer name after "for <name>" or before " ko "
    customer_name = "Walk-in Customer"
    m_for = re.search(r"\bfor\s+([a-zA-Z]+)", transcript, re.IGNORECASE)
    m_ko = re.search(r"^\s*([a-zA-Z]+)\s+ko\b", transcript, re.IGNORECASE)
    if m_for:
        customer_name = m_for.group(1).title()
    elif m_ko:
        customer_name = m_ko.group(1).title()

    # Split clauses by 'and', 'aur', ','
    clauses = re.split(r"\b(?:and|aur)\b|,", low)
    items = []
    for clause in clauses:
        clause = clause.strip()
        if not clause:
            continue
        qty = 1
        m_num = re.search(r"\b(\d+)\b", clause)
        if m_num:
            qty = max(1, int(m_num.group(1)))
        else:
            for word, num in HINDI_NUMBERS.items():
                if re.search(rf"\b{word}\b", clause):
                    qty = num
                    break

        # Strip noise words before fuzzy matching
        cleaned = re.sub(
            r"\b(bill|banao|ka|ki|ke|ko|via|se|pe|par|restock|add|stock|mein|daalo|bags?|packs?|packets?|bottles?|tubes?|kg|for|udhaar|udhar|cash|upi|card|\d+)\b",
            " ",
            clause,
        )
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if not cleaned:
            continue
        match = match_item_to_catalog(cleaned, products)
        if match["product"]:
            p = match["product"]
            items.append({
                "product_id": p.id,
                "name": p.name,
                "unit": p.unit,
                "qty": qty,
                "price": p.price,
                "gst_rate": p.gst_rate,
                "stock_qty": p.stock_qty,
                "match_confidence": match["confidence"],
                "needs_review": match["needs_review"],
                "candidates": match["candidates"],
            })

    return {
        "action": action,
        "customer_name": customer_name,
        "payment_mode": payment_mode,
        "items": items,
    }
