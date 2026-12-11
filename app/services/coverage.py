"""Did every number she said land in some entry?

The model can misread intent and drop a count ("111 diye, jisme se 19 reject" once came
back as only "19 reject"). That must never pass silently: a number said in digits that
went into no entry, and is not part of a day she named, is shown on the confirm sheet
and read out first, so she can say it again before anything is saved.
"""

import re
from decimal import Decimal, InvalidOperation

from app.i18n.date_words import DIGITS
from app.schemas import ParsedEvent

NUMBER = re.compile(r"\d+(?:\.\d+)?")
GROUPING = re.compile(r"(?<=\d),(?=\d)")  # 1,000 and 1,23,456
# "200... nahi 180": she corrected herself, so the first number is meant to be dropped.
CORRECTED = re.compile(
    r"\d+(?:\.\d+)?[\s.,…-]*(?:nahi|nahin|nai|nathi|nahi\s+nahi|no|not|sorry|i\s+mean|"
    r"matlab|नहीं|नही|નહીં|નહિ)(?!\w)",
    re.IGNORECASE,
)
NUMERIC_FIELDS = (
    "pieces", "rejected_pieces", "rate_per_piece", "amount", "deduction_amount", "quantity",
)  # fmt: skip
# Free-text fields whose digits are part of words she said, not separate numbers.
TEXT_FIELDS = (
    "date_said", "due_said", "contractor_name", "buyer_name", "item", "material", "description",
    "order_ref",
)  # fmt: skip


def _as_number(text: str) -> Decimal | None:
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def unplaced_numbers(text: str, actions: list[ParsedEvent]) -> list[str]:
    """Numbers in `text` (in the order said, each once) that no action carries."""
    clean = CORRECTED.sub(" ", GROUPING.sub("", text.translate(DIGITS)))
    for a in actions:
        for name in TEXT_FIELDS:
            words = getattr(a, name)
            if words:
                clean = clean.replace(str(words).translate(DIGITS), " ")
    used = {
        Decimal(str(value))
        for a in actions
        for value in (getattr(a, name) for name in NUMERIC_FIELDS)
        if value is not None
    }
    found: list[str] = []
    for token in NUMBER.findall(clean):
        number = _as_number(token)
        if number is not None and number not in used and token not in found:
            found.append(token)
    return found
