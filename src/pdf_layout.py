"""Translate one PDF page in place while keeping its layout.

How a page is processed:

1. Read the text lines, plus the drawn table borders and the pictures on the page.
2. Re-join pieces that PyMuPDF split on one baseline, then stack lines into units:
   a wrapped paragraph, or a bilingual label such as "अनुक्रमांक / Roll Number".
3. Decide what each unit should say. Bilingual forms repeat every label in two
   scripts, so only the copy in the source language is translated (otherwise the
   output says everything twice). Dates, IDs, phone numbers, URLs and e-mails at
   the edges are kept as they are, and ALL CAPS / curly quotes are tidied so the
   model translates them instead of copying them.
4. Translate the whole page in one batch per source language.
5. Give each translation exactly its original box (overlapping boxes are shrunk apart),
   remove all original glyphs of those boxes in one redaction pass (pictures, borders
   and cell shading stay), then draw each translation with insert_htmlbox inside its
   box only: original size, then tighter lines, then smaller text. Nothing is drawn
   outside its box, so translations cannot overlap.

Scanned pages go through the same steps using Tesseract's line boxes; the old
text is painted over with the surrounding background colour instead of removed.
"""
from __future__ import annotations

import html
import logging
import re
import traceback
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import pymupdf

from src.config import LANGUAGES
from src.ocr import tesseract_lang
from src.text_utils import clean_mt_output, normalize_for_mt, split_into_sentences

logger = logging.getLogger(__name__)

# True: draw a thin red rectangle around every detected text box in the output PDF.
DEBUG_LAYOUT = False
# True: a translation may widen sideways into EMPTY space beside it (never over other
# text, borders or the other column), so short lines like list items stay readable.
# False: every translation stays inside its original box exactly.
GROW_INTO_FREE_SPACE = True

BASE_DIR = Path(__file__).resolve().parent.parent
FONT_DIRS = (BASE_DIR / "fonts", Path("/usr/share/fonts/truetype/noto"))

# family -> (regular file, bold file)
FONT_FILES = {
    "NotoSans": ("NotoSans-Regular.ttf", "NotoSans-Bold.ttf"),
    "NotoSansMalayalam": ("NotoSansMalayalam-Regular.ttf", "NotoSansMalayalam-Bold.ttf"),
    "NotoSansDevanagari": ("NotoSansDevanagari-Regular.ttf", "NotoSansDevanagari-Bold.ttf"),
    "NotoSansTamil": ("NotoSansTamil-Regular.ttf", "NotoSansTamil-Bold.ttf"),
    "NotoSansKannada": ("NotoSansKannada-Regular.ttf", "NotoSansKannada-Bold.ttf"),
    "NotoNaskhArabic": ("NotoNaskhArabic-Regular.ttf", "NotoNaskhArabic-Bold.ttf"),
}
TARGET_FAMILY = {
    "English": "NotoSans",
    "Manglish": "NotoSans",
    "Malayalam": "NotoSansMalayalam",
    "Tamil": "NotoSansTamil",
    "Kannada": "NotoSansKannada",
    "Hindi": "NotoSansDevanagari",
    "Arabic": "NotoNaskhArabic",
}

LANG_SCRIPT = {"English": "latn", "Manglish": "latn", "Malayalam": "mlym", "Hindi": "deva", "Arabic": "arab",
               "Tamil": "taml", "Kannada": "knda"}
SCRIPT_LANG = {"latn": "English", "mlym": "Malayalam", "deva": "Hindi", "arab": "Arabic",
               "taml": "Tamil", "knda": "Kannada"}

_BOLD_FONT = re.compile(r"bold|black|heavy|semibold|demi", re.I)
_ITALIC_FONT = re.compile(r"italic|oblique", re.I)
# Bullet glyphs from symbol fonts (e.g. Wingdings3 "f" is an arrow): drawn, not translated.
_SYMBOL_FONT = re.compile(r"wingding|webding|dingbat|symbol", re.I)
_MARKER_ONLY = re.compile(r"^\s*(?:[-•▪●◦*·➢►▶✓✔■□]|\(?\d{1,3}[.)]|\(?[A-Za-z][.)]|\(?[ivxIVX]{1,4}[.)])\s*$")
_LIST_MARKER = re.compile(r"^\s*(?:[-•▪●◦*·]|\(?\d{1,3}[.)]|\(?[A-Za-z][.)]|\(?[ivxIVX]{1,4}[.)])\s")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
_EMAIL = re.compile(r"(?:[\w.+-]|\[dot\])+(?:@|\[at\])[\w-]+(?:(?:\.|\[dot\])[\w-]+)+", re.I)
_DATE = re.compile(r"\d{1,4}[./-]\d{1,2}[./-]\d{1,4}")
_BLANKS = re.compile(r"[.…_·\-–—]+")
_TERMINAL = ".!?।॥؟:;"
_CONTINUES_AFTER = ",-–—(&/+"
_CONNECTORS = {
    "a", "an", "and", "or", "of", "the", "to", "in", "on", "for", "with", "by", "at",
    "from", "as", "under", "into", "onto", "your", "their", "its", "our", "his", "her",
    "is", "are", "be", "was", "were", "that", "which", "who", "per", "than", "&",
}
# Short words that are ordinary words (not acronyms) when a line is in ALL CAPS.
_SMALL_WORDS = {
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "by", "and", "or", "as",
    "is", "be", "are", "was", "it", "its", "if", "no", "not", "from", "with", "has",
    "had", "he", "she", "we", "you", "our", "his", "her", "my", "me", "all", "any",
    "can", "may", "per", "off", "out", "up", "via", "yes", "do", "so", "new", "old",
}
_SAMPLE_DPI = 200


# --------------------------------------------------------------------------- fonts
@lru_cache(maxsize=1)
def _fonts() -> Tuple[str, pymupdf.Archive]:
    """CSS @font-face rules for the Noto fonts that exist, plus an archive to load them."""
    archive = pymupdf.Archive()
    dirs = [d for d in FONT_DIRS if d.is_dir()]
    for d in dirs:
        archive.add(str(d))
    rules = []
    for family, (regular, bold) in FONT_FILES.items():
        for weight, name in (("normal", regular), ("bold", bold)):
            if any((d / name).is_file() for d in dirs):
                rules.append(f"@font-face {{font-family: {family}; font-weight: {weight}; src: url('{name}');}}")
    rules.append("body, div, span, p {margin: 0; padding: 0;}")
    return "\n".join(rules), archive


# ------------------------------------------------------------------------- scripts
def _script(ch: str) -> Optional[str]:
    o = ord(ch)
    if 0x0900 <= o <= 0x097F or 0xA8E0 <= o <= 0xA8FF:
        return "deva"
    if 0x0D00 <= o <= 0x0D7F:
        return "mlym"
    if 0x0B80 <= o <= 0x0BFF or 0x11FC0 <= o <= 0x11FFF:
        return "taml"
    if 0x0C80 <= o <= 0x0CFF:
        return "knda"
    if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F or 0x08A0 <= o <= 0x08FF \
            or 0xFB50 <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF:
        return "arab"
    if ch.isalpha():
        return "latn" if o < 0x0250 or 0x1E00 <= o <= 0x1EFF else "other"
    return None


def _script_counts(text: str) -> Counter:
    # URLs and e-mails are language-neutral; don't let them decide the script.
    text = _EMAIL.sub(" ", _URL.sub(" ", text))
    return Counter(s for s in map(_script, text) if s)


def _dominant_script(text: str) -> Optional[str]:
    counts = _script_counts(text)
    return counts.most_common(1)[0][0] if counts else None


def _letters(text: str) -> int:
    return sum(_script_counts(text).values())


def _lang_for_script(script: Optional[str], src_lang: str) -> Optional[str]:
    if script is None:
        return None
    if script == LANG_SCRIPT.get(src_lang):
        return src_lang
    return SCRIPT_LANG.get(script)


