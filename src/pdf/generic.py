from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple, Optional

from reportlab.lib.pagesizes import letter as PAGE_LETTER
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle

from ..dates import format_date_mmddyyyy
from ..orders import _safe_str, store_name_for_order, ship_to_lines, build_code128_barcode
from ..logos import draw_logo_canvas
from .common import wrap_center_lines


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

XTREME_COMPANY_BLOCK = [
    "Xtreme Mats, LLC.",
    "3040 Shelby Industrial Dr",
    "Suite 200",
    "Apopka, FL 32703",
    "4073920950",
]


# ---------------------------
# Layout knobs (move blocks)
# ---------------------------
@dataclass(frozen=True)
class PackingSlipLayout:
    # Page / margins
    margin_in: float = 0.55

    # Top bar
    top_bar_y_from_top_in: float = 0.55
    top_bar_h_in: float = 0.42
    top_title_y_from_top_in: float = 0.38

    # Company block
    company_block_y_from_top_in: float = 0.85
    company_line_gap_in: float = 0.16
    company_title_gap_in: float = 0.18

    # Logo block (RIGHT)
    logo_x_from_right_in: float = 0.55
    logo_y_from_top_in: float = 1.45
    logo_max_w_in: float = 2.10
    logo_max_h_in: float = 1.05

    # Ship-to and order-info blocks
    shipto_label_x_offset_in: float = 0.35
    shipto_value_x_offset_in: float = 1.20
    shipto_label_y_from_top_in: float = 1.85
    shipto_value_y_from_top_in: float = 2.02
    shipto_line_gap_in: float = 0.16

    orderinfo_x_from_right_in: float = 2.55
    orderinfo_y_from_top_in: float = 2.02
    orderinfo_row_gap_in: float = 0.18
    orderinfo_value_x_offset_in: float = 0.95

    # Items table
    table_top_y_from_top_in: float = 3.15
    table_header_h_in: float = 0.28
    table_header_text_y_offset_in: float = 0.20
    table_rows_start_gap_in: float = 0.45
    table_row_min_gap_in: float = 0.22
    table_line_after_rows_pad_in: float = 0.10

    # Table column widths
    col_mpn_in: float = 0.85
    col_qty_in: float = 0.45

    # Item column: make wider, and allow dynamic widening
    col_item_in: float = 1.60         # base
    col_item_max_in: float = 2.30     # cap so Description doesn't vanish
    col_desc_min_in: float = 2.40     # minimum Description width

    # Table fonts
    table_header_font_size: int = 9
    table_row_font_size: int = 8
    table_row_leading: int = 9

    # Support block
    support_font_size: int = 8
    support_leading: int = 10
    support_max_width_pad_in: float = 0.0

    # Barcode block (BOTTOM CENTER)
    barcode_w_in: float = 4.0
    barcode_y_in: float = 0.65
    barcode_reserved_h_in: float = 0.85

    # Spacing between support block and barcode
    support_to_barcode_gap_in: float = 0.35

    # If True: place support block dynamically between under-table content and barcode reserve
    support_dynamic: bool = True

    # If support_dynamic is False, use this fixed anchor (distance from bottom)
    support_fixed_top_from_bottom_in: float = 3.85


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


def _fit_paragraph_max_height(text: str, style: ParagraphStyle, max_w: float, max_h: float) -> Paragraph:
    """
    Wrap with Paragraph, but truncate with ellipsis until it fits within max_h.
    (Used for Description only; max 1–2 lines.)
    """
    text = text or ""
    p = Paragraph(text, style)
    _, h = p.wrap(max_w, 1000)
    if h <= max_h:
        return p

    ell = "…"
    lo, hi = 0, len(text)
    best = ell

    while lo <= hi:
        mid = (lo + hi) // 2
        cand = (text[:mid].rstrip() + ell) if mid > 0 else ell
        p2 = Paragraph(cand, style)
        _, h2 = p2.wrap(max_w, 1000)
        if h2 <= max_h:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1

    return Paragraph(best, style)


