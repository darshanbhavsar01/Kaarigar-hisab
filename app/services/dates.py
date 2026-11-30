"""Spoken day ("kal", "parso", "10 Dec", "somvar") -> a date, in plain Python.

The extractor only copies the words she said into `date_said`; this module decides the
date against today. Anything it cannot read for certain returns None, and compose asks
one question instead of guessing. Entries are about work already done, so a date that
would land in the future is moved back (a weekday to last week, "10 Dec" to last year).
"""

import datetime as dt
import re

from app.i18n.date_words import DIGITS, MONTHS, RELATIVE, WEEKDAYS

ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DAY_MONTH = re.compile(r"(\d{1,2})\s*(?:st|nd|rd|th)?\s*([^\W\d_][\wऀ-૿]*)")
MONTH_DAY = re.compile(r"([^\W\d_][\wऀ-૿]*)\s*(\d{1,2})\b")
NUMERIC = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?\b")


def resolve(said: str | None, today: dt.date) -> dt.date | None:
    """The date she meant, or None when it is unclear (then ask). Empty -> today."""
    if not said or not said.strip():
        return today
    text = " ".join(said.translate(DIGITS).casefold().split())
    if ISO.match(text):  # an answer chip already holds an exact date
        return _not_future(dt.date.fromisoformat(text), today)
    return (
        _relative(text, today)
        or _weekday(text, today)
        or _day_month(text, today)
        or _numeric(text, today)
    )


def _relative(text: str, today: dt.date) -> dt.date | None:
    # Longest phrase first, so "day before yesterday" wins over "yesterday".
    for phrase in sorted(RELATIVE, key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text):
            return today - dt.timedelta(days=RELATIVE[phrase])
    return None


def _weekday(text: str, today: dt.date) -> dt.date | None:
    for word, weekday in WEEKDAYS.items():
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text):
            return today - dt.timedelta(days=(today.weekday() - weekday) % 7)
    return None


def _day_month(text: str, today: dt.date) -> dt.date | None:
    for match in DAY_MONTH.finditer(text):
        day, month = int(match.group(1)), MONTHS.get(match.group(2))
        if month:
            return _build(today.year, month, day, today)
    for match in MONTH_DAY.finditer(text):
        month, day = MONTHS.get(match.group(1)), int(match.group(2))
        if month:
            return _build(today.year, month, day, today)
    return None


def _numeric(text: str, today: dt.date) -> dt.date | None:
    match = NUMERIC.search(text)
    if match is None:
        return None
    day, month = int(match.group(1)), int(match.group(2))
    year = match.group(3)
    if year:
        full = int(year) + (2000 if len(year) == 2 else 0)
        try:
            return _not_future(dt.date(full, month, day), today)
        except ValueError:
            return None
    return _build(today.year, month, day, today)


def _build(year: int, month: int, day: int, today: dt.date) -> dt.date | None:
    """Day and month without a year: this year, or last year if that is still ahead."""
    try:
        when = dt.date(year, month, day)
    except ValueError:
        return None
    if when > today:
        try:
            return dt.date(year - 1, month, day)
        except ValueError:
            return None
    return when


def _not_future(when: dt.date, today: dt.date) -> dt.date | None:
    return when if when <= today else None


IN_DAYS = re.compile(r"(\d{1,3})\s*(?:din|dino|day|days|દિવસ|दिन)")


def resolve_due(said: str | None, today: dt.date) -> dt.date | None:
    """A delivery day, looking forward: "kal tak" is tomorrow, "somvar" the next Monday,
    "10 din mein" ten days on, "10 Dec" this year or next. None when not said or unclear
    (then compose asks)."""
    if not said or not said.strip():
        return None
    text = " ".join(said.translate(DIGITS).casefold().split())
    if ISO.match(text):
        when = dt.date.fromisoformat(text)
        return when if when >= today else None
    if match := IN_DAYS.search(text):
        return today + dt.timedelta(days=int(match.group(1)))
    back = _relative(text, today)
    if back is not None:  # the same words point forward for a delivery day
        return today + (today - back)
    for word, weekday in WEEKDAYS.items():
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text):
            return today + dt.timedelta(days=(weekday - today.weekday()) % 7 or 7)
    past = _day_month(text, today) or _numeric(text, today)
    return None if past is None else _ahead(past, today)


def _ahead(past: dt.date, today: dt.date) -> dt.date | None:
    """The same day and month on or after today."""
    for year in (today.year, today.year + 1):
        try:
            when = past.replace(year=year)
        except ValueError:
            continue
        if when >= today:
            return when
    return None
