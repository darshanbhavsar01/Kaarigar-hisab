"""Craft dictionary export for the Wispr Flow Personal Dictionary.

Wispr Flow bulk import (desktop): a .csv with no header, RFC 4180 quoting, at most
1,000 entries. One column = words to spell correctly; two columns = misspelling ->
correct spelling. So we export two files.
"""

import csv
import io
import re

MAX_ENTRIES = 1000
MAX_LENGTH = 60

# Words she says that general dictation tends to misspell (transliterated Gujarati/Hindi
# craft and money vocabulary). Data, not UI text.
CRAFT_WORDS = (
    "Kaarigar Hisaab", "kaarigar", "seth", "sethji", "thekedar", "maal", "bhaav", "baaki",
    "wapas", "reject", "kaata", "advance", "aari", "zari", "zardozi", "agarbatti", "papad",
    "patang", "bandhani", "chikankari", "kantha", "moti", "sitara", "lidha", "aapya",
    "pacha", "ketla", "rupiya", "rupaye", "dodh", "adhi", "dedh", "dhai", "saadhe", "saadaa",
    "pachaas", "bees", "vees", "Bhejo", "Suno", "Badlo",
)  # fmt: skip

# Spaced or split spellings dictation produces -> the spelling the app uses.
FIXED_CORRECTIONS = (
    ("agar batti", "agarbatti"),
    ("zari boarder", "zari border"),
    ("aari work", "aari"),
    ("Karigar Hisab", "Kaarigar Hisaab"),
)
HONORIFIC = re.compile(r"^(?P<name>.+?)(?P<title>bhai|ben|behen|ji|kaka|masi)$", re.IGNORECASE)


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    kept = []
    for value in (" ".join(v.split()) for v in values):
        if value and len(value) <= MAX_LENGTH and value.casefold() not in seen:
            seen.add(value.casefold())
            kept.append(value)
    return kept[:MAX_ENTRIES]


def words(contractor_names: list[str], items: list[str]) -> list[str]:
    """Her own names and items first, so they survive the 1,000-entry cap."""
    return _unique([*contractor_names, *items, *CRAFT_WORDS])


def corrections(contractor_names: list[str]) -> list[tuple[str, str]]:
    """'Ramesh bhai' -> 'Rameshbhai', 'Seth ji' -> 'Sethji', plus fixed craft spellings."""
    pairs = list(FIXED_CORRECTIONS)
    for name in contractor_names:
        match = HONORIFIC.match(name.strip())
        if match and " " not in name.strip():
            pairs.append((f"{match['name']} {match['title']}", name.strip()))
    seen: set[str] = set()
    unique = []
    for wrong, right in pairs:
        if wrong.casefold() not in seen and len(wrong) <= MAX_LENGTH:
            seen.add(wrong.casefold())
            unique.append((wrong, right))
    return unique[:MAX_ENTRIES]


def to_csv(rows: list[str] | list[tuple[str, str]]) -> str:
    """No header (Wispr Flow would import it as an entry); CRLF line endings per RFC 4180."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    for row in rows:
        writer.writerow([row] if isinstance(row, str) else list(row))
    return buffer.getvalue()
