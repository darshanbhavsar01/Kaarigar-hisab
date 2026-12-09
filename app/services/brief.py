"""Aaj Ka Munim morning brief: a few plain sentences from ledger numbers, top of Home.

The same facts are written twice: once for the screen (her display strings, ₹ figures)
and once for "Suno" (speech strings, rupees in words), so the voice never says a number
the ledger did not compute. Nothing here calls the AI.
"""

import datetime as dt
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from app.i18n import Strings, speech_strings
from app.i18n.numbers import format_inr
from app.ledger import engine as le
from app.ledger import munim
from app.ledger import orders as lo
from app.schemas import AlertView, MunimStrip
from app.services import speech
from app.services.karkhana_view import (
    OrderSummary,
    all_orders,
    buyer_dues,
    karigar_dues,
    links,
    unreturned_materials,
)
from app.services.ledger_view import ContractorLedger

COOKIE = "brief_day"  # the day the brief last played on this phone
MAX_DUE_LINES = 3
Money = Callable[[Decimal], str]


@dataclass(frozen=True)
class Brief:
    lines: list[str]
    speech: str


def should_autoplay(last_played: str | None, today: dt.date) -> bool:
    """The brief speaks by itself once a day; after that only when she taps Suno."""
    return last_played != today.isoformat()


def build(mode: str, ledgers: list[ContractorLedger], t: Strings, today: dt.date) -> Brief | None:
    if not ledgers:
        return None
    write = _karkhana_lines if mode == "karkhana" else _her_lines
    ts = speech_strings(t)
    lines = write(ledgers, t, format_inr, today)
    said = write(ledgers, ts, lambda a: speech.money(a, ts), today)
    return Brief(lines, " ".join(said)) if lines else None


# Her book: who owes her, since when, and whose hisaab is clear.


@dataclass(frozen=True)
class _Due:
    name: str
    amount: Decimal
    days_since_paid: int | None


def _her_facts(ledgers: list[ContractorLedger], today: dt.date) -> tuple[list[_Due], list[str]]:
    dues, settled = [], []
    for x in ledgers:
        s = le.summarize(x.batch_inputs(), x.payment_inputs())
        if s.due > 0:
            last = max((p.date for p in x.payments), default=None)
            dues.append(_Due(x.contractor.name, s.due, (today - last).days if last else None))
        elif x.batches and s.pending == 0:
            settled.append(x.contractor.name)
    dues.sort(key=lambda d: (-d.amount, d.name))
    return dues, settled


def _her_lines(
    ledgers: list[ContractorLedger], s: Strings, money: Money, today: dt.date
) -> list[str]:
    dues, settled = _her_facts(ledgers, today)
    lines = []
    for d in dues[:MAX_DUE_LINES]:
        key = "brief_due_since" if d.days_since_paid else "brief_due"
        lines.append(s[key].format(name=d.name, amount=money(d.amount), days=d.days_since_paid))
    if len(dues) > MAX_DUE_LINES:
        lines.append(s["brief_more_due"].format(n=len(dues) - MAX_DUE_LINES))
    if settled:
        lines.append(s["brief_settled"].format(names=", ".join(settled[:2])))
    return lines


def munim_strip(
    ledgers: list[ContractorLedger], alerts: list[AlertView], t: Strings, today: dt.date
) -> MunimStrip | None:
    """One line for the strip on her Home ("Rameshbhai ke paas ₹640 baaki. 2 baatein
    dhyan dijiye."). Spoken, it goes on to read each alert, so she hears what they are."""
    if not ledgers:
        return None
    ts = speech_strings(t)
    line = _strip_line(ledgers, len(alerts), t, format_inr, today)
    said = _strip_line(ledgers, len(alerts), ts, lambda a: speech.money(a, ts), today)
    return MunimStrip(line, " ".join([said, *(a.speech for a in alerts if a.speech)]))


def _strip_line(
    ledgers: list[ContractorLedger], n_alerts: int, s: Strings, money: Money, today: dt.date
) -> str:
    dues, _ = _her_facts(ledgers, today)
    parts = []
    if dues:  # the one who owes her most; the money card below shows the total
        parts.append(s["munim_due_line"].format(name=dues[0].name, amount=money(dues[0].amount)))
    if n_alerts == 1:
        parts.append(s["munim_alerts_one"])
    elif n_alerts > 1:
        parts.append(s["munim_alerts_many"].format(n=n_alerts))
    return " ".join(parts) or s["munim_clear"]


# His book: orders in trouble, who is holding their pieces, then lena / dena.


def order_lines(risky: list[OrderSummary], s: Strings, today: dt.date) -> list[str]:
    """One sentence per order in trouble (late, or due within 2 days with pieces short)."""
    lines = []
    for o in risky:
        short, days = o.quantity - o.progress.ready, munim.days_until(o.due, today)
        if o.risk == "late":
            key = "brief_late"
        else:
            key = {0: "brief_due_today", 1: "brief_due_tomorrow"}.get(days, "brief_due_soon")
        lines.append(s[key].format(buyer=o.buyer, short=short, days=abs(days)))
    return lines


def _holding(ledgers: list[ContractorLedger], risky: list[OrderSummary]) -> dict[str, int]:
    """Pieces each karigar still has on the orders in trouble."""
    found, held = links(ledgers), defaultdict(int)
    for o in risky:
        for b in found.batches.get(o.id, []):
            if le.pending(b):
                held[found.karigar_of[b.id]] += le.pending(b)
    return dict(sorted(held.items(), key=lambda pair: (-pair[1], pair[0])))


def _karkhana_lines(
    ledgers: list[ContractorLedger], s: Strings, money: Money, today: dt.date
) -> list[str]:
    orders = all_orders(ledgers, today)
    risky = [o for o in orders if o.risk != "on_track"]
    lines = order_lines(risky, s, today)
    for name, pieces in list(_holding(ledgers, risky).items())[:MAX_DUE_LINES]:
        lines.append(s["brief_holding"].format(name=name, pieces=pieces))
    if orders and not risky:
        lines.append(s["brief_on_track"].format(n=len(orders)))
    for m in unreturned_materials(ledgers, s)[:MAX_DUE_LINES]:
        lines.append(s["brief_material"].format(name=m.karigar, left=m.left, material=m.material))
    lena = lo.receivables(buyer_dues(ledgers).values())
    dena = lo.payables(karigar_dues(ledgers).values())
    lines.append(s["say_lena_dena"].format(lena=money(lena), dena=money(dena)))
    return lines
