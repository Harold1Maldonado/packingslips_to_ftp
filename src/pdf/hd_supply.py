from pathlib import Path
from typing import Any, Dict, List

from reportlab.lib.pagesizes import letter as PAGE_LETTER
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.pdfgen import canvas

from ..dates import format_date_mmddyyyy
from ..orders import _safe_str, store_name_for_order, extract_po_number
from ..logos import draw_logo_canvas


def build_hd_supply_pdf(
    orders: List[Dict[str, Any]],
    stores_map: Dict[str, str],
    out_path: Path,
) -> int:
    if not orders:
        return 0

    c = canvas.Canvas(str(out_path), pagesize=PAGE_LETTER)
    W, H = PAGE_LETTER
    margin = 0.5 * inch

    GREY = colors.HexColor("#7a7a7a")
    BLACK = colors.black
    WHITE = colors.white

    pages = 0

    for order in orders:
        store_name = (
            store_name_for_order(order, stores_map)
            or "HD Supply Facilities Maintenance"
        )

        # ---------------- HEADER ----------------
        draw_logo_canvas(
            c,
            store_name,
            x=margin,
            y=H - 1.30 * inch,
            max_w_in=2.8,
            max_h_in=1.05,
        )

        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 10)
        c.drawRightString(W - margin, H - 0.70 * inch,
                          "Phone Orders: 1.800.431.3000")
        c.drawRightString(W - margin, H - 0.90 * inch,
                          "Website Help: 1.877.694.4932")
        c.drawRightString(W - margin, H - 1.10 * inch,
                          "Email: customercare@hdsupply.com")

        # ---------------- ORDER HEADER ----------------
        y = H - 1.70 * inch
        c.setFillColor(BLACK)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(margin, y, "ORDER #:")
        c.drawString(margin + 1.35 * inch, y,
                     _safe_str(order.get("orderNumber")))

        c.setFont("Helvetica", 9)
        c.drawString(
            margin,
            y - 0.22 * inch,
            f"ORDER DATE: {format_date_mmddyyyy(order.get('orderDate'))}",
        )

        po_val = extract_po_number(order) or "N/A"
        c.drawString(margin, y - 0.40 * inch, f"PO NUMBER: {po_val}")

        # ---------------- SHIPPED TO ----------------
        ship = order.get("shipTo") or {}

        c.setFont("Helvetica-Bold", 9)
        c.drawString(W - 3.45 * inch, y, "SHIPPED TO:")

        c.setFont("Helvetica", 9)
        ship_lines = [
            _safe_str(ship.get("name")),
            _safe_str(ship.get("company")),
            _safe_str(ship.get("street1")),
            _safe_str(ship.get("street2")),
            f"{_safe_str(ship.get('city'))}, {_safe_str(ship.get('state'))} {_safe_str(ship.get('postalCode'))}".strip(
                " ,"),
            _safe_str(ship.get("country")),
            _safe_str(ship.get("phone")),
        ]
        ship_lines = [ln for ln in ship_lines if ln]

        ty = y - 0.18 * inch
        for ln in ship_lines[:7]:
            c.drawString(W - 3.45 * inch, ty, ln[:55])
            ty -= 0.16 * inch

        # ---------------- FREE SHIPPING BANNER ----------------
        banner_y = H - 3.05 * inch
        c.setFillColor(GREY)
        c.rect(margin, banner_y, W - 2 * margin, 0.35 * inch, fill=1, stroke=0)

        c.setFillColor(WHITE)
        c.setFont("Helvetica-Bold", 9)
        c.drawCentredString(
            W / 2,
            banner_y + 0.12 * inch,
            "Free, next-day shipping on most orders to most areas.",
        )

        # ---------------- ITEMS HEADER ----------------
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

        # ---------------- ITEMS ROWS ----------------
        yrow = tbl_top - 0.18 * inch
        c.setFillColor(BLACK)
        c.setFont("Helvetica", 9)

        items = order.get("items") or []
        for it in items[:10]:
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

        # ---------------- RETURNS SECTION ----------------
        FOOTER_Y = 0.60 * inch
        FOOTER_H = 0.30 * inch
        FOOTER_TOP = FOOTER_Y + FOOTER_H
        PADDING_ABOVE_FOOTER = 0.12 * inch

        yret = 2.95 * inch
        c.setFillColor(BLACK)
        c.setFont("Helvetica", 8)
        c.drawString(
            margin,
            yret,
            "This shipment may contain just a portion of your order.",
        )
        yret -= 0.18 * inch
        c.drawString(
            margin,
            yret,
            "Download the necessary Safety Data Sheets (SDS) online today at hdsupplysolutions.com",
        )
        yret -= 0.28 * inch

        c.setFont("Helvetica-Bold", 9)
        c.drawString(margin, yret, "RETURN INFORMATION")
        yret -= 0.18 * inch

        c.setFont("Helvetica", 8)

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

        leading = 10
        block_height_pts = leading * (len(lines2) - 1)
        block_height_in = (block_height_pts / 72.0) * inch

        min_bottom_y = FOOTER_TOP + PADDING_ABOVE_FOOTER
        if (yret - block_height_in) < min_bottom_y:
            yret = min_bottom_y + block_height_in

        txt = c.beginText(margin, yret)
        txt.setLeading(leading)
        for ln in lines2:
            txt.textLine(ln)
        c.drawText(txt)

        # ---------------- FOOTER ----------------
        c.setFillColor(GREY)
        c.rect(0, FOOTER_Y, W, FOOTER_H, fill=1, stroke=0)

        c.setFillColor(WHITE)
        c.setFont("Helvetica-Bold", 9)
        c.drawCentredString(
            W / 2,
            FOOTER_Y + 0.10 * inch,
            "Thank you for your order from HD Supply Facilities Maintenance.",
        )

        c.showPage()
        pages += 1

    c.save()
    return pages
