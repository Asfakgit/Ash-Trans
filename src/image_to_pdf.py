"""Image to PDF: turn photos and pictures into PDF pages with PyMuPDF.

One image is decoded at a time, and the combined PDF is written to disk every few
pages, so memory stays low even for 100+ phone photos.
"""
from __future__ import annotations

import base64
import io
import logging
import re
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, List, Optional, Sequence, Tuple

import pymupdf
from PIL import Image, ImageOps, ImageSequence

logger = logging.getLogger(__name__)

try:  # HEIC/HEIF (iPhone photos)
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_AVAILABLE = True
except Exception:  # pragma: no cover - optional dependency missing
    HEIF_AVAILABLE = False
    logger.warning("pillow-heif is not installed: HEIC/HEIF images cannot be read")

# Phone photos can be huge; this only guards against decompression bombs.
Image.MAX_IMAGE_PIXELS = 250_000_000

SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".heic", ".heif"}
UNSUPPORTED_MESSAGE = (
    "This file type is not supported. Please upload JPG, PNG, WEBP, BMP, GIF, TIFF, or HEIC images."
)

PAGE_SIZES = {"A4": (595.28, 841.89), "Letter": (612.0, 792.0)}  # points, portrait
MM = 72 / 25.4
MARGINS = {"None": 0.0, "Small": 10 * MM, "Large": 20 * MM}
MAX_PAGE_SIDE = 14400.0           # largest page PDF readers accept (200 in)
COMPRESSED_MAX_SIDE = 2000
COMPRESSED_JPEG_QUALITY = 75
HIGH_JPEG_QUALITY = 95
FLUSH_EVERY_PAGES = 10            # write the combined PDF to disk this often
_PHOTO_FORMATS = {"JPEG", "MPO", "HEIF", "HEIC", "AVIF", "WEBP"}


@dataclass
class Options:
    page_size: str = "A4"                      # "A4" | "Letter" | "Fit to image"
    orientation: str = "Auto"                  # "Auto" | "Portrait" | "Landscape"
    margin: str = "Small"                      # "None" | "Small" | "Large"
    output: str = "One PDF with all images"    # or "Separate PDF for each image"
    quality: str = "High"                      # "High" | "Compressed"

    @property
    def separate(self) -> bool:
        return self.output.startswith("Separate")

    @property
    def compressed(self) -> bool:
        return self.quality == "Compressed"


@dataclass
class OutputPdf:
    filename: str
    path: Path
    pages: int


# ----------------------------------------------------------------------------- files
def is_supported(name: str) -> bool:
    return Path(name).suffix.lower() in SUPPORTED_EXTENSIONS


def safe_stem(name: str, fallback: str = "image") -> str:
    """File name without extension, safe for disk and URLs (keeps Unicode letters)."""
    stem = re.sub(r"[^\w\-.]+", "_", Path(name).stem).strip("._")
    return stem[:80] or fallback


def human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


