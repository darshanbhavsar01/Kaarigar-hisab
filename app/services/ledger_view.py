"""Loads a worker's rows, runs them through app/ledger, and builds view models.

This is the only place DB rows become ledger inputs, so routes and templates never
do arithmetic and never see SQLModel objects.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlmodel import Session, col, select

from app.i18n import Strings, format_date, speech_strings
from app.i18n.numbers import format_inr, format_percent
from app.ledger import alerts as al
from app.ledger import engine as le
from app.ledger import materials as lm
from app.ledger import orders as lo
from app.models import (
    Batch,
    Contractor,
    CustomerOrder,
    HandBack,
    MaterialIssue,
    OrderCost,
    Payment,
    Rejection,
    ReturnEntry,
    WorkShare,
)
from app.schemas import (
    ActivityRow,
    AlertView,
    BatchRow,
    ContractorCard,
    ContractorDetail,
    HomeView,
    PaymentRow,
    Status,
)
from app.services import names, speech


@dataclass
class ContractorLedger:
    """One contractor's rows plus the same data as ledger inputs."""

    contractor: Contractor
    batches: list[Batch] = field(default_factory=list)
    returns: list[ReturnEntry] = field(default_factory=list)
    rejections: list[Rejection] = field(default_factory=list)
    payments: list[Payment] = field(default_factory=list)
    # Buyers only (karkhana mode): their orders and the costs booked on them.
    orders: list[CustomerOrder] = field(default_factory=list)
    costs: list[OrderCost] = field(default_factory=list)
    # Karigars only: material given out with their batches.
    materials: list[MaterialIssue] = field(default_factory=list)
    handbacks: list[HandBack] = field(default_factory=list)
    # Her informal split of a batch with helpers; never part of the contractor's maths.
    shares: list[WorkShare] = field(default_factory=list)

    @property
    def id(self) -> int:
        assert self.contractor.id is not None
        return self.contractor.id

    @property
    def kind(self) -> str:
        return self.contractor.kind

    def order_inputs(self) -> list[lo.OrderIn]:
        return [
            lo.OrderIn(
                o.id or 0,
                self.id,
                o.item,
                o.quantity,
                o.sell_rate,
                o.due_date,
                o.closed_at is not None,
            )
            for o in self.orders
        ]

    def batch_inputs(self) -> list[le.BatchIn]:
        rets, rejs, backs = defaultdict(list), defaultdict(list), defaultdict(list)
        for r in self.returns:
            rets[r.batch_id].append(le.ReturnIn(r.pieces_returned, r.date))
        for r in self.rejections:
            rejs[r.batch_id].append(le.RejectionIn(r.pieces, r.material_returned, r.date))
        for h in self.handbacks:
            backs[h.batch_id].append(le.ReturnIn(h.pieces, h.date))
        return [
            le.BatchIn(
                b.id or 0, self.id, b.item, b.pieces_in, b.rate_per_piece, b.date,
                tuple(rets[b.id]), tuple(rejs[b.id]), tuple(backs[b.id]),
            )
            for b in self.batches
        ]  # fmt: skip

    def material_inputs(self) -> list[lm.MaterialIn]:
        return [
            lm.MaterialIn(m.id or 0, m.batch_id, m.material, m.unit, m.quantity,
                          m.returned_quantity, m.settled_at is not None)
            for m in self.materials
        ]  # fmt: skip

    def payment_inputs(self) -> list[le.PaymentIn]:
        return [
            le.PaymentIn(self.id, p.amount, p.date, p.deduction_amount, p.deduction_agreed)
            for p in self.payments
        ]


