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
5. Remove only the original glyphs (pictures, borders and cell shading stay), then
   fit each translation into its own cell: original size first, then growing into
   free space up to the next border or text, shrinking only when it must.

Scanned pages go through the same steps using Tesseract's line boxes; the old
text is painted over with the surrounding background colour instead of removed.
"""
from __future__ import annotations

import html
import io
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import pymupdf

from src.config import LANGUAGES
from src.text_utils import clean_mt_output, normalize_for_mt, split_into_sentences

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
FONT_DIRS = (BASE_DIR / "fonts", Path("/usr/share/fonts/truetype/noto"))

# family -> (regular file, bold file)
FONT_FILES = {
    "NotoSans": ("NotoSans-Regular.ttf", "NotoSans-Bold.ttf"),
    "NotoSansMalayalam": ("NotoSansMalayalam-Regular.ttf", "NotoSansMalayalam-Bold.ttf"),
    "NotoSansDevanagari": ("NotoSansDevanagari-Regular.ttf", "NotoSansDevanagari-Bold.ttf"),
    "NotoNaskhArabic": ("NotoNaskhArabic-Regular.ttf", "NotoNaskhArabic-Bold.ttf"),
}
TARGET_FAMILY = {
    "English": "NotoSans",
    "Manglish": "NotoSans",
    "Malayalam": "NotoSansMalayalam",
    "Hindi": "NotoSansDevanagari",
    "Arabic": "NotoNaskhArabic",
}

LANG_SCRIPT = {"English": "latn", "Manglish": "latn", "Malayalam": "mlym", "Hindi": "deva", "Arabic": "arab"}
SCRIPT_LANG = {"latn": "English", "mlym": "Malayalam", "deva": "Hindi", "arab": "Arabic"}

_BOLD_FONT = re.compile(r"bold|black|heavy|semibold|demi", re.I)
_ITALIC_FONT = re.compile(r"italic|oblique", re.I)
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
    rules.append("body, div, span {margin: 0; padding: 0;}")
    return "\n".join(rules), archive


# ------------------------------------------------------------------------- scripts
def _script(ch: str) -> Optional[str]:
    o = ord(ch)
    if 0x0900 <= o <= 0x097F or 0xA8E0 <= o <= 0xA8FF:
        return "deva"
    if 0x0D00 <= o <= 0x0D7F:
        return "mlym"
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
    frags: List[pymupdf.Rect]
    size: float = 10.0
    script: Optional[str] = None
    segments: List[Tuple[str, Optional[str]]] = field(default_factory=list)

    def finish(self) -> "_Line":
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
def _read_lines(page: pymupdf.Page) -> Tuple[List[_Line], List[pymupdf.Rect], int, int]:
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
                lines.append(_Line(rect, text, out_spans, [pymupdf.Rect(rect)]))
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
            out.append(_Line(pymupdf.Rect(ln.rect), ln.text, list(ln.spans), list(ln.frags)))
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
    if first.isdigit() or b.script in ("deva", "mlym", "arab"):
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


def _html(text: str, family: str, style: _Style, align: str, rtl: bool) -> str:
    css = (
        f"font-family: {family}; font-size: {style.size:.2f}pt; line-height: 1.2; "
        f"color: {style.color}; font-weight: {'bold' if style.bold else 'normal'}; "
        f"font-style: {'italic' if style.italic else 'normal'}; text-align: {align};"
    )
    direction = ' dir="rtl"' if rtl else ""
    return f'<div{direction} style="{css}">{_font_runs(text, family)}</div>'


def _h_limits(rect, idx, obstacles, geo: _Geometry, pad=1.5, text_pad=1.5) -> Tuple[float, float]:
    """How far a unit may widen: up to the next border (pad) or the next text (text_pad,
    so a paragraph never runs right up against the neighbouring column)."""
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
            right = min(right, o.x0 - text_pad)
        elif o.x1 <= rect.x0 + 1:
            left = max(left, o.x1 + text_pad)
    return min(rect.x0, left), max(rect.x1, right)


def _bottom_limit(x0, x1, y_from, idx, obstacles, geo: _Geometry, pad=1.0, overlap=1.0) -> float:
    """Lowest y a unit may grow to. `overlap`: line boxes of consecutive paragraphs often
    overlap by a couple of points, so text starting up to that far above y_from is still below."""
    bottom = geo.content.y1
    for y, a, b in geo.hborders:
        if y >= y_from - 0.5 and b > x0 + 1 and a < x1 - 1:
            bottom = min(bottom, y)
    for j, o in enumerate(obstacles):
        if j != idx and o.y0 >= y_from - overlap and o.x1 > x0 + 1 and o.x0 < x1 - 1:
            bottom = min(bottom, o.y0)
    return max(y_from, bottom - pad)


def _in_cell(r: pymupdf.Rect, geo: _Geometry) -> bool:
    """A border just above and just below: the unit sits in a table cell."""
    def near(lo, hi):
        return any(lo <= y <= hi and b > r.x0 + 1 and a < r.x1 - 1 for y, a, b in geo.hborders)
    return near(r.y0 - 8, r.y0 + 1) and near(r.y1 - 1, r.y1 + 8)


def _alignment(unit: _Unit, left: float, right: float) -> str:
    size = unit.size
    tol = max(2.0, 0.3 * size)
    if len(unit.lines) > 1:
        x0s = [l.rect.x0 for l in unit.lines]
        x1s = [l.rect.x1 for l in unit.lines]
        cs = [(l.rect.x0 + l.rect.x1) / 2 for l in unit.lines]
        spread = max(x0s) - min(x0s)
        if spread > tol and max(cs) - min(cs) <= tol:
            return "center"
        if spread > tol and max(x1s) - min(x1s) <= tol:
            return "right"
        if spread <= tol and max(x1s) - min(x1s) > tol:
            return "left"
    r = unit.rect
    free_l, free_r = r.x0 - left, right - r.x1
    if free_l > 6 and free_r > 6 and abs(free_l - free_r) <= 0.2 * (free_l + free_r) + 3:
        return "center"
    if free_r < 3 and free_l > 12:
        return "right"
    return "left"


_NO_OVERFLOW = pymupdf.mupdf.FZ_PLACE_STORY_FLAG_NO_OVERFLOW


def _try_fit(markup: str, rect: pymupdf.Rect, scale_low: float):
    if rect.width < 2 or rect.height < 2:
        return None
    css, archive = _fonts()
    story = pymupdf.Story(markup, user_css=css, archive=archive)
    fit = story.fit_scale(
        pymupdf.Rect(0, 0, rect.width, rect.height),
        scale_min=1,
        scale_max=None if scale_low <= 0 else 1 / scale_low,
        flags=_NO_OVERFLOW,
    )
    if not fit.big_enough:
        return None
    return story, fit


def _place(unit: _Unit, idx: int, obstacles, geo: _Geometry, tgt_lang: str, original=None):
    """Pick the box for a translation and return (story, fit, target rect).
    `original`: the obstacles before any translation was placed (for judging alignment)."""
    style = _style(unit)
    family = TARGET_FAMILY.get(tgt_lang, "NotoSans")
    rtl = LANGUAGES.get(tgt_lang, {}).get("direction") == "rtl"
    r = unit.rect
    # alignment is judged on the original free space; the box keeps about half a
    # character away from the neighbouring column
    align = _alignment(unit, *_h_limits(r, idx, original or obstacles, geo))
    left, right = _h_limits(r, idx, obstacles, geo, text_pad=max(1.5, 0.5 * style.size))
    if rtl and align == "left":
        align = "right"

    if align == "center":
        half = min((r.x0 + r.x1) / 2 - left, right - (r.x0 + r.x1) / 2)
        wx0, wx1 = (r.x0 + r.x1) / 2 - half, (r.x0 + r.x1) / 2 + half
    elif align == "right":
        wx0, wx1 = left, r.x1
    else:
        wx0, wx1 = r.x0, right

    slack = 0.45 * style.size
    overlap = 0.5 * style.size
    base_floor = _bottom_limit(r.x0, r.x1, r.y1, idx, obstacles, geo, overlap=overlap)
    base = pymupdf.Rect(r.x0, r.y0, r.x1, max(r.y1, min(r.y1 + slack, base_floor)))
    floor = _bottom_limit(wx0, wx1, r.y1, idx, obstacles, geo, overlap=overlap)
    wide = pymupdf.Rect(wx0, r.y0, wx1, max(r.y1, min(r.y1 + slack, floor)))
    tall = pymupdf.Rect(wx0, r.y0, wx1, max(wide.y1, floor))
    # centre vertically on one-line units and inside table cells; paragraphs start at the top
    center_v = len(unit.lines) == 1 or _in_cell(r, geo)

    markup = _html(unit.translated, family, style, align, rtl)
    for rect, scale_low, centered in ((base, 1, center_v), (wide, 1, center_v), (tall, 1, False),
                                      (tall, 0.6, False), (tall, 0, False)):
        result = _try_fit(markup, rect, scale_low)
        if result is None:
            continue
        story, fit = result
        target = pymupdf.Rect(rect)
        if centered:
            used = pymupdf.Rect(fit.filled).y1 / fit.parameter
            dy = (r.height - used) / 2
            if dy > 0.5:
                target = target + (0, dy, 0, dy)
        return story, fit, target
    return None


def _draw(page: pymupdf.Page, placements) -> None:
    """Render every translation of the page into one scratch PDF, then stamp them on."""
    if not placements:
        return
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    for story, fit, _ in placements:
        device = writer.begin_page(fit.rect)
        story.reset()
        story.place(fit.rect)
        story.draw(device)
        writer.end_page()
    writer.close()
    scratch = pymupdf.open("pdf", buf.getvalue())
    try:
        for i, (_, _, target) in enumerate(placements):
            page.show_pdf_page(target, scratch, i, keep_proportion=True, overlay=True)
    finally:
        scratch.close()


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
    tess = LANGUAGES.get(src_lang, {}).get("tesseract_code", "eng")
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
    raw_lines, fixed, visible, hidden = _read_lines(page)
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
    plan = PagePlan(page, units, geo, fixed, scanned, img, scale)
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
    """Replace the page's text with its translations. Returns the page text in reading order."""
    if plan.note:
        return plan.note
    page, units, geo = plan.page, plan.units, plan.geo
    obstacles = [u.rect for u in units] + list(plan.fixed) + list(geo.pictures)
    original = list(obstacles)
    placements, changed = [], []
    for i, u in enumerate(units):
        if u.keep or not u.translated.strip():
            continue
        placed = _place(u, i, obstacles, geo, tgt_lang, original)
        if placed is None:
            logger.warning("Could not fit translation for %r", u.translated[:40])
            continue
        placements.append(placed)
        changed.append(u)
        # the space this translation grew into is now taken: later units must not use it
        _, fit, target = placed
        used = pymupdf.Rect(fit.filled).y1 / fit.parameter
        obstacles[i] = u.rect | pymupdf.Rect(target.x0, target.y0, target.x1, target.y0 + used)

    if plan.scanned:
        sx, sy = plan.scale
        for u in changed:
            for line in u.lines:
                box = line.rect + (-1.5, -1.5, 1.5, 1.5)
                color = _sample_background(plan.img, (box.x0 * sx, box.y0 * sy, box.x1 * sx, box.y1 * sy))
                page.draw_rect(box, color=None, fill=color, overlay=True)
    else:
        for u in changed:
            for line in u.lines:
                r, h = line.rect, line.rect.height
                # middle band of the whole line: removes its glyphs (including odd Type3
                # glyphs between fragments) without touching the lines above and below
                page.add_redact_annot(pymupdf.Rect(r.x0 - 0.5, r.y0 + 0.25 * h, r.x1 + 0.5, r.y1 - 0.25 * h),
                                      fill=False, cross_out=False)
        if changed:
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                                  graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                                  text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    _draw(page, placements)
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
