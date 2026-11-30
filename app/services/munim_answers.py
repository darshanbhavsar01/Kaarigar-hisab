"""Answers to his business questions (karkhana mode) and "who owes me the most" (both).

Numbers come only from app/ledger (orders.py, munim.py); the AI only recognised which
question it was. Each answer is written for the screen and, separately, for "Suno".
"""

import datetime as dt
from decimal import Decimal

from app.i18n import Strings, speech_strings
from app.i18n.numbers import format_inr, format_percent
from app.ledger import engine as le
from app.ledger import munim
from app.ledger import orders as lo
from app.schemas import QueryAnswer
from app.services import speech
from app.services.brief import order_lines
from app.services.compose import fuzzy_contractors
from app.services.karkhana_view import (
    all_orders,
    buyer_dues,
    karigar_dues,
    links,
    summarize_order,
)
from app.services.ledger_view import ContractorLedger


def answer(
    kind: str | None,
    ledgers: list[ContractorLedger],
    name: str | None,
    t: Strings,
    today: dt.date,
) -> QueryAnswer:
    match kind:
        case "late_orders":
            return late_orders(ledgers, t, today)
        case "profit_month":
            return profit_month(ledgers, t, today)
        case "best_karigar":
            return best_karigar(ledgers, t, today)
        case _:  # due, and questions from her book that mean "how much is due" here
            return karkhana_due(ledgers, name, t)


def _money(amount: Decimal, ts: Strings) -> str:
    return speech.money(amount, ts)


def late_orders(ledgers: list[ContractorLedger], t: Strings, today: dt.date) -> QueryAnswer:
    risky = [o for o in all_orders(ledgers, today) if o.risk != "on_track"]
    ts = speech_strings(t)
    if not risky:
        return QueryAnswer(
            title=t["q_late_title"],
            value="0",
            lines=[t["q_no_late"]],
            speech=ts["q_no_late"],
            link="/orders",
            link_label=t["nav_orders"],
        )
    said = [ts["say_late_orders"].format(n=len(risky)), *order_lines(risky, ts, today)]
    return QueryAnswer(
        title=t["q_late_title"],
        value=str(len(risky)),
        lines=order_lines(risky, t, today),
        speech=" ".join(said),
        link="/orders",
        link_label=t["nav_orders"],
    )


def profit_month(ledgers: list[ContractorLedger], t: Strings, today: dt.date) -> QueryAnswer:
    """Estimated profit on orders taken in the last 30 days (karigar wages still to
    come are counted, the same as on the order page)."""
    found, rows = links(ledgers), []
    for x in (b for b in ledgers if b.kind == "buyer"):
        for row, o in zip(x.orders, x.order_inputs(), strict=True):
            if munim.in_profit_window(row.created_at, today):
                rows.append(summarize_order(o, x.contractor.name, found, today))
    total, ts = munim.total_profit(o.margin for o in rows), speech_strings(t)
    if not rows:
        return QueryAnswer(
            title=t["q_profit_title"],
            value=format_inr(le.ZERO),
            lines=[t["q_no_orders"]],
            speech=ts["q_no_orders"],
        )
    lines = [
        t["q_profit_line"].format(buyer=o.buyer, item=o.item, profit=format_inr(o.margin.profit))
        for o in rows
    ]
    return QueryAnswer(
        title=t["q_profit_title"],
        value=format_inr(total),
        lines=[*lines, t["q_profit_note"]],
        speech=ts["say_profit_month"].format(n=len(rows), amount=_money(total, ts)),
        link="/orders",
        link_label=t["nav_orders"],
    )


def karigar_scores(ledgers: list[ContractorLedger], today: dt.date) -> dict[str, lo.Reliability]:
    order_due = {o.id: o.due_date for x in ledgers for o in x.orders}
    scores = {}
    for x in (k for k in ledgers if k.kind == "karigar"):
        due_by_batch = {b.id or 0: order_due[b.order_id] for b in x.batches if b.order_id}
        scores[x.contractor.name] = lo.reliability(x.batch_inputs(), due_by_batch, today)
    return scores


