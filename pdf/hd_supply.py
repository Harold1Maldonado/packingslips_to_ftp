from pathlib import Path
from typing import Any, Dict, List

from reportlab.lib.pagesizes import letter as PAGE_LETTER
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.pdfgen import canvas

from ..dates import format_date_mmddyyyy
from ..src.orders import _safe_str, store_name_for_order, extract_po_number, ship_to_lines
from ..src.logos import draw_logo_canvas
from .common import draw_qr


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
            right_x + right_w / 2,
            rp_top - 0.33 * inch,
            "visit: https://www.homedepot.com/Return_Policy",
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
        draw_qr(c, "https://www.homedepot.com/Return_Policy", qr_x, qr_y, qr_size)

        c.setFont("Helvetica-Bold", 9)
        c.drawCentredString(right_x + right_w / 2,
                            panel_bottom + 0.95 * inch, "**IMPORTANT**")
        c.setFont("Helvetica", 7)
        imp = (
            "Federal law prohibits items that use flammable liquids or gas from being returned through the mail. "
            "Custom-made products, such as paint samples and custom-cut blinds, are not eligible for return."
        )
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
