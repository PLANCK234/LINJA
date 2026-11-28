"""Pages without a text layer: scanned books, photographed notes (REQUIREMENTS §4.15 资料的读取).

Code does not guess at the words: it draws each PDF page as a picture (PDFium, through pypdfium2:
every picture encoding a scanner uses, JBIG2 and fax included) or uses the image file as it is,
and an AI that can see reads it, formulas in LaTeX. Where PDFium cannot be loaded or fails on a
page, the picture is taken out of the page instead: pypdf with Pillow (its ``image`` extra), and
without that JPEG as it is and raw pixels written as PNG here. What still cannot be had is
reported with its reason."""

from __future__ import annotations

import logging
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
# A page with fewer letters than this is taken as a picture (a scan, maybe with a page number).
TEXTLESS = 25
MIN_SIDE = 200  # smaller pictures on a page are logos and ornaments, not the page


class NoPicture(Exception):
    """The page's picture is in a format LINJA cannot hand to a model."""


@dataclass
class Picture:
    data: bytes
    suffix: str  # ".jpg" or ".png"


def needs_reading(pages: list[str]) -> list[int]:
    """1-based numbers of the pages that carry (almost) no text."""
    return [i + 1 for i, p in enumerate(pages) if len(p.strip()) < TEXTLESS]


def is_scan(pages: list[str]) -> bool:
    """Most pages are pictures: the document has to be read from them."""
    return bool(pages) and len(needs_reading(pages)) * 2 > len(pages)


def page_count(path: Path) -> int:
    if path.suffix.lower() in IMAGE_SUFFIXES:
        return 1
    from pypdf import PdfReader

    return len(PdfReader(str(path)).pages)


def picture(path: Path, page: int) -> Picture:
    """The picture of page ``page`` (1-based): the image file itself, or the largest picture on the
    PDF page."""
    suffix = path.suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return Picture(path.read_bytes(), ".jpg" if suffix == ".jpeg" else suffix)
    try:
        return _render(path, page)
    except _NoRenderer:
        pass
    except Exception as err:  # noqa: BLE001 - untrusted file: take the picture out of the page below
        log.info("PDFium could not draw page %d: %s", page, type(err).__name__)
    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    reader = PdfReader(str(path))
    pdf_page = reader.pages[page - 1]
    try:
        # pypdf with Pillow (pypdf[image]) decodes nearly every scanner format, fax and JPEG 2000 too.
        found = _via_pillow(pdf_page)
        if found is not None:
            return found
    except Exception as err:  # noqa: BLE001 - untrusted file: try the plain way below
        log.info("pypdf could not decode a picture: %s", type(err).__name__)
    raw = _largest_image(pdf_page)
    if raw is None:
        raise NoPicture("no picture on this page")
    return _as_picture(raw)


MAX_SIDE = 2000  # longer sides are scaled down: enough to read small print, not more to send
DPI = 150  # small print and subscripts stay legible; 200 read no better on a real book (2026-11-28)
GREY_SPREAD = 12  # a drawn page whose colours differ less than this is sent as grey


class _NoRenderer(Exception):
    """pypdfium2 is not installed or its library does not load on this system (macOS before 13)."""


def method() -> str:
    """How pages become pictures here; a file read with a weaker way is tried again with a better one."""
    try:
        import pypdfium2  # noqa: F401
    except (ImportError, OSError):
        return "pypdf"
    return "pdfium"


def _render(path: Path, page: int) -> Picture:
    """The whole page drawn as it looks, whatever encodes its pictures."""
    try:
        import pypdfium2 as pdfium
    except (ImportError, OSError) as err:
        raise _NoRenderer from err
    import io

    pdf = pdfium.PdfDocument(str(path))
    try:
        sheet = pdf[page - 1]
        width, height = sheet.get_size()
        scale = min(DPI / 72, MAX_SIDE / max(1.0, width, height))
        im = sheet.render(scale=scale).to_pil()
        sheet.close()
    finally:
        pdf.close()
    out = io.BytesIO()
    if _is_grey(im):
        im.convert("L").save(out, format="PNG", optimize=True)
        return Picture(out.getvalue(), ".png")
    im.convert("RGB").save(out, format="JPEG", quality=85)
    return Picture(out.getvalue(), ".jpg")


def _is_grey(im: Any) -> bool:
    small = im.convert("RGB").resize((96, 96))
    return all(max(px) - min(px) < GREY_SPREAD for px in small.get_flattened_data())


def _via_pillow(page: Any) -> Picture | None:
    import io

    best, area = None, 0
    for img in page.images:
        im = img.image
        if im is None or min(im.size) < MIN_SIDE:
            continue
        if im.size[0] * im.size[1] > area:
            best, area = img, im.size[0] * im.size[1]
    if best is None:
        return None
    im = best.image
    if best.name.lower().endswith((".jpg", ".jpeg")) and max(im.size) <= MAX_SIDE and im.mode in ("L", "RGB"):
        return Picture(best.data, ".jpg")
    im = im.convert("L" if im.mode in ("1", "L", "LA", "I", "I;16") else "RGB")
    if max(im.size) > MAX_SIDE:
        scale = MAX_SIDE / max(im.size)
        im = im.resize((max(1, int(im.size[0] * scale)), max(1, int(im.size[1] * scale))))
    out = io.BytesIO()
    im.save(out, format="PNG", optimize=True)
    return Picture(out.getvalue(), ".png")