def best_karigar(ledgers: list[ContractorLedger], t: Strings, today: dt.date) -> QueryAnswer:
    scores, ts = karigar_scores(ledgers, today), speech_strings(t)
    ranked = munim.rank_karigars(scores)
    if not ranked:
        return QueryAnswer(
            title=t["q_best_title"],
            value="-",
            lines=[t["q_no_karigar_data"]],
            speech=ts["q_no_karigar_data"],
        )

    def pct(value: Decimal | None) -> str:
        return format_percent(value or le.ZERO)

    lines = [
        t["q_best_line"].format(
            name=n, on_time=pct(scores[n].on_time), reject=pct(scores[n].rejection)
        )
        for n in ranked[:3]
    ]
    top = ranked[0]
    who = next(x for x in ledgers if x.contractor.name == top)
    return QueryAnswer(
        title=t["q_best_title"],
        value=top,
        lines=lines,
        link=f"/contractors/{who.id}",
        link_label=t["nav_people"],
        speech=ts["say_best_karigar"].format(
            name=top, on_time=pct(scores[top].on_time), reject=pct(scores[top].rejection)
        ),
    )


def who_owes_most(ledgers: list[ContractorLedger], mode: str, t: Strings) -> QueryAnswer:
    """His buyers, or her contractors, by money still owed (largest first)."""
    if mode == "karkhana":
        dues = buyer_dues(ledgers)
    else:
        dues = {x.id: le.summarize(x.batch_inputs(), x.payment_inputs()).due for x in ledgers}
    names = {x.id: x.contractor.name for x in ledgers}
    owing = sorted(
        ((d, names[i], i) for i, d in dues.items() if d > 0), key=lambda r: (-r[0], r[1])
    )
    ts = speech_strings(t)
    if not owing:
        return QueryAnswer(
            title=t["q_owes_most_title"],
            value=format_inr(le.ZERO),
            lines=[t["q_nobody_owes"]],
            speech=ts["q_nobody_owes"],
        )
    amount, name, cid = owing[0]
    return QueryAnswer(
        title=t["q_owes_most_title"],
        value=format_inr(amount),
        lines=[name, *(f"{n}: {format_inr(d)}" for d, n, _ in owing[1:3])],
        speech=ts["say_owes_most"].format(name=name, amount=_money(amount, ts)),
        link=f"/contractors/{cid}",
        link_label=t["nav_people"] if mode == "karkhana" else t["nav_contractors"],
    )


def karkhana_due(ledgers: list[ContractorLedger], name: str | None, t: Strings) -> QueryAnswer:
    """A buyer's balance (lena), a karigar's due (dena), or both totals."""
    found, ts = (fuzzy_contractors(name, ledgers) if name else []), speech_strings(t)
    if len(found) == 1:
        x = found[0]
        if x.kind == "buyer":
            due, title, key = (
                max(buyer_dues(ledgers).get(x.id, le.ZERO), le.ZERO),
                t["lena"],
                "say_buyer_owes",
            )
        else:
            due, title, key = (
                max(karigar_dues(ledgers).get(x.id, le.ZERO), le.ZERO),
                t["dena"],
                "say_karigar_owed",
            )
        return QueryAnswer(
            title=f"{x.contractor.name} · {title}",
            value=format_inr(due),
            speech=ts[key].format(name=x.contractor.name, amount=_money(due, ts)),
            link=f"/contractors/{x.id}",
            link_label=t["nav_people"],
        )
    lena = lo.receivables(buyer_dues(ledgers).values())
    dena = lo.payables(karigar_dues(ledgers).values())
    return QueryAnswer(
        title=t["lena"],
        value=format_inr(lena),
        lines=[f"{t['dena']}: {format_inr(dena)}"],
        speech=ts["say_lena_dena"].format(lena=_money(lena, ts), dena=_money(dena, ts)),
    )
