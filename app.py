"""
AshTrans: Document & Text Translator (English, Malayalam, Tamil, Kannada, Arabic, Hindi, Manglish)

Manglish Test Examples:
1. "njan naale varam" -> English: "I will come tomorrow"
2. "ഇത് എന്റെ വീട് ആണ്" -> Manglish: "ithu ente veedu aanu"
3. "How are you?" -> Manglish: "sukhamano?"
"""

import os
import re
import threading
import time
import json
import base64
import html
import logging
import shutil
import tempfile
import traceback
import uuid
from urllib.parse import quote
from pathlib import Path
from typing import List, Tuple, Dict, Any, Optional

import pymupdf
import gradio as gr

from src import image_to_pdf as img2pdf
from src.config import LANGUAGES, MAX_INPUT_CHARS
from src.pdf_processor import stream_translate_pdf
from src.translator import TranslationEngine

logger = logging.getLogger(__name__)

def make_download_all_js(json_id: str, links_selector: str, note_id: str) -> str:
    """Download each file in turn (500 ms apart) with temporary <a download> links.

    Plain direct links work in browsers and in the Android app's WebView DownloadListener.
    The file list comes from a hidden JSON textbox, or else from the result cards' links.
    """
    return """() => {
  var files = [];
  var jsonEl = document.querySelector("#__JSON__ textarea, #__JSON__ input");
  if (jsonEl && jsonEl.value) {
    try {
      files = JSON.parse(jsonEl.value);
    } catch (e) {}
  }
  if (!files || files.length === 0) {
    files = [];
    document.querySelectorAll("__LINKS__").forEach(function (a) {
      var href = a.getAttribute("href");
      var download = a.getAttribute("download");
      if (href) {
        files.push({ url: href, filename: download || "file.pdf" });
      }
    });
  }
  if (!files || files.length === 0) return;

  var noteContainer = document.getElementById("__NOTE__");
  var msg = "Your browser may ask permission to download multiple files - please choose Allow.";
  var noteHtml = "<div class='at-multi-download-note'><span>ℹ️ " + msg + "</span></div>";
  if (noteContainer) {
    noteContainer.innerHTML = noteHtml;
    noteContainer.style.display = "block";
  }

  files.forEach(function (file, idx) {
    setTimeout(function () {
      var a = document.createElement("a");
      a.href = file.url;
      a.download = file.filename;
      a.style.display = "none";
      document.body.appendChild(a);
      a.click();
      setTimeout(function () {
        if (a.parentNode) {
          a.parentNode.removeChild(a);
        }
      }, 200);
    }, idx * 500);
  });
}""".replace("__JSON__", json_id).replace("__LINKS__", links_selector).replace("__NOTE__", note_id)


DOWNLOAD_ALL_JS = make_download_all_js(
    "at-split-files-json", "#at-split-grid-container .at-split-card-dl-btn", "at-split-download-note")
IMG_DOWNLOAD_ALL_JS = make_download_all_js(
    "at-img-files-json", "#at-img-results .at-img-card-dl-btn", "at-img-download-note")

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
ICONS_DIR = ASSETS_DIR / "icons"
UI_DIR = BASE_DIR / "ui"
SPLITS_DIR = BASE_DIR / "data" / "splits"
SPLITS_DIR.mkdir(parents=True, exist_ok=True)
IMG2PDF_DIR = BASE_DIR / "data" / "img2pdf"
IMG2PDF_DIR.mkdir(parents=True, exist_ok=True)

# The built Android app, so phones can download it from the server
APK_DIR = BASE_DIR / "mobile" / "dist"

# Files under assets/, data/splits/, data/img2pdf/ and mobile/dist/ are served at /gradio_api/file=...
gr.set_static_paths([str(ASSETS_DIR), str(SPLITS_DIR), str(IMG2PDF_DIR), str(APK_DIR)])

APP_NAME = "Ash Trans"
APP_DESCRIPTION = (
    "Translate text and PDF documents between English, Malayalam, Tamil, Kannada, Arabic and Hindi "
    "with neural machine translation and OCR for scanned pages."
)
APP_TAGLINE = "Document & Text Translator"

# Display name in the language's own script + ISO 639-1 code
NATIVE_NAMES = {
    "English": ("English", "en"),
    "Malayalam": ("മലയാളം", "ml"),
    "Tamil": ("தமிழ்", "ta"),
    "Kannada": ("ಕನ್ನಡ", "kn"),
    "Arabic": ("العربية", "ar"),
    "Hindi": ("हिन्दी", "hi"),
    "Manglish": ("Manglish", "ml-latn"),
}

# Core CTranslate2 translation engine
engine = TranslationEngine()

def icon_url(name: str) -> str:
    return f"gradio_api/file=assets/icons/{name}"


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------
def switch_mode(selected_mode, src_lang, tgt_lang):
    """Toggle visibility between Text, PDF, Split PDF and Image to PDF modes."""
    is_text = selected_mode == "Text"
    is_pdf = selected_mode == "PDF"
    is_split = selected_mode == "Split PDF"
    is_img = selected_mode == "Image to PDF"
    show_langbar = is_text or is_pdf
    show_note = show_langbar and (src_lang == "Manglish" or tgt_lang == "Manglish")
    note_html = (
        "<div class='at-manglish-note'>Manglish is converted by transliteration, so spelling may vary.</div>"
        if show_note
        else ""
    )
    return (
        gr.update(visible=is_text),
        gr.update(visible=is_pdf),
        gr.update(visible=is_split),
        gr.update(visible=is_img),
        gr.update(visible=show_langbar),
        gr.update(value=note_html, visible=show_note),
    )


def cleanup_old_splits(max_age_seconds: int = 7200):
    """Remove old split session folders and temporary files older than 2 hours."""
    try:
        now = time.time()
        for p in SPLITS_DIR.iterdir():
            if now - p.stat().st_mtime > max_age_seconds:
                if p.is_dir():
                    import shutil
                    shutil.rmtree(p, ignore_errors=True)
                elif p.is_file():
                    try:
                        p.unlink()
                    except Exception:
                        pass
    except Exception as e:
        logger.warning(f"Error during split cleanup: {e}")


def parse_text_ranges(input_str: str, total_pages: int) -> List[Tuple[int, int]]:
    """Parse comma-separated page specifications like '1-5, 8, 10-15'."""
    if not input_str or not input_str.strip():
        return []

    parts = [p.strip() for p in input_str.split(",") if p.strip()]
    parsed = []

    for part in parts:
        m_single = re.fullmatch(r"(\d+)", part.replace(" ", ""))
        m_range = re.fullmatch(r"(\d+)\s*-\s*(\d+)", part)

        if m_single:
            p = int(m_single.group(1))
            if p < 1:
                raise ValueError("Page numbers start from 1.")
            if total_pages > 0 and p > total_pages:
                raise ValueError(f"Page {p} does not exist. This PDF has {total_pages} pages.")
            parsed.append((p, p))
        elif m_range:
            start = int(m_range.group(1))
            end = int(m_range.group(2))
            if start < 1 or end < 1:
                raise ValueError("Page numbers start from 1.")
            if start > end:
                raise ValueError(f"From page ({start}) cannot be greater than To page ({end}).")
            if total_pages > 0 and start > total_pages:
                raise ValueError(f"Page {start} does not exist. This PDF has {total_pages} pages.")
            if total_pages > 0 and end > total_pages:
                raise ValueError(f"Page {end} does not exist. This PDF has {total_pages} pages.")
            parsed.append((start, end))
        else:
            raise ValueError(f"Invalid page entry '{part}'. Please enter pages like 1-5, 8, 10-15.")

    return parsed


def reindex_ranges(ranges_list: List[dict]) -> List[dict]:
    """Re-index parts sequentially 1..N and update labels & slugs."""
    reindexed = []
    for idx, r in enumerate(ranges_list, 1):
        start = r["start"]
        end = r["end"]
        if start == end:
            label = f"Part {idx}: page {start}"
            slug = f"page_{start}"
        else:
            label = f"Part {idx}: pages {start}-{end}"
            slug = f"pages_{start}-{end}"
        reindexed.append({
            "id": idx,
            "start": start,
            "end": end,
            "label": label,
            "slug": slug,
        })
    return reindexed


