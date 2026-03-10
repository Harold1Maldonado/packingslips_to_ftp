from pathlib import Path
from typing import List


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
