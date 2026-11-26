"""Streaming PDF translation: one page at a time, with a downloadable PDF after each page."""
import gc
import logging
import shutil
import tempfile
import time
from pathlib import Path
from typing import Callable, Generator, List, Optional

import pymupdf

from src.config import LANGUAGES, MAX_PDF_PAGES
from src.exporter import create_translated_pdf
from src.ocr import is_tesseract_available, ocr_worker
from src.pdf_layout import finalize_document, plan_page, render_page, translate_plans
from src.text_utils import split_into_sentences

logger = logging.getLogger(__name__)

LAYOUT_MODE = "Same layout as original"
# Translate 1 page at a time for smooth streaming updates, keeping memory low and WebSocket alive
WINDOW_PAGES = 1
WINDOW_SENTENCES = 35


def _plain_page_text(page: pymupdf.Page, src_lang: str) -> str:
    """Text of a page for the "Simple text PDF" mode (OCR for scanned pages)."""
    text = page.get_text().strip()
    if not text and is_tesseract_available():
        pix = page.get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
        tess = LANGUAGES.get(src_lang, {}).get("tesseract_code", "eng")
        text = ocr_worker(pix.tobytes("png"), tess)
    return text


def _restore_page(work_doc: pymupdf.Document, orig_doc: pymupdf.Document, page_idx: int) -> None:
    work_doc.delete_page(page_idx)
    work_doc.insert_pdf(orig_doc, from_page=page_idx, to_page=page_idx, start_at=page_idx)


def _windows(total_pages: int, sentence_count: Callable[[int], int]) -> Generator[List[int], None, None]:
    """Group pages so the model gets big batches. The first window is one page (quick first result)."""
    idx, first = 0, True
    while idx < total_pages:
        window, count = [], 0
        while idx < total_pages and (not window or (not first and len(window) < WINDOW_PAGES
                                                     and count < WINDOW_SENTENCES)):
            count += sentence_count(idx)
            window.append(idx)
            idx += 1
        first = False
        yield window


def _layout_pages(work_doc, orig_doc, total_pages, src_lang, tgt_lang, translator, speed_mode,
                  ocr_available, skipped_pages, stop_check):
    """Yield (page number, page text) with each page translated in place."""
    plans, errors = {}, {}

    def plan(idx):
        try:
            plans[idx] = plan_page(work_doc[idx], src_lang, tgt_lang, ocr_available)
            return plans[idx].sentence_count
        except Exception as exc:
            logger.exception("Page %d could not be read", idx + 1)
            errors[idx] = exc
            return 0

    for window in _windows(total_pages, plan):
        if stop_check and stop_check():
            return
        try:
            translate_plans([plans[i] for i in window if i in plans], translator, tgt_lang, speed_mode)
        except Exception as exc:
            logger.exception("Translation failed for pages %s", [i + 1 for i in window])
            errors.update({i: exc for i in window if i not in errors})
        texts = {}
        for idx in window:
            if idx in errors:
                continue
            try:
                texts[idx] = render_page(plans[idx], tgt_lang)
            except Exception as exc:
                logger.exception("Page %d could not be rendered", idx + 1)
                errors[idx] = exc
        # roll back failed pages only after the window is drawn (page objects stay valid)
        for idx in window:
            plans.pop(idx, None)
            if idx in errors:
                _restore_page(work_doc, orig_doc, idx)
                skipped_pages.append(idx + 1)
                texts[idx] = f"[Page {idx + 1} kept in the original language: {errors.pop(idx)}]"
            yield idx + 1, texts[idx]


def _text_pages(orig_doc, total_pages, src_lang, tgt_lang, translator, speed_mode, stop_check):
    """Yield (page number, page text) for the "Simple text PDF" mode."""
    sentences = {}

    def read(idx):
        raw = _plain_page_text(orig_doc[idx], src_lang)
        sentences[idx] = split_into_sentences(raw) if raw.strip() else []
        return len(sentences[idx])

    for window in _windows(total_pages, read):
        if stop_check and stop_check():
            return
        batch = [s for idx in window for s in sentences[idx]]
        out = translator.translate_sentences(batch, src_lang=src_lang, tgt_lang=tgt_lang, speed_mode=speed_mode)
        pos = 0
        for idx in window:
            n = len(sentences.pop(idx))
            yield idx + 1, (" ".join(out[pos:pos + n]) if n else "[Empty page or unrecognized text]")
            pos += n


