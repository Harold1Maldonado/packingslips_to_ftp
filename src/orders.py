import re
from typing import Any, Dict, List, Optional, Tuple
from reportlab.lib.units import inch
from reportlab.graphics.barcode import code128


def _safe_str(v: Any) -> str:
    return ("" if v is None else str(v)).strip()


def store_name_for_order(order: Dict[str, Any], stores_map: Dict[str, str]) -> str:
    adv = order.get("advancedOptions") or {}
    sid = adv.get("storeId") or order.get("storeId")
    if sid is None:
        return ""
    return stores_map.get(str(sid), "") or ""


def sanitize_po(po: str) -> str:
    p = (po or "").strip()
    if not p:
        return ""
    if p == "1":
        return ""
    p2 = re.sub(r"[^A-Za-z0-9\-]", "", p)
    if len(p2) >= 3:
        return p2
    return ""


def extract_po_number(order: Dict[str, Any]) -> str:
    adv = order.get("advancedOptions") or {}
    candidates = [
        adv.get("customerPoNumber"),
        adv.get("customField1"),
        adv.get("customField2"),
        adv.get("customField3"),
        order.get("customerNotes"),
        order.get("internalNotes"),
    ]
    for c in candidates:
        if not c:
            continue
        raw = str(c).strip()
        if not raw:
            continue

        m = re.search(
            r"\bPO\s*[:#]?\s*([A-Za-z0-9\-]{3,})\b", raw, flags=re.IGNORECASE)
        if m:
            raw = m.group(1).strip()

        po = sanitize_po(raw)
        if po:
            return po
    return ""


def build_code128_barcode(order_number: str):
    val = (order_number or "").strip()
    if not val:
        return None
    return code128.Code128(val, barHeight=0.55 * inch, barWidth=1.25)


def ship_to_lines(order: Dict[str, Any]) -> List[str]:
    ship_to = order.get("shipTo") or {}
    lines = [
        _safe_str(ship_to.get("name")),
        _safe_str(ship_to.get("company")),
        _safe_str(ship_to.get("street1")),
        _safe_str(ship_to.get("street2")),
        (f"{_safe_str(ship_to.get('city'))} {_safe_str(ship_to.get('state'))} {_safe_str(ship_to.get('postalCode'))}").strip(),
        _safe_str(ship_to.get("country")),
        _safe_str(ship_to.get("phone")),
    ]
    return [x for x in lines if x]
