"""
Manglish (Malayalam written in Latin script) Transliteration Module.

Test Examples:
1. "njan naale varam" -> Manglish to Malayalam: "ഞാൻ നാളെ വരാം" -> English: "I will come tomorrow"
2. "ഇത് എന്റെ വീട് ആണ്" -> Malayalam to Manglish: "ithu ente veedu aanu"
3. "How are you?" -> Translated to Malayalam: "സുഖമാണോ?" -> Manglish: "sukhamano?"
"""

import re
import logging

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 1. Malayalam to Manglish (Chat-style natural mapping)
# ---------------------------------------------------------------------------
# Character and sign mappings following conversational Malayalam conventions.
MALAYALAM_CHILLU_MAP = {
    "ൻ": "n",
    "ൽ": "l",
    "ർ": "r",
    "ൾ": "l",
    "ൺ": "n",
    "ൿ": "k",
}

MALAYALAM_INDEPENDENT_VOWELS = {
    "അ": "a",
    "ആ": "aa",
    "ഇ": "i",
    "ഈ": "ee",
    "ഉ": "u",
    "ഊ": "oo",
    "ഋ": "ri",
    "എ": "e",
    "ഏ": "e",
    "ഐ": "ai",
    "ഒ": "o",
    "ഓ": "o",
    "ഔ": "au",
}

MALAYALAM_CONSONANTS = {
    "ക": "ka",
    "ഖ": "kha",
    "ഗ": "ga",
    "ഘ": "gha",
    "ങ": "nga",
    "ച": "cha",
    "ഛ": "chha",
    "ജ": "ja",
    "ഝ": "jha",
    "ഞ": "nja",
    "ട": "ta",
    "ഠ": "tha",
    "ഡ": "da",
    "ഢ": "dha",
    "ണ": "na",
    "ത": "tha",
    "ഥ": "tha",
    "ദ": "da",
    "ധ": "dha",
    "ന": "na",
    "പ": "pa",
    "ഫ": "fa",
    "ബ": "ba",
    "ഭ": "bha",
    "മ": "ma",
    "യ": "ya",
    "ര": "ra",
    "ല": "la",
    "വ": "va",
    "ശ": "sha",
    "ഷ": "sha",
    "സ": "sa",
    "ഹ": "ha",
    "ള": "la",
    "ഴ": "zh",
    "റ": "ra",
}

MALAYALAM_VOWEL_SIGNS = {
    "ാ": "aa",
    "ി": "i",
    "ീ": "ee",
    "ു": "u",
    "ൂ": "oo",
    "ൃ": "ri",
    "െ": "e",
    "േ": "e",
    "ൈ": "ai",
    "ൊ": "o",
    "ോ": "o",
    "ൌ": "au",
}

# Special chat mappings for common conversational words
MALAYALAM_CHAT_WORDS = {
    "ആണ്": "aanu",
    "ആണ്.": "aanu.",
    "ഉണ്ട്": "undu",
    "എന്റെ": "ente",
    "ഇത്": "ithu",
    "അത്": "athu",
    "ഒരു": "oru",
    "എന്ത്": "enthu",
    "ഞാൻ": "njan",
    "നാളെ": "naale",
    "വരാം": "varam",
    "വീട്": "veedu",
    "സുഖമാണോ": "sukhamano",
    "സുഖമാണോ?": "sukhamano?",
    "സുഖമാണ്": "sukhamanu",
    "എങ്ങനെ": "engane",
    "നന്ദി": "nanni",
    "നമസ്കാരം": "namaskaram",
    "എവിടെ": "evide",
    "എപ്പോൾ": "eppol",
}