def load_ledgers(session: Session, worker_id: int) -> list[ContractorLedger]:
    contractors = session.exec(
        select(Contractor).where(Contractor.worker_id == worker_id).order_by(col(Contractor.id))
    ).all()
    ledgers = {c.id: ContractorLedger(c) for c in contractors}
    batches = session.exec(
        select(Batch).where(col(Batch.contractor_id).in_(list(ledgers))).order_by(col(Batch.date))
    ).all()
    by_batch = {b.id: ledgers[b.contractor_id] for b in batches}
    for b in batches:
        by_batch[b.id].batches.append(b)
    for r in session.exec(select(ReturnEntry).where(col(ReturnEntry.batch_id).in_(list(by_batch)))):
        by_batch[r.batch_id].returns.append(r)
    for r in session.exec(select(Rejection).where(col(Rejection.batch_id).in_(list(by_batch)))):
        by_batch[r.batch_id].rejections.append(r)
    for m in session.exec(
        select(MaterialIssue).where(col(MaterialIssue.batch_id).in_(list(by_batch)))
    ):
        by_batch[m.batch_id].materials.append(m)
    for h in session.exec(select(HandBack).where(col(HandBack.batch_id).in_(list(by_batch)))):
        by_batch[h.batch_id].handbacks.append(h)
    shares = select(WorkShare).where(col(WorkShare.batch_id).in_(list(by_batch)))
    for w in session.exec(shares.order_by(col(WorkShare.id))):
        by_batch[w.batch_id].shares.append(w)
    for p in session.exec(select(Payment).where(col(Payment.contractor_id).in_(list(ledgers)))):
        ledgers[p.contractor_id].payments.append(p)
    _load_orders(session, ledgers)
    return list(ledgers.values())


def _load_orders(session: Session, ledgers: dict[int | None, ContractorLedger]) -> None:
    orders = session.exec(
        select(CustomerOrder)
        .where(col(CustomerOrder.buyer_id).in_(list(ledgers)))
        .order_by(col(CustomerOrder.id))
    ).all()
    by_order = {o.id: ledgers[o.buyer_id] for o in orders}
    for o in orders:
        by_order[o.id].orders.append(o)
    for c in session.exec(select(OrderCost).where(col(OrderCost.order_id).in_(list(by_order)))):
        by_order[c.order_id].costs.append(c)


def batch_labels(ledger: ContractorLedger, t: Strings) -> dict[int, str]:
    """'Aari embroidery (21 Nov)' per batch id, so alerts about two batches of the same
    item read differently."""
    return {b.id or 0: f"{b.item} ({format_date(b.date, t['_lang'])})" for b in ledger.batches}


def alert_text(alert: al.Alert, t: Strings, items: dict[int, str]) -> str:
    """`items` maps batch id -> batch label (see batch_labels)."""
    match alert:
        case al.RateCut():
            return t["alert_rate_cut"].format(
                item=alert.item,
                old=format_inr(alert.previous_rate, always_paise=True),
                new=format_inr(alert.new_rate, always_paise=True),
            )
        case al.UnreturnedMaterial():
            return t["alert_unreturned"].format(pieces=alert.pieces, item=items[alert.batch_id])
        case al.HighRejection(batch_id=None):
            return t["alert_high_rejection_all"].format(rate=format_percent(alert.ratio))
        case al.HighRejection():
            item = items.get(alert.batch_id or 0, "")
            return t["alert_high_rejection_batch"].format(
                rate=format_percent(alert.ratio), item=item
            )


def alert_short(alert: al.Alert, name: str, t: Strings) -> str:
    """The same alert in a few words for her Home ("Rameshbhai: 20 reject ka maal ...")."""
    match alert:
        case al.RateCut():
            old = format_inr(alert.previous_rate, always_paise=True)
            new = format_inr(alert.new_rate, always_paise=True)
            return t["alert_short_rate"].format(name=name, old=old, new=new)
        case al.UnreturnedMaterial():
            return t["alert_short_unreturned"].format(name=name, pieces=alert.pieces)
        case al.HighRejection():
            return t["alert_short_rejection"].format(name=name)


def alert_views(ledger: ContractorLedger, t: Strings) -> list[AlertView]:
    name, ts = ledger.contractor.name, speech_strings(t)
    items, spoken_items = batch_labels(ledger, t), batch_labels(ledger, ts)
    return [
        AlertView(
            a.severity.value,
            alert_text(a, t, items),
            ledger.id,
            name,
            a.batch_id,
            speech=alert_text(a, ts, spoken_items),
            kind=type(a).__name__,
            short=alert_short(a, name, t),
        )
        for a in al.contractor_alerts(ledger.id, ledger.batch_inputs())
    ]


def _status(summary: le.ContractorSummary, alerts: list[AlertView]) -> Status:
    if any(a.severity == al.Severity.DANGER for a in alerts):
        return Status.AT_RISK
    return Status.DUE if summary.due > 0 else Status.SETTLED