def render_ranges_html(ranges_list: List[dict]) -> str:
    """Render interactive range chips with individual ✕ remove buttons."""
    if not ranges_list:
        return "<div class='at-empty-ranges'>No page ranges added yet. Use 'From/To page' or type ranges on the left.</div>"

    badges = []
    for idx, r in enumerate(ranges_list):
        label = r["label"]
        badges.append(
            f'<div class="at-range-badge">'
            f'<span class="at-range-badge-text">{label}</span>'
            f'<button type="button" class="at-range-badge-remove" onclick="window.removeSplitRange({idx})" title="Remove range">✕</button>'
            f'</div>'
        )
    return f'<div class="at-ranges-container">{"".join(badges)}</div>'


def sync_ranges_to_text(ranges_list: List[dict]) -> str:
    """Format ranges as a comma-separated string e.g. '1-5, 8, 10-15'."""
    tokens = []
    for r in ranges_list:
        if r["start"] == r["end"]:
            tokens.append(str(r["start"]))
        else:
            tokens.append(f"{r['start']}-{r['end']}")
    return ", ".join(tokens)


def on_split_file_change(file_obj):
    """Inspects uploaded PDF and initializes page number bounds and range state."""
    hidden = gr.update(visible=False)
    if file_obj is None:
        return (
            "",  # split_file_info
            gr.update(value=1, minimum=1, maximum=1),  # from_page_input
            gr.update(value=1, minimum=1, maximum=1),  # to_page_input
            0,   # total_pages_state
            [],  # ranges_state
            render_ranges_html([]),  # ranges_display
            "",  # split_ranges_text
            hidden,  # download_all_btn
            hidden,  # download_merged_btn
            "",  # split_files_json
            "",  # split_results_grid
            "",  # split_status
            "",  # split_download_note
        )

    file_path = file_obj if isinstance(file_obj, str) else getattr(file_obj, "name", "")
    if not file_path or not file_path.lower().endswith(".pdf"):
        gr.Warning("Please upload a PDF file.")
        return (
            "<div class='at-pdf-status-pill' style='color:#dc2626;'>Please upload a PDF file.</div>",
            gr.update(value=1, minimum=1, maximum=1),
            gr.update(value=1, minimum=1, maximum=1),
            0,
            [],
            render_ranges_html([]),
            "",
            hidden,
            hidden,
            "",
            "",
            "",
            "",
        )

    try:
        doc = pymupdf.open(file_path)
        total_pages = len(doc)
        doc.close()
        original_name = getattr(file_obj, "orig_name", None) or Path(file_path).name
        info_html = f"<div class='at-pdf-status-pill'><b>{original_name} - {total_pages} pages</b></div>"
        return (
            info_html,
            gr.update(value=1, minimum=1, maximum=total_pages),
            gr.update(value=total_pages, minimum=1, maximum=total_pages),
            total_pages,
            [],
            render_ranges_html([]),
            "",
            hidden,
            hidden,
            "",
            "",
            "",
            "",
        )
    except Exception as e:
        traceback.print_exc()
        return (
            f"<div class='at-pdf-status-pill' style='color:#dc2626;'>Could not read PDF: {e}</div>",
            gr.update(value=1, minimum=1, maximum=1),
            gr.update(value=1, minimum=1, maximum=1),
            0,
            [],
            render_ranges_html([]),
            "",
            hidden,
            hidden,
            "",
            "",
            "",
            "",
        )


def add_range_from_numbers(from_page, to_page, total_pages, current_ranges):
    """Add a range from From and To page number inputs."""
    if not total_pages or total_pages < 1:
        gr.Warning("Please upload a PDF file first.")
        return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)

    if from_page is None or to_page is None:
        gr.Warning("Please enter valid page numbers.")
        return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)

    try:
        from_p = int(from_page)
        to_p = int(to_page)
    except (ValueError, TypeError):
        gr.Warning("Please enter whole numbers.")
        return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)

    if from_p < 1:
        gr.Warning("Page numbers start from 1.")
        return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)

    if from_p > total_pages:
        gr.Warning(f"Page {from_p} does not exist. This PDF has {total_pages} pages.")
        return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)

    if to_p > total_pages:
        gr.Warning(f"Page {to_p} does not exist. This PDF has {total_pages} pages.")
        return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)

    if from_p > to_p:
        gr.Warning(f"From page ({from_p}) cannot be greater than To page ({to_p}).")
        return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)

    new_ranges = list(current_ranges or []) + [{"start": from_p, "end": to_p}]
    reindexed = reindex_ranges(new_ranges)
    return reindexed, render_ranges_html(reindexed), sync_ranges_to_text(reindexed)


def add_ranges_from_text(input_str, total_pages, current_ranges):
    """Add ranges from free-form text input like '1-5, 8, 10-15'."""
    if not input_str or not input_str.strip():
        return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)

    if not total_pages or total_pages < 1:
        gr.Warning("Please upload a PDF file first.")
        return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)

    try:
        parsed = parse_text_ranges(input_str, total_pages)
    except ValueError as ve:
        err_msg = str(ve)
        gr.Warning(err_msg)
        return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)

    new_items = [{"start": s, "end": e} for s, e in parsed]
    new_ranges = list(current_ranges or []) + new_items
    reindexed = reindex_ranges(new_ranges)
    return reindexed, render_ranges_html(reindexed), sync_ranges_to_text(reindexed)


def remove_range_by_index(val, current_ranges):
    """Remove a range by index when its ✕ button is clicked."""
    if not val or not current_ranges:
        return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)

    try:
        raw_idx = str(val).split("_")[0]
        idx = int(raw_idx)
        if 0 <= idx < len(current_ranges):
            updated = [r for i, r in enumerate(current_ranges) if i != idx]
            reindexed = reindex_ranges(updated)
            return reindexed, render_ranges_html(reindexed), sync_ranges_to_text(reindexed)
    except Exception:
        traceback.print_exc()

    return current_ranges, render_ranges_html(current_ranges), sync_ranges_to_text(current_ranges)


def clear_all_ranges():
    """Clear all currently added ranges."""
    return [], render_ranges_html([]), ""


