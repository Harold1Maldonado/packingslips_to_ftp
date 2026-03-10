# src/pdf/home_depot.py
# Home Depot PDF generator (HTML -> Chromium Print to PDF)
#
# Requirements (Windows 11):
#   pip install playwright jinja2 qrcode[pil] python-barcode[pillow]
#   python -m playwright install chromium
#
# Template file expected at:
#   src/templates/home_depot.html
#
# Logo file expected at:
#   C:\logos\homedepot.png
#
# Public API (must match other templates):
#   build_home_depot_pdf(orders, stores_map, out_path) -> int

from __future__ import annotations

import base64
import io
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from barcode import Code128
from barcode.writer import ImageWriter
from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.sync_api import sync_playwright
import qrcode

from src.orders import _safe_str, extract_po_number, ship_to_lines


# ---------------------------------------------------------------------
# Data-URI helpers
# ---------------------------------------------------------------------

def _file_to_data_uri(path: str) -> str:
    """Reads a local file and returns a PNG data URI."""
    with open(path, "rb") as f:
        data = f.read()
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _png_data_uri_from_pil_image(img) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _make_qr_data_uri(url: str) -> str:
    img = qrcode.make(url)
    return _png_data_uri_from_pil_image(img)


def _format_date_mmddyy(date_str: str) -> str:
    """
    Converts dates like:
      2025-03-04T00:00:00.0000000
    into:
      03/04/25
    """
    if not date_str:
        return ""

    try:
        cleaned = str(date_str).replace("Z", "")
        # Handle 7-digit fractional seconds from some APIs
        if "." in cleaned:
            left, right = cleaned.split(".", 1)
            frac = "".join(ch for ch in right if ch.isdigit())[:6]
            cleaned = f"{left}.{frac}" if frac else left
        dt = datetime.fromisoformat(cleaned)
        return dt.strftime("%m/%d/%y")
    except Exception:
        return _safe_str(date_str)


def _make_code128_data_uri(text: str) -> str:
    if not text:
        return ""

    buf = io.BytesIO()

    Code128(text, writer=ImageWriter()).write(
        buf,
        options={
            "write_text": True,
            "module_width": 0.35,   # barcode width
            "module_height": 18,    # barcode height
            "text_distance": 6,     # gap between bars and text
            "font_size": 12,        # text size
            "quiet_zone": 2,        # side whitespace
            "dpi": 300,
        },
    )

    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


# ---------------------------------------------------------------------
# Order -> Template context
# ---------------------------------------------------------------------

_HD_LOGO_PATH = r"C:\logos\homedepot.png"


def _extract_internet_number(item: Dict[str, Any]) -> str:
    """
    Home Depot internet number appears in item['options'][...]['value']
    based on your raw item sample.
    """
    for opt in item.get("options", []) or []:
        value = _safe_str(opt.get("value"))
        if value:
            return value

    # Fallbacks in case payload varies
    return _safe_str(
        item.get("internetNumber")
        or item.get("internet_number")
        or ""
    )


def _extract_mfpn(item: Dict[str, Any]) -> str:
    """
    Based on your raw item sample:
      warehouseLocation = KM17
    Natalie said MFPN is the KMxx code, so use warehouseLocation first.
    """
    return _safe_str(
        item.get("warehouseLocation")
        or item.get("fulfillmentSku")
        or item.get("mfpn")
        or item.get("modelNumber")
        or item.get("model_number")
        or ""
    )