def contractor_card(ledger: ContractorLedger, t: Strings) -> ContractorCard:
    summary = le.summarize(ledger.batch_inputs(), ledger.payment_inputs())
    items = list(dict.fromkeys(b.item for b in ledger.batches))
    return ContractorCard(
        id=ledger.id,
        name=ledger.contractor.name,
        items=items,
        pending=summary.pending,
        rejection_rate=summary.rejection_rate,
        due=summary.due,
        status=_status(summary, alert_views(ledger, t)),
        speech=speech.contractor(
            ledger.contractor.name, summary.due, summary.pending, speech_strings(t)
        ),
        rejected=summary.rejected,
    )


def contractor_cards(
    session: Session, worker_id: int, t: Strings, query: str = "", kind: str | None = None
) -> list[ContractorCard]:
    """Cards for her contractors, or (karkhana mode, kind="karigar") his karigars.
    The search matches any spelling of the name; cards show the one in her script."""
    wanted = query.strip().casefold()
    found = [
        ledger
        for ledger in load_ledgers(session, worker_id)
        if any(wanted in n.casefold() for n in names.spellings(ledger.contractor))
        and kind in (None, ledger.kind)
    ]
    cards = [contractor_card(x, t) for x in names.localized(found, t["_lang"])]
    return sorted(cards, key=lambda c: (-c.due, c.name))


def _bar(b: le.BatchIn) -> tuple[int, int, int]:
    ret = round(100 * le.returned(b) / b.pieces_in)
    rej = round(100 * le.rejected(b) / b.pieces_in)
    return ret, rej, 100 - ret - rej


def _batch_rows(ledger: ContractorLedger) -> list[BatchRow]:
    flagged: dict[int, str] = {}
    kept: dict[int, int] = {}
    cuts: dict[int, tuple[Decimal, Decimal]] = {}
    for a in al.contractor_alerts(ledger.id, ledger.batch_inputs()):
        if a.batch_id is not None and a.batch_id not in flagged:
            flagged[a.batch_id] = a.severity.value
        if isinstance(a, al.UnreturnedMaterial):
            kept[a.batch_id] = a.pieces
        if isinstance(a, al.RateCut) and a.batch_id is not None:
            cuts[a.batch_id] = (a.previous_rate, a.new_rate)
    return [
        BatchRow(
            id=b.id, date=b.on, item=b.item, pieces_in=b.pieces_in, returned=le.returned(b),
            rejected=le.rejected(b), pending=le.pending(b), rate=b.rate, earned=le.earned(b),
            bar=_bar(b), alert_severity=flagged.get(b.id), material_out=kept.get(b.id, 0),
            rate_cut=cuts.get(b.id), handed_back=le.handed_back(b),
        )
        for b in sorted(ledger.batch_inputs(), key=lambda b: (b.on, b.id), reverse=True)
    ]  # fmt: skip


def contractor_detail(
    session: Session, worker_id: int, contractor_id: int, t: Strings
) -> ContractorDetail | None:
    ledger = next((x for x in load_ledgers(session, worker_id) if x.id == contractor_id), None)
    if ledger is None:
        return None
    ledger = names.localized([ledger], t["_lang"])[0]
    payments = [
        PaymentRow(p.date, p.amount, p.deduction_amount, p.deduction_reason, p.deduction_agreed)
        for p in sorted(ledger.payments, key=lambda p: (p.date, p.id or 0), reverse=True)
    ]
    views = alert_views(ledger, t)
    first = top_alerts(views)  # one of each kind first; the page shows these two
    card, alerts = contractor_card(ledger, t), first + [a for a in views if a not in first]
    return ContractorDetail(
        card=card,
        summary=le.summarize(ledger.batch_inputs(), ledger.payment_inputs()),
        alerts=alerts,
        batches=_batch_rows(ledger),
        payments=payments,
        speech=" ".join([card.speech, *(a.speech for a in alerts if a.speech)]),
    )


