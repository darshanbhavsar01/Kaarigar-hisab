"""UPI payment link and QR for the public parchi page.

The amount always comes from the ledger due (never from the AI or the browser).
"""

import re
from decimal import Decimal
from urllib.parse import quote

import segno

from app.ledger import engine as le

VPA_PATTERN = re.compile(r"^[A-Za-z0-9._-]{2,64}@[A-Za-z]{2,32}$")
MAX_NOTE = 50


def valid_vpa(vpa: str) -> bool:
    return bool(VPA_PATTERN.match(vpa))


def upi_uri(vpa: str, payee_name: str, amount: Decimal, note: str, ref: str) -> str:
    """upi://pay?pa=&pn=&am=&cu=INR&tn=&tr= with every value URL-encoded."""
    if not valid_vpa(vpa):
        raise ValueError("invalid UPI ID")
    if amount <= 0:
        raise ValueError("amount must be positive")
    # Some UPI apps reject a transaction ref with symbols, so keep letters and digits.
    clean_ref = re.sub(r"[^A-Za-z0-9]", "", ref)[:35]
    params = (
        ("pa", vpa), ("pn", payee_name), ("am", f"{le.money(amount):.2f}"), ("cu", "INR"),
        ("tn", note[:MAX_NOTE]), ("tr", clean_ref),
    )  # fmt: skip
    return "upi://pay?" + "&".join(f"{k}={quote(v, safe='@.')}" for k, v in params)


def qr_svg(uri: str) -> str:
    """Inline SVG for a laptop screen or a second phone to scan."""
    return segno.make(uri, error="m").svg_inline(scale=5, border=2, title="UPI QR")
