"""Display formatting for money and percentages (Latin digits, Indian grouping)."""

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


def format_inr(amount: Decimal, always_paise: bool = False) -> str:
    """₹1,23,456.50; whole amounts drop '.00' unless always_paise (used for rates)."""
    value = amount.quantize(PAISA, rounding=ROUND_HALF_UP)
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


def speak_inr(amount: Decimal, rupees: str, rupees_paise: str) -> str:
    """Money written the way TTS should say it: '640 रुपये', '2 रुपये 50 पैसे'.

    The two templates come from the speech language's string table.
    """
    value = abs(amount.quantize(PAISA, rounding=ROUND_HALF_UP))
    whole, paise = divmod(value, 1)
    if paise:
        return rupees_paise.format(r=int(whole), p=int(paise * 100))
    return rupees.format(r=int(whole))