def stream_translate_pdf(
    pdf_path: str,
    src_lang: str,
    tgt_lang: str,
    translator,
    speed_mode: str = "Fast",
    layout_mode: str = LAYOUT_MODE,
    out_pdf_path: Optional[str] = None,
    stop_check: Optional[Callable[[], bool]] = None,
) -> Generator[dict, None, None]:
    """
    Translate a PDF and yield progress after each page.

    - "Same layout as original": the text on each page is replaced in place, so tables,
      pictures, borders and positions stay as they were (see src/pdf_layout.py).
    - "Simple text PDF": a clean text-only PDF of the translation.

    Pages are translated in windows (several pages per model call) because the model is
    much faster on big batches. If a page fails, the original page is kept and reported.
    """
    orig_doc = pymupdf.open(pdf_path)
    total_pages = len(orig_doc)
    if MAX_PDF_PAGES and total_pages > MAX_PDF_PAGES:
        total_pages = MAX_PDF_PAGES

    effective_speed = "Fast" if total_pages > 20 else speed_mode
    work_doc = pymupdf.open(pdf_path) if layout_mode == LAYOUT_MODE else None

    if not out_pdf_path:
        name = Path(pdf_path).name
        if not name.lower().endswith(".pdf"):
            name = f"{Path(name).stem}.pdf"
        out_pdf_path = str(Path(tempfile.mkdtemp()) / name)

    start_time = time.time()
    last_snapshot = 0.0
    pages_text = []
    skipped_pages = []

    if work_doc is not None:
        pages = _layout_pages(work_doc, orig_doc, total_pages, src_lang, tgt_lang, translator,
                              effective_speed, is_tesseract_available(), skipped_pages, stop_check)
    else:
        pages = _text_pages(orig_doc, total_pages, src_lang, tgt_lang, translator, effective_speed, stop_check)

    try:
        for page_num, page_text in pages:
            is_last = page_num == total_pages
            pages_text.append(f"--- Page {page_num} ---\n\n{page_text}")

            # Only finalize and save to disk on the final page or when complete
            # Saving intermediate un-subset multi-page documents every 8s causes severe bloat and disk I/O
            if is_last:
                try:
                    if work_doc is not None:
                        finalize_document(work_doc, out_pdf_path)
                    else:
                        generated = create_translated_pdf(
                            "\n\n".join(pages_text),
                            target_lang=tgt_lang,
                            filename=Path(out_pdf_path).name,
                        )
                        if generated and Path(generated).is_file():
                            shutil.copyfile(generated, out_pdf_path)
                except Exception as exc:
                    logger.warning("Final save failed: %s", exc)

            elapsed = time.time() - start_time
            rate = page_num / elapsed if elapsed > 0 else 0.0
            yield {
                "page_num": page_num,
                "total_pages": total_pages,
                "translated_page": page_text,
                "full_text": "\n\n".join(pages_text),
                "elapsed_seconds": elapsed,
                "eta_seconds": (total_pages - page_num) / rate if rate else 0,
                "pages_per_minute": rate * 60.0,
                "is_done": is_last,
                "pdf_path": out_pdf_path if is_last and Path(out_pdf_path).is_file() else None,
                "skipped_pages": skipped_pages,
            }

            if page_num % 3 == 0:
                gc.collect()
    finally:
        orig_doc.close()
        if work_doc is not None and not work_doc.is_closed:
            # stopped early: keep what was translated so far
            if len(pages_text) < total_pages:
                try:
                    finalize_document(work_doc, out_pdf_path)
                except Exception as exc:
                    logger.warning("Final save failed: %s", exc)
            work_doc.close()
