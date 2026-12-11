"""Vasooli queue: money and work worth a polite reminder today.

Her book: every contractor who still owes her. His book: orders past delivery with money
to collect, and karigar work out for more than 5 days. Both: a sent hisaab with no reply
for more than 3 days. Each row carries a ready WhatsApp reminder (polite, factual, no
blame words) and the live /p link when one exists. Nothing is sent
from here: WhatsApp opens only when she taps.
"""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass

from sqlmodel import Session

from app import clock
from app.i18n import Strings, format_date
from app.i18n.numbers import format_inr
from app.ledger import engine as le
from app.ledger import munim
from app.ledger import orders as lo
from app.models import ShareLink, Worker
from app.services import sharing
from app.services.karkhana_view import links as order_links
from app.services.ledger_view import ContractorLedger, load_ledgers
from app.services.statements import whatsapp_link

LinkUrl = Callable[[str], str]  # public id -> full /p URL
Key = tuple[int, int | None]  # (contractor id, order id or None for a statement)


@dataclass(frozen=True)
class VasooliRow:
    kind: str  # due | bill | work | link
    name: str
    contractor_id: int
    reason: str
    message: str
    whatsapp: str
    days: int
    order_id: int | None = None
    send_bill: bool = False  # no live bill link yet: offer "send bill" instead


@dataclass(frozen=True)
class _Ctx:
    t: Strings
    lang: str
    sender: str
    today: dt.date
    live: dict[Key, ShareLink]
    url: LinkUrl

    def with_link(self, message: str, key: Key) -> str:
        link = self.live.get(key)
        if link is None:
            return message
        return message + " " + self.t["remind_link_part"].format(link=self.url(link.public_id))


def queue(
    session: Session, worker: Worker, t: Strings, url: LinkUrl, now: dt.datetime
) -> list[VasooliRow]:
    assert worker.id is not None
    ledgers = load_ledgers(session, worker.id)
    sent = sharing.worker_links(session, worker.id)
    sender = (worker.business_name or worker.name) if worker.mode == "karkhana" else worker.name
    ctx = _Ctx(t, worker.language, sender, clock.local_date(now), _live(sent, now), url)
    if worker.mode == "karkhana":
        rows = _bill_rows(ledgers, ctx) + _work_rows(ledgers, ctx)
    else:
        rows = _due_rows(ledgers, ctx)
    rows += _link_rows(ledgers, ctx, {(r.contractor_id, r.order_id) for r in rows})
    return sorted(rows, key=lambda r: (-r.days, r.name))


def _key(link: ShareLink) -> Key:
    return link.contractor_id, sharing.bill_order_id(link)


def _live(sent: list[ShareLink], now: dt.datetime) -> dict[Key, ShareLink]:
    """The newest usable link per contractor (statement) or per order (bill)."""
    return {
        _key(x): x
        for x in sent  # oldest first, so the newest wins
        if x.revoked_at is None and sharing.aware(x.expires_at) > now
    }


def _row(
    x: ContractorLedger,
    ctx: _Ctx,
    kind: str,
    reason: str,
    message: str,
    days: int,
    order_id: int | None = None,
    send_bill: bool = False,
) -> VasooliRow:
    return VasooliRow(
        kind,
        x.contractor.name,
        x.id,
        reason,
        message,
        whatsapp_link(message, x.contractor.phone),
        days,
        order_id,
        send_bill,
    )


def _due_rows(ledgers: list[ContractorLedger], ctx: _Ctx) -> list[VasooliRow]:
    rows = []
    for x in ledgers:
        due = le.summarize(x.batch_inputs(), x.payment_inputs()).due
        if due <= 0:
            continue
        last = max((p.date for p in x.payments), default=None)
        since = last or min(b.date for b in x.batches)
        days, amount = (ctx.today - since).days, format_inr(due)
        key = "vasooli_never_paid" if last is None else "vasooli_due_reason"
        key = "vasooli_paid_today" if days == 0 and last else key
        message = ctx.t["remind_due"].format(
            name=x.contractor.name, amount=amount, sender=ctx.sender
        )
        reason = ctx.t[key].format(amount=amount, days=days)
        rows.append(_row(x, ctx, "due", reason, ctx.with_link(message, (x.id, None)), days))
    return rows


def _bill_rows(ledgers: list[ContractorLedger], ctx: _Ctx) -> list[VasooliRow]:
    found, rows = order_links(ledgers), []
    for x in (b for b in ledgers if b.kind == "buyer"):
        for o in x.order_inputs():
            balance = lo.order_balance(o, found.received.get(o.id, []))
            days = munim.order_overdue_days(o, balance, ctx.today)
            if days is None:
                continue
            amount = format_inr(balance)
            message = ctx.t["remind_bill"].format(
                name=x.contractor.name,
                item=o.item,
                quantity=o.quantity,
                amount=amount,
                sender=ctx.sender,
            )
            reason = ctx.t["vasooli_bill_reason"].format(amount=amount, days=days)
            rows.append(
                _row(
                    x,
                    ctx,
                    "bill",
                    reason,
                    ctx.with_link(message, (x.id, o.id)),
                    days,
                    o.id,
                    send_bill=(x.id, o.id) not in ctx.live,
                )
            )
    return rows


def _work_rows(ledgers: list[ContractorLedger], ctx: _Ctx) -> list[VasooliRow]:
    rows = []
    for x in (k for k in ledgers if k.kind == "karigar"):
        for b in x.batch_inputs():
            days = munim.work_overdue_days(b, ctx.today)
            if days is None:
                continue
            pieces = le.pending(b)
            message = ctx.t["remind_work"].format(
                name=x.contractor.name,
                pieces=pieces,
                item=b.item,
                date=format_date(b.on, ctx.lang),
                sender=ctx.sender,
            )
            reason = ctx.t["vasooli_work_reason"].format(pieces=pieces, item=b.item, days=days)
            rows.append(_row(x, ctx, "work", reason, message, days))
    return rows


def _link_rows(ledgers: list[ContractorLedger], ctx: _Ctx, done: set[Key]) -> list[VasooliRow]:
    """Live links nobody answered, unless that person already has a row above."""
    people, rows = {x.id: x for x in ledgers}, []
    for key, link in ctx.live.items():
        sent_on = clock.local_date(link.created_at)
        days = munim.link_waiting_days(sent_on, link.response is not None, ctx.today)
        if days is None or key in done or key[0] not in people:
            continue
        x = people[key[0]]
        message = ctx.t["remind_link"].format(
            name=x.contractor.name, days=days, link=ctx.url(link.public_id), sender=ctx.sender
        )
        reason = ctx.t["vasooli_link_reason"].format(days=days)
        rows.append(_row(x, ctx, "link", reason, message, days, key[1]))
    return rows
