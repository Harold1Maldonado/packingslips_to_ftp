import os
import re
import time
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv

from PIL import Image as PILImage, ImageChops

from reportlab.lib.pagesizes import letter as PAGE_LETTER
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.pdfgen import canvas

from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    PageBreak,
    Image,
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.graphics.barcode import code128, qr
from reportlab.graphics.shapes import Drawing
from reportlab.graphics import renderPDF
from reportlab.lib.utils import ImageReader

from sftp_utils import sftp_upload


# ============================================================
# CONFIG
# ============================================================
SHIPSTATION_BASE = "https://ssapi.shipstation.com"
ORDERS_BY_TAG_URL = f"{SHIPSTATION_BASE}/orders/listbytag"
STORES_URL = f"{SHIPSTATION_BASE}/stores"

BASE_DIR = Path(__file__).parent
EXPORT_DIR = BASE_DIR / "exports"
LOG_DIR = BASE_DIR / "logs"
EXPORT_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

LOG_FILE = LOG_DIR / f"packing_slips_{datetime.now().strftime('%Y-%m-%d')}.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[logging.FileHandler(
        LOG_FILE, encoding="utf-8"), logging.StreamHandler()],
)
logger = logging.getLogger("packing_slips")

# Prevent Task Scheduler overlap
LOCK_PATH = EXPORT_DIR / ".lock_packingslips"
LOCK_MAX_AGE_SEC = 2 * 60 * 60  # 2 hours


def acquire_lock(lock_path: Path, max_age_sec: int = LOCK_MAX_AGE_SEC) -> None:
    now = time.time()
    if lock_path.exists():
        try:
            age = now - lock_path.stat().st_mtime
        except Exception:
            age = 0
        if age < max_age_sec:
            raise RuntimeError(
                f"Lock exists and is recent ({int(age)}s): {lock_path}")
        logger.warning(f"Stale lock detected ({int(age)}s). Replacing lock.")
    lock_path.write_text(f"{datetime.now().isoformat()}\n", encoding="utf-8")


def release_lock(lock_path: Path) -> None:
    try:
        lock_path.unlink(missing_ok=True)
    except Exception as e:
        logger.warning(f"Could not remove lock: {e}")


# ============================================================
# STYLES
# ============================================================
STYLES = getSampleStyleSheet()
STYLE_CELL = ParagraphStyle(
    "cell", parent=STYLES["BodyText"], fontSize=9, leading=11)
STYLE_CELL_SMALL = ParagraphStyle(
    "cell_small", parent=STYLES["BodyText"], fontSize=8, leading=10)
STYLE_TITLE = STYLES["Title"]
STYLE_H2 = STYLES["Heading2"]

# New generic support block is part of the CANVAS template (we print it centered).
GENERIC_SUPPORT_BLOCK_TEXT = [
    ("Need help? Questions? Concerns? Feedback?", True),
    ("Email us 24/7: Customerservice@xtrememats.com", False),
    ("", False),
    ("Register for your Lifetime Limited Warranty for CABINET MATS or your 1-Year Warranty for GOLF CART MATS by visiting: https://xtrememats.com/warranty", False),
    ("", False),
    ("CABINET MATS:", True),
    ("-Be sure to install the mat in the proper direction.", False),
    ("-The Xtreme Mats Logo should be on the right side of the cabinet and the water sensor indention should be in the back center of the cabinet.", False),
    ("-Complete instructions are included with your mat.", False),
    ("If you have a fit issue,", True),
    ("please contact us before returning the mat.", False),
    ("You may have purchased the wrong size mat. We can help find the perfect fit!", False),
    ("", False),
    ("Please open the box completely from both sides as water sensors or other purchased accessories will often settle at the bottom of the box.", False),
    ("", False),
    ("WATER SENSOR INSTRUCTIONS:", True),
    ("Visit: xtrememats.com/watersensorinfo", False),
    ("", False),
    ("GOLF CART MATS", True),
    ("If you purchased an Xtreme Mats Golf Cart mat:", False),
    ("Please visit xtrememats.com/install for installation instructional videos", False),
    ("If you have a fit issue,", True),
    ("please contact us before returning the mat.", False),
    ("You may have purchased the wrong mat for your cart. We can help you determine the right mat for your cart.", False),
    ("", False),
    ("NEED TO RETURN?", True),
    ("Visit xtrememats.com/returns to begin your return.", False),
    ("", False),
    ("Check us out on YouTube for product and installation videos: www.youtube.com/xtrememats", False),
    ("TAG US! @xtrememats @xtremematsgolf", False),
]


# ============================================================
# TEMPLATE RULES
# ============================================================
AMAZON_STORES = {"Amazon CA", "Amazon MX", "Amazon Store"}
SHOPIFY_STORES = {"Xtreme Mats", "Xtreme Mats VIP"}

# HD Pro uses Home Depot template
HOME_DEPOT_STORES = {"The Home Depot", "HD Pro"}
HD_SUPPLY_STORES = {"HD Supply Facilities Maintenance"}
LOWES_STORES = {"Lowes"}


def is_amazon_store(store_name: str) -> bool:
    return (store_name or "").strip() in AMAZON_STORES


def resolve_template(store_name: str) -> str:
    sn = (store_name or "").strip()
    if sn in HOME_DEPOT_STORES:
        return "HOME_DEPOT"
    if sn in HD_SUPPLY_STORES:
        return "HD_SUPPLY"
    if sn in LOWES_STORES:
        return "LOWES"
    # everything else = GENERIC (per latest instruction: includes Amazon too, but Amazon has no PO)
    return "GENERIC"


# ============================================================
# LOGOS (aspect ratio safe + auto-trim padding)
# ============================================================
def logo_dir() -> Path:
    p = (os.environ.get("LOGO_DIR") or "").strip()
    return Path(p) if p else (BASE_DIR / "logos")


STORE_LOGO_FILE = {
    "Xtreme Mats": "xtreme.png",
    "Xtreme Mats VIP": "xtreme.png",
    "Xtreme Mats eBay 2.0": "ebay.png",
    "Amazon CA": "amazonca.png",
    "Amazon MX": "amazonmx.png",
    "Amazon Store": "amazon.png",
    "Bed Bath and Beyond": "bedbathandbeyond.png",
    "HD Pro": "homedepot.png",
    "HD Supply Facilities Maintenance": "hdsupply.jpg",
    "Houzz": "houzz.png",
    "Lowes": "lowes.png",
    "The Home Depot": "homedepot.png",
    "Walmart Marketplace": "walmart.png",
    "Wayfair": "wayfair.png",
}


def _find_case_insensitive(path: Path) -> Optional[Path]:
    if path.exists():
        return path
    parent = path.parent
    if not parent.exists():
        return None
    target = path.name.lower()
    for p in parent.iterdir():
        if p.is_file() and p.name.lower() == target:
            return p
    return None


LOGO_CACHE_DIR = (EXPORT_DIR / "logo_cache")
LOGO_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def trim_logo(path: Path) -> Path:
    """
    Crops transparent/white borders and caches result.
    Fixes logos that look "small" due to padding.
    """
    out_path = LOGO_CACHE_DIR / f"{path.stem}__trim{path.suffix.lower()}"
    try:
        src_mtime = path.stat().st_mtime
        if out_path.exists() and out_path.stat().st_mtime >= src_mtime:
            return out_path

        img = PILImage.open(path).convert("RGBA")
        alpha = img.split()[-1]
        bbox = alpha.getbbox()

        if bbox:
            cropped = img.crop(bbox)
        else:
            bg = PILImage.new("RGBA", img.size, (255, 255, 255, 255))
            diff = ImageChops.difference(img, bg)
            bbox2 = diff.getbbox()
            cropped = img.crop(bbox2) if bbox2 else img

        if cropped.size[0] < 20 or cropped.size[1] < 20:
            return path

        cropped.save(out_path)
        return out_path
    except Exception as e:
        logger.warning(f"Logo trim failed for {path.name}: {e}")
        return path