def handle_split_pdf(file_obj, current_ranges, typed_ranges_str, total_pages):
    """
    Executes the split operation:
    - Generates one PDF for each range: originalname_part1_pages_1-5.pdf, originalname_part2_page_8.pdf
    - Renders 72 dpi thumbnail of the first page of each part
    - Generates originalname_merged.pdf combining all selected ranges in order
    - Builds a responsive card grid showing all results with direct download links
    - Provides sequential multi-file downloading for all parts
    """
    hidden = gr.update(visible=False)

    if file_obj is None:
        gr.Warning("Please upload a PDF file.")
        return (hidden, hidden, "", "", "<div class='at-pdf-status-pill' style='color:#dc2626;'>Please upload a PDF file.</div>", "")

    file_path = file_obj if isinstance(file_obj, str) else getattr(file_obj, "name", "")
    if not file_path or not file_path.lower().endswith(".pdf"):
        gr.Warning("Please upload a PDF file.")
        return (hidden, hidden, "", "", "<div class='at-pdf-status-pill' style='color:#dc2626;'>Please upload a PDF file.</div>", "")

    # If ranges_state is empty, try to parse from typed_ranges_str
    effective_ranges = list(current_ranges or [])
    if not effective_ranges and typed_ranges_str and typed_ranges_str.strip():
        try:
            parsed = parse_text_ranges(typed_ranges_str, total_pages)
            effective_ranges = [{"start": s, "end": e} for s, e in parsed]
            effective_ranges = reindex_ranges(effective_ranges)
        except ValueError as ve:
            gr.Warning(str(ve))
            return (hidden, hidden, "", "", f"<div class='at-pdf-status-pill' style='color:#dc2626;'>{ve}</div>", "")

    if not effective_ranges:
        gr.Warning("Please add at least one page range to split.")
        return (hidden, hidden, "", "", "<div class='at-pdf-status-pill' style='color:#dc2626;'>Please add at least one page range to split.</div>", "")

    cleanup_old_splits()

    try:
        src_doc = pymupdf.open(file_path)
    except Exception as e:
        traceback.print_exc()
        gr.Warning(f"Could not open PDF: {e}")
        return (hidden, hidden, "", "", f"<div class='at-pdf-status-pill' style='color:#dc2626;'>Could not open PDF: {e}</div>", "")

    try:
        orig_filename = getattr(file_obj, "orig_name", None) or Path(file_path).name
        orig_stem = Path(orig_filename).stem
        clean_stem = re.sub(r'[^\w\-.]', '_', orig_stem).strip('_') or "document"

        session_id = uuid.uuid4().hex  # unguessable folder: other users can't find these files
        session_out_dir = SPLITS_DIR / session_id
        session_out_dir.mkdir(parents=True, exist_ok=True)

        parts_info = []
        part_paths = []
        merged_doc = pymupdf.open()

        for idx, r in enumerate(effective_ranges, 1):
            start = r["start"]
            end = r["end"]
            page_count = end - start + 1

            if start == end:
                filename = f"{clean_stem}_part{idx}_page_{start}.pdf"
                title = f"Part {idx} - page {start}"
                page_label = "1 page"
            else:
                filename = f"{clean_stem}_part{idx}_pages_{start}-{end}.pdf"
                title = f"Part {idx} - pages {start}-{end}"
                page_label = f"{page_count} pages"

            part_path = session_out_dir / filename
            part_doc = pymupdf.open()

            for p in range(start, end + 1):
                part_doc.insert_pdf(src_doc, from_page=p - 1, to_page=p - 1)
                merged_doc.insert_pdf(src_doc, from_page=p - 1, to_page=p - 1)

            part_doc.save(str(part_path))

            # 72 dpi thumbnail of part's first page
            pix = part_doc[0].get_pixmap(dpi=72)
            thumb_b64 = base64.b64encode(pix.tobytes("jpeg")).decode("ascii")
            thumb_uri = f"data:image/jpeg;base64,{thumb_b64}"
            part_doc.close()

            size_bytes = part_path.stat().st_size
            if size_bytes < 1024:
                size_str = f"{size_bytes} B"
            elif size_bytes < 1024 * 1024:
                size_str = f"{size_bytes / 1024:.1f} KB"
            else:
                size_str = f"{size_bytes / (1024 * 1024):.1f} MB"

            rel_url = f"gradio_api/file=data/splits/{session_id}/{filename}"

            parts_info.append({
                "title": title,
                "filename": filename,
                "path": str(part_path),
                "url": rel_url,
                "page_label": page_label,
                "size_str": size_str,
                "thumb_uri": thumb_uri,
            })
            part_paths.append(str(part_path))

        # Save merged PDF
        merged_name = f"{clean_stem}_merged.pdf"
        merged_path = session_out_dir / merged_name
        merged_doc.save(str(merged_path))
        merged_doc.close()

        src_doc.close()

        # Build responsive card grid HTML
        cards_html = []
        for p in parts_info:
            cards_html.append(f"""
            <div class="at-split-card">
              <div class="at-split-card-thumb">
                <img src="{p['thumb_uri']}" alt="{p['title']}" loading="lazy" />
                <span class="at-split-card-badge">{p['page_label']}</span>
              </div>
              <div class="at-split-card-body">
                <h4 class="at-split-card-title">{p['title']}</h4>
                <p class="at-split-card-meta">{p['filename']} · {p['size_str']}</p>
                <a href="{p['url']}" download="{p['filename']}" class="at-split-card-dl-btn">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                    <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
                    <polyline points="7 10 12 15 17 10"/>
                    <line x1="12" y1="15" x2="12" y2="3"/>
                  </svg>
                  Download
                </a>
              </div>
            </div>
            """)

        grid_html = f'<div class="at-split-grid">{"".join(cards_html)}</div>'
        status_html = f"<div class='at-pdf-status-pill'><b>Split complete!</b> &nbsp;·&nbsp; {len(parts_info)} separate PDF files created</div>"
        files_json = json.dumps([{"url": p["url"], "filename": p["filename"]} for p in parts_info])

        return (
            gr.update(value=f"Download all ({len(parts_info)} PDFs)", visible=True),
            gr.update(value=str(merged_path), label=f"Merge into one PDF ({merged_name})", visible=True),
            files_json,
            grid_html,
            status_html,
            "",  # split_download_note
        )

    except Exception as e:
        traceback.print_exc()
        if "src_doc" in locals() and not src_doc.is_closed:
            src_doc.close()
        gr.Warning(f"Split failed: {e}")
        return (hidden, hidden, "", "", f"<div class='at-pdf-status-pill' style='color:#dc2626;'>Split failed: {e}</div>", "")


# ---------------------------------------------------------------------------
# Image to PDF
# ---------------------------------------------------------------------------
IMG_ACCEPT_HINT = "JPG, PNG, WEBP, BMP, GIF, TIFF, HEIC"
MULTI_DOWNLOAD_NOTE = (
    "<div class='at-multi-download-note'><span>ℹ️ Your browser may ask permission to download "
    "multiple files - please choose Allow.</span></div>"
)


def status_pill(html: str, error: bool = False) -> str:
    style = " style='color:#dc2626;'" if error else ""
    return f"<div class='at-pdf-status-pill'{style}>{html}</div>"


def cleanup_old_image_pdfs(max_age_seconds: int = 7200):
    """Remove Image to PDF result folders older than 2 hours."""
    try:
        now = time.time()
        for p in IMG2PDF_DIR.iterdir():
            if now - p.stat().st_mtime > max_age_seconds:
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink(missing_ok=True)
    except Exception:
        traceback.print_exc()


def render_images_grid(items: List[dict]) -> str:
    """Numbered thumbnails in the chosen order, each with move up / move down / remove."""
    if not items:
        steps = (("1", "Add images"), ("2", "Arrange"), ("3", "Convert to PDF"))
        chips = "<span class='at-img-step-arrow'>→</span>".join(
            f"<span class='at-img-step'><b>{n}</b>{t}</span>" for n, t in steps
        )
        return f"<div class='at-img-empty'><div class='at-img-steps'>{chips}</div></div>"
    last = len(items) - 1
    cards = []
    for idx, it in enumerate(items):
        name = html.escape(it["name"])
        pages = f"<span class='at-img-thumb-pages'>{it['pages']} pages</span>" if it.get("pages", 1) > 1 else ""
        up_dis = " disabled" if idx == 0 else ""
        down_dis = " disabled" if idx == last else ""
        iid = it["id"]
        cards.append(f"""
<div class="at-img-thumb" data-id="{iid}">
  <div class="at-img-thumb-pic">
    <img src="{it['thumb']}" alt="{name}" />
    <span class="at-img-thumb-num">{idx + 1}</span>{pages}
    <button type="button" class="at-img-thumb-remove" onclick="window.atImgAction('remove','{iid}')" title="Remove" aria-label="Remove {name}">✕</button>
  </div>
  <div class="at-img-thumb-name" title="{name}">{name}</div>
  <div class="at-img-thumb-moves">
    <button type="button" onclick="window.atImgAction('up','{iid}')" title="Move up" aria-label="Move {name} up"{up_dis}>↑</button>
    <button type="button" onclick="window.atImgAction('down','{iid}')" title="Move down" aria-label="Move {name} down"{down_dis}>↓</button>
  </div>
</div>""")
    total_pages = sum(it.get("pages", 1) for it in items)
    head = f"<div class='at-img-count'>{len(items)} image{'s' if len(items) != 1 else ''} · {total_pages} page{'s' if total_pages != 1 else ''}</div>"
    return f"{head}<div class='at-img-grid'>{''.join(cards)}</div>"


def _uploaded_paths(files) -> List[str]:
    out = []
    for f in files or []:
        path = f if isinstance(f, str) else (f.get("path") if isinstance(f, dict) else getattr(f, "name", ""))
        if path:
            out.append(str(path))
    return out


def img_options_label(page_size, orientation, margin, output, quality) -> str:
    """'Options: A4 · One PDF · Best quality' (+ anything changed from the defaults)."""
    parts = [page_size or "A4",
             "Separate PDFs" if str(output).startswith("Separate") else "One PDF",
             "Smaller file" if quality == "Compressed" else "Best quality"]
    if page_size != "Fit to image":
        if orientation and orientation != "Auto":
            parts.append(orientation)
        if margin and margin != "Small":
            parts.append("No margins" if margin == "None" else "Large margins")
    return "Options: " + " · ".join(parts)


