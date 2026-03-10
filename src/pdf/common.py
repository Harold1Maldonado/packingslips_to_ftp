import logging
from typing import List, Tuple
from reportlab.pdfgen import canvas
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.graphics import renderPDF

logger = logging.getLogger("packing_slips")


def wrap_center_lines(
    c: canvas.Canvas,
    lines: List[Tuple[str, bool]],
    center_x: float,
    y_top: float,
    max_width: float,
    font_size: int = 8,
    leading: float = 10,
) -> float:
    y = y_top
    for text, bold in lines:
        if not text:
            y -= leading * 0.6
            continue

        font = "Helvetica-Bold" if bold else "Helvetica"
        c.setFont(font, font_size)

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


def draw_qr(c: canvas.Canvas, url: str, x: float, y: float, size_pt: float) -> None:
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
