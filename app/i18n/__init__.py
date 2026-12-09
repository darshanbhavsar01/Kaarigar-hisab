"""UI strings per language. Every user-facing string lives in these modules."""

import datetime as dt

from app.i18n import en, gu, hi, hinglish

Strings = dict[str, str]

_MODULES = {"en": en, "hi": hi, "gu": gu, "hinglish": hinglish}

# The languages she can pick, each written in its own script (not translated).
LANGUAGES: tuple[tuple[str, str], ...] = (
    ("gu", "ગુજરાતી"),
    ("hi", "हिंदी"),
    ("hinglish", "Hinglish"),
    ("en", "English"),
)

# Each language's name as its own voice says it (speaker buttons on the language screen).
# Hinglish is spoken by the Hindi voice, so its name is written in Devanagari here.
LANGUAGE_SPOKEN = {"gu": "ગુજરાતી", "hi": "हिंदी", "hinglish": "हिंग्लिश", "en": "English"}

# Value for <html lang>; Hinglish is Hindi in Latin script.
HTML_LANG = {"en": "en", "hi": "hi", "gu": "gu", "hinglish": "hi-Latn"}


def get_strings(lang: str) -> Strings:
    """Return the string table for `lang`, falling back to English for missing keys."""
    module = _MODULES.get(lang, en)
    # "_lang" lets services find the matching speech strings from any table.
    return {**en.STRINGS, **module.STRINGS, "_lang": lang if lang in _MODULES else "en"}


def format_date(day: dt.date, lang: str) -> str:
    """29 Nov, with the month name in her language."""
    months = getattr(_MODULES.get(lang, en), "MONTHS", en.MONTHS)
    return f"{day.day} {months[day.month - 1]}"


def speech_strings(t: Strings) -> Strings:
    """String table for the TTS voice that matches the display table `t`."""
    return get_strings(speech_lang(t["_lang"]))


def speech_lang(lang: str) -> str:
    """Language the TTS voice speaks: Hinglish is read from the Devanagari (hi) strings,
    because Latin-script Hindi is mispronounced."""
    return "hi" if lang == "hinglish" else lang