def malayalam_to_manglish(text: str) -> str:
    """
    Convert Malayalam script into natural, conversational Manglish.
    - Word-final virama '്' becomes 'u' (e.g. ഇത് -> ithu, വീട് -> veedu, ആണ് -> aanu)
    - Mid-word virama removes the inherent 'a'
    - Conversational vowel choices (e.g. ീ -> ee, ൂ -> oo, ാ -> aa)
    """
    if not text:
        return ""

    lines = text.split("\n")
    converted_lines = []

    for line in lines:
        words = line.split(" ")
        converted_words = []

        for word in words:
            if not word:
                converted_words.append("")
                continue

            # Strip leading/trailing punctuation for lookup
            prefix = ""
            suffix = ""
            core = word

            while core and core[0] in ".,!?;:\"'()[]{}<>-":
                prefix += core[0]
                core = core[1:]
            while core and core[-1] in ".,!?;:\"'()[]{}<>-":
                suffix = core[-1] + suffix
                core = core[:-1]

            if not core:
                converted_words.append(word)
                continue

            if core in MALAYALAM_CHAT_WORDS:
                converted_words.append(prefix + MALAYALAM_CHAT_WORDS[core] + suffix)
                continue

            # Parse characters in core
            out = []
            i = 0
            n = len(core)

            while i < n:
                ch = core[i]

                # Common conjuncts
                if i + 2 < n and ch == "ൻ" and core[i + 1] == "്" and core[i + 2] == "റ":
                    out.append("nt")
                    i += 3
                    continue
                if i + 2 < n and ch == "റ" and core[i + 1] == "്" and core[i + 2] == "റ":
                    out.append("tt")
                    i += 3
                    continue
                if i + 2 < n and ch == "ന" and core[i + 1] == "്" and core[i + 2] == "ന":
                    out.append("nn")
                    i += 3
                    continue
                if i + 2 < n and ch == "ങ" and core[i + 1] == "്" and core[i + 2] == "ങ":
                    out.append("ng")
                    i += 3
                    continue
                if i + 2 < n and ch == "ഞ" and core[i + 1] == "്" and core[i + 2] == "ഞ":
                    out.append("nj")
                    i += 3
                    continue

                if ch in MALAYALAM_CHILLU_MAP:
                    out.append(MALAYALAM_CHILLU_MAP[ch])
                    i += 1
                elif ch in MALAYALAM_INDEPENDENT_VOWELS:
                    out.append(MALAYALAM_INDEPENDENT_VOWELS[ch])
                    i += 1
                elif ch in MALAYALAM_CONSONANTS:
                    cons_base = MALAYALAM_CONSONANTS[ch][:-1]  # remove trailing 'a'
                    if i + 1 < n:
                        nxt = core[i + 1]
                        if nxt in MALAYALAM_VOWEL_SIGNS:
                            out.append(cons_base + MALAYALAM_VOWEL_SIGNS[nxt])
                            i += 2
                        elif nxt == "്":
                            # Virama
                            if i + 2 == n:
                                # Word-final virama in conversational Malayalam sounds like 'u'
                                out.append(cons_base + "u")
                                i += 2
                            else:
                                out.append(cons_base)
                                i += 2
                        else:
                            out.append(cons_base + "a")
                            i += 1
                    else:
                        out.append(cons_base + "a")
                        i += 1
                elif ch == "ം":
                    out.append("m")
                    i += 1
                elif ch == "ഃ":
                    out.append("h")
                    i += 1
                elif ch in MALAYALAM_VOWEL_SIGNS:
                    out.append(MALAYALAM_VOWEL_SIGNS[ch])
                    i += 1
                else:
                    out.append(ch)
                    i += 1

            converted_words.append(prefix + "".join(out) + suffix)

        converted_lines.append(" ".join(converted_words))

    return "\n".join(converted_lines)


# ---------------------------------------------------------------------------
# 2. Manglish to Malayalam (IndicXlit with Rule-Based Fallback)
# ---------------------------------------------------------------------------
COMMON_ENGLISH_WORDS = {
    "pdf", "office", "bus", "school", "hospital", "doctor", "car", "bike",
    "computer", "mobile", "phone", "file", "page", "bank", "train", "flight",
    "hotel", "room", "police", "post", "card", "bill", "college", "class",
    "book", "pen", "table", "road", "light", "fan", "tv", "radio", "app",
    "email", "internet", "online", "bank", "atm", "sim", "message", "chat"
}