def _segments(text: str) -> List[Tuple[str, Optional[str]]]:
    """Split "हिंदी / English" style text at slashes that separate two scripts."""
    cuts = []
    for m in re.finditer(r"\s*[/|]\s*", text):
        before = next((s for s in map(_script, reversed(text[: m.start()])) if s), None)
        after = next((s for s in map(_script, text[m.end():]) if s), None)
        if before and after and before != after:
            cuts.append(m)
    pieces, start = [], 0
    for m in cuts:
        pieces.append(text[start: m.start()])
        start = m.end()
    pieces.append(text[start:])
    return [(p.strip(), _dominant_script(p)) for p in pieces if p.strip()]


# --------------------------------------------------------------------- data model
@dataclass
class _Span:
    text: str
    size: float
    bold: bool
    italic: bool
    color: int


@dataclass
class _Line:
    rect: pymupdf.Rect
    text: str
    spans: List[_Span]
    frags: List[pymupdf.Rect]   # bbox of every original span (visible or hidden): redacted
    text_x0: Optional[float] = None  # where the words start after a list number ("6.  Which")
    size: float = 10.0
    script: Optional[str] = None
    segments: List[Tuple[str, Optional[str]]] = field(default_factory=list)

    def finish(self) -> "_Line":
        if self.text_x0 is None:
            self.text_x0 = self.rect.x0
        sizes = Counter()
        for sp in self.spans:
            sizes[round(sp.size, 1)] += len(sp.text.strip()) or 1
        self.size = sizes.most_common(1)[0][0] if sizes else max(self.rect.height * 0.8, 4.0)
        self.script = _dominant_script(self.text)
        self.segments = _segments(self.text)
        return self


@dataclass
class _Unit:
    lines: List[_Line]
    rect: pymupdf.Rect
    keep: bool = True            # leave the original glyphs untouched
    bilingual: bool = False
    paired: bool = False         # absorbed a twin paragraph in _pair_twins
    chosen_script: Optional[str] = None
    lang: Optional[str] = None   # source language of `source`
    source: str = ""             # text to translate (or to redraw for passthrough)
    passthrough: bool = False    # already in the target language: redraw as is
    prefix: str = ""
    suffix: str = ""
    sentences: List[str] = field(default_factory=list)
    translated: str = ""

    def add(self, line: _Line) -> None:
        self.lines.append(line)
        self.rect |= line.rect

    @property
    def runs(self) -> List[str]:
        """Scripts in reading order, e.g. ["deva", "latn"] for a Hindi/English pair."""
        out: List[str] = []
        for line in self.lines:
            for text, script in line.segments:
                if script and _letters(text) >= 2 and (not out or out[-1] != script):
                    out.append(script)
        return out

    @property
    def size(self) -> float:
        return max(line.size for line in self.lines)

    def original_text(self) -> str:
        return " ".join(line.text.strip() for line in self.lines)


# -------------------------------------------------------------- page geometry
@dataclass
class _Geometry:
    vborders: List[Tuple[float, float, float]]   # (x, y0, y1)
    hborders: List[Tuple[float, float, float]]   # (y, x0, x1)
    pictures: List[pymupdf.Rect]
    content: pymupdf.Rect


def _borders(page: pymupdf.Page) -> Tuple[list, list]:
    vb, hb = [], []
    page_area = abs(page.rect)

    def add_rect(r: pymupdf.Rect) -> None:
        if r.is_empty and r.width < 0.1 and r.height < 0.1:
            return
        if r.width * r.height > 0.5 * page_area:
            return  # page background
        if r.width < 1.5 and r.height > 2:
            vb.append(((r.x0 + r.x1) / 2, r.y0, r.y1))
        elif r.height < 1.5 and r.width > 2:
            hb.append(((r.y0 + r.y1) / 2, r.x0, r.x1))
        elif r.width >= 2 and r.height >= 2:
            vb.extend([(r.x0, r.y0, r.y1), (r.x1, r.y0, r.y1)])
            hb.extend([(r.y0, r.x0, r.x1), (r.y1, r.x0, r.x1)])

    try:
        drawings = page.get_drawings()
    except Exception:  # damaged content streams should not stop translation
        drawings = []
    for path in drawings:
        for item in path.get("items", []):
            kind = item[0]
            if kind == "l":
                p, q = item[1], item[2]
                if abs(p.x - q.x) < 1.0 and abs(p.y - q.y) > 2:
                    vb.append(((p.x + q.x) / 2, min(p.y, q.y), max(p.y, q.y)))
                elif abs(p.y - q.y) < 1.0 and abs(p.x - q.x) > 2:
                    hb.append(((p.y + q.y) / 2, min(p.x, q.x), max(p.x, q.x)))
            elif kind == "re":
                add_rect(pymupdf.Rect(item[1]))
            elif kind == "qu":
                add_rect(pymupdf.Quad(item[1]).rect)
    return vb, hb


def _pictures(page: pymupdf.Page, lines: Sequence[_Line]) -> List[pymupdf.Rect]:
    """Photos, logos and barcodes that text must not cover (not backgrounds or watermarks)."""
    try:
        infos = page.get_image_info()
    except Exception:
        return []
    page_area = abs(page.rect)
    boxes = [pymupdf.Rect(i["bbox"]) & page.rect for i in infos]
    sizes = Counter((round(b.width), round(b.height)) for b in boxes if not b.is_empty)
    out = []
    for b in boxes:
        if b.is_empty or abs(b) > 0.3 * page_area:
            continue
        if sizes[(round(b.width), round(b.height))] >= 4:
            continue  # tiled watermark
        if any(abs(b & ln.rect) > 0.25 * abs(ln.rect) for ln in lines):
            continue  # text is printed on top of it, so it is a background
        out.append(b)
    return out


def _geometry(page: pymupdf.Page, lines: Sequence[_Line], extra: Sequence[pymupdf.Rect], vb, hb) -> _Geometry:
    pictures = _pictures(page, lines)
    content = pymupdf.Rect()
    for r in [ln.rect for ln in lines] + list(extra) + pictures:
        content |= r
    for x, y0, y1 in vb:
        content |= pymupdf.Rect(x, y0, x, y1)
    for y, x0, x1 in hb:
        content |= pymupdf.Rect(x0, y, x1, y)
    content &= page.rect
    if content.is_empty:
        content = pymupdf.Rect(page.rect)
    return _Geometry(vb, hb, pictures, content)