def _largest_image(page: Any) -> Any:
    best, area = None, 0
    seen: set[int] = set()

    def walk(resources: Any, depth: int) -> None:
        nonlocal best, area
        if depth > 3 or resources is None:
            return
        xobjects = resources.get("/XObject")
        if xobjects is None:
            return
        xobjects = xobjects.get_object()
        for name in xobjects:
            obj = xobjects[name].get_object()
            if id(obj) in seen:
                continue
            seen.add(id(obj))
            sub = obj.get("/Subtype")
            if sub == "/Image":
                w, h = int(obj.get("/Width", 0)), int(obj.get("/Height", 0))
                if min(w, h) >= MIN_SIDE and w * h > area:
                    best, area = obj, w * h
            elif sub == "/Form":  # some scanners wrap the page picture in a form
                walk(obj.get("/Resources"), depth + 1)

    walk(page.get("/Resources"), 0)
    return best


def _filters(obj: Any) -> list[str]:
    raw = obj.get("/Filter")
    if raw is None:
        return []
    raw = raw.get_object() if hasattr(raw, "get_object") else raw
    return [str(f) for f in raw] if isinstance(raw, list) else [str(raw)]


def _as_picture(obj: Any) -> Picture:
    filters = _filters(obj)
    if filters and filters[-1] == "/DCTDecode":
        # pypdf removes any outer filters and leaves the JPEG as it is.
        return Picture(obj.get_data(), ".jpg")
    unsupported = {"/JBIG2Decode": "JBIG2", "/CCITTFaxDecode": "CCITT fax", "/JPXDecode": "JPEG 2000"}
    for f in filters:
        if f in unsupported:
            raise NoPicture(f"the page picture is {unsupported[f]}")
    width, height = int(obj["/Width"]), int(obj["/Height"])
    bits = int(obj.get("/BitsPerComponent", 1 if obj.get("/ImageMask") else 8))
    data = obj.get_data()
    space = _colour_space(obj)
    if space[0] == "indexed":
        _, base, palette = space
        return Picture(_png(width, height, bits, 3, data, palette=_rgb_palette(base, palette)), ".png")
    channels = space[1]
    if channels == 4:  # CMYK: models take RGB; a plain conversion is enough for reading
        data, channels = _cmyk_to_rgb(data, bits), 3
    decode = obj.get("/Decode")
    if channels == 1 and decode is not None and [float(x) for x in decode][:2] == [1.0, 0.0]:
        data = bytes(255 - b for b in data)  # black is 1 in this picture; PNG has black as 0
    # A stencil mask paints its 0 bits by default, as PNG draws 0 black: nothing to turn round.
    return Picture(_png(width, height, bits, channels, data), ".png")


def _colour_space(obj: Any) -> tuple[Any, ...]:
    raw = obj.get("/ColorSpace")
    if obj.get("/ImageMask") or raw is None:
        return ("plain", 1)
    raw = raw.get_object()
    if isinstance(raw, list):
        kind = str(raw[0])
        if kind == "/Indexed":
            base = _colour_space_of(raw[1].get_object() if hasattr(raw[1], "get_object") else raw[1])
            lookup = raw[3].get_object()
            table = lookup.get_data() if hasattr(lookup, "get_data") else bytes(str(lookup), "latin-1")
            return ("indexed", base, table)
        if kind == "/ICCBased":
            return ("plain", int(raw[1].get_object().get("/N", 3)))
        return ("plain", _colour_space_of(raw))
    return ("plain", _colour_space_of(raw))


def _colour_space_of(raw: Any) -> int:
    name = str(raw[0] if isinstance(raw, list) else raw)
    if name == "/ICCBased" and isinstance(raw, list):
        return int(raw[1].get_object().get("/N", 3))
    return {"/DeviceGray": 1, "/CalGray": 1, "/DeviceCMYK": 4}.get(name, 3)


def _rgb_palette(channels: int, table: bytes) -> bytes:
    if channels == 1:
        return b"".join(bytes((v, v, v)) for v in table)
    if channels == 4:
        return _cmyk_to_rgb(table, 8)
    return table


def _cmyk_to_rgb(data: bytes, bits: int) -> bytes:
    if bits != 8:
        raise NoPicture("the page picture is CMYK with unusual depth")
    out = bytearray()
    for i in range(0, len(data) - 3, 4):
        c, m, y, k = data[i : i + 4]
        out += bytes((255 - min(255, c + k), 255 - min(255, m + k), 255 - min(255, y + k)))
    return bytes(out)


def _png(width: int, height: int, bits: int, channels: int, data: bytes, palette: bytes | None = None) -> bytes:
    """A PNG from raw rows (no dependency): grey, RGB or a palette, 1-8 bits."""
    if bits not in (1, 2, 4, 8):
        raise NoPicture(f"the page picture has {bits} bits per colour")
    if palette is not None:
        colour, samples = 3, 1
    else:
        colour, samples = (0, 1) if channels == 1 else (2, 3)
        if channels not in (1, 3):
            raise NoPicture(f"the page picture has {channels} colours per pixel")
    row = (width * bits * samples + 7) // 8
    if len(data) < row * height:
        raise NoPicture("the page picture is shorter than its size says")
    raw = b"".join(b"\x00" + data[y * row : (y + 1) * row] for y in range(height))

    def chunk(tag: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, bits, colour, 0, 0, 0))
    if palette is not None:
        out += chunk(b"PLTE", palette[: 3 * 256])
    return out + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
