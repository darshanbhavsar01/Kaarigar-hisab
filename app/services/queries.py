"""Answers to spoken questions: "kitne baaki?", "kitna kamaya?", "sabse zyada reject?".

All numbers come from the ledger; the LLM only recognised which question it was.
"""

import datetime as dt
from decimal import Decimal

from rapidfuzz import fuzz, utils
from sqlmodel import Session

from app.i18n import Strings, speech_strings
from app.i18n.numbers import format_inr, format_percent
from app.schemas import ParsedEvent, QueryAnswer
from app.services import munim_answers, speech
from app.services.compose import fuzzy_contractors
from app.services.earnings import earnings_view
from app.services.ledger_view import (
    ContractorLedger,
    alert_views,
    contractor_card,
    load_ledgers,
    top_alerts,
)


def answer(
    session: Session, worker_id: int, event: ParsedEvent, t: Strings, today: dt.date,
    text: str = "", mode: str = "karigar",
) -> QueryAnswer:  # fmt: skip
    ledgers = load_ledgers(session, worker_id)
    name = event.contractor_name or named_in(text, ledgers)
    if event.query_type == "who_owes_most":
        return munim_answers.who_owes_most(ledgers, mode, t)
    if mode == "karkhana":
        return munim_answers.answer(event.query_type, ledgers, name, t, today)
    match event.query_type:
        case "earnings_month":
            return _earnings(session, worker_id, t, today)
        case "top_rejection":
            return _top_rejection(ledgers, t)
        case _:
            return _due(ledgers, name, t)


def named_in(text: str, ledgers: list[ContractorLedger]) -> str | None:
    """A contractor whose name appears in the sentence itself (safety net for when the
    model leaves contractor_name empty). Only a name she actually said; never a guess."""
    hits = [
        x.contractor.name
        for x in ledgers
        if fuzz.partial_ratio(x.contractor.name, text, processor=utils.default_process) >= 90
    ]
    return hits[0] if len(hits) == 1 else None


def _due(ledgers: list[ContractorLedger], name: str | None, t: Strings) -> QueryAnswer:
    found = fuzzy_contractors(name, ledgers) if name else []
    if len(found) == 1:
        ledger = found[0]
        card = contractor_card(ledger, t)
        alerts = top_alerts(alert_views(ledger, t))
        return QueryAnswer(
            title=f"{card.name} · {t['due']}", value=format_inr(max(card.due, 0)),
            lines=[a.text for a in alerts], link=f"/contractors/{card.id}",
            link_label=t["nav_contractors"],
            speech=" ".join([card.speech, *(a.speech for a in alerts)]),
        )  # fmt: skip
    cards = [contractor_card(x, t) for x in ledgers]
    total = sum((c.due for c in cards if c.due > 0), Decimal("0"))
    return QueryAnswer(
        title=t["total_due"], value=format_inr(total),
        speech=speech.total_due(total, speech_strings(t)),
        lines=[f"{c.name}: {format_inr(c.due)}" for c in cards if c.due > 0],
    )  # fmt: skip


def _earnings(session: Session, worker_id: int, t: Strings, today: dt.date) -> QueryAnswer:
    view = earnings_view(session, worker_id, "month", t, today)
    return QueryAnswer(
        title=t["earned_in_period"].format(days=view.days), value=format_inr(view.total),
        lines=[s for s in (view.sentence,) if s], speech=view.speech, link="/earnings",
        link_label=t["nav_earnings"],
    )  # fmt: skip


def _top_rejection(ledgers: list[ContractorLedger], t: Strings) -> QueryAnswer:
    cards = [contractor_card(x, t) for x in ledgers]
    rated = [c for c in cards if c.rejection_rate]
    if not rated:
        ts = speech_strings(t)
        return QueryAnswer(title=t["q_top_rejection_title"], value="0%",
                           lines=[t["q_no_rejection"]], speech=ts["q_no_rejection"])  # fmt: skip
    top = max(rated, key=lambda c: c.rejection_rate or 0)
    assert top.rejection_rate is not None
    return QueryAnswer(
        title=t["q_top_rejection_title"], value=format_percent(top.rejection_rate),
        lines=[top.name], link=f"/contractors/{top.id}", link_label=t["nav_contractors"],
        speech=speech.top_rejection(top.name, top.rejection_rate, speech_strings(t)),
    )  # fmt: skip
