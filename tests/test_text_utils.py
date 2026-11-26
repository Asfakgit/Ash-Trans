import unittest

from src.text_utils import clean_extracted_text, clean_mt_output, normalize_for_mt, split_into_sentences


class TestTextUtils(unittest.TestCase):
    def test_english_sentence_splitting(self):
        text = "Hello world. This is test two! And test three? Indeed."
        sentences = split_into_sentences(text)
        self.assertEqual(len(sentences), 4)

    def test_hindi_sentence_splitting(self):
        # Purna viram '।'
        text = "यह पहला वाक्य है। यह दूसरा वाक्य है! क्या यह तीसरा वाक्य है?"
        sentences = split_into_sentences(text)
        self.assertEqual(len(sentences), 3)

    def test_arabic_sentence_splitting(self):
        # Arabic question mark '؟'
        text = "مرحباً بكم في هذا الدليل. هل تبحث عن الترجمة؟ هذا رائع!"
        sentences = split_into_sentences(text)
        self.assertEqual(len(sentences), 3)

    def test_malayalam_sentence_splitting(self):
        text = "ഇതൊരു പരീക്ഷണമാണ്. അടുത്ത വാചകം ഇവിടെ തുടങ്ങുന്നു! മൂന്നാമത്തെ വാചകം."
        sentences = split_into_sentences(text)
        self.assertEqual(len(sentences), 3)

    def test_abbreviations_do_not_end_sentences(self):
        text = "See notice HQ-IT018 (Comp. No. 12373) on the website. O. K. House is the venue."
        self.assertEqual(
            split_into_sentences(text),
            ["See notice HQ-IT018 (Comp. No. 12373) on the website.", "O. K. House is the venue."],
        )

    def test_clean_extracted_text(self):
        self.assertEqual(clean_extracted_text("a  \t b\r\n\n\n\nc"), "a b\n\nc")

    def test_normalize_for_mt(self):
        self.assertEqual(normalize_for_mt("”Other” Candidate’s name"), "\"Other\" Candidate's name")

    def test_clean_mt_output(self):
        self.assertEqual(clean_mt_output("a <unk>b"), "a b")
        self.assertEqual(clean_mt_output("one two one two"), "one two")          # doubled output
        self.assertEqual(clean_mt_output("x x. x. x. x. x. done"), "x x. done")    # model loop
        self.assertEqual(clean_mt_output("very good"), "very good")
        self.assertEqual(clean_mt_output(""), "")


if __name__ == "__main__":
    unittest.main()
