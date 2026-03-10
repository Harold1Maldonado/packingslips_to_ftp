from pathlib import Path
from typing import Any, Dict, List

from reportlab.lib.pagesizes import letter as PAGE_LETTER
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.pdfgen import canvas

from ..dates import format_date_mmddyyyy
from ..orders import _safe_str, store_name_for_order, extract_po_number
from ..logos import draw_logo_canvas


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

        draw_logo_canvas(
            c,
            store_name,
            x=margin,
            y=H - 1.25 * inch,
            max_w_in=2.2,
            max_h_in=0.95,
        )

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
        col_qs = tbl_w - (col_item + col_desc + col_model)

        c.drawString(tbl_x + 0.08 * inch, tbl_top -
                     hdr_h + 0.06 * inch, "Item #")

        c.drawString(tbl_x + col_item + 0.08 * inch, tbl_top -
                     hdr_h + 0.06 * inch, "Item Description")

        c.drawString(
            tbl_x + col_item + col_desc + 0.08 * inch,
            tbl_top - hdr_h + 0.06 * inch,
            "Model #",
        )

        c.drawRightString(
            tbl_x + tbl_w - 0.10 * inch,
            tbl_top - hdr_h + 0.06 * inch,
            "Qty. Shipped",
        )

        c.setFillColor(colors.black)
        c.setFont("Helvetica", 7)

        y = tbl_top - hdr_h - 0.14 * inch

        for it in (order.get("items") or [])[:10]:

            item_num = _safe_str(it.get("sku"))
            desc = _safe_str(it.get("name"))

            model = _safe_str(it.get("fulfillmentSku")) or _safe_str(
                it.get("warehouseLocation")
            )

            qty = str(int(it.get("quantity", 0) or 0))

            c.drawString(tbl_x + 0.08 * inch, y, item_num[:12])
            c.drawString(tbl_x + col_item + 0.08 * inch, y, desc[:45])
            c.drawString(tbl_x + col_item + col_desc +
                         0.08 * inch, y, model[:15])

            c.drawRightString(tbl_x + tbl_w - 0.10 * inch, y, qty)

            y -= 0.20 * inch

        ret_h = 1.55 * inch
        ret_y = 0.85 * inch

        info_h = 0.75 * inch
        info_y = ret_y + ret_h

        c.setStrokeColor(colors.black)
        c.setLineWidth(0.8)
        c.rect(tbl_x, info_y, tbl_w, info_h, fill=0, stroke=1)

        c.setFont("Helvetica", 7)
        c.setFillColor(colors.black)

        tx = tbl_x + 0.10 * inch
        ty_info = info_y + info_h - 0.18 * inch

        pre_lines = [
            "If you ordered more than the above-shown item(s), the rest of your items will be shipped and billed separately. A separate shipping document will be enclosed with that portion of your order.",
            "",
            "Check the status of your order by signing in to your mylowes account on Lowes.com and select Purchases.",
        ]

        for ln in pre_lines:

            if ln == "":
                ty_info -= 0.10 * inch
                continue

            words = ln.split()
            line = ""

            while words:

                w = words.pop(0)
                test = (line + " " + w).strip()

                if c.stringWidth(test, "Helvetica", 7) <= (tbl_w - 0.20 * inch):
                    line = test
                else:
                    c.drawString(tx, ty_info, line)
                    ty_info -= 9
                    line = w

            if line:
                c.drawString(tx, ty_info, line)
                ty_info -= 9

        c.setStrokeColor(colors.black)
        c.setLineWidth(0.8)
        c.rect(tbl_x, ret_y, tbl_w, ret_h, fill=0, stroke=1)

        c.setFillColor(BLACK)
        c.rect(tbl_x, ret_y + ret_h - 0.22 * inch,
               tbl_w, 0.22 * inch, fill=1, stroke=0)

        c.setFillColor(WHITE)
        c.setFont("Helvetica-Bold", 10)

        c.drawString(
            tbl_x + 0.10 * inch,
            ret_y + ret_h - 0.16 * inch,
            "Returns and Refunds Information",
        )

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