def on_images_upload(files, items, progress=gr.Progress()):
    """Add uploaded images (in upload order) to the list; unsupported/broken files are reported."""
    items = list(items or [])
    paths = _uploaded_paths(files)
    unsupported, unreadable = [], []
    for i, path in enumerate(paths):
        name = Path(path).name
        if len(paths) > 3:
            progress(i / len(paths), desc=f"Reading image {i + 1} of {len(paths)}")
        if not img2pdf.is_supported(name):
            unsupported.append(name)
            continue
        try:
            items.append({
                "id": uuid.uuid4().hex[:10],
                "path": path,
                "name": name,
                "thumb": img2pdf.thumbnail_data_uri(path),
                "pages": img2pdf.frame_count(path),
            })
        except Exception:
            traceback.print_exc()
            unreadable.append(name)

    notes = []
    if unsupported:
        gr.Warning(img2pdf.UNSUPPORTED_MESSAGE)
        notes.append(f"{img2pdf.UNSUPPORTED_MESSAGE} Skipped: {html.escape(', '.join(unsupported))}")
    if unreadable:
        msg = f"Could not read {', '.join(unreadable)} (the file may be damaged)."
        gr.Warning(msg)
        notes.append(html.escape(msg))
    status = status_pill("<br>".join(notes), error=True) if notes else ""
    # reset the drop zone so more images can be added
    return items, render_images_grid(items), status, gr.update(value=None)


def on_image_action(val, items):
    """Move up / move down / remove one image (sent from the thumbnail buttons)."""
    items = list(items or [])
    try:
        action, item_id = str(val).split(":")[:2]
    except ValueError:
        return items, render_images_grid(items)
    idx = next((i for i, it in enumerate(items) if it["id"] == item_id), None)
    if idx is not None:
        if action == "remove":
            items.pop(idx)
        elif action == "up" and idx > 0:
            items[idx - 1], items[idx] = items[idx], items[idx - 1]
        elif action == "down" and idx < len(items) - 1:
            items[idx + 1], items[idx] = items[idx], items[idx + 1]
    return items, render_images_grid(items)


def clear_images():
    hidden = gr.update(visible=False)
    return [], render_images_grid([]), "", hidden, "", "", ""


def image_result_cards(results: List[dict]) -> str:
    cards = []
    for r in results:
        name = html.escape(r["filename"])
        pages = f"{r['pages']} page{'s' if r['pages'] != 1 else ''}"
        cards.append(f"""
<div class="at-split-card">
  <div class="at-split-card-thumb">
    <img src="{r['thumb']}" alt="{name}" />
    <span class="at-split-card-badge">{pages}</span>
  </div>
  <div class="at-split-card-body">
    <h4 class="at-split-card-title">{name}</h4>
    <p class="at-split-card-meta">{pages} · {r['size']}</p>
    <a href="{html.escape(r['url'])}" download="{name}" class="at-split-card-dl-btn at-img-card-dl-btn">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
        <polyline points="7 10 12 15 17 10"/>
        <line x1="12" y1="15" x2="12" y2="3"/>
      </svg>
      Download
    </a>
  </div>
</div>""")
    return f'<div class="at-split-grid">{"".join(cards)}</div>'


def handle_images_to_pdf(items, page_size, orientation, margin, output, quality, progress=gr.Progress()):
    """Convert the arranged images; returns (download-all button, files JSON, cards, status, note)."""
    hidden = gr.update(visible=False)
    items = list(items or [])
    if not items:
        gr.Warning("Please add at least one image.")
        return hidden, "", "", status_pill("Please add at least one image.", error=True), ""

    cleanup_old_image_pdfs()
    opts = img2pdf.Options(page_size=page_size or "A4", orientation=orientation or "Auto",
                           margin=margin or "Small", output=output or "One PDF with all images",
                           quality=quality or "High")
    session = uuid.uuid4().hex  # unguessable folder: other users can't find these files
    out_dir = IMG2PDF_DIR / session

    def on_progress(i, total, name):
        if total:
            desc = f"Converting image {min(i + 1, total)} of {total}" if i < total else "Finishing…"
            progress(i / total, desc=desc)

    try:
        results, skipped = img2pdf.convert_images(items, opts, out_dir, on_progress)
    except Exception as e:
        traceback.print_exc()
        shutil.rmtree(out_dir, ignore_errors=True)
        gr.Warning("Conversion failed. Please try again.")
        return hidden, "", "", status_pill(f"Conversion failed: {html.escape(str(e))}", error=True), ""

    skipped_html = ""
    if skipped:
        listed = "; ".join(f"{n} ({why})" for n, why in skipped)
        skipped_html = f"<br><span style='color:#ea580c;'>Skipped: {html.escape(listed)}</span>"
        gr.Warning(f"{len(skipped)} image(s) could not be converted and were skipped.")

    if not results:
        shutil.rmtree(out_dir, ignore_errors=True)
        return hidden, "", "", status_pill(f"No PDF was created.{skipped_html}", error=True), ""

    cards = []
    for r in results:
        try:
            thumb = img2pdf.first_page_thumbnail(r.path)
        except Exception:
            traceback.print_exc()
            thumb = ""
        cards.append({
            "filename": r.filename,
            "pages": r.pages,
            "size": img2pdf.human_size(r.path.stat().st_size),
            "thumb": thumb,
            "url": f"gradio_api/file=data/img2pdf/{session}/{quote(r.filename)}",
        })

    total_pages = sum(c["pages"] for c in cards)
    if len(cards) == 1:
        summary = f"<b>PDF ready!</b> &nbsp;·&nbsp; {total_pages} page{'s' if total_pages != 1 else ''}"
        dl_all = hidden
    else:
        summary = f"<b>Done!</b> &nbsp;·&nbsp; {len(cards)} separate PDF files created"
        dl_all = gr.update(value=f"Download all ({len(cards)} PDFs)", visible=True)
    files_json = json.dumps([{"url": c["url"], "filename": c["filename"]} for c in cards]) if len(cards) > 1 else ""
    note = MULTI_DOWNLOAD_NOTE if len(cards) > 1 else ""
    return dl_all, files_json, image_result_cards(cards), status_pill(summary + skipped_html), note


def is_rtl(lang_name):
    return LANGUAGES.get(lang_name, {}).get("direction", "ltr") == "rtl"


def update_lang_selection(src_lang, tgt_lang):
    """Update RTL directions and Manglish transliteration note."""
    show_note = src_lang == "Manglish" or tgt_lang == "Manglish"
    note_html = (
        "<div class='at-manglish-note'>Manglish is converted by transliteration, so spelling may vary.</div>"
        if show_note
        else ""
    )
    return (
        gr.update(rtl=is_rtl(src_lang)),
        gr.update(rtl=is_rtl(tgt_lang)),
        gr.update(rtl=is_rtl(tgt_lang)),
        gr.update(value=note_html, visible=show_note),
    )


def swap_languages(src, tgt, source_text, translated_text):
    """Swap languages; if a translation exists, flip the texts too."""
    if translated_text and translated_text.strip():
        new_src, new_tgt, new_src_txt, new_tgt_txt = tgt, src, translated_text, source_text
    else:
        new_src, new_tgt, new_src_txt, new_tgt_txt = tgt, src, source_text, translated_text

    show_note = new_src == "Manglish" or new_tgt == "Manglish"
    note_html = (
        "<div class='at-manglish-note'>Manglish is converted by transliteration, so spelling may vary.</div>"
        if show_note
        else ""
    )
    return new_src, new_tgt, new_src_txt, new_tgt_txt, gr.update(value=note_html, visible=show_note)


def handle_text_translation(text, src_lang, tgt_lang, progress=gr.Progress()):
    """Translate raw text input using CTranslate2."""
    if not text or not text.strip():
        gr.Warning("Type or paste some text to translate.")
        return ""

    if src_lang == tgt_lang:
        return text

    def on_progress(p, msg):
        if progress:
            try:
                progress(p, desc=msg)
            except Exception:
                pass

    try:
        return engine.translate(
            text=text,
            src_lang=src_lang,
            tgt_lang=tgt_lang,
            speed_mode="Fast",
            progress_callback=on_progress,
        )
    except Exception as e:
        traceback.print_exc()
        logger.error(f"Text translation failed: {e}")
        raise gr.Error(f"Translation failed: {e}")


