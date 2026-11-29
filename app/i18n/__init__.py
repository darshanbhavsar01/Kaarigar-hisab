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
)

# Value for <html lang>; Hinglish is Hindi in Latin script.
HTML_LANG = {"en": "en", "hi": "hi", "gu": "gu", "hinglish": "hi-Latn"}


def get_strings(lang: str) -> Strings:
    """Return the string table for `lang`, falling back to English for missing keys."""
    module = _MODULES.get(lang, en)
    return {**en.STRINGS, **module.STRINGS}


def format_date(day: dt.date, lang: str) -> str:
    """29 Nov, with the month name in her language."""
    months = getattr(_MODULES.get(lang, en), "MONTHS", en.MONTHS)
    return f"{day.day} {months[day.month - 1]}"