COMMON_MANGLISH_DICT = {
    "njan": "ഞാൻ", "njn": "ഞാൻ", "njaan": "ഞാൻ",
    "naale": "നാളെ", "nale": "നാളെ",
    "varam": "വരാം", "varaam": "വരാം",
    "ithu": "ഇത്", "ith": "ഇത്",
    "athu": "അത്", "ath": "അത്",
    "ente": "എന്റെ", "endey": "എന്റെ",
    "veedu": "വീട്", "veed": "വീട്",
    "aanu": "ആണ്", "aann": "ആണ്", "aan": "ആണ്", "aane": "ആണ്",
    "undu": "ഉണ്ട്", "und": "ഉണ്ട്",
    "illa": "ഇല്ല", "ill": "ഇല്ല",
    "evide": "എവിടെ", "evidey": "എവിടെ",
    "eppol": "എപ്പോൾ", "eppo": "എപ്പോൾ",
    "enthonnu": "എന്തൊന്നു", "entha": "എന്താ", "entharu": "എന്താ",
    "nokku": "നോക്കൂ", "nokk": "നോക്കൂ",
    "cheyyam": "ചെയ്യാം", "cheyyaam": "ചെയ്യാം",
    "para": "പറ", "parayu": "പറയൂ",
    "pokam": "പോകാം", "pokaam": "പോകാം",
    "vannu": "വന്നു", "poyi": "പോയി",
    "namaskaram": "നമസ്കാരം",
    "sukhamano": "സുഖമാണോ",
    "sukhamanu": "സുഖമാണ്", "sukham": "സുഖം",
    "engane": "എങ്ങനെ", "enganey": "എങ്ങനെ",
    "nanni": "നന്ദി", "nandhi": "നന്ദി",
    "aarannu": "ആരാണ്", "aaranu": "ആരാണ്",
    "kollam": "കൊള്ളാം", "adipoli": "അടിപൊളി",
    "kazhinju": "കഴിഞ്ഞു", "kazhijo": "കഴിഞ്ഞോ",
    "varum": "വരും", "poyi": "പോയി", "vanno": "വന്നോ",
    "cheythu": "ചെയ്തു", "tharam": "തരാം", "chodichu": "ചോദിച്ചു",
}

# Phonetic consonants and vowels for rule-based transliteration fallback
PHONETIC_VOWELS_INIT = {
    "aa": "ആ", "ee": "ഈ", "oo": "ഊ", "ai": "ഐ", "au": "ഔ",
    "a": "അ", "i": "ഇ", "u": "ഉ", "e": "എ", "o": "ഒ",
}

PHONETIC_VOWEL_SIGNS = {
    "aa": "ാ", "ee": "ീ", "oo": "ൂ", "ai": "ൈ", "au": "ൌ",
    "a": "", "i": "ി", "u": "ു", "e": "െ", "o": "ൊ",
}

PHONETIC_CONSONANTS = [
    ("chh", "ഛ"), ("ch", "ച"), ("th", "ത"), ("dh", "ദ"),
    ("kh", "ഖ"), ("gh", "ഗ"), ("jh", "ജ"), ("sh", "ശ"),
    ("zh", "ഴ"), ("ng", "ങ"), ("nj", "ഞ"), ("ph", "ഫ"),
    ("bh", "ഭ"), ("tt", "റ്റ"), ("nn", "ന്ന"), ("mm", "മ്മ"),
    ("kk", "ക്ക"), ("ll", "ല്ല"), ("pp", "പ്പ"),
    ("k", "ക"), ("g", "ഗ"), ("j", "ജ"), ("t", "ട"),
    ("d", "ഡ"), ("n", "ന"), ("p", "പ"), ("b", "ബ"),
    ("m", "മ"), ("y", "യ"), ("r", "ര"), ("l", "ല"),
    ("v", "വ"), ("w", "വ"), ("s", "സ"), ("h", "ഹ"),
    ("f", "ഫ"), ("z", "സ"),
]

VOWEL_PATTERNS = ["aa", "ee", "oo", "ai", "au", "a", "i", "u", "e", "o"]

_INDIC_XLIT_ENGINE = None
_INDIC_XLIT_TRIED = False


