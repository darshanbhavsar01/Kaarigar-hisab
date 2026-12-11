"""Sentences for "Suno" (read-back). Built from the speech-language strings and ledger
numbers only, so the voice never says a number the ledger did not compute."""

from decimal import Decimal
from typing import TYPE_CHECKING

from app.i18n import Strings
from app.i18n.numbers import format_percent, format_qty, speak_inr, words_en_in

if TYPE_CHECKING:  # compose imports ledger_view, which imports this module
    from app.services.compose import PendingEvent


def money(amount: Decimal, ts: Strings) -> str:
    words = words_en_in if ts.get("_lang") == "en" else None
    return speak_inr(amount, ts["speak_rupees"], ts["speak_rupees_paise"], words)


def total_due(amount: Decimal, ts: Strings) -> str:
    return ts["say_total_due"].format(amount=money(amount, ts))


def contractor(name: str, due: Decimal, pending: int, ts: Strings) -> str:
    if due <= 0 and pending == 0:
        return ts["say_contractor_settled"].format(name=name)
    return ts["say_contractor"].format(name=name, amount=money(max(due, Decimal(0)), ts),
                                       pending=pending)  # fmt: skip


def confirm(p: "PendingEvent", name: str, ts: Strings, ask: bool = True) -> str:
    """Read-back for one action; ends with "Is this correct?" unless `ask` is False (a
    multi-action sheet asks once at the end)."""
    parts: list[str] = []
    if p.kind == "order_created":
        rate = money(p.rate or Decimal(0), ts)
        said = ts["say_order_created"].format(buyer=name, pieces=p.pieces, item=p.item, rate=rate)
        parts.append(said)
    elif p.kind == "order_cost":
        parts.append(ts["say_cost"].format(amount=money(p.amount or Decimal(0), ts)))
    elif p.kind in {"material_issued", "material_back"}:
        key = "say_material_issued" if p.kind == "material_issued" else "say_material_back"
        quantity = f"{format_qty(p.quantity or Decimal(0))} {p.unit}".strip()
        parts.append(ts[key].format(karigar=name, quantity=quantity, material=p.material))
    elif p.kind == "material_received":
        rate = money(p.rate or Decimal(0), ts)
        parts.append(ts["say_received"].format(contractor=name, pieces=p.pieces, item=p.item,
                                               rate=rate))  # fmt: skip
    elif p.kind == "payment":
        parts.append(ts["say_payment"].format(contractor=name, amount=money(p.amount or 0, ts)))
        if p.deduction:
            parts.append(ts["say_deduction"].format(amount=money(p.deduction, ts)))
    elif p.kind == "work_handed_back":
        parts.append(ts["say_handed_back"].format(contractor=name, pieces=p.pieces))
    else:
        if p.said_total:  # "111 diye, jisme se 19 reject": say the total and the split
            parts.append(ts["say_out_of"].format(contractor=name, total=p.said_total,
                                                 pieces=p.pieces))  # fmt: skip
        elif p.pieces:
            parts.append(ts["say_returned"].format(contractor=name, pieces=p.pieces))
        if p.rejected_pieces:
            parts.append(ts["say_rejected"].format(pieces=p.rejected_pieces))
    if ask:
        parts.append(ts["say_is_correct"])
    return " ".join(parts)


def earnings(days: int, amount: Decimal, average: Decimal, ts: Strings) -> str:
    return ts["say_earnings"].format(days=days, amount=money(amount, ts), avg=money(average, ts))


def top_rejection(name: str, ratio: Decimal, ts: Strings) -> str:
    return ts["say_top_rejection"].format(name=name, rate=format_percent(ratio))