# ------------------------------------------------------------------- reading text
def _read_lines(page: pymupdf.Page, bullets: Optional[list] = None) -> Tuple[List[_Line], List[pymupdf.Rect], int, int]:
    """Horizontal text lines, boxes of text we must leave alone, visible and hidden char counts."""
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    data = page.get_text("dict", flags=flags)
    lines: List[_Line] = []
    fixed: List[pymupdf.Rect] = []
    visible = hidden = 0
    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        for raw in block.get("lines", []):
            spans = [s for s in raw.get("spans", []) if s.get("text")]
            text = "".join(s["text"] for s in spans)
            if not text.strip():
                continue
            rect = pymupdf.Rect(raw["bbox"])
            dx, dy = raw.get("dir", (1, 0))
            if abs(dy) > 0.05 or dx < 0 or raw.get("wmode", 0):
                fixed.append(rect)  # rotated or vertical text stays as it is
                continue
            # a bullet from a symbol font at the start of the line stays as drawn
            first = next((k for k, sp in enumerate(spans) if sp["text"].strip()), None)
            if (first is not None and _SYMBOL_FONT.search(spans[first].get("font", ""))
                    and len(spans[first]["text"].strip()) <= 2):
                fixed.append(pymupdf.Rect(spans[first]["bbox"]))
                if bullets is not None:  # (bbox, colour, NotoSans look-alike)
                    arrow = "wingdings3" in spans[first].get("font", "").lower()
                    bullets.append((pymupdf.Rect(spans[first]["bbox"]), int(spans[first].get("color", 0)),
                                    "‣" if arrow else "•"))
                spans = spans[first + 1:]
                text = "".join(sp["text"] for sp in spans)
                if not text.strip():
                    continue
                rect = pymupdf.Rect()
                for sp in spans:
                    if sp["text"].strip():
                        rect |= pymupdf.Rect(sp["bbox"])
            # where the words start after a list number: wrapped lines align there
            text_x0 = next((sp["bbox"][0] for sp in spans
                            if sp["text"].strip() and not _MARKER_ONLY.match(sp["text"])), rect.x0)
            out_spans = []
            for s in spans:
                n = len(s["text"].strip())
                if s.get("alpha", 255) == 0:
                    hidden += n
                    continue
                visible += n
                font = s.get("font", "")
                flags_ = s.get("flags", 0)
                out_spans.append(_Span(
                    text=s["text"],
                    size=float(s.get("size", 10.0)),
                    bold=bool(flags_ & 16) or bool(_BOLD_FONT.search(font)),
                    italic=bool(flags_ & 2) or bool(_ITALIC_FONT.search(font)),
                    color=int(s.get("color", 0)),
                ))
            if out_spans:
                boxes = [pymupdf.Rect(s["bbox"]) for s in spans if s["text"].strip()]
                lines.append(_Line(rect, text, out_spans, boxes or [pymupdf.Rect(rect)], text_x0=text_x0))
    return lines, fixed, visible, hidden


def _has_vborder_between(vb, x0: float, x1: float, y0: float, y1: float) -> bool:
    h = max(y1 - y0, 0.1)
    for x, a, b in vb:
        if x0 <= x <= x1 and min(b, y1) - max(a, y0) > 0.5 * h:
            return True
    return False


def _has_hborder_between(hb, y0: float, y1: float, x0: float, x1: float) -> bool:
    for y, a, b in hb:
        if y0 <= y <= y1 and min(b, x1) - max(a, x0) > 2:
            return True
    return False


def _edge_count(lines: Sequence[_Line], x: float, side: str, skip: Optional["_Line"] = None) -> int:
    """How many lines start (side="x0") or end (side="x1") within 2pt of x: a column edge.
    Lines on the baseline of `skip` don't count (they are pieces of the line being tested)."""
    return sum(1 for l in lines
               if abs(getattr(l.rect, side) - x) <= 2.0 and not (skip and _same_baseline(l, skip)))


def _near(lines: Sequence[_Line], left: _Line, right: _Line) -> List[_Line]:
    """Lines on the rows just above and below a pair of pieces (not on their baseline)."""
    size = max((sp.size for sp in left.spans + right.spans), default=10.0)
    y0 = min(left.rect.y0, right.rect.y0) - 4 * size
    y1 = max(left.rect.y1, right.rect.y1) + 4 * size
    return [l for l in lines if l.rect.y1 > y0 and l.rect.y0 < y1 and not _same_baseline(l, left)]


def _gap_crossed(near: Sequence[_Line], left: _Line, right: _Line, at_least: int = 1) -> bool:
    """Do neighbouring lines run straight through the gap between left and right?"""
    x_lo, x_hi = left.rect.x1, right.rect.x0
    return sum(1 for l in near if l.rect.x0 < x_lo - 1 and l.rect.x1 > x_hi + 1) >= at_least


def _is_gutter(lines: Sequence[_Line], left: _Line, right: _Line) -> bool:
    """Is the gap between two pieces on one baseline the space between two text columns?

    Judged on the rows just above and below: in a column layout no line there crosses
    the gap, and the gap sits on a column edge (neighbouring lines end where `left` ends
    or start where `right` starts). In single-column text, ordinary lines run straight
    through the gap; on a form, edges far away on the page don't count.
    """
    near = _near(lines, left, right)
    x_lo, x_hi = left.rect.x1, right.rect.x0
    crossing = sum(1 for l in near if l.rect.x0 < x_lo - 1 and l.rect.x1 > x_hi + 1)
    edges = max(_edge_count(near, x_lo, "x1"), _edge_count(near, x_hi, "x0"))
    # a stray full-width footer, title or box next to the columns doesn't outweigh the edge
    return edges >= 2 and crossing < max(2, edges)


def _same_baseline(a: _Line, b: _Line) -> bool:
    h = min(a.rect.height, b.rect.height)
    return h > 0 and min(a.rect.y1, b.rect.y1) - max(a.rect.y0, b.rect.y0) >= 0.6 * h


def _join_justified(lines: List[_Line], vb) -> List[_Line]:
    """Re-join a justified line that PyMuPDF split at its wide word gaps.

    "6. Parochial      participant      political" spans its column from the left edge
    to the right edge; translated piece by piece, the pieces pile up on each other.
    """
    out = sorted(lines, key=lambda l: (round(l.rect.y0, 1), l.rect.x0))
    i = 0
    while i < len(out):
        row = [out[i]]
        for ln in out[i + 1:]:
            if _same_baseline(out[i], ln) and ln.rect.x0 >= row[-1].rect.x1 - 1:
                row.append(ln)
        row.sort(key=lambda l: l.rect.x0)
        run = row[:1]
        for ln in row[1:]:
            prev, size = run[-1], max(run[-1].size, ln.size)
            gap = ln.rect.x0 - prev.rect.x1
            if gap > 2.5 * size or abs(prev.size - ln.size) > 0.3 * size \
                    or _has_vborder_between(vb, prev.rect.x1 - 0.5, ln.rect.x0 + 0.5,
                                            max(prev.rect.y0, ln.rect.y0), min(prev.rect.y1, ln.rect.y1)) \
                    or not _gap_crossed(_near(out, prev, ln), prev, ln, at_least=2) \
                    or _is_gutter(out, prev, ln):
                break  # a stretched word space lies inside a column: lines above/below cross it
            run.append(ln)
        if len(run) >= 2 and all(_letters(l.text) for l in run) \
                and _edge_count(out, run[0].rect.x0, "x0", run[0]) >= 2 \
                and _edge_count(out, run[-1].rect.x1, "x1", run[0]) >= 2:
            head = run[0]
            for ln in run[1:]:
                head.text = head.text.rstrip() + " " + ln.text.lstrip()
                head.rect |= ln.rect
                head.frags.extend(ln.frags)
                head.spans.extend(ln.spans)
                out.remove(ln)
            head.finish()
        i += 1
    return out


def _join_baseline(lines: List[_Line], vb) -> List[_Line]:
    """Re-join pieces of one visual line (PyMuPDF splits at font changes and odd gaps)."""
    all_lines = list(lines)
    out: List[_Line] = []
    for ln in sorted(lines, key=lambda l: l.rect.x0):
        size = max((sp.size for sp in ln.spans), default=10.0)
        target = None
        for cand in out:
            r, c = ln.rect, cand.rect
            h = min(r.height, c.height)
            if h <= 0 or min(r.y1, c.y1) - max(r.y0, c.y0) < 0.6 * h:
                continue
            csize = max((sp.size for sp in cand.spans), default=10.0)
            if abs(size - csize) > 0.3 * max(size, csize):
                continue
            gap = r.x0 - c.x1
            if gap < -0.5 * size or gap > 1.2 * max(size, csize):
                continue
            if gap > 0.6 * size and (not _letters(ln.text) or not _letters(cand.text)):
                continue  # "2." + text: keep the list number as its own piece
            if _has_vborder_between(vb, c.x1 - 0.5, r.x0 + 0.5, max(r.y0, c.y0), min(r.y1, c.y1)):
                continue
            if gap > 0.4 * size and _is_gutter(all_lines, cand, ln):
                continue  # left column + right column: never one line
            target = cand
            break
        if target is None:
            out.append(_Line(pymupdf.Rect(ln.rect), ln.text, list(ln.spans), list(ln.frags), text_x0=ln.text_x0))
            continue
        gap = ln.rect.x0 - target.rect.x1
        needs_space = gap > 0.2 * size and not target.text[-1:].isspace() and not ln.text[:1].isspace()
        target.text += (" " if needs_space else "") + ln.text
        target.rect |= ln.rect
        target.frags.extend(ln.frags)
        target.spans.extend(ln.spans)
    return _join_justified([ln.finish() for ln in out], vb)