# Current PDF job of each browser session, so Stop can only return the visitor's own document
_pdf_jobs: Dict[str, Dict[str, str]] = {}


def cleanup_old_temp_files():
    """Remove AshTrans temporary folders older than 30 minutes to prevent disk exhaustion."""
    try:
        now = time.time()
        temp_dir = Path(tempfile.gettempdir())
        for path in temp_dir.glob("ashtrans_*"):
            if path.is_dir() and (now - path.stat().st_mtime > 1800):
                shutil.rmtree(path, ignore_errors=True)
        for session, job in list(_pdf_jobs.items()):
            if not Path(job["path"]).parent.is_dir():
                _pdf_jobs.pop(session, None)
    except Exception:
        pass


def handle_pdf_translation(file_obj, src_lang, tgt_lang, speed_mode="Fast", layout_mode="Same layout as original", progress=gr.Progress(), request: gr.Request = None):
    """
    High-performance streaming translation for PDFs up to 100+ pages.
    Streams translated pages in real-time to the UI as they complete.
    Preserves exact layout, images, and fonts when 'Same layout as original' is selected.
    The download is named <original name>_<target language>.pdf.
    """
    hidden = gr.update(visible=False)
    if file_obj is None:
        gr.Warning("Please upload a PDF file.")
        yield "Please upload a PDF file.", hidden, ""
        return

    file_path = file_obj if isinstance(file_obj, str) else getattr(file_obj, "name", "")
    if not file_path or not file_path.lower().endswith(".pdf"):
        gr.Warning("Please upload a PDF file.")
        yield "Please upload a PDF file.", hidden, ""
        return

    cleanup_old_temp_files()

    try:
        orig_name = None
        if isinstance(file_obj, dict):
            orig_name = file_obj.get("orig_name")
        else:
            orig_name = getattr(file_obj, "orig_name", None)

        if not orig_name:
            orig_name = Path(file_path).name

        if not orig_name.lower().endswith(".pdf"):
            orig_name = f"{Path(orig_name).stem}.pdf"

        out_filename = f"{Path(orig_name).stem}_{tgt_lang}.pdf"
        out_dir = Path(tempfile.mkdtemp(prefix="ashtrans_"))
        out_pdf_path = str(out_dir / out_filename)

        session = getattr(request, "session_hash", None)
        if session:
            _pdf_jobs[session] = {"path": out_pdf_path, "filename": out_filename}

        generator = stream_translate_pdf(
            pdf_path=file_path,
            src_lang=src_lang,
            tgt_lang=tgt_lang,
            translator=engine,
            speed_mode=speed_mode or "Fast",
            layout_mode=layout_mode or "Same layout as original",
            out_pdf_path=out_pdf_path,
        )

        for update in generator:
            page_num = update["page_num"]
            total_pages = update["total_pages"]
            full_text = update["full_text"]
            eta = update["eta_seconds"]
            ppm = update["pages_per_minute"]
            pdf_file = update.get("pdf_path")
            is_done = update.get("is_done", False)
            skipped_pages = update.get("skipped_pages", [])

            # CRITICAL: Only yield download button with value when finished!
            # If provided on every intermediate yield, Gradio duplicates and serializes the multi-MB
            # file into /tmp on EVERY single page, exhausting memory/disk and breaking the WebSocket connection.
            pdf_download_update = (
                gr.update(value=pdf_file, label=f"Download {out_filename}", visible=True)
                if is_done and pdf_file and Path(pdf_file).is_file()
                else gr.update(visible=False)
            )

            progress_val = page_num / total_pages if total_pages > 0 else 0
            status_desc = f"Page {page_num} of {total_pages} · ETA: {int(eta)}s · {ppm:.1f} ppm"
            if progress:
                try:
                    progress(progress_val, desc=status_desc)
                except Exception:
                    pass

            skipped_html = ""
            if skipped_pages:
                skipped_str = ", ".join(str(p) for p in skipped_pages)
                skipped_html = f" &nbsp;·&nbsp; <span style='color: #ea580c;'>Skipped pages (kept original): {skipped_str}</span>"

            status_html = (
                f"<div class='at-pdf-status-pill'><b>Page {page_num} / {total_pages}</b>"
                f" &nbsp;·&nbsp; ETA: {int(eta)}s &nbsp;·&nbsp; {ppm:.1f} pages/min{skipped_html}</div>"
            )

            # Cap live preview text to ~30k chars so the browser DOM doesn't freeze on huge PDFs
            if len(full_text) > 30000:
                display_text = (
                    f"--- Translating page {page_num}/{total_pages} (previewing recent text; full document in download) ---\n\n"
                    + full_text[-25000:]
                )
            else:
                display_text = full_text

            yield display_text, pdf_download_update, status_html

    except Exception as e:
        traceback.print_exc()
        logger.error(f"PDF processing failed: {e}")
        raise gr.Error(f"Could not process this PDF: {e}")


def html_block(value, **kwargs):
    """gr.HTML without Gradio's prose styles."""
    return gr.HTML(value, apply_default_css=False, **kwargs)


def busy(label):
    return lambda: gr.update(value=label, interactive=False)


def ready(label):
    return lambda: gr.update(value=label, interactive=True)


# ---------------------------------------------------------------------------
# Static HTML fragments
# ---------------------------------------------------------------------------
SUN_ICON = (
    '<svg class="at-icon-sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.2"/>'
    '<path d="M12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4"/></svg>'
)
MOON_ICON = (
    '<svg class="at-icon-moon" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M20.5 14.2A8.5 8.5 0 0 1 9.8 3.5a8.5 8.5 0 1 0 10.7 10.7Z"/></svg>'
)


def header_html():
    return f"""
<header class="at-header">
  <a class="at-brand" href="./" aria-label="{APP_NAME} home">
    <img class="at-brand-logo" src="{icon_url('logo-128.png')}" alt="" width="40" height="40" />
    <span class="at-brand-text">
      <span class="at-brand-name">{APP_NAME}</span>
      <span class="at-brand-tag">{APP_TAGLINE}</span>
    </span>
  </a>
  <button id="at-theme-toggle" class="at-icon-btn" type="button" aria-label="Toggle dark mode" title="Toggle theme">
    {SUN_ICON}{MOON_ICON}
  </button>
</header>
"""


def pane_title(label, kind):
    return f'<div class="at-pane-title"><span class="at-pane-dot at-pane-dot-{kind}"></span>{label}</div>'


def empty_state_html(title, hint):
    return f"""
<div class="at-empty-inner">
  <img src="{icon_url('logo-128.png')}" alt="" width="64" height="64" />
  <strong>{title}</strong>
  <span>{hint}</span>
</div>
"""


def input_footer_html():
    return f"""
<div class="at-pane-foot">
  <span id="at-char-count" aria-live="polite">0 / {MAX_INPUT_CHARS:,}</span>
  <span class="at-kbd-hint"><kbd>Ctrl</kbd><span>+</span><kbd>Enter</kbd></span>
</div>
"""


FEATURES = (
    ("at-fi-text", "Text translation", "Type or paste, get it translated instantly."),
    ("at-fi-layout", "PDF translation", "Same layout; only the words change."),
    ("at-fi-scan", "Scanned PDFs", "Built-in OCR reads scans and photos."),
    ("at-fi-split", "Split PDF", "Pick pages, get separate PDFs."),
    ("at-fi-image", "Image to PDF", "JPG, PNG, HEIC & more into one PDF."),
    ("at-fi-lang", "Seven languages", None),  # filled with the language names
    ("at-fi-private", "Private & offline", "Runs on your computer; files stay with you."),
    ("at-fi-phone", "On your phone", "Android app and mobile-friendly."),
)


