import os
import logging
from pathlib import Path
from typing import Optional

from PIL import Image as PILImage, ImageChops
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader

from .config import BASE_DIR, EXPORT_DIR

logger = logging.getLogger("packing_slips")

STORE_LOGO_FILE = {
    "Xtreme Mats": "xtreme.png",
    "Xtreme Mats VIP": "xtreme.png",
    "Xtreme Mats eBay 2.0": "ebay.png",
    "Amazon CA": "amazonca.png",
    "Amazon MX": "amazonmx.png",
    "Amazon Store": "amazon.png",
    "Bed Bath and Beyond": "bedbathandbeyond.png",
    "HD Pro": "homedepot.png",
    "HD Supply Facilities Maintenance": "hdsupply.png",
    "Houzz": "houzz.png",
    "Lowes": "lowes.png",
    "The Home Depot": "homedepot.png",
    "Walmart Marketplace": "walmart.png",
    "Wayfair": "wayfair.png",
}


def logo_dir() -> Path:
    p = (os.environ.get("LOGO_DIR") or "").strip()
    return Path(p) if p else (BASE_DIR / "logos")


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