def draw_logo_canvas(c: canvas.Canvas, store_name: str, x: float, y: float, max_w_in: float, max_h_in: float) -> None:
    sn = (store_name or "").strip()
    filename = STORE_LOGO_FILE.get(sn)
    if not filename:
        return
    p = _find_case_insensitive(logo_dir() / filename)
    if not p:
        return
    try:
        p = trim_logo(p)
        reader = ImageReader(str(p))
        iw, ih = reader.getSize()
        if not iw or not ih:
            return
        max_w = max_w_in * inch
        max_h = max_h_in * inch
        scale = min(max_w / float(iw), max_h / float(ih))
        w = float(iw) * scale
        h = float(ih) * scale
        c.drawImage(reader, x, y, width=w, height=h, mask="auto")
    except Exception as e:
        logger.warning(f"Canvas logo draw failed ({sn}): {e}")


# ============================================================
# ERRORS
# ============================================================
class ConfigError(RuntimeError):
    pass


def require_env(name: str) -> str:
    v = os.environ.get(name)
    if not v:
        raise ConfigError(f"Missing required env var: {name}")
    return v


# ============================================================
# DATE FORMAT (GLOBAL): MM/DD/YYYY only
# ============================================================
def format_date_mmddyyyy(value: Any) -> str:
    """
    Converts ShipStation orderDate into MM/DD/YYYY (no time, no extra digits).
    """
    if value is None:
        return ""

    if isinstance(value, datetime):
        return value.strftime("%m/%d/%Y")

    s = str(value).strip()
    if not s:
        return ""

    s = s.replace("Z", "").replace("T", " ")
    if "." in s:
        s = s.split(".", 1)[0]

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.strftime("%m/%d/%Y")
        except Exception:
            pass

    # fallback: YYYY-MM-DD...
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        try:
            y, m, d = s[:10].split("-")
            return f"{m}/{d}/{y}"
        except Exception:
            return ""

    return ""


# ============================================================
# SHIPSTATION HTTP
# ============================================================
def shipstation_get(url: str, params: Dict[str, Any], auth: Tuple[str, str], retries: int = 4) -> Dict[str, Any]:
    last_err: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, params=params, auth=auth, timeout=(10, 60))
            if r.status_code == 429:
                retry_after = r.headers.get("Retry-After")
                sleep_s = int(retry_after) if retry_after and retry_after.isdigit() else min(
                    30, 2**attempt)
                logger.warning(
                    f"429 rate limit. Sleep {sleep_s}s (attempt {attempt}/{retries})")
                time.sleep(sleep_s)
                continue
            r.raise_for_status()
            return r.json() if r.content else {}
        except Exception as e:
            last_err = e
            if attempt < retries:
                sleep_s = min(30, 2**attempt)
                logger.warning(
                    f"Request failed: {e} (attempt {attempt}/{retries}) sleep {sleep_s}s")
                time.sleep(sleep_s)
            else:
                raise
    raise last_err  # type: ignore


def fetch_stores_map(auth: Tuple[str, str]) -> Dict[str, str]:
    data = shipstation_get(STORES_URL, params={}, auth=auth)
    stores = data if isinstance(data, list) else (data.get("stores") or [])
    out: Dict[str, str] = {}
    for s in stores:
        sid = s.get("storeId")
        name = (s.get("storeName") or "").strip()
        if sid is not None:
            out[str(sid)] = name
    return out


def fetch_awaiting_orders_by_tag(tag_id: str, auth: Tuple[str, str], page_size: int = 100) -> List[Dict[str, Any]]:
    page = 1
    out: List[Dict[str, Any]] = []
    while True:
        params = {"orderStatus": "awaiting_shipment", "tagId": str(
            tag_id), "page": page, "pageSize": page_size}
        logger.info(
            f"[tag={tag_id}] Fetch orders/listbytag awaiting_shipment page={page}")
        data = shipstation_get(ORDERS_BY_TAG_URL, params=params, auth=auth)
        batch = data.get("orders", []) or []
        out.extend(batch)

        pages = data.get("pages")
        if pages and isinstance(pages, int) and page >= pages:
            break
        if (not pages) and len(batch) < page_size:
            break
        page += 1

    logger.info(f"[tag={tag_id}] Orders fetched: {len(out)}")
    return out


# ============================================================
# TAG SPLIT (robust)
# ============================================================
def order_has_tag(order: Dict[str, Any], tag_id: str) -> bool:
    tags = order.get("tagIds") or order.get("tags") or []
    if isinstance(tags, list):
        for t in tags:
            if str(t) == str(tag_id):
                return True
            if isinstance(t, dict) and str(t.get("tagId")) == str(tag_id):
                return True
    return False