# ---------------------------------------------------------------------------- images
def _to_rgb(img: Image.Image) -> Image.Image:
    """Any colour mode to RGB; transparency goes onto a white background."""
    if img.mode == "P":
        img = img.convert("RGBA" if "transparency" in img.info else "RGB")
    elif img.mode in ("I", "F") or img.mode.startswith("I;16"):
        img = img.convert("I") if img.mode != "F" else img
        lo, hi = img.getextrema()
        scale = 255.0 / hi if hi and hi > 255 else 1.0
        img = img.point(lambda v: v * scale).convert("L")
    if img.mode in ("RGBA", "LA", "PA", "RGBa", "La") or (img.mode == "RGB" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if img.mode != "RGB":
        img = img.convert("RGB")  # CMYK, L, 1, YCbCr, ...
    return img


def _frames(img: Image.Image) -> Iterator[Image.Image]:
    """TIFF: every page. GIF and everything else: the first frame only."""
    if (img.format or "").upper() == "TIFF" and getattr(img, "n_frames", 1) > 1:
        for frame in ImageSequence.Iterator(img):
            yield frame
    else:
        img.seek(0)
        yield img


def frame_count(path: str) -> int:
    with Image.open(path) as img:
        if (img.format or "").upper() == "TIFF":
            return max(1, getattr(img, "n_frames", 1))
        return 1


def thumbnail_data_uri(path: str, size: int = 220) -> str:
    """Small JPEG preview (rotation fixed), as a data: URI for the arrange grid."""
    with Image.open(path) as img:
        if img.format == "JPEG":
            img.draft("RGB", (size * 2, size * 2))  # decode at reduced size: much faster
        img.seek(0)
        frame = ImageOps.exif_transpose(img)
        frame = _to_rgb(frame)
        frame.thumbnail((size, size), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        frame.save(buf, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


@dataclass
class _Prepared:
    data: bytes
    width: int          # pixels of the encoded image
    height: int
    page_w: float       # original size (after rotation), used for "Fit to image"
    page_h: float


def _encode(frame: Image.Image, fmt: str, source_path: str, single_frame: bool, opts: Options,
            full_size: Optional[Tuple[int, int]] = None) -> _Prepared:
    """full_size: the pixel size before a reduced-size JPEG decode (draft), for page sizing."""
    orientation = 1
    try:
        orientation = frame.getexif().get(0x0112, 1) or 1
    except Exception:
        pass

    # Untouched JPEG: embed the original bytes (no quality loss, no size growth).
    if (not opts.compressed and fmt == "JPEG" and single_frame and orientation == 1
            and frame.mode in ("RGB", "L")):
        data = Path(source_path).read_bytes()
        return _Prepared(data, frame.width, frame.height, frame.width, frame.height)

    rotated = ImageOps.exif_transpose(frame)
    rgb = _to_rgb(rotated)
    page_w, page_h = rgb.size
    if full_size and full_size != frame.size:
        page_w, page_h = full_size if orientation in (1, 2, 3, 4) else full_size[::-1]
    buf = io.BytesIO()
    if opts.compressed:
        if max(rgb.size) > COMPRESSED_MAX_SIDE:
            rgb = rgb.copy()
            rgb.thumbnail((COMPRESSED_MAX_SIDE, COMPRESSED_MAX_SIDE), Image.Resampling.LANCZOS)
        rgb.save(buf, "JPEG", quality=COMPRESSED_JPEG_QUALITY, optimize=True)
    elif fmt in _PHOTO_FORMATS:
        rgb.save(buf, "JPEG", quality=HIGH_JPEG_QUALITY, subsampling=0)
    else:  # PNG, BMP, GIF, TIFF: keep it lossless
        rgb.save(buf, "PNG", compress_level=6)
    return _Prepared(buf.getvalue(), rgb.width, rgb.height, page_w, page_h)


def _prepared_frames(path: str, opts: Options) -> Iterator[_Prepared]:
    with Image.open(path) as img:
        fmt = (img.format or "").upper()
        single = getattr(img, "n_frames", 1) == 1
        full_size = img.size
        if opts.compressed and fmt in ("JPEG", "MPO") and max(img.size) > COMPRESSED_MAX_SIDE:
            # decode at 1/2, 1/4 or 1/8 size straight away: far faster and lighter
            k = COMPRESSED_MAX_SIDE / max(img.size)
            img.draft("RGB", (int(img.width * k), int(img.height * k)))
        for frame in _frames(img):
            yield _encode(frame, fmt, path, single, opts, full_size)


# ----------------------------------------------------------------------------- pages
def page_layout(img_w: float, img_h: float, opts: Options) -> Tuple[pymupdf.Rect, pymupdf.Rect]:
    """(page rect, image rect): image centred, aspect ratio kept, never stretched."""
    if opts.page_size == "Fit to image":
        scale = min(1.0, MAX_PAGE_SIDE / max(img_w, img_h, 1))
        page = pymupdf.Rect(0, 0, max(img_w * scale, 1), max(img_h * scale, 1))
        return page, pymupdf.Rect(page)

    w, h = PAGE_SIZES.get(opts.page_size, PAGE_SIZES["A4"])
    landscape = (img_w > img_h) if opts.orientation == "Auto" else opts.orientation == "Landscape"
    if landscape:
        w, h = h, w
    page = pymupdf.Rect(0, 0, w, h)
    m = MARGINS.get(opts.margin, MARGINS["Small"])
    box = pymupdf.Rect(m, m, w - m, h - m)
    scale = min(box.width / img_w, box.height / img_h)
    iw, ih = img_w * scale, img_h * scale
    x0 = box.x0 + (box.width - iw) / 2
    y0 = box.y0 + (box.height - ih) / 2
    return page, pymupdf.Rect(x0, y0, x0 + iw, y0 + ih)


def _add_page(doc: pymupdf.Document, prep: _Prepared, opts: Options) -> None:
    page_rect, image_rect = page_layout(prep.page_w, prep.page_h, opts)
    page = doc.new_page(width=page_rect.width, height=page_rect.height)
    page.insert_image(image_rect, stream=prep.data, keep_proportion=True)


class _DiskPdf:
    """A PDF that is flushed to disk every few pages so image data doesn't pile up in RAM."""

    def __init__(self, path: Path):
        self.path = path
        self.work = path.with_name(path.stem + ".part.pdf")
        self.doc = pymupdf.open()
        self.saved = False
        self.unsaved_pages = 0

    @property
    def page_count(self) -> int:
        return self.doc.page_count

    def flush(self) -> None:
        if self.unsaved_pages == 0:
            return
        if self.saved:
            self.doc.saveIncr()
        else:
            self.doc.save(str(self.work))
            self.saved = True
        self.doc.close()
        self.doc = pymupdf.open(str(self.work))
        self.unsaved_pages = 0

    def rollback(self, to_pages: int) -> None:
        if self.doc.page_count > to_pages:
            self.doc.delete_pages(range(to_pages, self.doc.page_count))

    def finish(self) -> int:
        pages = self.doc.page_count
        if pages:
            self.doc.save(str(self.path), garbage=3, deflate=True)
        self.doc.close()
        self.work.unlink(missing_ok=True)
        return pages

    def discard(self) -> None:
        if not self.doc.is_closed:
            self.doc.close()
        self.work.unlink(missing_ok=True)
        self.path.unlink(missing_ok=True)


def first_page_thumbnail(pdf_path: Path, width: int = 220) -> str:
    with pymupdf.open(str(pdf_path)) as doc:
        page = doc[0]
        zoom = width / max(page.rect.width, 1)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        data = pix.tobytes("jpeg", jpg_quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


# ------------------------------------------------------------------------- convert
ProgressFn = Callable[[int, int, str], None]


def convert_images(
    items: Sequence[dict],
    opts: Options,
    out_dir: Path,
    progress: Optional[ProgressFn] = None,
) -> Tuple[List[OutputPdf], List[Tuple[str, str]]]:
    """Convert images (dicts with "path" and "name") in order.

    Returns the PDFs written and the skipped files as (name, short reason).
    A failing image is skipped; the others are still converted.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    results: List[OutputPdf] = []
    skipped: List[Tuple[str, str]] = []
    total = len(items)

    combined: Optional[_DiskPdf] = None
    if not opts.separate:
        combined = _DiskPdf(out_dir / "images_converted.pdf")

    used_names = set()
    try:
        for i, item in enumerate(items):
            name = item.get("name") or Path(item["path"]).name
            if progress:
                progress(i, total, name)
            if not is_supported(name):
                skipped.append((name, "file type not supported"))
                continue
            if not Path(item["path"]).is_file():
                skipped.append((name, "file is no longer on the server, please upload it again"))
                continue

            if combined is not None:
                start = combined.page_count
                try:
                    for prep in _prepared_frames(item["path"], opts):
                        _add_page(combined.doc, prep, opts)
                        combined.unsaved_pages += 1
                except Exception as exc:
                    traceback.print_exc()
                    combined.rollback(start)
                    skipped.append((name, _short_reason(exc)))
                    continue
                if combined.unsaved_pages >= FLUSH_EVERY_PAGES:
                    combined.flush()
            else:
                stem = safe_stem(name)
                filename, n = f"{stem}.pdf", 2
                while filename.lower() in used_names:
                    filename, n = f"{stem}_{n}.pdf", n + 1
                pdf = _DiskPdf(out_dir / filename)
                try:
                    for prep in _prepared_frames(item["path"], opts):
                        _add_page(pdf.doc, prep, opts)
                    pages = pdf.finish()
                except Exception as exc:
                    traceback.print_exc()
                    pdf.discard()
                    skipped.append((name, _short_reason(exc)))
                    continue
                used_names.add(filename.lower())
                results.append(OutputPdf(filename, pdf.path, pages))

        if combined is not None:
            pages = combined.finish()
            if pages:
                results.append(OutputPdf(combined.path.name, combined.path, pages))
            combined = None
    finally:
        if combined is not None:  # an unexpected error: don't leave half-written files
            combined.discard()

    if progress:
        progress(total, total, "")
    return results, skipped


def _short_reason(exc: Exception) -> str:
    if isinstance(exc, Image.DecompressionBombError):
        return "image is too large"
    if isinstance(exc, (Image.UnidentifiedImageError, OSError, SyntaxError)):
        return "could not read the image (the file may be damaged)"
    return "could not convert this image"
