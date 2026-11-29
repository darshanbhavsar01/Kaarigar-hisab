"""UI strings per language. Every user-facing string lives in these modules."""

from app.i18n import en, gu, hi, hinglish

_LANGS = {"en": en.STRINGS, "hi": hi.STRINGS, "gu": gu.STRINGS, "hinglish": hinglish.STRINGS}


def get_strings(lang: str) -> dict[str, str]:
    """Return the string table for `lang`, falling back to English for missing keys."""
    return {**en.STRINGS, **_LANGS.get(lang, {})}
