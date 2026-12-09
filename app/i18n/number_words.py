"""Reads the number in a short spoken answer ("60", "૬૦", "saath", "do sau pachas").

Used for the one-question Ask screen, so her answer never goes back to the AI. Returns
None when there is no number or more than one different number: the screen then asks
again. Wispr Flow usually writes digits; the words cover the times it does not.
"""

import re

from app.i18n.date_words import DIGITS

NUMBER = re.compile(r"\d+(?:\.\d+)?")
GROUPED = re.compile(r"(?<=\d),(?=\d)")  # "1,200" -> "1200"
PUNCTUATION = ".,!?;:।'\"₹()"

_WORDS: dict[int, tuple[str, ...]] = {
    1: ("one", "ek", "एक", "એક"),
    2: ("two", "do", "दो", "બે"),
    3: ("three", "teen", "तीन", "ત્રણ"),
    4: ("four", "char", "chaar", "चार", "ચાર"),
    5: ("five", "paanch", "panch", "पाँच", "पांच", "પાંચ"),
    6: ("six", "chhe", "chhah", "छह", "छः", "છ"),
    7: ("seven", "saat", "सात", "સાત"),
    8: ("eight", "aath", "आठ", "આઠ"),
    9: ("nine", "nau", "नौ", "નવ"),
    10: ("ten", "das", "दस", "દસ"),
    11: ("eleven", "gyarah", "ग्यारह", "અગિયાર"),
    12: ("twelve", "barah", "बारह", "બાર"),
    15: ("fifteen", "pandrah", "पंद्रह", "પંદર"),
    20: ("twenty", "bees", "बीस", "વીસ"),
    25: ("pachees", "पच्चीस", "પચીસ"),
    30: ("thirty", "tees", "तीस", "ત્રીસ"),
    40: ("forty", "chalis", "chaalis", "चालीस", "ચાલીસ"),
    50: ("fifty", "pachas", "pachaas", "पचास", "પચાસ"),
    60: ("sixty", "saath", "sath", "साठ", "સાઠ"),
    70: ("seventy", "sattar", "सत्तर", "સિત્તેર"),
    80: ("eighty", "assi", "अस्सी", "એંસી"),
    90: ("ninety", "nabbe", "नब्बे", "નેવું"),
}
_HUNDRED = {"hundred", "sau", "सौ", "સો"}
_THOUSAND = {"thousand", "hazaar", "hazar", "हज़ार", "हजार", "હજાર"}
VALUES = {word: value for value, words in _WORDS.items() for word in words}


def parse_spoken_number(text: str) -> str | None:
    """The one number in `text`, as a string ("60", "2.50"), or None if unclear."""
    clean = GROUPED.sub("", text.translate(DIGITS))
    found = set(NUMBER.findall(clean))
    if len(found) == 1:
        return found.pop()
    if found:
        return None  # two different numbers: never pick one
    return _from_words(clean)


def _from_words(text: str) -> str | None:
    """'do sau pachas' -> 250. Words that are not numbers ("piece", "rupaye") are skipped."""
    total, current, seen = 0, 0, False
    # Split on spaces, not \w: Gujarati and Devanagari vowel signs are not \w characters.
    for word in (w.strip(PUNCTUATION) for w in text.casefold().split()):
        if word in _HUNDRED:
            current, seen = (current or 1) * 100, True
        elif word in _THOUSAND:
            total, current, seen = total + (current or 1) * 1000, 0, True
        elif word in VALUES:
            current, seen = current + VALUES[word], True
    value = total + current
    return str(value) if seen and value > 0 else None