def _first_char(text: str) -> str:
    return next((ch for ch in text if ch.isalnum() or _script(ch)), "")


def _continues(a: _Line, b: _Line, unit: _Unit) -> bool:
    """Is line b the wrapped continuation of line a (same script)?"""
    tail, head = a.text.rstrip(), b.text.lstrip()
    if not tail or not head:
        return False
    first = _first_char(head)
    if tail[-1] in _TERMINAL:
        return first.islower()
    if tail[-1] in _CONTINUES_AFTER:
        return True
    last_word = re.sub(r"\W+$", "", tail.split()[-1]).lower()
    if last_word in _CONNECTORS:
        return True
    if first.islower():
        return True
    widest = max(line.rect.x1 for line in unit.lines + [b])
    wide = a.rect.x1 >= widest - 2 * a.size
    if first.isdigit() or b.script in ("deva", "mlym", "arab", "taml", "knda"):
        return wide
    return False


def _can_stack(unit: _Unit, b: _Line, hb) -> bool:
    a = unit.lines[-1]
    if not a.script or not b.script or "other" in (a.script, b.script):
        return False
    size = max(a.size, b.size)
    if b.rect.y0 < a.rect.y0 + 0.5 * a.rect.height:
        return False
    if b.rect.y0 - a.rect.y1 > 0.65 * size:
        return False
    if not 0.75 <= a.size / max(b.size, 0.1) <= 1.34:
        return False
    tol = max(2.5, 0.35 * size)
    left = abs(a.rect.x0 - b.rect.x0) <= tol
    # hanging indent: "6.  Which institutions ..." wraps under "Which", not under "6."
    hanging = (_LIST_MARKER.match(unit.lines[0].text) is not None and b.rect.x0 > unit.lines[0].rect.x0 + tol
               and abs((unit.lines[0].text_x0 or unit.lines[0].rect.x0) - b.rect.x0) <= tol)
    left = left or hanging
    center = abs((a.rect.x0 + a.rect.x1) / 2 - (b.rect.x0 + b.rect.x1) / 2) <= tol
    if not (left or center):
        return False
    if _has_hborder_between(hb, a.rect.y1 - 1, b.rect.y0 + 1,
                            max(a.rect.x0, b.rect.x0), min(a.rect.x1, b.rect.x1)):
        return False
    if _LIST_MARKER.match(b.text):
        return False
    a_tail = next((s for t, s in reversed(a.segments) if s and _letters(t) >= 2), a.script)
    b_head = next((s for t, s in b.segments if s and _letters(t) >= 2), b.script)
    if a_tail != b_head:
        # a label and its twin in another script; only one switch per unit
        return len(unit.runs) == 1
    return _continues(a, b, unit)


def _stack(lines: List[_Line], hb) -> List[_Unit]:
    units: List[_Unit] = []
    for ln in sorted(lines, key=lambda l: (round(l.rect.y0, 1), l.rect.x0)):
        best, best_gap = None, None
        for u in units:
            if _can_stack(u, ln, hb):
                gap = ln.rect.y0 - u.lines[-1].rect.y1
                if best is None or gap < best_gap:
                    best, best_gap = u, gap
        if best is not None:
            best.add(ln)
        else:
            units.append(_Unit([ln], pymupdf.Rect(ln.rect)))
    return units


# ------------------------------------------------------------- what to translate
def _plan(unit: _Unit, src_lang: str, tgt_lang: str) -> None:
    segments = [seg for line in unit.lines for seg in line.segments]
    scripts: List[str] = []
    for text, script in segments:
        if script and _letters(text) >= 2 and script not in scripts:
            scripts.append(script)
    if not scripts:
        return  # numbers, dates, symbols: keep the original
    src_script, tgt_script = LANG_SCRIPT.get(src_lang), LANG_SCRIPT.get(tgt_lang)

    if len(scripts) >= 2:
        unit.bilingual = True
        if tgt_script in scripts and tgt_script != src_script:
            chosen = tgt_script  # the document already says it in the target language
        elif src_script in scripts:
            chosen = src_script
        else:
            chosen = max(scripts, key=lambda s: sum(_letters(t) for t, ss in segments if ss == s))
        parts = []
        for line in unit.lines:
            for t, s in line.segments:
                if s == chosen:
                    parts.append(t.strip().strip("/|").strip())
                    continue
                # keep URLs, numbers and e-mails that only the dropped copy carries
                pre, core, suf = _split_protected(t)
                if (pre or suf) and parts and core.rstrip().endswith(":") and not parts[-1].endswith(":"):
                    parts[-1] += ":"
                parts.extend(x for x in (pre, suf) if x)
        parts = [p for p in parts if p]
    else:
        chosen = scripts[0]
        parts = [t for t, _ in segments]

    lang = _lang_for_script(chosen, src_lang)
    if lang is None:
        return  # a script we cannot translate
    unit.chosen_script = chosen
    text = " ".join(parts).strip()
    if lang == tgt_lang or (chosen == tgt_script and tgt_script != src_script):
        if unit.bilingual:  # drop the other copy, redraw this one
            unit.keep, unit.passthrough, unit.translated = False, True, text
        return
    unit.keep, unit.lang, unit.source = False, lang, text


def _pair_twins(units: List[_Unit], src_lang: str) -> List[_Unit]:
    """On bilingual pages, a paragraph in the other script next to a source paragraph is its twin."""
    if sum(u.bilingual for u in units) < 2:
        return units
    src_script = LANG_SCRIPT.get(src_lang)
    changed = True
    while changed:
        changed = False
        for u in units:
            if u.bilingual or u.keep or u.passthrough or u.chosen_script in (None, src_script):
                continue
            size = u.size
            # the twin usually follows (Hindi first, then English), so try below first
            candidates = sorted(units, key=lambda v: (v.rect.y0 < u.rect.y0, abs(v.rect.y0 - u.rect.y0)))
            for v in candidates:
                if v is u or v.keep or v.passthrough or v.chosen_script != src_script:
                    continue
                if v.bilingual and not v.paired:
                    continue  # already has its twin on the same lines
                gap = v.rect.y0 - u.rect.y1 if v.rect.y0 >= u.rect.y0 else u.rect.y0 - v.rect.y1
                overlap = min(u.rect.x1, v.rect.x1) - max(u.rect.x0, v.rect.x0)
                if -1 <= gap <= 1.6 * size and abs(u.rect.x0 - v.rect.x0) <= max(3, 0.4 * size) \
                        and overlap > 0.5 * min(u.rect.width, v.rect.width):
                    v.lines = sorted(v.lines + u.lines, key=lambda l: l.rect.y0)
                    v.rect |= u.rect
                    v.bilingual = v.paired = True
                    units.remove(u)
                    changed = True
                    break
            if changed:
                break
    return units


def _is_data_token(token: str, allow_acronym: bool) -> bool:
    t = token.strip(",;:()[]{}")
    if not t:
        return False
    if _URL.fullmatch(t) or _EMAIL.fullmatch(t):
        return True
    if allow_acronym and 3 <= len(t) <= 4 and t.isalpha() and t.isupper() and t.isascii():
        return True  # codes like KKR, OBC next to normal text
    if any(ch.isalpha() for ch in t):
        return False
    if _BLANKS.fullmatch(t):
        return True  # fill-in blanks; the model loops on these
    return sum(ch.isdigit() for ch in t) >= 5 or bool(_DATE.fullmatch(t))