def _draw_items_table(
    c: canvas.Canvas,
    *,
    order: Dict[str, Any],
    W: float,
    H: float,
    margin: float,
    layout: PackingSlipLayout,
    GREY_BAR,
    BLACK,
) -> float:
    tbl_x = margin
    tbl_w = W - 2 * margin
    tbl_top = H - layout.table_top_y_from_top_in * inch

    # top line above header
    c.setStrokeColor(colors.HexColor("#9a9a9a"))
    c.setLineWidth(0.8)
    c.line(tbl_x, tbl_top, tbl_x + tbl_w, tbl_top)

    # header background
    c.setFillColor(GREY_BAR)
    c.rect(
        tbl_x,
        tbl_top - layout.table_header_h_in * inch,
        tbl_w,
        layout.table_header_h_in * inch,
        fill=1,
        stroke=0,
    )

    # header labels
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", layout.table_header_font_size)

    # ---- Columns (Item widened; Description reduced)
    col_mpn = layout.col_mpn_in * inch
    col_qty = layout.col_qty_in * inch

    # Base from layout
    col_item = layout.col_item_in * inch

    # Dynamic widen Item to fit the widest SKU among first 10 rows (with padding)
    rows = _generic_items_rows(order)
    row_font = "Helvetica"
    row_fs = layout.table_row_font_size

    max_item_needed = 0.0
    for _mpn, _qty, _item, _desc in rows[:10]:
        _item = _item or ""
        w = c.stringWidth(_item, row_font, row_fs)
        if w > max_item_needed:
            max_item_needed = w

    item_needed_with_pad = max_item_needed + (0.20 * inch)
    col_item = max(col_item, item_needed_with_pad)
    col_item = min(col_item, layout.col_item_max_in * inch)

    # Description is remainder, but not less than minimum
    col_desc = tbl_w - (col_mpn + col_qty + col_item)
    min_desc = layout.col_desc_min_in * inch
    if col_desc < min_desc:
        deficit = min_desc - col_desc
        col_item = max(col_item - deficit, layout.col_item_in * inch)
        col_desc = tbl_w - (col_mpn + col_qty + col_item)

    header_y = tbl_top - layout.table_header_text_y_offset_in * inch
    c.drawString(tbl_x + 0.10 * inch, header_y, "MPN")
    c.drawString(tbl_x + col_mpn + 0.10 * inch, header_y, "Qty")
    c.drawString(tbl_x + col_mpn + col_qty + 0.10 * inch, header_y, "Item")
    c.drawString(tbl_x + col_mpn + col_qty + col_item +
                 0.10 * inch, header_y, "Description")

    # rows
    c.setFillColor(BLACK)

    row_leading = layout.table_row_leading
    c.setFont(row_font, row_fs)

    row_y = tbl_top - layout.table_rows_start_gap_in * inch

    # Description: 1–2 lines max
    desc_style = ParagraphStyle(
        "desc",
        fontName=row_font,
        fontSize=row_fs,
        leading=row_leading,
    )

    # Available widths per column (padding inside)
    # (MPN/Item: single-line; Description: wrapped)
    max_desc_w = max(10, col_desc - 0.20 * inch)
    max_desc_h = 2 * row_leading  # 2 lines

    for mpn, qty, item, desc in rows[:10]:
        mpn = mpn or ""
        item = item or ""
        desc = desc or ""

        # Description: wrap 1–2 lines, truncate with ellipsis if needed
        p = _fit_paragraph_max_height(desc, desc_style, max_desc_w, max_desc_h)
        _, ph = p.wrap(max_desc_w, 1000)

        # draw columns (fixed font size; no truncation logic here)
        c.drawString(tbl_x + 0.10 * inch, row_y, mpn)
        c.drawRightString(tbl_x + col_mpn + col_qty - 0.10 * inch, row_y, qty)
        c.drawString(tbl_x + col_mpn + col_qty + 0.10 * inch, row_y, item)

        p.drawOn(
            c,
            tbl_x + col_mpn + col_qty + col_item + 0.10 * inch,
            row_y - (ph - row_fs),
        )

        row_advance = max(layout.table_row_min_gap_in * inch, ph)
        row_y -= row_advance

    # bottom line after rows
    c.setStrokeColor(colors.HexColor("#9a9a9a"))
    c.setLineWidth(0.8)
    c.line(
        tbl_x,
        row_y + layout.table_line_after_rows_pad_in * inch,
        tbl_x + tbl_w,
        row_y + layout.table_line_after_rows_pad_in * inch,
    )

    return row_y