def get_indic_xlit_engine():
    """Lazily initialize IndicXlit engine if available."""
    global _INDIC_XLIT_ENGINE, _INDIC_XLIT_TRIED
    if _INDIC_XLIT_TRIED:
        return _INDIC_XLIT_ENGINE

    _INDIC_XLIT_TRIED = True
    try:
        from ai4bharat.transliteration import XlitEngine
        _INDIC_XLIT_ENGINE = XlitEngine(src_script_type="roman", tgt_script_type="indic", lang_code="ml")
        logger.info("AI4Bharat IndicXlit initialized successfully for Malayalam.")
    except Exception as e:
        logger.info(f"AI4Bharat IndicXlit not available ({e}). Using rule-based transliterator.")
        _INDIC_XLIT_ENGINE = None

    return _INDIC_XLIT_ENGINE


def rule_based_translit_word(word: str) -> str:
    """Phonetic fallback converter for arbitrary Manglish words."""
    w = word.lower()
    if w in COMMON_MANGLISH_DICT:
        return COMMON_MANGLISH_DICT[w]

    i = 0
    n = len(w)
    out = []

    # Check if starts with a vowel
    matched_vowel = None
    for vp in VOWEL_PATTERNS:
        if w.startswith(vp):
            matched_vowel = vp
            break
    if matched_vowel:
        out.append(PHONETIC_VOWELS_INIT[matched_vowel])
        i += len(matched_vowel)

    while i < n:
        matched_cons = None
        cons_char = None
        for cp, c_ml in PHONETIC_CONSONANTS:
            if w.startswith(cp, i):
                matched_cons = cp
                cons_char = c_ml
                break

        if matched_cons:
            i += len(matched_cons)
            # Look ahead for vowel sign
            vowel_matched = None
            for vp in VOWEL_PATTERNS:
                if w.startswith(vp, i):
                    vowel_matched = vp
                    break
            if vowel_matched:
                i += len(vowel_matched)
                out.append(cons_char + PHONETIC_VOWEL_SIGNS[vowel_matched])
            else:
                # Word-final chillu or virama
                if i == n:
                    if matched_cons in ("n", "nn"):
                        out.append("ൻ")
                    elif matched_cons in ("l", "ll"):
                        out.append("ൽ")
                    elif matched_cons == "r":
                        out.append("ർ")
                    elif matched_cons == "m":
                        out.append("ം")
                    else:
                        out.append(cons_char + "്")
                else:
                    out.append(cons_char + "്")
        else:
            vowel_matched = None
            for vp in VOWEL_PATTERNS:
                if w.startswith(vp, i):
                    vowel_matched = vp
                    break
            if vowel_matched:
                out.append(PHONETIC_VOWELS_INIT[vowel_matched])
                i += len(vowel_matched)
            else:
                out.append(w[i])
                i += 1

    return "".join(out)


def manglish_to_malayalam(text: str) -> str:
    """
    Convert Manglish text into Malayalam script.
    - Word by word conversion
    - Preserves numbers, punctuation, and line breaks
    - Keeps common English words (PDF, office, bus, etc.) unchanged
    - Uses AI4Bharat IndicXlit if installed, otherwise rule-based fallback
    """
    if not text:
        return ""

    xlit_engine = get_indic_xlit_engine()
    lines = text.split("\n")
    converted_lines = []

    for line in lines:
        # Split tokens preserving delimiters, numbers, and whitespace
        tokens = re.findall(r"[A-Za-z]+|[0-9]+|[^\w\s]+|\s+", line)
        converted_tokens = []

        for token in tokens:
            lower = token.lower()
            if not token.isalpha():
                converted_tokens.append(token)
            elif lower in COMMON_ENGLISH_WORDS:
                # Keep common English words unchanged (e.g. PDF, office, bus)
                converted_tokens.append(token)
            elif lower in COMMON_MANGLISH_DICT:
                converted_tokens.append(COMMON_MANGLISH_DICT[lower])
            elif xlit_engine:
                try:
                    res = xlit_engine.translit_word(token, topk=1)
                    if res and "ml" in res and res["ml"]:
                        converted_tokens.append(res["ml"][0])
                    else:
                        converted_tokens.append(rule_based_translit_word(token))
                except Exception:
                    converted_tokens.append(rule_based_translit_word(token))
            else:
                converted_tokens.append(rule_based_translit_word(token))

        converted_lines.append("".join(converted_tokens))

    return "\n".join(converted_lines)