def _split_protected(text: str) -> Tuple[str, str, str]:
    """Keep IDs, dates, phone numbers, URLs and e-mails at either end out of the model."""
    tokens = re.split(r"(\s+)", text.strip())
    words = [i for i, t in enumerate(tokens) if t and not t.isspace()]
    allow_acronym = any(ch.islower() for ch in text)
    seps = {"-", "–", "—", ":", "|", "/", "·", "•", ",", "."}

    def edge(order):
        cut, seen_data = None, False
        for i in order:
            tok = tokens[i]
            if _is_data_token(tok, allow_acronym):
                seen_data, cut = True, i
            elif tok in seps and seen_data:
                cut = i
            else:
                break
        return cut if seen_data else None

    start_cut = edge(words)
    end_cut = edge(list(reversed(words)))
    lo = start_cut + 1 if start_cut is not None else 0
    hi = end_cut if end_cut is not None else len(tokens)
    if lo >= hi:
        return text.strip(), "", ""
    prefix = "".join(tokens[:lo]).strip()
    core = "".join(tokens[lo:hi]).strip()
    suffix = "".join(tokens[hi:]).strip()
    return prefix, core, suffix


def _tame_caps(text: str) -> str:
    """NLLB copies ALL CAPS text instead of translating it; use title case instead."""
    letters = [ch for ch in text if ch.isascii() and ch.isalpha()]
    if len(letters) < 4 or sum(ch.isupper() for ch in letters) < 0.8 * len(letters):
        return text
    first = True

    def fix(m):
        nonlocal first
        word, lower = m.group(0), m.group(0).lower()
        was_first, first = first, False
        if lower in _SMALL_WORDS:
            return word.capitalize() if was_first else lower
        if len(word) <= 3:
            return word  # acronym or initial: OBC, KKR, O
        return word.capitalize()

    return re.sub(r"[A-Za-z]+", fix, text)


def _prepare_units(units: List[_Unit]) -> Dict[str, List[str]]:
    """Work out each unit's sentences; returns {source language: sentences} for the model."""
    requests: Dict[str, List[str]] = {}
    for u in units:
        if u.keep or u.passthrough:
            continue
        prefix, core, suffix = _split_protected(u.source)
        if not _letters(core):
            if u.bilingual:  # still drop the twin, redraw the kept part
                u.passthrough, u.translated = True, u.source
            else:
                u.keep = True
            continue
        core = _tame_caps(normalize_for_mt(core))
        u.prefix, u.suffix = prefix, suffix
        u.sentences = split_into_sentences(core) or [core]
        requests.setdefault(u.lang, []).extend(u.sentences)
    return requests


def _apply_translations(units: List[_Unit], translated: Dict[str, Dict[str, str]]) -> None:
    for u in units:
        if u.keep or u.passthrough or not u.sentences:
            continue
        lookup = translated.get(u.lang, {})
        pieces = [clean_mt_output(lookup.get(s, s)) for s in u.sentences]
        body = " ".join(p for p in pieces if p) or u.source
        u.translated = " ".join(p for p in (u.prefix, body, u.suffix) if p)


# ---------------------------------------------------------------------- drawing
@dataclass
class _Style:
    size: float
    bold: bool
    italic: bool
    color: str


def _style(unit: _Unit) -> _Style:
    spans = [sp for line in unit.lines for sp in line.spans]
    if unit.chosen_script:
        relevant = [sp for sp in spans if _script_counts(sp.text).get(unit.chosen_script)]
        spans = relevant or spans
    sizes, colors = Counter(), Counter()
    bold = italic = total = 0
    for sp in spans:
        n = len(sp.text.strip()) or 1
        total += n
        sizes[round(sp.size, 1)] += n
        colors[sp.color] += n
        bold += n if sp.bold else 0
        italic += n if sp.italic else 0
    size = sizes.most_common(1)[0][0] if sizes else unit.size
    color = colors.most_common(1)[0][0] if colors else 0
    return _Style(size=max(size, 4.0), bold=bold * 2 >= total, italic=italic * 2 >= total,
                  color=f"#{color & 0xFFFFFF:06x}")


def _font_runs(text: str, family: str) -> str:
    """Escape text; Latin letters/digits use Noto Sans so they match on non-Latin pages."""
    if family == "NotoSans":
        return html.escape(text)
    out, run, latin = [], "", None
    for ch in text:
        is_latin = ord(ch) < 0x0250 and not ch.isspace()
        neutral = ch.isspace()
        if latin is None or neutral or is_latin == latin:
            run += ch
            if not neutral:
                latin = is_latin
            continue
        out.append((run, latin))
        run, latin = ch, is_latin
    if run:
        out.append((run, latin))
    return "".join(
        f'<span style="font-family: NotoSans">{html.escape(r)}</span>' if lat else html.escape(r)
        for r, lat in out
    )


# Fitting steps for insert_htmlbox, tried in order (the first one that fits wins):
# original size -> tighter line spacing -> shrink as much as needed.
# (MuPDF's HTML engine ignores letter-spacing, word-spacing and font-stretch, so
# tighter letters are not possible; measured with PyMuPDF 2.1.)
_FIT_STEPS = (
    # (line-height, scale_low)
    (1.15, 1),
    (1.1, 1),
    (1.1, 0),
)


def _html(text: str, family: str, style: _Style, align: str, rtl: bool,
          line_height: float = 1.15, nowrap: bool = False, scale: float = 1.0, extra: str = "") -> str:
    css = (
        f"font-family: {family}; font-size: {style.size * scale:.2f}pt; line-height: {line_height}; "
        f"margin: 0; padding: 0; {'white-space: nowrap; ' if nowrap else ''}{extra}"
        f"color: {style.color}; font-weight: {'bold' if style.bold else 'normal'}; "
        f"font-style: {'italic' if style.italic else 'normal'}; text-align: {align};"
    )
    direction = ' dir="rtl"' if rtl else ""
    return f'<div{direction} style="{css}">{_font_runs(text, family)}</div>'


def _h_limits(rect, idx, obstacles, geo: _Geometry, pad=1.5) -> Tuple[float, float]:
    """Free space left and right of a unit, up to the next border or text (minus pad).
    Used to recognise centred/right-aligned text and to widen boxes into empty space."""
    left, right = geo.content.x0, geo.content.x1
    ylo, yhi = rect.y0 + 0.2 * rect.height, rect.y1 - 0.2 * rect.height
    for x, y0, y1 in geo.vborders:
        if y1 < ylo or y0 > yhi:
            continue
        if x >= rect.x1 - 0.5:
            right = min(right, x - pad)
        elif x <= rect.x0 + 0.5:
            left = max(left, x + pad)
    for j, o in enumerate(obstacles):
        if j == idx or o.y1 < ylo or o.y0 > yhi:
            continue
        if o.x0 >= rect.x1 - 1:
            right = min(right, o.x0 - pad)
        elif o.x1 <= rect.x0 + 1:
            left = max(left, o.x1 + pad)
    return min(rect.x0, left), max(rect.x1, right)


def _alignment(unit: _Unit, left: float, right: float) -> str:
    size = unit.size
    tol = max(2.0, 0.3 * size)
    if len(unit.lines) > 1:
        x0s = [l.rect.x0 for l in unit.lines]
        if _LIST_MARKER.match(unit.lines[0].text):  # hanging indent is not centring
            x0s[0] = unit.lines[0].text_x0 or x0s[0]
        x1s = [l.rect.x1 for l in unit.lines]
        cs = [(l.rect.x0 + l.rect.x1) / 2 for l in unit.lines]
        spread = max(x0s) - min(x0s)
        if spread > tol and max(cs) - min(cs) <= tol:
            return "center"
        if spread > tol and max(x1s) - min(x1s) <= tol:
            return "right"
        if spread <= tol and max(x1s) - min(x1s) > tol:
            return "left"
        # justified paragraphs stay left-aligned (long Malayalam words leave wide gaps);
        # the free-space guess below is only reliable for single lines
        return "left"
    r = unit.rect
    free_l, free_r = r.x0 - left, right - r.x1
    if free_l > 6 and free_r > 6 and abs(free_l - free_r) <= 0.2 * (free_l + free_r) + 3:
        return "center"
    if free_r < 3 and free_l > 12:
        return "right"
    return "left"