def features_footer_html():
    langs = "".join(
        f'<span lang="{code}" dir="{"rtl" if is_rtl(name) else "ltr"}">{native}</span>'
        for name, (native, code) in NATIVE_NAMES.items()
    )
    cards = []
    for icon, title, text in FEATURES:
        body = f'<div class="at-feature-langs">{langs}</div>' if text is None else f"<p>{text}</p>"
        cards.append(f"""
  <article class="at-feature">
    <span class="at-feature-icon {icon}" aria-hidden="true"></span>
    <div class="at-feature-body">
      <h3>{title}</h3>
      {body}
    </div>
  </article>""")
    return f"""
<section class="at-features" aria-label="Why {APP_NAME}">{"".join(cards)}
</section>
<footer class="at-footer at-footer-compact">
  <div class="at-footer-brand">
    <img src="{icon_url('logo-128.png')}" alt="" width="18" height="18" />
    <b>{APP_NAME}</b>
  </div>
  <p>&middot; Crafted by Ashfak</p>
</footer>
"""


def head_html():
    font_css = (
        "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800"
        "&family=Noto+Sans+Malayalam:wght@400;500;600;700"
        "&family=Noto+Sans+Tamil:wght@400;500;600;700"
        "&family=Noto+Sans+Kannada:wght@400;500;600;700"
        "&family=Noto+Sans+Arabic:wght@400;500;600;700"
        "&family=Noto+Sans+Devanagari:wght@400;500;600;700&display=swap"
    )
    script = (UI_DIR / "app.js").read_text(encoding="utf-8")
    title = APP_NAME
    return f"""
<title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
<meta name="description" content="{APP_DESCRIPTION}" />
<meta name="theme-color" content="#f4f7f5" />
<meta name="color-scheme" content="light dark" />
<meta name="mobile-web-app-capable" content="yes" />
<meta name="apple-mobile-web-app-capable" content="yes" />
<meta name="apple-mobile-web-app-title" content="{APP_NAME}" />
<meta name="apple-mobile-web-app-status-bar-style" content="default" />
<meta name="application-name" content="{APP_NAME}" />
<link rel="icon" type="image/png" sizes="32x32" href="{icon_url('favicon-32.png')}" />
<link rel="icon" type="image/png" sizes="16x16" href="{icon_url('favicon-16.png')}" />
<link rel="apple-touch-icon" sizes="180x180" href="{icon_url('apple-touch-icon.png')}" />
<meta property="og:title" content="{title}" />
<meta property="og:description" content="{APP_DESCRIPTION}" />
<meta property="og:image" content="{icon_url('og-image.png')}" />
<meta name="twitter:title" content="{title}" />
<meta name="twitter:description" content="{APP_DESCRIPTION}" />
<meta name="twitter:image" content="{icon_url('og-image.png')}" />
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link rel="stylesheet" href="{font_css}" />
<script>{script}</script>
"""


def build_theme():
    return gr.themes.Base(
        primary_hue=gr.themes.colors.green,
        secondary_hue=gr.themes.colors.sky,
        neutral_hue=gr.themes.colors.gray,
        radius_size=gr.themes.sizes.radius_lg,
        font=["Inter", "Noto Sans Malayalam", "Noto Sans Tamil", "Noto Sans Kannada", "Noto Sans Arabic",
                  "Noto Sans Devanagari", "Noto Sans", "sans-serif"],
        font_mono=["monospace"],
    )


