"""Receipts and invoices in a form an AI can read: a page as an image, and a PDF's own text."""

from __future__ import annotations

import io
import threading
from dataclasses import dataclass

import pypdfium2
from mcp.server.mcpserver.exceptions import ToolError
from PIL import Image as PILImage
from PIL import ImageOps

# More pixels than this on the long side are scaled down by Claude anyway
LONG_SIDE = 1568
MAX_TEXT = 20_000

# PDFium must not be used from two threads at the same time
_pdfium = threading.Lock()


@dataclass
class Page:
    jpeg: bytes
    pages: int
    text: str | None = None


def _jpeg(image: PILImage.Image) -> bytes:
    image = ImageOps.exif_transpose(image)
    if image.mode != "RGB":
        rgba = image.convert("RGBA")
        image = PILImage.new("RGB", rgba.size, "white")
        image.paste(rgba, mask=rgba.getchannel("A"))
    image.thumbnail((LONG_SIDE, LONG_SIDE))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=80)
    return out.getvalue()


def _pdf_page(content: bytes, number: int) -> Page:
    with _pdfium:
        pdf = pypdfium2.PdfDocument(content)
        try:
            count = len(pdf)
            if not 1 <= number <= count:
                raise ToolError(f"Sidan {number} finns inte. Antal sidor i dokumentet: {count}.")
            page = pdf[number - 1]
            text = page.get_textpage().get_text_bounded().strip()
            image = page.render(scale=LONG_SIDE / max(page.get_size())).to_pil()
            return Page(_jpeg(image), count, text[:MAX_TEXT] or None)
        finally:
            pdf.close()


def read_page(content: bytes, mime_type: str, number: int) -> Page:
    try:
        if mime_type == "application/pdf":
            return _pdf_page(content, number)
        if number != 1:
            raise ToolError("Dokumentet är en bild och har bara en sida.")
        with PILImage.open(io.BytesIO(content)) as image:
            return Page(_jpeg(image), 1)
    except (pypdfium2.PdfiumError, OSError, PILImage.DecompressionBombError) as exc:
        raise ToolError("Filen går inte att läsa. Den kan vara skadad eller låst med lösenord.") from exc