# ------------------------------------------------------------------ text boxes
def _split_overlap(a: pymupdf.Rect, b: pymupdf.Rect) -> bool:
    """Two translation boxes intersect: cut both at the middle of the overlap,
    along the axis where the overlap is thinnest. Returns True if anything changed."""
    inter = a & b
    if inter.is_empty or inter.width < 0.05 or inter.height < 0.05:
        return False
    if inter.height <= inter.width:  # stacked: split horizontally
        top, bottom = (a, b) if a.y0 + a.y1 <= b.y0 + b.y1 else (b, a)
        mid = (inter.y0 + inter.y1) / 2
        top.y1, bottom.y0 = min(top.y1, mid), max(bottom.y0, mid)
    else:  # side by side: split vertically
        left, right = (a, b) if a.x0 + a.x1 <= b.x0 + b.x1 else (b, a)
        mid = (inter.x0 + inter.x1) / 2
        left.x1, right.x0 = min(left.x1, mid), max(right.x0, mid)
    return True


def _push_off(box: pymupdf.Rect, fixed: pymupdf.Rect) -> bool:
    """A translation box covers text that stays: move the box's edge off it."""
    inter = box & fixed
    if inter.is_empty or inter.width < 0.05 or inter.height < 0.05:
        return False
    if inter.height <= inter.width:
        if box.y0 + box.y1 <= fixed.y0 + fixed.y1:
            box.y1 = min(box.y1, fixed.y0)
        else:
            box.y0 = max(box.y0, fixed.y1)
    else:
        if box.x0 + box.x1 <= fixed.x0 + fixed.x1:
            box.x1 = min(box.x1, fixed.x0)
        else:
            box.x0 = max(box.x0, fixed.x1)
    return True


def _separate_boxes(boxes: Dict[int, pymupdf.Rect], fixed: Sequence[pymupdf.Rect]) -> None:
    """Shrink the translation boxes (in place) until no two intersect and none covers
    text that keeps its original glyphs. Boxes only ever get smaller."""
    ids = sorted(boxes, key=lambda i: (boxes[i].y0, boxes[i].x0))
    for _ in range(4):
        changed = False
        for n, i in enumerate(ids):
            a = boxes[i]
            for j in ids[n + 1:]:
                b = boxes[j]
                if b.y0 > a.y1 + 1:
                    break  # sorted by top: nothing further down can touch a
                changed |= _split_overlap(a, b)
            for f in fixed:
                changed |= _push_off(a, f)
        if not changed:
            return


def _insert(page: pymupdf.Page, rect: pymupdf.Rect, text: str, family: str, style: _Style,
            align: str, rtl: bool) -> bool:
    """Draw text inside rect (never outside) with insert_htmlbox; True if drawn."""
    css, archive = _fonts()
    for line_height, scale_low in _FIT_STEPS:
        markup = _html(text, family, style, align, rtl, line_height)
        spare, _scale = page.insert_htmlbox(rect, markup, css=css, scale_low=scale_low, archive=archive)
        if spare >= 0:  # -1: did not fit at this step, nothing was drawn
            return True
    return False


_NO_OVERFLOW = pymupdf.mupdf.FZ_PLACE_STORY_FLAG_NO_OVERFLOW


def _draw_box(page: pymupdf.Page, box: pymupdf.Rect, markup: str) -> bool:
    """Draw one translation inside box only (shrinks further if it must); True if drawn."""
    css, archive = _fonts()
    spare, _ = page.insert_htmlbox(box, markup, css=css, scale_low=0, archive=archive)
    return spare >= 0


def _measure(markup: str, rect: pymupdf.Rect) -> float:
    """Largest scale (<= 1) at which markup fits in rect, without drawing anything."""
    if rect.width < 2 or rect.height < 2:
        return 0.0
    css, archive = _fonts()
    story = pymupdf.Story(markup, user_css=css, archive=archive)
    fit = story.fit_scale(pymupdf.Rect(0, 0, rect.width, rect.height), scale_min=1,
                          scale_max=None, flags=_NO_OVERFLOW)
    return 1.0 / fit.parameter if fit.big_enough and fit.parameter else 0.0


def _grow(box: pymupdf.Rect, left: float, right: float, align: str) -> None:
    """Widen box (in place) into the free space [left, right] on the side the text runs."""
    if align == "center":
        c = (box.x0 + box.x1) / 2
        half = max(min(c - left, right - c), box.width / 2)
        box.x0, box.x1 = min(box.x0, c - half), max(box.x1, c + half)
    elif align == "right":
        box.x0 = min(box.x0, left)
    else:
        box.x1 = max(box.x1, right)


def _flow_groups(units: Sequence[_Unit], boxes: Dict[int, pymupdf.Rect]) -> List[List[int]]:
    """Runs of sibling units stacked in one column: same text start, same original size and
    weight, close together (list items, questions, bullet points, paragraphs of one column).
    Each run is drawn at one shared size."""
    groups: List[List[int]] = []
    for i in sorted(boxes, key=lambda i: (units[i].rect.y0, units[i].rect.x0)):
        u = units[i]
        style = _style(u)
        for g in groups:
            last = units[g[-1]]
            gap = u.rect.y0 - last.rect.y1
            if (abs(last.rect.x0 - u.rect.x0) <= max(2.5, 0.35 * u.size)
                    and abs(last.size - u.size) <= 0.3 and _style(last).bold == style.bold
                    and -0.5 * u.size <= gap <= 1.6 * u.size
                    and not any(j not in g and units[j].rect.y0 > last.rect.y0 and units[j].rect.y1 < u.rect.y1
                                and units[j].rect.x1 > u.rect.x0 and units[j].rect.x0 < u.rect.x1
                                for j in range(len(units)))):
                g.append(i)
                break
        else:
            groups.append([i])
    return [g for g in groups if len(g) > 1]


def _free_below(region: pymupdf.Rect, others: Sequence[pymupdf.Rect], geo: _Geometry, pad: float) -> float:
    """Lowest y the region may extend to: the next text, border or picture below it."""
    bottom = geo.content.y1
    for y, a, b in geo.hborders:
        if y >= region.y1 - 0.5 and b > region.x0 + 1 and a < region.x1 - 1:
            bottom = min(bottom, y)
    for o in others:
        if o.y0 >= region.y1 - 0.5 * pad and o.x1 > region.x0 + 1 and o.x0 < region.x1 - 1:
            bottom = min(bottom, o.y0)
    return max(region.y1, bottom - pad)


def _bullet_of(unit: _Unit, bullets: Sequence[Tuple[pymupdf.Rect, int, str]]):
    """The symbol bullet just left of the unit's first line, if any."""
    first = unit.lines[0].rect
    for b in bullets:
        r = b[0]
        if (r.x1 <= first.x0 + 1 and r.x1 >= first.x0 - 3 * unit.size
                and min(r.y1, first.y1) - max(r.y0, first.y0) > 0.3 * first.height):
            return b
    return None


def _page_text(units: Sequence[_Unit]) -> str:
    rows: List[Tuple[float, List[str]]] = []
    for u in sorted(units, key=lambda u: (round(u.rect.y0), u.rect.x0)):
        text = u.original_text() if u.keep else u.translated
        if not text.strip():
            continue
        if rows and abs(rows[-1][0] - u.rect.y0) < 3:
            rows[-1][1].append(text)
        else:
            rows.append((u.rect.y0, [text]))
    return "\n".join("   ".join(parts) for _, parts in rows)