def split_by_tags(
    orders_from_golf_call: List[Dict[str, Any]],
    orders_from_cab_call: List[Dict[str, Any]],
    tag_golf: str,
    tag_cab: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Returns: (golf_only, cabinet_only, both_tags)
    Re-check tag membership to prevent inverted PDFs.
    """
    all_map: Dict[str, Dict[str, Any]] = {}
    for o in (orders_from_golf_call + orders_from_cab_call):
        oid = str(o.get("orderId") or o.get("orderNumber") or "")
        if oid:
            all_map[oid] = o

    golf_only: List[Dict[str, Any]] = []
    cabinet_only: List[Dict[str, Any]] = []
    both: List[Dict[str, Any]] = []
    neither: List[Dict[str, Any]] = []

    for _, o in all_map.items():
        has_g = order_has_tag(o, tag_golf)
        has_c = order_has_tag(o, tag_cab)
        if has_g and has_c:
            both.append(o)
        elif has_g:
            golf_only.append(o)
        elif has_c:
            cabinet_only.append(o)
        else:
            neither.append(o)

    if neither:
        logger.warning(
            f"[TAGS] Orders with neither tag (unexpected): {len(neither)}")

    logger.info(
        f"[TAGS] Split results: GOLF={len(golf_only)} CABINET={len(cabinet_only)} BOTH={len(both)}")
    return golf_only, cabinet_only, both


# ============================================================
# ORDER HELPERS
# ============================================================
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


# ============================================================
# PDF MERGE (only 1 final PDF per tag)
# ============================================================
def merge_pdfs(input_paths: List[Path], output_path: Path) -> int:
    try:
        from pypdf import PdfReader, PdfWriter  # type: ignore
    except Exception as e:
        raise RuntimeError(
            "Missing dependency for PDF merge. Install once: pip install pypdf") from e

    writer = PdfWriter()
    pages = 0
    for p in input_paths:
        if not p.exists() or p.stat().st_size == 0:
            continue
        r = PdfReader(str(p))
        for page in r.pages:
            writer.add_page(page)
            pages += 1

    if pages == 0:
        return 0

    with open(output_path, "wb") as f:
        writer.write(f)

    return pages


# ============================================================
# CANVAS HELPERS
# ============================================================
def _wrap_center_lines(
    c: canvas.Canvas,
    lines: List[Tuple[str, bool]],
    center_x: float,
    y_top: float,
    max_width: float,
    font_size: int = 8,
    leading: float = 10,
) -> float:
    """
    Draws centered wrapped text block. Each line tuple = (text, bold?).
    Returns new y.
    """
    y = y_top
    for text, bold in lines:
        if not text:
            y -= leading * 0.6
            continue

        font = "Helvetica-Bold" if bold else "Helvetica"
        c.setFont(font, font_size)

        # wrap words into multiple lines centered
        words = text.split()
        if not words:
            y -= leading
            continue

        current = ""
        wrapped: List[str] = []
        for w in words:
            test = (current + " " + w).strip()
            if c.stringWidth(test, font, font_size) <= max_width:
                current = test
            else:
                if current:
                    wrapped.append(current)
                current = w
        if current:
            wrapped.append(current)

        for wline in wrapped:
            c.drawCentredString(center_x, y, wline)
            y -= leading

    return y


def _draw_qr(c: canvas.Canvas, url: str, x: float, y: float, size_pt: float) -> None:
    try:
        widget = qr.QrCodeWidget(url)
        bounds = widget.getBounds()
        w = bounds[2] - bounds[0]
        h = bounds[3] - bounds[1]
        d = Drawing(size_pt, size_pt, transform=[
                    size_pt / w, 0, 0, size_pt / h, 0, 0])
        d.add(widget)
        renderPDF.draw(d, c, x, y)
    except Exception as e:
        logger.warning(f"QR draw failed: {e}")


# ============================================================
# GENERIC TEMPLATE (NEW) - matches screenshot
# ============================================================
XTREME_COMPANY_BLOCK = [
    "Xtreme Mats, LLC.",
    "3040 Shelby Industrial Dr",
    "Suite 200",
    "Apopka, FL 32703",
    "4073920950",
]


def _generic_items_rows(order: Dict[str, Any]) -> List[Tuple[str, str, str, str]]:
    rows: List[Tuple[str, str, str, str]] = []
    for it in (order.get("items") or []):
        mpn = _safe_str(it.get("fulfillmentSku")) or _safe_str(
            it.get("warehouseLocation"))
        qty = str(int(it.get("quantity", 0) or 0))
        item = _safe_str(it.get("sku"))
        desc = _safe_str(it.get("name"))
        rows.append((mpn, qty, item, desc))
    return rows


def build_generic_pdf(orders: List[Dict[str, Any]], stores_map: Dict[str, str], out_path: Path) -> int:
    if not orders:
        return 0

    c = canvas.Canvas(str(out_path), pagesize=PAGE_LETTER)
    W, H = PAGE_LETTER
    margin = 0.55 * inch

    GREY_BAR = colors.HexColor("#6f6f6f")
    BLACK = colors.black

    for order in orders:
        store_name = store_name_for_order(order, stores_map) or ""
        order_number = _safe_str(order.get("orderNumber"))
        order_date = format_date_mmddyyyy(order.get("orderDate"))
        # we don't have shipDate pre-fulfillment; keep consistent with screenshot
        ship_date = order_date
        user_val = _safe_str((order.get("advancedOptions")
                             or {}).get("source"))  # often blank
        if not user_val:
            # fallback to storeId or store name
            user_val = _safe_str(
                (order.get("advancedOptions") or {}).get("storeId")) or store_name

        # ===== Top grey bar: "Packing Slip" centered
        c.setFillColor(GREY_BAR)
        c.rect(0, H - 0.55 * inch, W, 0.42 * inch, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 12)
        c.drawCentredString(W / 2, H - 0.38 * inch, "Packing Slip")

        # ===== Company block (left)
        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 12)
        y = H - 0.85 * inch
        c.drawString(margin, y, XTREME_COMPANY_BLOCK[0])
        c.setFont("Helvetica", 9)
        y -= 0.18 * inch
        for line in XTREME_COMPANY_BLOCK[1:]:
            c.drawString(margin, y, line)
            y -= 0.16 * inch

        # ===== Store logo (right)
        # Bigger logo, keep proportion
        draw_logo_canvas(c, store_name, x=W - margin - 2.20 *
                         inch, y=H - 1.30 * inch, max_w_in=2.10, max_h_in=1.05)

        # ===== Ship To + Order info block
        ship_lines = ship_to_lines(order)

        # left: Ship To
        c.setFont("Helvetica-Bold", 9)
        c.drawString(margin + 0.35 * inch, H - 1.85 * inch, "Ship To:")
        c.setFont("Helvetica", 9)
        ty = H - 2.02 * inch
        for ln in ship_lines[:6]:
            c.drawString(margin + 1.20 * inch, ty, ln[:60])
            ty -= 0.16 * inch

        # right: Order info
        rx = W - margin - 2.55 * inch
        ry = H - 2.02 * inch
        c.setFont("Helvetica-Bold", 9)
        c.drawString(rx, ry, "Order #")
        c.setFont("Helvetica", 9)
        c.drawString(rx + 0.95 * inch, ry, order_number)

        c.setFont("Helvetica-Bold", 9)
        c.drawString(rx, ry - 0.18 * inch, "Shipments")
        c.setFont("Helvetica", 9)
        c.drawString(rx + 0.95 * inch, ry - 0.18 * inch, "")

        c.setFont("Helvetica-Bold", 9)
        c.drawString(rx, ry - 0.36 * inch, "Date")
        c.setFont("Helvetica", 9)
        c.drawString(rx + 0.95 * inch, ry - 0.36 * inch, order_date)

        c.setFont("Helvetica-Bold", 9)
        c.drawString(rx, ry - 0.54 * inch, "User")
        c.setFont("Helvetica", 9)
        c.drawString(rx + 0.95 * inch, ry - 0.54 * inch, user_val[:28])

        c.setFont("Helvetica-Bold", 9)
        c.drawString(rx, ry - 0.72 * inch, "Ship Date")
        c.setFont("Helvetica", 9)
        c.drawString(rx + 0.95 * inch, ry - 0.72 * inch, ship_date)

        # ===== Items table header bar
        tbl_x = margin
        tbl_w = W - 2 * margin
        tbl_top = H - 3.15 * inch

        c.setStrokeColor(colors.HexColor("#9a9a9a"))
        c.setLineWidth(0.8)
        c.line(tbl_x, tbl_top, tbl_x + tbl_w, tbl_top)

        c.setFillColor(GREY_BAR)
        c.rect(tbl_x, tbl_top - 0.28 * inch, tbl_w,
               0.28 * inch, fill=1, stroke=0)

        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 9)

        col_mpn = 0.85 * inch
        col_qty = 0.45 * inch
        col_item = 1.10 * inch
        col_desc = tbl_w - (col_mpn + col_qty + col_item)

        c.drawString(tbl_x + 0.10 * inch, tbl_top - 0.20 * inch, "MPN")
        c.drawString(tbl_x + col_mpn + 0.10 * inch,
                     tbl_top - 0.20 * inch, "Qty")
        c.drawString(tbl_x + col_mpn + col_qty + 0.10 *
                     inch, tbl_top - 0.20 * inch, "Item")
        c.drawString(tbl_x + col_mpn + col_qty + col_item +
                     0.10 * inch, tbl_top - 0.20 * inch, "Description")

        # ===== Items rows
        c.setFillColor(BLACK)
        c.setFont("Helvetica", 9)
        row_y = tbl_top - 0.45 * inch
        rows = _generic_items_rows(order)

        # show up to 10 rows; text truncation similar to screenshot
        for mpn, qty, item, desc in rows[:10]:
            c.drawString(tbl_x + 0.10 * inch, row_y, mpn[:12])
            c.drawRightString(tbl_x + col_mpn + col_qty -
                              0.10 * inch, row_y, qty)
            c.drawString(tbl_x + col_mpn + col_qty +
                         0.10 * inch, row_y, item[:18])
            c.drawString(tbl_x + col_mpn + col_qty + col_item +
                         0.10 * inch, row_y, desc[:95])
            row_y -= 0.22 * inch

        c.setStrokeColor(colors.HexColor("#9a9a9a"))
        c.setLineWidth(0.8)
        c.line(tbl_x, row_y + 0.10 * inch, tbl_x + tbl_w, row_y + 0.10 * inch)

        # ===== Shipping service / tracking (left under table)
        carrier = _safe_str(order.get("carrierCode"))
        service = _safe_str(order.get("serviceCode"))
        tracking = _safe_str(order.get("trackingNumber"))
        if carrier or service:
            c.setFont("Helvetica", 9)
            c.drawString(tbl_x, row_y - 0.20 * inch,
                         f"{carrier} {service}".strip())
            row_y -= 0.18 * inch
        if tracking:
            c.setFont("Helvetica", 9)
            c.drawString(tbl_x, row_y - 0.20 * inch, tracking)
            row_y -= 0.18 * inch

        # ===== Center support block (like screenshot)
        center_x = W / 2
        support_top = 3.85 * inch  # anchored similar to screenshot
        c.setFillColor(BLACK)
        y_after = _wrap_center_lines(
            c,
            GENERIC_SUPPORT_BLOCK_TEXT,
            center_x=center_x,
            y_top=support_top,
            max_width=W - 2 * margin,
            font_size=8,
            leading=10,
        )

        # ===== Barcode bottom center
        bc = build_code128_barcode(order_number)
        if bc:
            # draw onto canvas using its drawOn method requires a "canvas-like" object with translate.
            # easiest: draw as reportlab barcode directly
            bc_x = (W - 4.0 * inch) / 2
            bc_y = 0.55 * inch
            bc.drawOn(c, bc_x, bc_y)

        c.showPage()

    c.save()
    return len(orders)


# ============================================================
# HOME_DEPOT (CONTRACT)
# ============================================================
def _hd_ordered_by(order: Dict[str, Any]) -> str:
    bill = order.get("billTo") or {}
    ship = order.get("shipTo") or {}
    return _safe_str(bill.get("name")) or _safe_str(ship.get("name"))


def _hd_ship_via(order: Dict[str, Any]) -> str:
    carrier = _safe_str(order.get("carrierCode"))
    service = _safe_str(order.get("serviceCode"))
    if carrier and service:
        return f"{carrier} {service}"
    return service or carrier


def build_home_depot_pdf(orders: List[Dict[str, Any]], stores_map: Dict[str, str], out_path: Path) -> int:
    if not orders:
        return 0

    c = canvas.Canvas(str(out_path), pagesize=PAGE_LETTER)
    W, H = PAGE_LETTER

    GREY_FILL = colors.HexColor("#e6e6e6")
    ORANGE = colors.HexColor("#f96302")
    BLACK = colors.black

    def draw_box(x: float, y: float, w: float, h: float, fill_color=None, stroke=1):
        if fill_color is None:
            c.setFillColor(colors.white)
            fill = 0
        else:
            c.setFillColor(fill_color)
            fill = 1
        c.setStrokeColor(BLACK)
        c.setLineWidth(0.8)
        c.rect(x, y, w, h, fill=fill, stroke=stroke)

    def draw_label_box(x: float, y: float, w: float, h: float, label: str, value: str, label_w: float):
        draw_box(x, y, label_w, h, fill_color=GREY_FILL)
        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(x + 0.08 * inch, y + h - 0.20 * inch, label)

        draw_box(x + label_w, y, w - label_w, h, fill_color=colors.white)
        c.setFillColor(BLACK)
        c.setFont("Helvetica", 9)
        c.drawString(x + label_w + 0.08 * inch, y +
                     h - 0.20 * inch, (value or "")[:80])

    count = 0

    for order in orders:
        store_name = store_name_for_order(
            order, stores_map) or "The Home Depot"

        margin_l = 0.45 * inch
        margin_r = 0.45 * inch
        top_y = H - 0.45 * inch

        # Orange rule
        c.setStrokeColor(ORANGE)
        c.setLineWidth(1)
        c.line(margin_l, top_y, W - margin_r, top_y)

        # Panels
        panel_top = top_y - 0.10 * inch
        panel_h = 6.15 * inch
        panel_bottom = panel_top - panel_h

        gap = 0.20 * inch
        left_w = 4.45 * inch
        right_w = (W - margin_l - margin_r) - left_w - gap

        left_x = margin_l
        right_x = margin_l + left_w + gap

        draw_box(left_x, panel_bottom, left_w,
                 panel_h, fill_color=None, stroke=1)
        draw_box(right_x, panel_bottom, right_w,
                 panel_h, fill_color=None, stroke=1)

        # Logo + header
        draw_logo_canvas(c, store_name, x=left_x + 0.12 * inch,
                         y=panel_top - 1.05 * inch, max_w_in=2.1, max_h_in=0.95)

        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 11)
        c.drawString(left_x + 2.05 * inch, panel_top -
                     0.55 * inch, "homedepot.com")
        c.setFont("Helvetica", 10)
        c.drawString(left_x + 2.05 * inch, panel_top -
                     0.82 * inch, "1-800-430-3376")
        c.setFont("Helvetica-Bold", 7)
        c.drawString(left_x + 0.12 * inch, panel_top - 1.12 *
                     inch, "Monday - Sunday : 6 am to 2 am ET")
        c.setFont("Helvetica-Bold", 16)
        c.drawString(left_x + 0.12 * inch, panel_top -
                     1.42 * inch, "Thank you for your order!")

        # Ordered By row
        header_y_top = panel_top - 1.58 * inch
        draw_label_box(
            x=left_x + 0.12 * inch,
            y=header_y_top - 0.30 * inch,
            w=left_w - 0.24 * inch,
            h=0.30 * inch,
            label="Ordered By:",
            value=_hd_ordered_by(order),
            label_w=1.10 * inch,
        )

        # Right mini box (order header section)
        mini_x = left_x + 2.25 * inch
        mini_w = left_w - (mini_x - left_x) - 0.12 * inch
        mini_y_top = header_y_top - 0.35 * inch
        mini_row_h = 0.22 * inch
        mini_h = 4 * mini_row_h + 0.12 * inch
        mini_y = mini_y_top - mini_h

        draw_box(mini_x, mini_y, mini_w, mini_h,
                 fill_color=colors.white, stroke=1)
        c.setFillColor(BLACK)
        c.setFont("Helvetica", 7)
        lines = [
            ("Customer Order #:", _safe_str(order.get("orderNumber"))),
            ("Purchase Order #:", extract_po_number(order) or "N/A"),
            ("Date:", format_date_mmddyyyy(order.get("orderDate"))),
            ("Ship Via:", _hd_ship_via(order) or "UPS (service level unspecified)"),
        ]
        ty = mini_y_top - 0.20 * inch
        for k, v in lines:
            c.setFont("Helvetica", 7)
            c.drawString(mini_x + 0.10 * inch, ty, k)
            c.drawString(mini_x + 1.40 * inch, ty, (v or "")[:40])
            ty -= mini_row_h

        # Ship To block
        header_bottom = header_y_top - 0.30 * inch - 0.12 * inch
        ship_y_top = header_bottom - 0.10 * inch
        ship_h = 1.28 * inch
        ship_y = ship_y_top - ship_h

        draw_box(left_x + 0.12 * inch, ship_y, 1.05 * inch,
                 ship_h, fill_color=GREY_FILL, stroke=1)
        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(left_x + 0.20 * inch, ship_y_top -
                     0.25 * inch, "Ship To:")

        draw_box(left_x + 1.17 * inch, ship_y, left_w - 1.29 *
                 inch, ship_h, fill_color=colors.white, stroke=1)
        ship_lines = ship_to_lines(order)
        c.setFont("Helvetica", 9)
        ty = ship_y_top - 0.28 * inch
        for ln in ship_lines[:7]:
            c.drawString(left_x + 1.25 * inch, ty, ln[:60])
            ty -= 0.18 * inch

        # Message box
        msg_y_top = ship_y - 0.15 * inch
        msg_h = 0.70 * inch
        msg_y = msg_y_top - msg_h
        draw_box(left_x + 2.45 * inch, msg_y, left_w - 2.57 *
                 inch, msg_h, fill_color=colors.white, stroke=1)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(left_x + 2.55 * inch, msg_y_top - 0.22 * inch, "Message:")
        c.setFont("Helvetica", 9)
        c.drawString(left_x + 2.55 * inch, msg_y_top - 0.45 * inch, "")

        # Merchandise table
        tbl_top = msg_y - 0.18 * inch
        tbl_h = 2.10 * inch
        tbl_y = tbl_top - tbl_h

        draw_box(left_x + 0.12 * inch, tbl_y, left_w - 0.24 *
                 inch, tbl_h, fill_color=colors.white, stroke=1)
        hdr_h = 0.26 * inch
        c.setFillColor(GREY_FILL)
        c.rect(left_x + 0.12 * inch, tbl_top - hdr_h,
               left_w - 0.24 * inch, hdr_h, fill=1, stroke=1)
        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 9)

        col_model = 1.20 * inch
        col_inet = 1.25 * inch
        col_desc = 1.60 * inch
        col_qty = (left_w - 0.24 * inch) - (col_model + col_inet + col_desc)

        x0 = left_x + 0.12 * inch
        c.drawString(x0 + 0.08 * inch, tbl_top - 0.19 * inch, "Model Number")
        c.drawString(x0 + col_model + 0.08 * inch, tbl_top -
                     0.19 * inch, "Internet Number")
        c.drawString(x0 + col_model + col_inet + 0.08 * inch,
                     tbl_top - 0.19 * inch, "Item Description")
        c.drawString(x0 + col_model + col_inet + col_desc +
                     0.08 * inch, tbl_top - 0.19 * inch, "Qty Shipped")

        c.setStrokeColor(BLACK)
        c.setLineWidth(0.8)
        c.line(x0 + col_model, tbl_top, x0 + col_model, tbl_y)
        c.line(x0 + col_model + col_inet, tbl_top,
               x0 + col_model + col_inet, tbl_y)
        c.line(x0 + col_model + col_inet + col_desc, tbl_top,
               x0 + col_model + col_inet + col_desc, tbl_y)

        c.setFont("Helvetica", 9)
        y = tbl_top - hdr_h - 0.20 * inch
        for it in (order.get("items") or [])[:6]:
            model = _safe_str(it.get("fulfillmentSku")) or _safe_str(
                it.get("warehouseLocation"))
            internet = _safe_str(it.get("sku"))
            desc = _safe_str(it.get("name"))
            qty = str(int(it.get("quantity", 0) or 0))

            c.drawString(x0 + 0.08 * inch, y, model[:18])
            c.drawString(x0 + col_model + 0.08 * inch, y, internet[:18])
            c.drawString(x0 + col_model + col_inet + 0.08 * inch, y, desc[:22])
            c.drawRightString(x0 + col_model + col_inet +
                              col_desc + col_qty - 0.10 * inch, y, qty)
            y -= 0.24 * inch

        # ========= RIGHT PANEL: Return Policy + Options + QR =========
        rp_top = panel_top - 0.20 * inch
        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 11)
        c.drawCentredString(right_x + right_w / 2, rp_top,
                            "Return Policy Basics")

        c.setFont("Helvetica", 7)
        c.drawCentredString(right_x + right_w / 2, rp_top -
                            0.18 * inch, "For our complete return policy,")
        c.setFont("Helvetica-Bold", 7)
        c.drawCentredString(
            right_x + right_w / 2, rp_top - 0.33 *
            inch, "visit: https://www.homedepot.com/Return_Policy"
        )

        bullets = [
            "Most merchandise must be returned within 90 days in unused, like-new condition, unless noted in our return policy exceptions on homedepot.com.",
            "Return all items using the original packaging, if available.",
            "Refunds will be issued back into the original form of payment.",
            "Expedited shipping costs will not be paid by The Home Depot.",
            "The Home Depot return policies apply to items purchased from The Home Depot (in store or online at homedepot.com). Items purchased from a third-party marketplace seller with their own policies must be returned to the selling party in accordance with their return policies. For more information, refer to our return policy exceptions on homedepot.com.",
        ]

        text_x = right_x + 0.12 * inch
        y2 = rp_top - 0.55 * inch
        c.setFont("Helvetica", 7)
        for b in bullets:
            c.drawString(text_x, y2, u"\u2022")
            # wrap simple
            words = b.split()
            line = ""
            max_w = right_w - 0.30 * inch
            font = "Helvetica"
            size = 7
            c.setFont(font, size)
            xw = text_x + 0.12 * inch
            while words:
                w = words.pop(0)
                test = (line + " " + w).strip()
                if c.stringWidth(test, font, size) <= max_w:
                    line = test
                else:
                    c.drawString(xw, y2, line)
                    y2 -= 9
                    line = w
            if line:
                c.drawString(xw, y2, line)
                y2 -= 9
            y2 -= 4

        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(right_x + right_w / 2, y2 - 2, "Options To Return")
        y2 -= 18

        options = [
            ("A", "Take to your nearest Home Depot Store",
             "Bring your shipping confirmation email or packing slip containing the Customer Order number and the credit card you used for the purchase."),
            ("B", "Visit https://www.homedepot.com/Return_Policy to begin return process",
             "For items eligible to return online you can start a return using our complete return & refund policies."),
            ("C", "Call us at 1-800-430-3376",
             "A Customer Support Associate can get your return started for you, or advise you on your other options."),
            ("D", "Scan the QR Code",
             "Need to create a return or have questions about The Home Depot's return & refund policies? Start a new return or view our complete policy online."),
        ]
        for opt_letter, title, sub in options:
            c.setFont("Helvetica-Bold", 8)
            c.drawString(text_x, y2, opt_letter)
            c.drawString(text_x + 0.18 * inch, y2, title[:55])
            y2 -= 10
            # wrap sub
            c.setFont("Helvetica", 7)
            words = sub.split()
            line = ""
            xw = text_x + 0.18 * inch
            max_w = right_w - 0.36 * inch
            while words:
                w = words.pop(0)
                test = (line + " " + w).strip()
                if c.stringWidth(test, "Helvetica", 7) <= max_w:
                    line = test
                else:
                    c.drawString(xw, y2, line)
                    y2 -= 9
                    line = w
            if line:
                c.drawString(xw, y2, line)
                y2 -= 9
            y2 -= 4

        qr_size = 1.10 * inch
        qr_x = right_x + 0.18 * inch
        qr_y = panel_bottom + 1.45 * inch
        _draw_qr(c, "https://www.homedepot.com/Return_Policy",
                 qr_x, qr_y, qr_size)

        c.setFont("Helvetica-Bold", 9)
        c.drawCentredString(right_x + right_w / 2,
                            panel_bottom + 0.95 * inch, "**IMPORTANT**")
        c.setFont("Helvetica", 7)
        imp = (
            "Federal law prohibits items that use flammable liquids or gas from being returned through the mail. "
            "Custom-made products, such as paint samples and custom-cut blinds, are not eligible for return."
        )
        # quick wrap important
        words = imp.split()
        line = ""
        yimp = panel_bottom + 0.80 * inch
        ximp = right_x + 0.12 * inch
        max_w = right_w - 0.24 * inch
        while words:
            w = words.pop(0)
            test = (line + " " + w).strip()
            if c.stringWidth(test, "Helvetica", 7) <= max_w:
                line = test
            else:
                c.drawString(ximp, yimp, line)
                yimp -= 9
                line = w
        if line:
            c.drawString(ximp, yimp, line)

        # ========= Bottom Return Form =========
        form_top = panel_bottom - 0.20 * inch
        c.setStrokeColor(colors.HexColor("#666666"))
        c.setDash(3, 3)
        c.setLineWidth(1)
        c.line(margin_l, form_top, W - margin_r, form_top)
        c.setDash()
        c.setStrokeColor(BLACK)

        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(W / 2, form_top - 0.18 * inch, "Return Form")
        c.setFont("Helvetica", 8)
        c.drawString(margin_l + 3.05 * inch, form_top - 0.18 *
                     inch, " - Please detach and return with items")

        c.setFont("Helvetica", 8)
        c.drawString(margin_l, form_top - 0.45 * inch,
                     f"PO # {extract_po_number(order) or ''}")
        c.drawString(margin_l, form_top - 0.62 * inch,
                     f"Customer Order #: {_safe_str(order.get('orderNumber'))}")
        c.drawString(margin_l, form_top - 0.79 * inch,
                     f"Customer Name: {_hd_ordered_by(order)}")

        # return table box
        tbl_x2 = margin_l + 2.25 * inch
        tbl_w2 = (W - margin_r) - tbl_x2
        tbl_h2 = 1.25 * inch
        tbl_top2 = form_top - 0.38 * inch
        tbl_y2 = tbl_top2 - tbl_h2

        c.setLineWidth(0.8)
        c.rect(tbl_x2, tbl_y2, tbl_w2, tbl_h2, fill=0, stroke=1)
        hdr_h2 = 0.22 * inch
        c.setFillColor(GREY_FILL)
        c.rect(tbl_x2, tbl_top2 - hdr_h2, tbl_w2, hdr_h2, fill=1, stroke=1)
        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 7)

        col1 = 1.05 * inch
        col2 = 1.05 * inch
        col4 = 0.75 * inch
        col5 = 0.75 * inch
        col3 = tbl_w2 - (col1 + col2 + col4 + col5)

        c.drawString(tbl_x2 + 0.06 * inch, tbl_top2 -
                     0.16 * inch, "Model Number")
        c.drawString(tbl_x2 + col1 + 0.06 * inch, tbl_top2 -
                     0.16 * inch, "Internet Number")
        c.drawString(tbl_x2 + col1 + col2 + 0.06 * inch,
                     tbl_top2 - 0.16 * inch, "Item Description")
        c.drawString(tbl_x2 + col1 + col2 + col3 + 0.06 * inch,
                     tbl_top2 - 0.16 * inch, "Qty Returned")
        c.drawString(tbl_x2 + col1 + col2 + col3 + col4 + 0.06 *
                     inch, tbl_top2 - 0.16 * inch, "Return Code")

        # vertical lines
        c.setStrokeColor(BLACK)
        c.line(tbl_x2 + col1, tbl_top2, tbl_x2 + col1, tbl_y2)
        c.line(tbl_x2 + col1 + col2, tbl_top2, tbl_x2 + col1 + col2, tbl_y2)
        c.line(tbl_x2 + col1 + col2 + col3, tbl_top2,
               tbl_x2 + col1 + col2 + col3, tbl_y2)
        c.line(tbl_x2 + col1 + col2 + col3 + col4, tbl_top2,
               tbl_x2 + col1 + col2 + col3 + col4, tbl_y2)

        items = order.get("items") or []
        it0 = items[0] if items else {}
        model = _safe_str(it0.get("fulfillmentSku")) or _safe_str(
            it0.get("warehouseLocation"))
        internet = _safe_str(it0.get("sku"))
        desc = _safe_str(it0.get("name"))

        c.setFont("Helvetica", 7)
        row_y = tbl_top2 - hdr_h2 - 0.18 * inch
        c.drawString(tbl_x2 + 0.06 * inch, row_y, model[:18])
        c.drawString(tbl_x2 + col1 + 0.06 * inch, row_y, internet[:18])
        c.drawString(tbl_x2 + col1 + col2 + 0.06 * inch, row_y, desc[:40])

        c.setFont("Helvetica-Bold", 7)
        c.drawString(W - margin_r - 1.65 * inch, form_top -
                     0.56 * inch, "Reason Code Options:")
        c.setFont("Helvetica", 7)
        codes = [
            "01 - Defective Merchandise",
            "09 - Damaged Merchandise",
            "12 - Late Delivery",
            "13 - Received Wrong Product",
            "14 - Changed Mind/Didn't Like",
            "15 - Ordered Wrong Product",
        ]
        cy = form_top - 0.72 * inch
        for ln in codes:
            c.drawString(W - margin_r - 1.65 * inch, cy, ln)
            cy -= 0.14 * inch

        # Footer
        c.setFont("Helvetica", 8)
        c.setFillColor(BLACK)
        c.drawString(margin_l, 0.42 * inch, "Page: 1")
        c.setFont("Helvetica-Oblique", 9)
        c.drawCentredString(
            W / 2, 0.42 * inch, "Thank you for shopping at The Home Depot and please come again soon!")

        c.showPage()
        count += 1

    c.save()
    return count


# ============================================================
# HD_SUPPLY (CONTRACT - includes returns section + PO not blank + date format)
# ============================================================
def build_hd_supply_pdf(orders: List[Dict[str, Any]], stores_map: Dict[str, str], out_path: Path) -> int:
    if not orders:
        return 0

    c = canvas.Canvas(str(out_path), pagesize=PAGE_LETTER)
    W, H = PAGE_LETTER
    margin = 0.5 * inch

    GREY = colors.HexColor("#7a7a7a")
    BLACK = colors.black
    WHITE = colors.white

    for order in orders:
        store_name = store_name_for_order(
            order, stores_map) or "HD Supply Facilities Maintenance"

        # Logo + contact block
        draw_logo_canvas(c, store_name, x=margin, y=H -
                         1.30 * inch, max_w_in=2.8, max_h_in=1.05)
        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 10)
        c.drawRightString(W - margin, H - 0.70 * inch,
                          "Phone Orders: 1.800.431.3000")
        c.drawRightString(W - margin, H - 0.90 * inch,
                          "Website Help: 1.877.694.4932")
        c.drawRightString(W - margin, H - 1.10 * inch,
                          "Email: customercare@hdsupply.com")

        # ORDER header
        y = H - 1.70 * inch
        c.setFont("Helvetica-Bold", 14)
        c.drawString(margin, y, "ORDER #:")
        c.drawString(margin + 1.35 * inch, y,
                     _safe_str(order.get("orderNumber")))

        c.setFont("Helvetica", 9)
        c.drawString(margin, y - 0.22 * inch,
                     f"ORDER DATE: {format_date_mmddyyyy(order.get('orderDate'))}")
        po_val = extract_po_number(order) or "N/A"
        c.drawString(margin, y - 0.40 * inch, f"PO NUMBER: {po_val}")

        # SHIPPED TO
        ship = order.get("shipTo") or {}
        c.setFont("Helvetica-Bold", 9)
        c.drawString(W - 3.45 * inch, y, "SHIPPED TO:")
        c.setFont("Helvetica", 9)
        lines = [
            _safe_str(ship.get("name")),
            _safe_str(ship.get("company")),
            _safe_str(ship.get("street1")),
            _safe_str(ship.get("street2")),
            f"{_safe_str(ship.get('city'))}, {_safe_str(ship.get('state'))} {_safe_str(ship.get('postalCode'))}".strip(
                " ,"),
            _safe_str(ship.get("country")),
            _safe_str(ship.get("phone")),
        ]
        lines = [ln for ln in lines if ln]
        ty = y - 0.18 * inch
        for ln in lines[:7]:
            c.drawString(W - 3.45 * inch, ty, ln[:55])
            ty -= 0.16 * inch

        # Free shipping banner
        banner_y = H - 3.05 * inch
        c.setFillColor(GREY)
        c.rect(margin, banner_y, W - 2 * margin, 0.35 * inch, fill=1, stroke=0)
        c.setFillColor(WHITE)
        c.setFont("Helvetica-Bold", 9)
        c.drawCentredString(W / 2, banner_y + 0.12 * inch,
                            "Free, next-day shipping on most orders to most areas.")

        # Items header
        tbl_top = banner_y - 0.35 * inch
        c.setFillColor(GREY)
        c.rect(margin, tbl_top, W - 2 * margin, 0.28 * inch, fill=1, stroke=0)
        c.setFillColor(WHITE)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(margin + 0.10 * inch, tbl_top + 0.08 * inch, "PART #")
        c.drawString(margin + 1.40 * inch, tbl_top + 0.08 * inch, "MFG #")
        c.drawString(margin + 2.60 * inch, tbl_top + 0.08 * inch, "QTY")
        c.drawString(margin + 3.20 * inch, tbl_top +
                     0.08 * inch, "DESCRIPTION")

        # Items rows
        yrow = tbl_top - 0.18 * inch
        c.setFillColor(BLACK)
        c.setFont("Helvetica", 9)

        for it in (order.get("items") or [])[:10]:
            part = _safe_str(it.get("fulfillmentSku")) or _safe_str(
                it.get("warehouseLocation"))
            mfg = _safe_str(it.get("sku"))
            qty = str(int(it.get("quantity", 0) or 0))
            desc = _safe_str(it.get("name"))

            c.drawString(margin + 0.10 * inch, yrow, part[:18])
            c.drawString(margin + 1.40 * inch, yrow, mfg[:18])
            c.drawRightString(margin + 3.00 * inch, yrow, qty)
            c.drawString(margin + 3.20 * inch, yrow, desc[:65])
            yrow -= 0.20 * inch

        # ========= RETURNS SECTION =========
        yret = 2.95 * inch
        c.setFont("Helvetica", 8)
        c.drawString(
            margin, yret, "This shipment may contain just a portion of your order.")
        yret -= 0.18 * inch
        c.drawString(
            margin, yret, "Download the necessary Safety Data Sheets (SDS) online today at hdsupplysolutions.com")
        yret -= 0.28 * inch

        c.setFont("Helvetica-Bold", 9)
        c.drawString(margin, yret, "RETURN INFORMATION")
        yret -= 0.18 * inch

        c.setFont("Helvetica", 8)
        txt = c.beginText(margin, yret)
        txt.setLeading(10)
        lines2 = [
            "Certain items in this order may not be returnable or may have specific return instructions. IMPORTANT - Please",
            "call us within 3 days at 1.866.455.8901 if you have an issue with your order.",
            "",
            "Please refer to our Return Policy online at hdsupplysolutions.com, in the customer support section. Note that if you",
            "paid freight to receive an item, freight charges may apply to return item.",
            "",
            "We accept products back in its original packaging up to 90 days from the date of purchase unless the product",
            "is one of the following:",
            " * Special order product",
            " * Hazardous material",
            " * Factory Direct Product",
            " * Contains a gas powered engine",
            " * Shipped outside the continental U.S.",
            " * Manufacturer's warranty as designated in our catalog",
            " * Custom cut or made-to-order product",
        ]
        for ln in lines2:
            txt.textLine(ln)
        c.drawText(txt)

        # Footer bar
        c.setFillColor(GREY)
        c.rect(margin, 0.60 * inch, W - 2 * margin,
               0.30 * inch, fill=1, stroke=0)
        c.setFillColor(WHITE)
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(W / 2, 0.70 * inch, "Thank You for Your Order!")
        c.setFillColor(BLACK)
        c.setFont("Helvetica", 8)
        c.drawRightString(W - margin, 0.50 * inch, "Page 1 of 1")

        c.showPage()

    c.save()
    return len(orders)


# ============================================================
# LOWES (CONTRACT)
# ============================================================
def _lowes_ship_method(order: Dict[str, Any]) -> str:
    carrier = _safe_str(order.get("carrierCode"))
    service = _safe_str(order.get("serviceCode"))
    if carrier and service:
        return f"{carrier} {service}"
    return service or carrier


def _addr_lines(block: Dict[str, Any]) -> List[str]:
    if not block:
        return []
    lines = [
        _safe_str(block.get("company")),
        _safe_str(block.get("name")),
        _safe_str(block.get("street1")),
        _safe_str(block.get("street2")),
        f"{_safe_str(block.get('city'))}, {_safe_str(block.get('state'))} {_safe_str(block.get('postalCode'))}".strip(
            " ,"),
        _safe_str(block.get("country")),
    ]
    return [x for x in lines if x]


def build_lowes_pdf(orders: List[Dict[str, Any]], stores_map: Dict[str, str], out_path: Path) -> int:
    if not orders:
        return 0

    c = canvas.Canvas(str(out_path), pagesize=PAGE_LETTER)
    W, H = PAGE_LETTER
    margin = 0.5 * inch

    BLACK = colors.black
    WHITE = colors.white

    def header_bar(x: float, y: float, w: float, h: float, title: str):
        c.setFillColor(BLACK)
        c.rect(x, y, w, h, fill=1, stroke=0)
        c.setFillColor(WHITE)
        c.setFont("Helvetica-Bold", 7)
        c.drawString(x + 0.10 * inch, y + 0.07 * inch, title)

    for order in orders:
        store_name = store_name_for_order(order, stores_map) or "Lowes"
        draw_logo_canvas(c, store_name, x=margin, y=H -
                         1.25 * inch, max_w_in=2.2, max_h_in=0.95)

        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 10)
        c.drawRightString(W - margin, H - 0.55 * inch, "Contact Us")
        c.setFont("Helvetica", 8)
        c.drawRightString(W - margin, H - 0.72 * inch, "Lowe's Customer Care")
        c.drawRightString(W - margin, H - 0.88 * inch,
                          "Phone: 1-800-44-LOWES (56937)")

        c.setFont("Helvetica-Bold", 12)
        c.drawCentredString(W / 2, H - 1.18 * inch,
                            "Thank you for shopping at Lowe's!")
        c.setFont("Helvetica", 9)
        c.drawCentredString(W / 2, H - 1.33 * inch,
                            "We hope you enjoy your new purchase!")

        c.setStrokeColor(colors.grey)
        c.setLineWidth(0.8)
        c.line(margin, H - 1.45 * inch, W - margin, H - 1.45 * inch)

        c.setFont("Helvetica-Oblique", 8)
        c.drawString(margin, H - 1.65 * inch, "Page 1 of 1")
        c.setFont("Helvetica-BoldOblique", 8)
        c.drawRightString(W - margin, H - 1.65 * inch,
                          "Refer to this information for all inquiries")

        col_gap = 0.18 * inch
        col_w = (W - 2 * margin - 2 * col_gap) / 3.0
        block_top = H - 1.80 * inch
        bar_h = 0.20 * inch

        x1 = margin
        x2 = margin + col_w + col_gap
        x3 = margin + 2 * (col_w + col_gap)
        y_bar = block_top - bar_h

        header_bar(x1, y_bar, col_w, bar_h, "Sold To")
        header_bar(x2, y_bar, col_w, bar_h, "Ship To")
        header_bar(x3, y_bar, col_w, bar_h, "Order Information")

        sold = order.get("billTo") or {}
        ship = order.get("shipTo") or {}
        sold_lines = _addr_lines(sold) or _addr_lines(ship)
        ship_lines = _addr_lines(ship)

        c.setFillColor(BLACK)
        c.setFont("Helvetica", 7)

        ty = y_bar - 0.12 * inch
        for ln in sold_lines[:6]:
            c.drawString(x1 + 0.10 * inch, ty, ln[:60])
            ty -= 0.14 * inch

        ty = y_bar - 0.12 * inch
        for ln in ship_lines[:6]:
            c.drawString(x2 + 0.10 * inch, ty, ln[:60])
            ty -= 0.14 * inch

        info_x_l = x3 + 0.10 * inch
        info_x_r = x3 + col_w - 0.10 * inch
        info_y = y_bar - 0.12 * inch

        def kv(label: str, value: str):
            nonlocal info_y
            c.setFont("Helvetica-Bold", 7)
            c.drawString(info_x_l, info_y, label)
            c.setFont("Helvetica", 7)
            c.drawRightString(info_x_r, info_y, (value or "")[:40])
            info_y -= 0.15 * inch

        kv("Customer Order Number:", _safe_str(order.get("orderNumber")))
        kv("PO Number:", extract_po_number(order) or "N/A")
        kv("Sales Date:", format_date_mmddyyyy(order.get("orderDate")))
        kv("Location:", _safe_str((order.get("shipTo") or {}).get("postalCode")))
        kv("Salesperson:", "")
        kv("Shipment Expectation:", "Single Shipment")
        kv("Selling Store:", "")

        c.setFont("Helvetica", 7)
        c.drawString(x1, block_top - 1.25 * inch - 0.10 * inch, "Ship Method")
        c.drawString(x1 + 0.85 * inch, block_top - 1.25 * inch -
                     0.10 * inch, _lowes_ship_method(order))

        # Merchandise table
        tbl_top = block_top - 1.25 * inch - 0.30 * inch
        tbl_x = margin
        tbl_w = W - 2 * margin
        hdr_h = 0.22 * inch

        c.setFillColor(BLACK)
        c.rect(tbl_x, tbl_top - hdr_h, tbl_w, hdr_h, fill=1, stroke=0)
        c.setFillColor(WHITE)
        c.setFont("Helvetica-Bold", 7)

        col_item = 0.85 * inch
        col_desc = 3.05 * inch
        col_model = 1.15 * inch
        col_qo = 0.85 * inch
        col_qs = tbl_w - (col_item + col_desc + col_model + col_qo)

        c.drawString(tbl_x + 0.08 * inch, tbl_top -
                     hdr_h + 0.06 * inch, "Item #")
        c.drawString(tbl_x + col_item + 0.08 * inch, tbl_top -
                     hdr_h + 0.06 * inch, "Item Description")
        c.drawString(tbl_x + col_item + col_desc + 0.08 * inch,
                     tbl_top - hdr_h + 0.06 * inch, "Model #")
        c.drawString(tbl_x + col_item + col_desc + col_model +
                     0.08 * inch, tbl_top - hdr_h + 0.06 * inch, "Qty. Ordered")
        c.drawString(tbl_x + col_item + col_desc + col_model + col_qo +
                     0.08 * inch, tbl_top - hdr_h + 0.06 * inch, "Qty. Shipped")

        c.setFillColor(colors.black)
        c.setFont("Helvetica", 7)
        y = tbl_top - hdr_h - 0.14 * inch
        for it in (order.get("items") or [])[:10]:
            item_num = _safe_str(it.get("sku"))
            desc = _safe_str(it.get("name"))
            model = _safe_str(it.get("fulfillmentSku")) or _safe_str(
                it.get("warehouseLocation"))
            qty = str(int(it.get("quantity", 0) or 0))

            c.drawString(tbl_x + 0.08 * inch, y, item_num[:12])
            c.drawString(tbl_x + col_item + 0.08 * inch, y, desc[:45])
            c.drawString(tbl_x + col_item + col_desc +
                         0.08 * inch, y, model[:15])
            c.drawRightString(tbl_x + col_item + col_desc +
                              col_model + col_qo - 0.10 * inch, y, qty)
            c.drawRightString(tbl_x + tbl_w - 0.10 * inch, y, qty)
            y -= 0.20 * inch

        # Returns box
        ret_h = 1.55 * inch
        ret_y = 0.85 * inch
        c.setStrokeColor(colors.black)
        c.setLineWidth(0.8)
        c.rect(tbl_x, ret_y, tbl_w, ret_h, fill=0, stroke=1)

        c.setFillColor(BLACK)
        c.rect(tbl_x, ret_y + ret_h - 0.22 * inch,
               tbl_w, 0.22 * inch, fill=1, stroke=0)
        c.setFillColor(WHITE)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(tbl_x + 0.10 * inch, ret_y + ret_h - 0.16 *
                     inch, "Returns and Refunds Information")

        c.setFillColor(colors.black)
        c.setFont("Helvetica", 7)
        tx = tbl_x + 0.10 * inch
        ty2 = ret_y + ret_h - 0.35 * inch
        lines = [
            "Customer satisfaction is our goal. If you are not completely satisfied with your purchase, let us know. For Return and Refund policy details and options:",
            "",
            "- Visit www.lowes.com/returns",
            "- Visit your local store. To find your nearest Lowe's store, use our store locator available online at www.lowes.com, or call our automated line at 1-800-44-LOWES (56937)",
            "- Contact Lowe's Customer Care toll free at 1-800-44-LOWES (56937)",
            "- When contacting us, please include your Customer Order Number",
        ]
        for ln in lines:
            if ln == "":
                ty2 -= 0.10 * inch
                continue
            # wrap
            words = ln.split()
            line = ""
            while words:
                w = words.pop(0)
                test = (line + " " + w).strip()
                if c.stringWidth(test, "Helvetica", 7) <= (tbl_w - 0.20 * inch):
                    line = test
                else:
                    c.drawString(tx, ty2, line)
                    ty2 -= 9
                    line = w
            if line:
                c.drawString(tx, ty2, line)
                ty2 -= 9

        c.showPage()

    c.save()
    return len(orders)


# ============================================================
# SPLIT ORDERS BY TEMPLATE
# ============================================================
def split_orders_by_template(orders: List[Dict[str, Any]], stores_map: Dict[str, str]) -> Dict[str, List[Dict[str, Any]]]:
    buckets: Dict[str, List[Dict[str, Any]]] = {
        "GENERIC": [], "HOME_DEPOT": [], "HD_SUPPLY": [], "LOWES": []}
    for o in orders:
        sn = store_name_for_order(o, stores_map)
        tmpl = resolve_template(sn)
        buckets[tmpl].append(o)
    return buckets


# ============================================================
# MAIN
# ============================================================
def main() -> None:
    dotenv_path = BASE_DIR / ".env"
    load_dotenv(dotenv_path=dotenv_path, override=True)

    acquire_lock(LOCK_PATH)
    try:
        ss_key = require_env("SHIPSTATION_API_KEY")
        ss_secret = require_env("SHIPSTATION_API_SECRET")
        auth = (ss_key, ss_secret)

        remote_dir = (os.environ.get("FTP_BASE_DIR")
                      or "/3pl/xtr/shipstation_orders/inbound/").rstrip("/")
        tag_golf = os.environ.get("TAG_GOLF", "").strip()
        tag_cabinet = os.environ.get("TAG_CABINET", "").strip()
        if not tag_golf or not tag_cabinet:
            raise ConfigError("TAG_GOLF and TAG_CABINET must be set in .env")

        logger.info("==== Packing Slips Export START ====")
        logger.info(f"TAG_GOLF={tag_golf} TAG_CABINET={tag_cabinet}")

        stores_map = fetch_stores_map(auth=auth)
        logger.info(f"Stores loaded: {len(stores_map)}")

        # Pull both tags
        orders_from_golf_call = fetch_awaiting_orders_by_tag(
            tag_golf, auth=auth)
        orders_from_cab_call = fetch_awaiting_orders_by_tag(
            tag_cabinet, auth=auth)

        # Robust split
        golf_orders, cab_orders, both_orders = split_by_tags(
            orders_from_golf_call, orders_from_cab_call, tag_golf=tag_golf, tag_cab=tag_cabinet
        )

        # Sort stable for print ops
        def sort_key(o: Dict[str, Any]) -> Tuple[int, str, str]:
            sn = store_name_for_order(o, stores_map)
            tmpl = resolve_template(sn)
            rank = {"HOME_DEPOT": 0, "HD_SUPPLY": 1,
                    "LOWES": 2, "GENERIC": 3}.get(tmpl, 99)
            return (rank, sn.lower(), _safe_str(o.get("orderNumber")))

        golf_orders.sort(key=sort_key)
        cab_orders.sort(key=sort_key)
        both_orders.sort(key=sort_key)

        ts = datetime.now().strftime("%Y%m%d_%H%M")

        def build_one_final_pdf(group_label: str, orders: List[Dict[str, Any]]) -> Optional[Path]:
            if not orders:
                return None

            buckets = split_orders_by_template(orders, stores_map)
            partials: List[Path] = []

            # Contractual first, then generic
            if buckets["HOME_DEPOT"]:
                p = EXPORT_DIR / f"__TMP_{group_label}_HOMEDEPOT_{ts}.pdf"
                n = build_home_depot_pdf(buckets["HOME_DEPOT"], stores_map, p)
                if n > 0:
                    partials.append(p)

            if buckets["HD_SUPPLY"]:
                p = EXPORT_DIR / f"__TMP_{group_label}_HDSUPPLY_{ts}.pdf"
                n = build_hd_supply_pdf(buckets["HD_SUPPLY"], stores_map, p)
                if n > 0:
                    partials.append(p)

            if buckets["LOWES"]:
                p = EXPORT_DIR / f"__TMP_{group_label}_LOWES_{ts}.pdf"
                n = build_lowes_pdf(buckets["LOWES"], stores_map, p)
                if n > 0:
                    partials.append(p)

            if buckets["GENERIC"]:
                p = EXPORT_DIR / f"__TMP_{group_label}_GENERIC_{ts}.pdf"
                n = build_generic_pdf(buckets["GENERIC"], stores_map, p)
                if n > 0:
                    partials.append(p)

            final_pdf = EXPORT_DIR / f"PACKINGSLIPS_{group_label}_{ts}.pdf"
            pages = merge_pdfs(partials, final_pdf)

            # cleanup partials
            for p in partials:
                try:
                    p.unlink(missing_ok=True)
                except Exception as e:
                    logger.warning(f"Could not delete temp pdf {p.name}: {e}")

            if pages <= 0:
                return None

            logger.info(
                f"{group_label} FINAL created: {final_pdf.name} pages={pages}")
            return final_pdf

        # Build ONLY 2 outputs (GOLF + CABINET)
        outputs: List[Path] = []
        p1 = build_one_final_pdf("GOLF", golf_orders)
        if p1:
            outputs.append(p1)
        p2 = build_one_final_pdf("CABINET", cab_orders)
        if p2:
            outputs.append(p2)

        if not outputs:
            logger.info(
                "No awaiting_shipment orders found (no PDFs uploaded).")
        else:
            for pdf_path in outputs:
                sftp_upload(
                    local_path=str(pdf_path),
                    remote_dir=remote_dir,
                    retries=4,
                    delay_sec=5,
                    timeout_sec=15,
                    ensure_dir=False,
                    atomic=True,
                )
                logger.info(f"Uploaded FINAL: {pdf_path.name} -> {remote_dir}")

        logger.info("==== Packing Slips Export END ====")

    finally:
        release_lock(LOCK_PATH)


if __name__ == "__main__":
    main()
