"""Display formatting for money and percentages (Latin digits, Indian grouping)."""

from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal

PAISA = Decimal("0.01")


def group_indian(whole: int) -> str:
    """1234567 -> '12,34,567' (last three digits, then pairs)."""
    digits = str(whole)
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    pairs = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head, *pairs, tail])


def format_inr(amount: Decimal | int, always_paise: bool = False) -> str:
    """₹1,23,456.50; whole amounts drop '.00' unless always_paise (used for rates)."""
    # Templates can hand over a plain 0 (e.g. "[due, 0] | max"); an int converts exactly.
    value = Decimal(amount).quantize(PAISA, rounding=ROUND_HALF_UP)
    sign = "-" if value < 0 else ""
    whole, paise = divmod(abs(value), 1)
    text = f"₹{group_indian(int(whole))}"
    if paise or always_paise:
        text += f".{int(paise * 100):02d}"
    return sign + text


def format_percent(ratio: Decimal) -> str:
    """0.1 -> '10%', 0.0465 -> '4.7%'."""
    pct = (ratio * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{pct.normalize():f}%" if pct == pct.to_integral() else f"{pct}%"


_ONES = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_TENS = ["_", "_", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
# Indian place values, largest first: crore = 1,00,00,000, lakh = 1,00,000.
_PLACES = ((10_000_000, "crore"), (100_000, "lakh"), (1000, "thousand"), (100, "hundred"))


def _below_100(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    return _TENS[tens] + (f"-{_ONES[ones]}" if ones else "")


def words_en_in(n: int) -> str:
    """640 -> 'six hundred forty'; 123456 -> 'one lakh twenty-three thousand four hundred
    fifty-six'. Indian English counts in lakh and crore, never 'hundred thousand'."""
    if n < 100:
        return _below_100(n)
    parts = []
    for size, name in _PLACES:
        count, n = divmod(n, size)
        if count:
            parts.append(f"{words_en_in(count)} {name}")
    if n:
        parts.append(_below_100(n))
    return " ".join(parts)


def speak_inr(
    amount: Decimal, rupees: str, rupees_paise: str, words: Callable[[int], str] | None = None
) -> str:
    """Money written the way TTS should say it: '640 रुपये', '2 रुपये 50 पैसे'.

    The two templates come from the speech language's string table. `words` spells the
    numbers out (English) so the voice does not read 640 as "six four zero".
    """
    value = abs(amount.quantize(PAISA, rounding=ROUND_HALF_UP))
    whole, paise = divmod(value, 1)
    say: Callable[[int], object] = words or (lambda n: n)
    if paise:
        return rupees_paise.format(r=say(int(whole)), p=say(int(paise * 100)))
    return rupees.format(r=say(int(whole)))


def format_qty(quantity: Decimal) -> str:
    """Material quantity without trailing zeros: 20.00 -> '20', 2.50 -> '2.5'."""
    return f"{quantity.normalize():f}"
