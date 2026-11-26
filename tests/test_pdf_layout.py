import unittest
from pathlib import Path

import pymupdf

from src import pdf_layout
from src.pdf_layout import _segments, _split_protected, _tame_caps, plan_page, translate_page

DEVANAGARI_FONT = next(
    (p for p in (Path("fonts/NotoSansDevanagari-Regular.ttf"),
                 Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf")) if p.is_file()),
    None,
)


class FakeTranslator:
    """Marks every sentence so the test can see what was sent and where it landed."""

    def __init__(self):
        self.calls = []

    def translate_sentences(self, sentences, src_lang, tgt_lang, speed_mode="Fast"):
        self.calls.append((src_lang, list(sentences)))
        return [f"ML {s}" for s in sentences]


class TestHelpers(unittest.TestCase):
    def test_segments_split_bilingual_labels(self):
        self.assertEqual(_segments("जन्म तिथि / Date of Birth"),
                         [("जन्म तिथि", "deva"), ("Date of Birth", "latn")])
        # a slash inside one script (or a URL) is not a split point
        self.assertEqual(len(_segments("Seal/Signature of Venue Head")), 1)
        self.assertEqual(len(_segments("https://ssc.gov.in/api/file.pdf")), 1)

    def test_protected_edges(self):
        self.assertEqual(_split_protected("Helpline No: 1800-309-3063"), ("", "Helpline No:", "1800-309-3063"))
        self.assertEqual(_split_protected("180506 - MUDRA INSTITUTE, KERALA 673008"),
                         ("180506 -", "MUDRA INSTITUTE, KERALA", "673008"))
        self.assertEqual(_split_protected("Website: www.ssc.gov.in"), ("", "Website:", "www.ssc.gov.in"))
        self.assertEqual(_split_protected("Zone: KKR"), ("", "Zone:", "KKR"))
        # AM/PM belong to the time, not protected codes
        self.assertEqual(_split_protected("5:00 PM To 6:00 PM"), ("", "5:00 PM To 6:00 PM", ""))

    def test_tame_caps(self):
        self.assertEqual(_tame_caps("A BIRTH MARK ON THE RIGHT UPPERARM"), "A Birth Mark on the Right Upperarm")
        self.assertEqual(_tame_caps("CATEGORY OBC"), "Category OBC")
        self.assertEqual(_tame_caps("Candidates are advised NOT to write"), "Candidates are advised NOT to write")


class TestTranslatePage(unittest.TestCase):
    def make_form(self):
        """A two-row table: label | value cells, with drawn borders."""
        doc = pymupdf.open()
        page = doc.new_page(width=400, height=200)
        for y in (20, 60, 100):
            page.draw_line((20, y), (380, y))
        for x in (20, 170, 380):
            page.draw_line((x, 20), (x, 100))
        if DEVANAGARI_FONT:
            page.insert_font(fontname="deva", fontfile=str(DEVANAGARI_FONT))
            page.insert_text((25, 36), "अनुक्रमांक", fontname="deva", fontsize=9)
        page.insert_text((25, 50), "Roll Number", fontname="helv", fontsize=9)
        page.insert_text((180, 45), "926120134901", fontname="helv", fontsize=9)
        page.insert_text((25, 85), "Eligible for Compensatory Time", fontname="helv", fontsize=9)
        page.insert_text((180, 85), "No", fontname="helv", fontsize=9)
        return doc

    def test_cells_stay_separate_and_numbers_untouched(self):
        doc = self.make_form()
        fake = FakeTranslator()
        text = translate_page(doc[0], "English", "Malayalam", fake)
        sent = [s for _, batch in fake.calls for s in batch]

        # every cell is its own unit: label and value are never merged
        self.assertIn("Roll Number", sent)
        self.assertIn("Eligible for Compensatory Time", sent)
        self.assertIn("No", sent)
        self.assertFalse(any("926120134901" in s for s in sent))
        # bilingual label: only the English copy is translated, the Hindi twin is dropped
        self.assertFalse(any("अनुक्रमांक" in s for s in sent))

        self.assertIn("926120134901", text)
        self.assertIn("ML Roll Number", text)
        page_text = doc[0].get_text()
        self.assertIn("926120134901", page_text)           # value kept as original text
        self.assertNotIn("Roll Number", page_text.replace("ML Roll Number", ""))

    def test_translation_stays_inside_its_cell(self):
        doc = self.make_form()
        translate_page(doc[0], "English", "Malayalam", FakeTranslator())
        words = doc[0].get_text("words")
        label_words = [w for w in words if w[0] < 170]
        self.assertTrue(any(w[4] == "ML" for w in label_words))
        for x0, y0, x1, y1, word, *_ in label_words:
            self.assertLessEqual(x1, 171, f"{word!r} runs into the value column")


class TestColumns(unittest.TestCase):
    def test_two_columns_are_never_joined(self):
        """A left-column line and a right-column heading on one baseline, 9pt apart, stay
        separate (joined, the translation was drawn across both columns)."""
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        # written column by column, as real two-column PDFs are
        for i in range(10):
            left = "left column text line number %d" % i
            # left column lines end at x=295 (justified edge); the heading starts at 304
            x = 295 - pymupdf.get_text_length(left, fontname="helv", fontsize=12)
            page.insert_text((x, 100 + 14.4 * i), left, fontname="helv", fontsize=12)
        for i in range(10):
            right = "3. Participant political culture" if i == 4 else "right column text line %d" % i
            page.insert_text((304 if i == 4 else 322, 100 + 14.4 * i), right, fontname="helv", fontsize=12)
        units = plan_page(page, "English", "Malayalam", False).units
        self.assertTrue(units)
        for u in units:
            text = u.original_text()
            self.assertFalse("left" in text and "right" in text or "left" in text and "Participant" in text,
                             f"columns merged: {text!r}")
            self.assertTrue(u.rect.x1 < 300 or u.rect.x0 > 300, f"unit spans both columns: {text!r}")

    def test_translations_do_not_overlap(self):
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        y = 100
        for i in range(10):
            page.insert_text((72, y), "left column text line number %d" % i, fontname="helv", fontsize=12)
            page.insert_text((322, y), "right column text line %d" % i, fontname="helv", fontsize=12)
            y += 14.4

        class Longer(FakeTranslator):
            def translate_sentences(self, sentences, src_lang, tgt_lang, speed_mode="Fast"):
                return ["ML " + s + " " + s for s in sentences]  # translations run ~2x longer

        translate_page(page, "English", "Malayalam", Longer())
        # middle band of each word (word boxes include ascender/descender space)
        cores = []
        for x0, y0, x1, y1, word, *_ in page.get_text("words"):
            h = y1 - y0
            cores.append((word, pymupdf.Rect(x0 + 0.5, y0 + 0.25 * h, x1 - 0.5, y1 - 0.25 * h)))
        for i, (wa, a) in enumerate(cores):
            for wb, b in cores[i + 1:]:
                self.assertTrue((a & b).is_empty, f"{wa!r} {a} overlaps {wb!r} {b}")
        # and the left column keeps clear of the right one
        self.assertTrue(all(r.x1 < 322 for _, r in cores if r.x0 < 300))


class TestStrictBoxes(unittest.TestCase):
    """Translations are drawn only inside their original text box."""

    def make_page(self):
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        for i in range(6):
            page.insert_text((72, 100 + 14.4 * i), "a short line of English text number %d" % i,
                             fontname="helv", fontsize=12)
        page.insert_text((72, 300), "Heading of the next part", fontname="hebo", fontsize=16)
        return doc

    class Longer(FakeTranslator):
        def translate_sentences(self, sentences, src_lang, tgt_lang, speed_mode="Fast"):
            return ["ML " + " ".join([s] * 3) for s in sentences]  # 3x longer

    def _cores(self, page):
        for x0, y0, x1, y1, word, *_ in page.get_text("words"):
            h = y1 - y0
            yield word, pymupdf.Rect(x0 + 0.5, y0 + 0.3 * h, x1 - 0.5, y1 - 0.3 * h)

    def test_text_stays_inside_original_boxes(self):
        doc = self.make_page()
        page = doc[0]
        boxes = [u.rect for u in plan_page(page, "English", "Malayalam", False).units]
        pdf_layout.GROW_INTO_FREE_SPACE = False
        try:
            translate_page(page, "English", "Malayalam", self.Longer())
        finally:
            pdf_layout.GROW_INTO_FREE_SPACE = True
        for word, core in self._cores(page):
            self.assertTrue(any(b.contains(core) for b in boxes), f"{word!r} {core} is outside every box")

    def test_growing_only_widens_sideways(self):
        doc = self.make_page()
        page = doc[0]
        boxes = [u.rect for u in plan_page(page, "English", "Malayalam", False).units]
        translate_page(page, "English", "Malayalam", self.Longer())
        for word, core in self._cores(page):
            self.assertTrue(any(b.y0 - 0.5 <= core.y0 and core.y1 <= b.y1 + 0.5 for b in boxes),
                            f"{word!r} {core} left its rows")
            self.assertLessEqual(core.x1, page.rect.x1)

    def test_list_items_share_one_size(self):
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        words = ["Plato", "Code of Hammurabi", "Aristotle", "Politics", "Governance"]
        for i, w in enumerate(words):
            page.insert_text((80, 100 + 14.4 * i), f"{i + 1}. {w}", fontname="helv", fontsize=12)
        for i in range(len(words)):  # a second column right next to the list: no room to grow
            page.insert_text((215, 100 + 14.4 * i), "12345", fontname="helv", fontsize=12)
        # very different translation lengths
        lengths = {w: n for w, n in zip(words, (1, 6, 2, 1, 4))}

        # distinct words (repeated words would be collapsed by the loop clean-up)
        vocab = [a + b for a in "കചടതപമയരലവ" for b in "ലമനരസ"]

        class Uneven(FakeTranslator):
            def translate_sentences(self, sentences, src_lang, tgt_lang, speed_mode="Fast"):
                out = []
                for s in sentences:
                    n = next((v for k, v in lengths.items() if k in s), 1)
                    out.append(" ".join(vocab[:n * 3]))
                return out

        translate_page(page, "English", "Malayalam", Uneven())
        sizes = {round(sp["size"], 1) for b in page.get_text("dict")["blocks"] for l in b.get("lines", [])
                 for sp in l["spans"] if any(0x0D00 <= ord(c) <= 0x0D7F for c in sp["text"])}
        self.assertEqual(len(sizes), 1, f"list items drawn at different sizes: {sorted(sizes)}")

    def test_failed_block_keeps_original_text(self):
        doc = self.make_page()
        real_draw = pdf_layout._draw_box

        def broken(page, box, markup):
            if "ML " in markup:
                raise RuntimeError("simulated drawing failure")
            return real_draw(page, box, markup)

        pdf_layout._draw_box = broken
        try:
            translate_page(doc[0], "English", "Malayalam", self.Longer())
        finally:
            pdf_layout._draw_box = real_draw
        text = doc[0].get_text()
        self.assertIn("Heading of the next part", text)
        self.assertIn("English text number 3", text)
        self.assertNotIn("ML ", text)

    def test_debug_layout_draws_boxes(self):
        doc = self.make_page()
        pdf_layout.DEBUG_LAYOUT = True
        try:
            translate_page(doc[0], "English", "Malayalam", FakeTranslator())
        finally:
            pdf_layout.DEBUG_LAYOUT = False
        red = [d for d in doc[0].get_drawings() if d.get("color") == (1.0, 0.0, 0.0)]
        self.assertGreaterEqual(len(red), 2)


if __name__ == "__main__":
    unittest.main()
