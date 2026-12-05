"""Indian mobile numbers only. Accepting no other country is also the simplest guard
against SMS pumping (bots requesting codes to costly foreign numbers)."""

import re

_MOBILE = re.compile(r"^[6-9]\d{9}$")


def normalise_phone(raw: str) -> str | None:
    """'98250 12345', '+91 98250-12345', '098250 12345' -> '+919825012345'; else None."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return f"+91{digits}" if _MOBILE.match(digits) else None


def mask_phone(phone: str) -> str:
    """'+919825012345' -> '+91 98•••••345', for screens that confirm which number."""
    local = phone.removeprefix("+91")
    return f"+91 {local[:2]}{'•' * 5}{local[-3:]}"


def display_phone(phone: str) -> str:
    """'+919825012345' -> '+91 98250 12345'."""
    local = phone.removeprefix("+91")
    return f"+91 {local[:5]} {local[5:]}"