def _activity(ledger: ContractorLedger, t: Strings) -> list[tuple[tuple, ActivityRow]]:
    """(sort key, row) pairs; on the same day, receive < return < reject < payment."""
    name, cid = ledger.contractor.name, ledger.id
    items = {b.id: b.item for b in ledger.batches}
    rows: list[tuple[tuple, ActivityRow]] = []
    for b in ledger.batches:
        text = t["event_received"].format(contractor=name, pieces=b.pieces_in, item=b.item)
        rows.append(((b.date, 0, b.id), ActivityRow(b.date, "received", text, cid)))
    for r in ledger.returns:
        text = t["event_returned"].format(contractor=name, pieces=r.pieces_returned)
        rows.append(((r.date, 1, r.id), ActivityRow(r.date, "returned", text, cid)))
    for h in ledger.handbacks:
        text = t["event_handed_back"].format(contractor=name, pieces=h.pieces)
        rows.append(((h.date, 1, h.id), ActivityRow(h.date, "handed_back", text, cid)))
    for r in ledger.rejections:
        text = t["event_rejected"].format(contractor=name, pieces=r.pieces, item=items[r.batch_id])
        sev = None if r.material_returned else al.Severity.DANGER.value
        rows.append(((r.date, 2, r.id), ActivityRow(r.date, "rejected", text, cid, sev)))
    for p in ledger.payments:
        text = t["event_payment"].format(contractor=name, amount=format_inr(p.amount))
        rows.append(((p.date, 3, p.id), ActivityRow(p.date, "payment", text, cid)))
    return rows


def top_alerts(alerts: list[AlertView], limit: int = 2) -> list[AlertView]:
    """The few alerts worth showing first: red before amber, and new kinds about new
    batches before repeats, so flags about one rejection never crowd out a rate cut."""
    ordered = sorted(alerts, key=lambda a: a.severity != al.Severity.DANGER.value)
    picked: list[AlertView] = []
    seen_kinds: set[str] = set()
    seen_batches: set[tuple[int, int]] = set()
    for a in ordered:
        batch = (a.contractor_id, a.batch_id) if a.batch_id is not None else None
        # Unreturned material and high rejection are one topic: rejections.
        topic = "rate" if a.kind == "RateCut" else "rejection"
        if topic not in seen_kinds and batch not in seen_batches:
            seen_kinds.add(topic)
            if batch:
                seen_batches.add(batch)
            picked.append(a)
    picked += [a for a in ordered if a not in picked]
    return sorted(picked[:limit], key=lambda a: a.severity != al.Severity.DANGER.value)


def all_activity(ledgers: list[ContractorLedger], t: Strings) -> list[ActivityRow]:
    """Every entry in her book, newest first (the Activity page; Home shows the top 3)."""
    activity = [pair for x in ledgers for pair in _activity(x, t)]
    activity.sort(key=lambda pair: pair[0], reverse=True)
    return [row for _, row in activity]


def all_alerts(ledgers: list[ContractorLedger], t: Strings) -> list[AlertView]:
    """Every alert, most urgent first (the Alerts page; Home shows the top 2)."""
    alerts = [a for x in ledgers for a in alert_views(x, t)]
    return top_alerts(alerts, limit=len(alerts))


HOME_RECENT = 3  # Home stays short; the rest is one tap away on the Activity page
HOME_PEOPLE = 3


def home_view(
    session: Session, worker_id: int, worker_name: str, t: Strings,
    ledgers: list[ContractorLedger] | None = None,
) -> HomeView:  # fmt: skip
    """`ledgers`: already loaded (and put in her script) by the caller, else loaded here."""
    if ledgers is None:
        ledgers = names.localized(load_ledgers(session, worker_id), t["_lang"])
    cards = sorted((contractor_card(x, t) for x in ledgers), key=lambda c: (-c.due, c.name))
    alerts = [a for x in ledgers for a in alert_views(x, t)]
    total_due = sum((c.due for c in cards if c.due > 0), Decimal("0"))
    return HomeView(
        worker_name=worker_name,
        total_due=total_due,
        contractors_with_due=sum(1 for c in cards if c.due > 0),
        alerts=top_alerts(alerts),
        recent=all_activity(ledgers, t)[:HOME_RECENT],
        speech=speech.total_due(total_due, speech_strings(t)),
        dues=sorted((c for c in cards if c.due > 0), key=lambda c: (-c.due, c.name)),
        alerts_total=len(alerts),
        contractors=cards[:HOME_PEOPLE],
        contractors_total=len(cards),
    )
