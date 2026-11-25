import unittest
from src.text_utils import split_into_sentences, clean_extracted_text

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

if __name__ == "__main__":
    unittest.main()