def _sample_background(img, box) -> Tuple[float, float, float]:
    """Median colour of a thin ring around box (pixel coordinates)."""
    w, h = img.size
    x0, y0, x1, y1 = (int(v) for v in box)
    pixels = []
    for x in range(max(0, x0 - 3), min(w, x1 + 3), 2):
        for y in (y0 - 3, y0 - 2, y1 + 2, y1 + 3):
            if 0 <= y < h:
                pixels.append(img.getpixel((x, y)))
    for y in range(max(0, y0 - 3), min(h, y1 + 3), 2):
        for x in (x0 - 3, x0 - 2, x1 + 2, x1 + 3):
            if 0 <= x < w:
                pixels.append(img.getpixel((x, y)))
    if not pixels:
        return (1.0, 1.0, 1.0)
    mid = len(pixels) // 2
    return tuple(sorted(p[c] for p in pixels)[mid] / 255.0 for c in range(3))


# --------------------------------------------------------------------- scanning
def _ocr_lines(page: pymupdf.Page, src_lang: str):
    """Text lines of a scanned page from Tesseract, in PDF coordinates."""
    import pytesseract
    from PIL import Image

    pix = page.get_pixmap(dpi=_SAMPLE_DPI, colorspace=pymupdf.csRGB)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    sx, sy = page.rect.width / pix.width, page.rect.height / pix.height
    tess = tesseract_lang(LANGUAGES.get(src_lang, {}).get("tesseract_code", "eng"))
    lang = f"{tess}+eng" if tess != "eng" else "eng"
    try:
        data = pytesseract.image_to_data(img, lang=lang, output_type=pytesseract.Output.DICT)
    except Exception:
        data = pytesseract.image_to_data(img, lang=tess, output_type=pytesseract.Output.DICT)

    groups: Dict[Tuple[int, int, int], list] = {}
    for i, word in enumerate(data["text"]):
        word = (word or "").strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1
        if not word or conf < 30:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        groups.setdefault(key, []).append(i)

    lines = []
    for idxs in groups.values():
        x0 = min(data["left"][i] for i in idxs)
        y0 = min(data["top"][i] for i in idxs)
        x1 = max(data["left"][i] + data["width"][i] for i in idxs)
        y1 = max(data["top"][i] + data["height"][i] for i in idxs)
        heights = sorted(data["height"][i] for i in idxs)
        size = max(6.0, min(36.0, heights[len(heights) // 2] * sy * 0.8))
        text = " ".join(data["text"][i].strip() for i in idxs)
        rect = pymupdf.Rect(x0 * sx, y0 * sy, x1 * sx, y1 * sy)
        lines.append(_Line(rect, text, [_Span(text, size, False, False, 0x111111)], [rect]).finish())
    return lines, img, (1 / sx, 1 / sy)


# ------------------------------------------------------------------------ entry
@dataclass
class PagePlan:
    """A page read and analysed, waiting for its translations."""
    page: pymupdf.Page
    units: List[_Unit]
    geo: Optional[_Geometry] = None
    fixed: List[pymupdf.Rect] = field(default_factory=list)
    bullets: List[Tuple[pymupdf.Rect, int, str]] = field(default_factory=list)
    scanned: bool = False
    img: object = None
    scale: Tuple[float, float] = (1.0, 1.0)
    note: str = ""          # set when the page cannot be translated at all
    requests: Dict[str, List[str]] = field(default_factory=dict)

    @property
    def sentence_count(self) -> int:
        return sum(len(v) for v in self.requests.values())


def plan_page(page: pymupdf.Page, src_lang: str, tgt_lang: str, ocr_available: bool = True) -> PagePlan:
    """Read a page and decide what to translate (no model calls, nothing changed yet)."""
    bullets: List[Tuple[pymupdf.Rect, int, str]] = []
    raw_lines, fixed, visible, hidden = _read_lines(page, bullets)
    scanned = visible < 20 or hidden > visible
    img, scale = None, (1.0, 1.0)
    if scanned:
        if not ocr_available:
            return PagePlan(page, [], note="[Scanned page: Tesseract OCR is not installed]")
        lines, img, scale = _ocr_lines(page, src_lang)
        geo = _Geometry([], [], [], pymupdf.Rect(page.rect))
    else:
        vb, hb = _borders(page)
        lines = _join_baseline(raw_lines, vb)
        geo = _geometry(page, lines, fixed, vb, hb)

    units = _stack(lines, geo.hborders)
    for u in units:
        _plan(u, src_lang, tgt_lang)
    units = _pair_twins(units, src_lang)
    plan = PagePlan(page, units, geo, fixed=fixed, bullets=bullets, scanned=scanned, img=img, scale=scale)
    plan.requests = _prepare_units(units)
    return plan


def translate_plans(plans: Sequence[PagePlan], translator, tgt_lang: str, speed_mode: str = "Fast") -> None:
    """Translate the sentences of several pages together: big batches keep the CPU busy."""
    merged: Dict[str, List[str]] = {}
    for plan in plans:
        for lang, sentences in plan.requests.items():
            merged.setdefault(lang, []).extend(sentences)
    translated: Dict[str, Dict[str, str]] = {}
    for lang, sentences in merged.items():
        unique = list(dict.fromkeys(sentences))
        out = translator.translate_sentences(unique, src_lang=lang, tgt_lang=tgt_lang, speed_mode=speed_mode)
        translated[lang] = dict(zip(unique, out))
    for plan in plans:
        _apply_translations(plan.units, translated)


def render_page(plan: PagePlan, tgt_lang: str) -> str:
    """Replace the page's text with its translations. Returns the page text in reading order.

    1. Each translated unit gets its original box, widened sideways into empty space
       when GROW_INTO_FREE_SPACE is on. Overlapping boxes are then shrunk apart, and no
       box may cover text that keeps its original glyphs.
    2. All original text of those units is removed in ONE apply_redactions call
       (images and line art untouched), before anything is drawn.
    3. For each box the largest readable layout is measured (normal, tighter lines, or
       one line for one-line units); list items of one style share one size. Then each
       translation is drawn with insert_htmlbox inside its box only. If drawing fails,
       the original text goes back in the box.
    """
    if plan.note:
        return plan.note
    page, units, geo = plan.page, plan.units, plan.geo
    obstacles = [u.rect for u in units] + list(plan.fixed) + list(geo.pictures)
    family = TARGET_FAMILY.get(tgt_lang, "NotoSans")
    rtl = LANGUAGES.get(tgt_lang, {}).get("direction") == "rtl"

    boxes: Dict[int, pymupdf.Rect] = {}
    aligns: Dict[int, str] = {}
    styles: Dict[int, _Style] = {}
    for i, u in enumerate(units):
        if u.keep or not u.translated.strip():
            continue
        boxes[i] = pymupdf.Rect(u.rect)
        styles[i] = _style(u)
        align = _alignment(u, *_h_limits(u.rect, i, obstacles, geo))
        aligns[i] = "right" if rtl and align == "left" else align
        if GROW_INTO_FREE_SPACE:
            # keep half a character away from neighbouring text
            left, right = _h_limits(u.rect, i, obstacles, geo, pad=max(1.5, 0.5 * styles[i].size))
            _grow(boxes[i], left, right, aligns[i])

    stays = [u.rect for i, u in enumerate(units) if i not in boxes] + list(plan.fixed)
    _separate_boxes(boxes, stays)
    for i in [i for i, b in boxes.items() if b.width < 2 or b.height < 2]:
        logger.warning("No room left for %r; keeping the original", units[i].original_text()[:40])
        del boxes[i]  # nothing removed, so the original text stays

    # Runs of sibling units (one list, one column of paragraphs) flow as one block through
    # the space they share and share one size, so long translations borrow room from
    # short ones. Their bullets are redrawn inside the text, so they move with it.
    flows: List[Tuple[List[int], pymupdf.Rect, Dict[int, tuple]]] = []
    for g in _flow_groups(units, boxes):
        region = pymupdf.Rect(boxes[g[0]])
        for i in g[1:]:
            region |= boxes[i]
        marks = {i: b for i in g if (b := _bullet_of(units[i], plan.bullets))}
        for b in marks.values():
            region.x0 = min(region.x0, b[0].x0)
        # the block may only take space no other text uses (e.g. one full-width item
        # above a column would otherwise swallow the column next to it)
        bullet_rects = [b[0] for b in marks.values()]
        others = [b for j, b in boxes.items() if j not in g]
        others += [u.rect for j, u in enumerate(units) if j not in boxes] + list(plan.fixed) + list(geo.pictures)
        if any(abs(region & o) > 0.5 for o in others if not any(o == r for r in bullet_rects)):
            continue  # draw these items one by one instead
        if GROW_INTO_FREE_SPACE:
            others = [b for j, b in boxes.items() if j not in g]
            others += [u.rect for j, u in enumerate(units) if j not in boxes] + list(plan.fixed) + list(geo.pictures)
            others = [o for o in others if not any(o == b[0] for b in marks.values())]
            region.y1 = _free_below(region, others, geo, pad=max(1.0, 0.3 * styles[g[0]].size))
        flows.append((g, region, marks))
    flowing = {i for g, _, _ in flows for i in g}

    # remove the original text of every unit we redraw (once, before drawing)
    if plan.scanned:
        sx, sy = plan.scale
        for i in boxes:
            for line in units[i].lines:
                box = line.rect + (-1.5, -1.5, 1.5, 1.5)
                color = _sample_background(plan.img, (box.x0 * sx, box.y0 * sy, box.x1 * sx, box.y1 * sy))
                page.draw_rect(box, color=None, fill=color, overlay=True)
    elif boxes:
        for i in boxes:
            for line in units[i].lines:
                # each span, plus the whole line: Type3 glyphs can sit between spans
                for r in list(line.frags) + [line.rect]:
                    h = r.height
                    # middle band of each span: its glyphs, not the neighbouring lines'
                    page.add_redact_annot(pymupdf.Rect(r.x0 - 0.5, r.y0 + 0.25 * h, r.x1 + 0.5, r.y1 - 0.25 * h),
                                          fill=False, cross_out=False)
        for _, _, marks in flows:  # bullets that move with their text
            for r, _, _ in marks.values():
                page.add_redact_annot(r, fill=False, cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)

    # single boxes: pick the most readable layout (measured, nothing drawn yet)
    layouts: Dict[int, Tuple[float, bool, float]] = {}  # (line-height, nowrap, scale)
    for i, box in boxes.items():
        if i in flowing:
            continue
        u = units[i]
        options = [(1.15, False), (1.1, False)] + ([(1.15, True)] if len(u.lines) == 1 else [])
        best = (1.15, False, 0.0)
        for line_height, nowrap in options:
            try:
                scale = _measure(_html(u.translated, family, styles[i], aligns[i], rtl,
                                       line_height, nowrap), box)
            except Exception:
                traceback.print_exc()
                continue
            if scale > best[2] + 0.01:  # earlier options win ties
                best = (line_height, nowrap, scale)
            if scale >= 1:
                break
        layouts[i] = best

    def restore(i: int) -> None:
        """Drawing failed: put the original text back in the same box."""
        u = units[i]
        try:
            original_family = TARGET_FAMILY.get(SCRIPT_LANG.get(u.chosen_script or "latn", "English"), "NotoSans")
            _insert(page, boxes[i], u.original_text(), original_family, styles[i], "left", False)
            u.translated = u.original_text()
        except Exception:
            traceback.print_exc()

    for g, region, marks in flows:
        try:
            # one hanging indent for the whole run: where the words start after the
            # number or bullet (list items whose number shares a span with the text
            # borrow it from their siblings)
            indents = {}
            for i in g:
                u = units[i]
                if i in marks:
                    indents[i] = u.rect.x0 - region.x0
                elif _LIST_MARKER.match(u.lines[0].text):
                    indents[i] = (u.lines[0].text_x0 or u.rect.x0) - u.rect.x0
            widest = max([v for v in indents.values() if v > 1], default=0.0)

            def flow_markup(line_height: float, scale: float) -> str:
                parts = []
                for n, i in enumerate(g):
                    u = units[i]
                    extra = ""
                    text_html = None
                    if i in marks:
                        _, color, glyph = marks[i]
                        ind = max(indents[i], 1.0) * scale
                        extra += f"padding-left: {ind:.1f}pt; text-indent: -{ind:.1f}pt; "
                        bullet = (f'<span style="font-family: NotoSans; color: #{color & 0xFFFFFF:06x}">'
                                  f'{glyph}</span>')
                        text_html = bullet + " " + _font_runs(u.translated, family)
                    elif _LIST_MARKER.match(u.lines[0].text) and widest > 1:
                        extra += f"padding-left: {widest * scale:.1f}pt; text-indent: -{widest * scale:.1f}pt; "
                    elif marks and units[i].rect.x0 - region.x0 > 1:
                        extra += f"padding-left: {(units[i].rect.x0 - region.x0) * scale:.1f}pt; "
                    if n and u.rect.y0 - units[g[n - 1]].rect.y1 > 0.4 * u.size:
                        extra += "margin-top: 0.35em; "  # keep paragraph breaks
                    html_part = _html(u.translated, family, styles[i], aligns[i], rtl,
                                      line_height, False, scale, extra)
                    if text_html is not None:
                        html_part = html_part[:html_part.index(">") + 1] + text_html + "</div>"
                    parts.append(html_part)
                return "".join(parts)

            line_height, scale = 1.15, _measure(flow_markup(1.15, 1.0), region)
            if scale < 1:
                tight = _measure(flow_markup(1.1, 1.0), region)
                if tight > scale + 0.01:
                    line_height, scale = 1.1, tight
            if scale <= 0 or not _draw_box(page, region, flow_markup(line_height, min(1.0, scale) * 0.995)):
                raise RuntimeError("flow did not fit")
            for i in g:
                boxes[i] = region  # for DEBUG_LAYOUT
        except Exception:
            traceback.print_exc()
            logger.warning("Could not draw %d items as one block; keeping the originals", len(g))
            for i in g:
                restore(i)

    for i, box in boxes.items():
        if i in flowing:
            continue
        u = units[i]
        line_height, nowrap, scale = layouts[i]
        try:
            if scale <= 0:
                raise RuntimeError("no layout fits")
            markup = _html(u.translated, family, styles[i], aligns[i], rtl, line_height, nowrap,
                           min(1.0, scale) * 0.995)
            if _draw_box(page, box, markup):
                continue
            raise RuntimeError("translation did not fit")
        except Exception:
            traceback.print_exc()
            logger.warning("Could not draw translation for %r; keeping the original", u.translated[:40])
        restore(i)

    if DEBUG_LAYOUT:  # thin red box around every detected text box
        for i, u in enumerate(units):
            page.draw_rect(boxes.get(i, u.rect), color=(1, 0, 0), width=0.4, overlay=True)

    plan.img = None  # free the page image
    return _page_text(units)


def translate_page(page: pymupdf.Page, src_lang: str, tgt_lang: str, translator,
                   speed_mode: str = "Fast", ocr_available: bool = True) -> str:
    """Translate one page in place. Returns the page's translated text (reading order)."""
    plan = plan_page(page, src_lang, tgt_lang, ocr_available)
    translate_plans([plan], translator, tgt_lang, speed_mode)
    return render_page(plan, tgt_lang)


def finalize_document(doc: pymupdf.Document, path: str) -> None:
    """Save with fonts subset and duplicate objects merged (keeps the file small)."""
    try:
        doc.subset_fonts()
    except Exception as exc:  # fontTools missing or an unusual font: still save
        logger.warning("Font subsetting skipped: %s", exc)
    doc.save(path, garbage=4, deflate=True)