def build_generic_pdf(
    orders: List[Dict[str, Any]],
    stores_map: Dict[str, str],
    out_path: Path,
    *,
    layout: Optional[PackingSlipLayout] = None,
) -> int:
    """
    Includes requested conditions:
      - Remove: Shipments, User, Ship Date (right-side order info).
      - Remove: shipment method / tracking line below items table (e.g., "ups ups_ground").
      - Keep Description wrap to max 1–2 lines (with ellipsis if needed).
      - Make Item (SKU) column wider; take width from Description.
      - Barcode centered using actual barcode width.
      - Margins/overall page coordinates unchanged (only internal table column allocation).
    """
    if not orders:
        return 0

    layout = layout or PackingSlipLayout()

    c = canvas.Canvas(str(out_path), pagesize=PAGE_LETTER)
    W, H = PAGE_LETTER
    margin = layout.margin_in * inch

    GREY_BAR = colors.HexColor("#6f6f6f")
    BLACK = colors.black

    for order in orders:
        store_name = store_name_for_order(order, stores_map) or ""
        order_number = _safe_str(order.get("orderNumber"))
        order_date = format_date_mmddyyyy(order.get("orderDate"))

        # ===== Top grey bar
        top_bar_y = H - layout.top_bar_y_from_top_in * inch
        c.setFillColor(GREY_BAR)
        c.rect(0, top_bar_y, W, layout.top_bar_h_in * inch, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 12)
        c.drawCentredString(
            W / 2, H - layout.top_title_y_from_top_in * inch, "Packing Slip")

        # ===== Company block (left)
        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 12)
        y = H - layout.company_block_y_from_top_in * inch
        c.drawString(margin, y, XTREME_COMPANY_BLOCK[0])
        c.setFont("Helvetica", 9)
        y -= layout.company_title_gap_in * inch
        for line in XTREME_COMPANY_BLOCK[1:]:
            c.drawString(margin, y, line)
            y -= layout.company_line_gap_in * inch

        # ===== Store logo (right)
        draw_logo_canvas(
            c,
            store_name,
            x=W - (layout.logo_x_from_right_in * inch) -
            layout.logo_max_w_in * inch,
            y=H - layout.logo_y_from_top_in * inch,
            max_w_in=layout.logo_max_w_in,
            max_h_in=layout.logo_max_h_in,
        )

        # ===== Ship To block (left)
        ship_lines = ship_to_lines(order)

        c.setFont("Helvetica-Bold", 9)
        c.drawString(
            margin + layout.shipto_label_x_offset_in * inch,
            H - layout.shipto_label_y_from_top_in * inch,
            "Ship To:",
        )
        c.setFont("Helvetica", 9)
        ty = H - layout.shipto_value_y_from_top_in * inch
        for ln in ship_lines[:6]:
            c.drawString(margin + layout.shipto_value_x_offset_in *
                         inch, ty, (ln or "")[:60])
            ty -= layout.shipto_line_gap_in * inch

        # ===== Order info block (right) - only Order # and Date
        rx = W - margin - layout.orderinfo_x_from_right_in * inch
        ry = H - layout.orderinfo_y_from_top_in * inch
        gap = layout.orderinfo_row_gap_in * inch

        c.setFont("Helvetica-Bold", 9)
        c.drawString(rx, ry, "Order #")
        c.setFont("Helvetica", 9)
        c.drawString(rx + layout.orderinfo_value_x_offset_in *
                     inch, ry, order_number)

        c.setFont("Helvetica-Bold", 9)
        c.drawString(rx, ry - 2 * gap, "Date")
        c.setFont("Helvetica", 9)
        c.drawString(rx + layout.orderinfo_value_x_offset_in *
                     inch, ry - 2 * gap, order_date)

        # ===== Items table (Item widened, Description reduced)
        row_y = _draw_items_table(
            c,
            order=order,
            W=W,
            H=H,
            margin=margin,
            layout=layout,
            GREY_BAR=GREY_BAR,
            BLACK=BLACK,
        )

        # ===== Barcode bottom center
        bc = build_code128_barcode(order_number)
        bc_y = layout.barcode_y_in * inch
        if bc:
            bc_w = float(getattr(bc, "width", 0.0) or 0.0)
            if bc_w <= 0:
                bc_w = layout.barcode_w_in * inch
            bc_x = (W - bc_w) / 2
            bc.drawOn(c, bc_x, bc_y)

        # ===== Support block centered
        center_x = W / 2
        c.setFillColor(BLACK)

        max_width = (W - 2 * margin) - (layout.support_max_width_pad_in * inch)

        if layout.support_dynamic:
            bottom_text_limit = bc_y + layout.barcode_reserved_h_in * \
                inch + layout.support_to_barcode_gap_in * inch
            preferred_top = row_y - 0.45 * inch
            min_top = bottom_text_limit + 2.75 * inch
            support_top_y = max(preferred_top, min_top)
        else:
            support_top_y = layout.support_fixed_top_from_bottom_in * inch

        _ = wrap_center_lines(
            c,
            GENERIC_SUPPORT_BLOCK_TEXT,
            center_x=center_x,
            y_top=support_top_y,
            max_width=max_width,
            font_size=layout.support_font_size,
            leading=layout.support_leading,
        )

        c.showPage()

    c.save()
    return len(orders)