def _order_to_context(order: Dict[str, Any], stores_map: Dict[str, str]) -> Dict[str, Any]:
    # Logo embedded as base64 so Chromium always renders it reliably
    try:
        store_logo_data_uri = _file_to_data_uri(_HD_LOGO_PATH)
    except Exception:
        store_logo_data_uri = ""

    customer_order_number = _safe_str(order.get("orderNumber") or "")
    purchase_order_number = _safe_str(extract_po_number(order) or "")
    order_date = _format_date_mmddyy(order.get("orderDate") or "")
    ship_via = _safe_str(order.get("shipVia") or "")

    ship_to = ship_to_lines(order) or []
    ship_to = [_safe_str(x) for x in ship_to if _safe_str(x)]

    items_in = order.get("items") or []
    items: List[Dict[str, str]] = []

    for it in items_in:
        items.append({
            "mfpn": _extract_mfpn(it),
            "internet_number": _extract_internet_number(it),
            "description": _safe_str(it.get("name") or it.get("description") or it.get("title") or ""),
            "sku": _safe_str(it.get("sku") or it.get("productSku") or it.get("product_sku") or ""),
            "qty_shipped": _safe_str(it.get("quantity") or it.get("qty_shipped") or 1),
            # optional extras if you want them later
            "upc": _safe_str(it.get("upc") or ""),
            "product_id": _safe_str(it.get("productId") or ""),
        })

    # Optional list in case your template later wants dynamic blank/filled rows
    return_items = items[:4] if items else [{
        "sku": "",
        "mfpn": "",
        "description": "",
    }]

    # Barcode content: prefer orderNumber; fallback to PO if empty
    order_number_for_barcode = _safe_str(
        order.get("orderNumber") or purchase_order_number or ""
    )

    ctx: Dict[str, Any] = {
        # Header
        "store_logo_data_uri": store_logo_data_uri,
        "store_website": "homedepot.com",
        "store_phone": "1-800-430-3376",
        "store_hours": "Monday - Sunday : 6 am to 2 am ET",
        "thank_you": "Thank you for your order!",

        # Order-by / meta
        "buyer_name": _safe_str(
            (order.get("billTo") or {}).get("name")
            or (order.get("shipTo") or {}).get("name")
            or ""
        ),
        "customer_order_number": customer_order_number,
        "purchase_order_number": purchase_order_number,
        "order_date": order_date,
        "ship_via": ship_via,

        # Ship + message
        "ship_to": ship_to,
        "gift_message": _safe_str(order.get("giftMessage") or order.get("message") or ""),

        # Items
        "items": items,
        "return_items": return_items,

        # Footer
        "footer_thanks": "Thank you for shopping at The Home Depot and please come again soon!",
        "order_number": order_number_for_barcode,

        # QR + Barcode as images
        "qr_data_uri": _make_qr_data_uri("https://www.homedepot.com/Return_Policy"),
        "barcode_data_uri": _make_code128_data_uri(order_number_for_barcode),
    }
    return ctx


# ---------------------------------------------------------------------
# Public API (keeps your pipeline compatible)
# ---------------------------------------------------------------------

def build_home_depot_pdf(
    orders: List[Dict[str, Any]],
    stores_map: Dict[str, str],
    out_path: Path,
) -> int:
    """
    Must match other templates:
      n = build_home_depot_pdf(buckets["HOME_DEPOT"], stores_map, p)

    Generates a multi-page PDF (1 order per page).
    Returns number of pages rendered.
    """
    if not orders:
        return 0

    env = Environment(
        loader=FileSystemLoader("src/templates"),
        autoescape=select_autoescape(["html", "xml"]),
    )
    tpl = env.get_template("home_depot.html")

    pages_html: List[str] = []
    for order in orders:
        ctx = _order_to_context(order, stores_map)
        pages_html.append(tpl.render(**ctx))

    full_html = (
        "<!doctype html><html><head><meta charset='utf-8'></head><body>"
        + '<div style="page-break-after:always;"></div>'.join(pages_html)
        + "</body></html>"
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.set_content(full_html, wait_until="load")
        page.pdf(
            path=str(out_path),
            format="Letter",
            landscape=True,
            print_background=True,
            margin={
                "top": "0.25in",
                "bottom": "0.25in",
                "left": "0.25in",
                "right": "0.25in",
            },
        )
        browser.close()

    return len(orders)