# ---------------------------------------------------------------------------
# UI layout
# ---------------------------------------------------------------------------
def create_ui():
    lang_names = list(LANGUAGES.keys())

    with gr.Blocks(title=APP_NAME) as demo:
        ranges_state = gr.State(value=[])
        total_pages_state = gr.State(value=0)
        img_items_state = gr.State(value=[])

        html_block(header_html(), elem_classes=["at-header-wrap"])

        with gr.Column(elem_classes=["at-workspace"]):
            mode_toggle = gr.Radio(
                choices=["Text", "PDF", "Split PDF", "Image to PDF"],
                value="Text",
                show_label=False,
                container=False,
                elem_id="at-mode",
                elem_classes=["at-segmented"],
            )

            with gr.Row(elem_classes=["at-langbar"], equal_height=False) as lang_bar:
                src_dropdown = gr.Dropdown(
                    choices=lang_names,
                    value="English",
                    label="From",
                    filterable=False,
                    scale=1,
                    min_width=0,
                    elem_id="at-src",
                    elem_classes=["at-lang-select"],
                )
                swap_btn = gr.Button(
                    "⇄",
                    size="sm",
                    scale=0,
                    min_width=0,
                    elem_id="at-swap",
                    elem_classes=["at-ghost-btn", "at-swap-btn"],
                )
                tgt_dropdown = gr.Dropdown(
                    choices=lang_names,
                    value="Malayalam",
                    label="To",
                    filterable=False,
                    scale=1,
                    min_width=0,
                    elem_id="at-tgt",
                    elem_classes=["at-lang-select"],
                )

            manglish_note = gr.HTML(
                "",
                elem_id="at-manglish-note",
                visible=False,
            )

            # -------------------------------------------------------------
            # Text mode
            # -------------------------------------------------------------
            with gr.Column(visible=True, elem_classes=["at-mode-section"]) as text_section:
                with gr.Row(elem_classes=["at-cta-row"]):
                    text_translate_btn = gr.Button(
                        "Translate",
                        variant="primary",
                        size="lg",
                        elem_id="at-translate-btn",
                        elem_classes=["at-cta"],
                    )
                with gr.Row(elem_classes=["at-panes"], equal_height=True):
                    with gr.Column(elem_classes=["at-pane", "at-pane-in"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Source text", "in"))
                            clear_btn = gr.Button(
                                "Clear",
                                size="sm",
                                scale=0,
                                min_width=0,
                                elem_id="at-clear",
                                elem_classes=["at-ghost-btn", "at-clear-btn"],
                            )
                        text_input = gr.Textbox(
                            lines=7,
                            max_lines=20,
                            max_length=MAX_INPUT_CHARS,
                            placeholder="Type or paste text…",
                            show_label=False,
                            container=False,
                            elem_id="at-text-input",
                        )
                        html_block(input_footer_html())

                    with gr.Column(elem_classes=["at-pane", "at-pane-out"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Translation", "out"))
                            gr.Button(
                                "Copy",
                                size="sm",
                                scale=0,
                                min_width=0,
                                elem_id="at-copy-text",
                                elem_classes=["at-ghost-btn", "at-copy-btn"],
                            )
                        text_output = gr.Textbox(
                            lines=7,
                            max_lines=20,
                            placeholder=" ",
                            show_label=False,
                            container=False,
                            interactive=False,
                            elem_id="at-text-output",
                        )
                        html_block(
                            empty_state_html("Your translation appears here",
                                             "Type something and press Translate"),
                            elem_classes=["at-empty"],
                        )

            # -------------------------------------------------------------
            # PDF mode
            # -------------------------------------------------------------
            with gr.Column(visible=False, elem_classes=["at-mode-section"]) as pdf_section:
                with gr.Row(elem_classes=["at-cta-row"]):
                    pdf_translate_btn = gr.Button(
                        "Translate PDF",
                        variant="primary",
                        size="lg",
                        elem_id="at-translate-pdf-btn",
                        elem_classes=["at-cta"],
                    )
                    pdf_stop_btn = gr.Button(
                        "Stop",
                        variant="stop",
                        size="lg",
                        elem_id="at-stop-btn",
                        elem_classes=["at-cta", "at-stop-btn"],
                        visible=False,
                    )
                with gr.Row(elem_classes=["at-panes", "at-pdf-panes"], equal_height=False):
                    with gr.Column(elem_classes=["at-pane", "at-pane-upload"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Document", "in"))
                        pdf_upload = gr.File(
                            file_types=[".pdf"],
                            file_count="single",
                            show_label=False,
                            container=False,
                            elem_id="at-pdf-upload",
                        )
                        with gr.Accordion("Options", open=False, elem_id="at-pdf-options"):
                            pdf_layout_mode = gr.Radio(
                                choices=["Same layout as original", "Simple text PDF"],
                                value="Same layout as original",
                                label="Translated PDF",
                                elem_id="at-pdf-layout-mode",
                            )
                            pdf_speed_mode = gr.Radio(
                                choices=["Fast", "Best quality"],
                                value="Fast",
                                label="Speed",
                                info="Best quality is slower; documents over 20 pages always use Fast.",
                                elem_id="at-speed-mode",
                            )

                    with gr.Column(elem_classes=["at-pane", "at-pane-out"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Translation", "out"))
                            gr.Button(
                                "Copy",
                                size="sm",
                                scale=0,
                                min_width=0,
                                elem_id="at-copy-pdf",
                                elem_classes=["at-ghost-btn", "at-copy-btn"],
                            )
                        pdf_status = gr.HTML("", elem_id="at-pdf-status")
                        pdf_output = gr.Textbox(
                            lines=7,
                            max_lines=14,
                            placeholder=" ",
                            show_label=False,
                            container=False,
                            interactive=False,
                            elem_id="at-pdf-output",
                        )
                        html_block(
                            empty_state_html("Translated document appears here",
                                             "Upload a PDF and press Translate PDF"),
                            elem_classes=["at-empty"],
                        )
                        pdf_download_btn = gr.DownloadButton(
                            "Download translation (PDF)",
                            visible=False,
                            elem_id="at-download",
                            elem_classes=["at-download-btn"],
                        )

            # -------------------------------------------------------------
            # Split PDF mode
            # -------------------------------------------------------------
            with gr.Column(visible=False, elem_classes=["at-mode-section"]) as split_section:
                with gr.Row(elem_classes=["at-cta-row"]):
                    split_action_btn = gr.Button(
                        "Split PDF",
                        variant="primary",
                        size="lg",
                        elem_id="at-split-btn",
                        elem_classes=["at-cta"],
                    )
                with gr.Row(elem_classes=["at-panes"], equal_height=True):
                    with gr.Column(elem_classes=["at-pane", "at-pane-upload"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Document & Pages", "in"))
                        split_upload = gr.File(
                            file_types=[".pdf"],
                            file_count="single",
                            show_label=False,
                            container=False,
                            height=190,
                            elem_id="at-split-upload",
                        )
                        split_file_info = gr.HTML("", elem_id="at-split-file-info")

                        # Number boxes row
                        with gr.Row(elem_classes=["at-split-num-row"]):
                            from_page_input = gr.Number(
                                label="From page",
                                value=1,
                                minimum=1,
                                precision=0,
                                step=1,
                                elem_id="at-from-page",
                            )
                            to_page_input = gr.Number(
                                label="To page",
                                value=1,
                                minimum=1,
                                precision=0,
                                step=1,
                                elem_id="at-to-page",
                            )
                            add_range_btn = gr.Button(
                                "+ Add range",
                                size="sm",
                                elem_id="at-add-range-btn",
                            )

                        # Free-form typing row
                        with gr.Row(elem_classes=["at-split-text-row"]):
                            split_ranges_text = gr.Textbox(
                                lines=1,
                                max_lines=1,
                                placeholder="e.g. 1-5, 8, 10-15",
                                label="Or type page ranges",
                                container=True,
                                elem_id="at-split-ranges-text",
                            )
                            add_text_ranges_btn = gr.Button(
                                "Add",
                                size="sm",
                                elem_id="at-add-text-ranges-btn",
                            )

                    with gr.Column(elem_classes=["at-pane", "at-pane-out"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Selected ranges & Results", "out"))
                            clear_ranges_btn = gr.Button(
                                "Clear all",
                                size="sm",
                                scale=0,
                                min_width=0,
                                elem_id="at-clear-ranges",
                                elem_classes=["at-ghost-btn"],
                            )
                        ranges_display = gr.HTML(render_ranges_html([]), elem_id="at-ranges-display")
                        remove_range_input = gr.Textbox(visible="hidden", elem_id="at-remove-range-input")

                        with gr.Row(elem_classes=["at-split-action-bar"]):
                            download_all_btn = gr.Button(
                                "Download all",
                                visible=False,
                                elem_id="at-split-dl-all",
                                elem_classes=["at-download-btn"],
                            )
                            download_merged_btn = gr.DownloadButton(
                                "Merge into one PDF",
                                visible=False,
                                elem_id="at-split-merged-dl",
                                elem_classes=["at-download-btn"],
                            )

                        split_download_note = gr.HTML("", elem_id="at-split-download-note")
                        split_files_json = gr.Textbox(visible="hidden", elem_id="at-split-files-json")
                        split_status = gr.HTML("", elem_id="at-split-status")
                        split_results_grid = gr.HTML("", elem_id="at-split-grid-container")

            # -------------------------------------------------------------
            # Image to PDF mode
            # -------------------------------------------------------------
            with gr.Column(visible=False, elem_classes=["at-mode-section"]) as img_section:
                with gr.Row(elem_classes=["at-cta-row"]):
                    img_convert_btn = gr.Button(
                        "Convert to PDF",
                        variant="primary",
                        size="lg",
                        elem_id="at-img-convert-btn",
                        elem_classes=["at-cta"],
                    )
                with gr.Row(elem_classes=["at-panes", "at-img-panes"], equal_height=False):
                    with gr.Column(elem_classes=["at-pane", "at-pane-upload"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Images", "in"))
                        # no file_types: every file reaches the handler, which explains
                        # unsupported ones; ui/app.js still makes the picker show images first
                        img_upload = gr.File(
                            file_count="multiple",
                            show_label=False,
                            container=False,
                            height=170,
                            elem_id="at-img-upload",
                        )
                        html_block(
                            f"<div class='at-img-hint'>Add one or many photos ({IMG_ACCEPT_HINT})</div>"
                        )
                        with gr.Accordion(
                            img_options_label("A4", "Auto", "Small", "One PDF with all images", "High"),
                            open=False,
                            elem_id="at-img-options",
                        ) as img_options_acc:
                            img_page_size = gr.Radio(
                                choices=["A4", "Letter", "Fit to image"],
                                value="A4",
                                label="Page size",
                                elem_id="at-img-page-size",
                            )
                            img_orientation = gr.Radio(
                                choices=["Auto", "Portrait", "Landscape"],
                                value="Auto",
                                label="Orientation",
                                elem_id="at-img-orientation",
                            )
                            img_margin = gr.Radio(
                                choices=["None", "Small", "Large"],
                                value="Small",
                                label="Margins",
                                elem_id="at-img-margin",
                            )
                            img_output = gr.Radio(
                                choices=[("One PDF", "One PDF with all images"),
                                         ("Separate PDFs", "Separate PDF for each image")],
                                value="One PDF with all images",
                                label="Make",
                                elem_id="at-img-output",
                            )
                            img_quality = gr.Radio(
                                choices=[("Best quality", "High"), ("Smaller file", "Compressed")],
                                value="High",
                                label="Quality",
                                elem_id="at-img-quality",
                            )

                    with gr.Column(elem_classes=["at-pane", "at-pane-out"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Pages & Results", "out"))
                            img_clear_btn = gr.Button(
                                "Clear all",
                                size="sm",
                                scale=0,
                                min_width=0,
                                elem_id="at-img-clear",
                                elem_classes=["at-ghost-btn"],
                            )
                        img_grid = gr.HTML(render_images_grid([]), elem_id="at-img-grid-wrap")
                        img_action_input = gr.Textbox(visible="hidden", elem_id="at-img-action-input")
                        img_status = gr.HTML("", elem_id="at-img-status")
                        with gr.Row(elem_classes=["at-split-action-bar"]):
                            img_dl_all_btn = gr.Button(
                                "Download all",
                                visible=False,
                                elem_id="at-img-dl-all",
                                elem_classes=["at-download-btn"],
                            )
                        img_download_note = gr.HTML("", elem_id="at-img-download-note")
                        img_files_json = gr.Textbox(visible="hidden", elem_id="at-img-files-json")
                        img_results = gr.HTML("", elem_id="at-img-results")

        html_block(features_footer_html(), elem_classes=["at-bottom-wrap"])

        # -----------------------------------------------------------------
        # Events
        # -----------------------------------------------------------------
        mode_toggle.change(
            fn=switch_mode,
            inputs=[mode_toggle, src_dropdown, tgt_dropdown],
            outputs=[text_section, pdf_section, split_section, img_section, lang_bar, manglish_note],
            queue=False,
        )

        swap_btn.click(
            fn=swap_languages,
            inputs=[src_dropdown, tgt_dropdown, text_input, text_output],
            outputs=[src_dropdown, tgt_dropdown, text_input, text_output, manglish_note],
            queue=False,
        )

        for dropdown in (src_dropdown, tgt_dropdown):
            dropdown.change(
                fn=update_lang_selection,
                inputs=[src_dropdown, tgt_dropdown],
                outputs=[text_input, text_output, pdf_output, manglish_note],
                queue=False,
            )

        clear_btn.click(fn=lambda: ("", ""), outputs=[text_input, text_output], queue=False)

        # Text mode translate
        text_translate_btn.click(
            fn=busy("Translating…"), outputs=[text_translate_btn], queue=False
        ).then(
            fn=handle_text_translation,
            inputs=[text_input, src_dropdown, tgt_dropdown],
            outputs=[text_output],
        ).then(
            fn=ready("Translate"), outputs=[text_translate_btn], queue=False
        )

        # PDF mode translate with streaming updates and cancellation support
        pdf_job = pdf_translate_btn.click(
            fn=lambda: (gr.update(visible=False), gr.update(visible=True)),
            outputs=[pdf_translate_btn, pdf_stop_btn],
        ).then(
            fn=handle_pdf_translation,
            inputs=[pdf_upload, src_dropdown, tgt_dropdown, pdf_speed_mode, pdf_layout_mode],
            outputs=[pdf_output, pdf_download_btn, pdf_status],
        ).then(
            fn=lambda: (gr.update(visible=True), gr.update(visible=False)),
            outputs=[pdf_translate_btn, pdf_stop_btn],
        )

        def on_pdf_stop(request: gr.Request):
            job = _pdf_jobs.get(getattr(request, "session_hash", None) or "", {})
            pdf_path = job.get("path")
            out_fn = job.get("filename", "translation.pdf")
            if pdf_path and Path(pdf_path).is_file() and Path(pdf_path).stat().st_size > 0:
                dl_update = gr.update(value=pdf_path, label=f"Download {out_fn} (partial)", visible=True)
                status = "<div class='at-pdf-status-pill'><b>Translation stopped</b> · Partial document saved</div>"
            else:
                dl_update = gr.update(visible=False)
                status = "<div class='at-pdf-status-pill'><b>Translation stopped</b></div>"
            return gr.update(visible=True), gr.update(visible=False), dl_update, status

        pdf_stop_btn.click(
            fn=on_pdf_stop,
            outputs=[pdf_translate_btn, pdf_stop_btn, pdf_download_btn, pdf_status],
            cancels=[pdf_job],
        )

        pdf_upload.clear(
            fn=lambda: ("", gr.update(visible=False), ""),
            outputs=[pdf_output, pdf_download_btn, pdf_status],
            queue=False,
        )

        # Split mode events
        split_upload.change(
            fn=on_split_file_change,
            inputs=[split_upload],
            outputs=[
                split_file_info,
                from_page_input,
                to_page_input,
                total_pages_state,
                ranges_state,
                ranges_display,
                split_ranges_text,
                download_all_btn,
                download_merged_btn,
                split_files_json,
                split_results_grid,
                split_status,
                split_download_note,
            ],
            queue=False,
        )

        split_upload.clear(
            fn=on_split_file_change,
            inputs=[split_upload],
            outputs=[
                split_file_info,
                from_page_input,
                to_page_input,
                total_pages_state,
                ranges_state,
                ranges_display,
                split_ranges_text,
                download_all_btn,
                download_merged_btn,
                split_files_json,
                split_results_grid,
                split_status,
                split_download_note,
            ],
            queue=False,
        )

        add_range_btn.click(
            fn=add_range_from_numbers,
            inputs=[from_page_input, to_page_input, total_pages_state, ranges_state],
            outputs=[ranges_state, ranges_display, split_ranges_text],
            queue=False,
        )

        add_text_ranges_btn.click(
            fn=add_ranges_from_text,
            inputs=[split_ranges_text, total_pages_state, ranges_state],
            outputs=[ranges_state, ranges_display, split_ranges_text],
            queue=False,
        )

        split_ranges_text.submit(
            fn=add_ranges_from_text,
            inputs=[split_ranges_text, total_pages_state, ranges_state],
            outputs=[ranges_state, ranges_display, split_ranges_text],
            queue=False,
        )

        remove_range_input.change(
            fn=remove_range_by_index,
            inputs=[remove_range_input, ranges_state],
            outputs=[ranges_state, ranges_display, split_ranges_text],
            queue=False,
        )

        clear_ranges_btn.click(
            fn=clear_all_ranges,
            outputs=[ranges_state, ranges_display, split_ranges_text],
            queue=False,
        )

        split_action_btn.click(
            fn=busy("Splitting PDF…"), outputs=[split_action_btn], queue=False
        ).then(
            fn=handle_split_pdf,
            inputs=[split_upload, ranges_state, split_ranges_text, total_pages_state],
            outputs=[
                download_all_btn,
                download_merged_btn,
                split_files_json,
                split_results_grid,
                split_status,
                split_download_note,
            ],
        ).then(
            fn=ready("Split PDF"), outputs=[split_action_btn], queue=False
        )

        download_all_btn.click(
            fn=None,
            js=DOWNLOAD_ALL_JS,
            queue=False,
        )

        # Image to PDF events
        img_upload.upload(
            fn=on_images_upload,
            inputs=[img_upload, img_items_state],
            outputs=[img_items_state, img_grid, img_status, img_upload],
        )

        img_action_input.change(
            fn=on_image_action,
            inputs=[img_action_input, img_items_state],
            outputs=[img_items_state, img_grid],
            queue=False,
        )

        img_clear_btn.click(
            fn=clear_images,
            outputs=[img_items_state, img_grid, img_status, img_dl_all_btn,
                     img_files_json, img_results, img_download_note],
            queue=False,
        )

        def on_img_page_size(size):
            fit = size == "Fit to image"
            hint = "Not used with Fit to image" if fit else None
            return (gr.update(interactive=not fit, info=hint),
                    gr.update(interactive=not fit, info=hint))

        img_page_size.change(
            fn=on_img_page_size,
            inputs=[img_page_size],
            outputs=[img_orientation, img_margin],
            queue=False,
        )

        img_option_inputs = [img_page_size, img_orientation, img_margin, img_output, img_quality]
        for option in img_option_inputs:
            option.change(
                fn=lambda *vals: gr.update(label=img_options_label(*vals)),
                inputs=img_option_inputs,
                outputs=[img_options_acc],
                queue=False,
            )

        img_convert_btn.click(
            fn=busy("Converting…"), outputs=[img_convert_btn], queue=False
        ).then(
            fn=handle_images_to_pdf,
            inputs=[img_items_state, img_page_size, img_orientation, img_margin, img_output, img_quality],
            outputs=[img_dl_all_btn, img_files_json, img_results, img_status, img_download_note],
        ).then(
            fn=ready("Convert to PDF"), outputs=[img_convert_btn], queue=False
        )

        img_dl_all_btn.click(
            fn=None,
            js=IMG_DOWNLOAD_ALL_JS,
            queue=False,
        )

    return demo


AUTH_FILE = BASE_DIR / "auth.json"


def login_credentials() -> Optional[List[Tuple[str, str]]]:
    """Username/password from auth.json ({"username": "...", "password": "..."}), or None.

    Optional: without the file the app opens without a login, also on the internet
    (run_remote.sh / Tailscale Funnel). auth.json is kept out of git.
    """
    if not AUTH_FILE.is_file():
        return None
    try:
        data = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
        user, password = str(data["username"]).strip(), str(data["password"])
        if user and password:
            return [(user, password)]
    except Exception:
        traceback.print_exc()
    logger.warning("auth.json is not valid; starting without a login")
    return None


def launch_kwargs():
    return dict(
        theme=build_theme(),
        css=(UI_DIR / "styles.css").read_text(encoding="utf-8"),
        head=head_html(),
        favicon_path=str(ICONS_DIR / "icon-512.png"),
        pwa=True,
        auth=login_credentials(),
        auth_message=f"Sign in to {APP_NAME}",
    )


if __name__ == "__main__":
    os.chdir(BASE_DIR)
    # Load the model while the UI starts, so the first translation doesn't wait for it.
    threading.Thread(target=engine.load_model, name="model-preload", daemon=True).start()
    app = create_ui()
    # Queue enabled with concurrency limit to prevent blocking
    app.queue(max_size=50, default_concurrency_limit=2)
    app.launch(
        server_name="0.0.0.0",
        server_port=7860,
        share=False,
        show_error=True,
        max_threads=40,
        **launch_kwargs(),
    )
