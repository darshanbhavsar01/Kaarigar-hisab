"""View models for karkhana mode (a workshop owner's book): Home, orders, buyers.

Karigar rows are the same ledgers as her contractors (app/services/ledger_view.py);
order numbers come only from app/ledger/orders.py.
"""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from app.i18n import Strings, format_date, speech_strings
from app.i18n.numbers import format_inr, format_qty
from app.ledger import engine as le
from app.ledger import materials as lm
from app.ledger import orders as lo
from app.schemas import ActivityRow
from app.services import speech
from app.services.ledger_view import HOME_RECENT, ContractorLedger


@dataclass
class OrderLinks:
    """Everything tied to each order id, gathered from karigar and buyer ledgers."""

    batches: dict[int, list[le.BatchIn]] = field(default_factory=lambda: defaultdict(list))
    karigar_of: dict[int, str] = field(default_factory=dict)  # batch id -> karigar name
    costs: dict[int, list[lo.CostIn]] = field(default_factory=lambda: defaultdict(list))
    received: dict[int, list[Decimal]] = field(default_factory=lambda: defaultdict(list))


def links(ledgers: list[ContractorLedger]) -> OrderLinks:
    found = OrderLinks()
    for x in ledgers:
        for row, batch in zip(x.batches, x.batch_inputs(), strict=True):
            if row.order_id is not None:
                found.batches[row.order_id].append(batch)
                found.karigar_of[batch.id] = x.contractor.name
        for c in x.costs:
            found.costs[c.order_id].append(lo.CostIn(c.order_id, c.amount))
        for p in x.payments:
            if p.order_id is not None:
                found.received[p.order_id].append(p.amount)
    return found


@dataclass(frozen=True)
class OrderSummary:
    id: int
    buyer_id: int
    buyer: str
    item: str
    quantity: int
    sell_rate: Decimal
    due: dt.date
    progress: lo.Progress
    margin: lo.Margin
    risk: str
    received: Decimal
    balance: Decimal  # below zero when the buyer paid more than the order value
    bar: tuple[int, int, int]  # percent ready / with karigars / not given out

    @property
    def to_collect(self) -> Decimal:
        return max(self.balance, le.ZERO)


def _bar(order: lo.OrderIn, p: lo.Progress) -> tuple[int, int, int]:
    ready = min(round(100 * p.ready / order.quantity), 100)
    out = min(round(100 * p.with_karigars / order.quantity), 100 - ready)
    return ready, out, 100 - ready - out


def summarize_order(
    order: lo.OrderIn, buyer: str, found: OrderLinks, today: dt.date
) -> OrderSummary:
    batches = found.batches.get(order.id, [])
    prog = lo.progress(order, batches)
    received = found.received.get(order.id, [])
    return OrderSummary(
        id=order.id, buyer_id=order.buyer_id, buyer=buyer, item=order.item,
        quantity=order.quantity, sell_rate=order.sell_rate, due=order.due, progress=prog,
        margin=lo.order_margin(order, batches, found.costs.get(order.id, [])),
        risk=lo.delivery_risk(order, batches, today).value,
        received=le.money(sum(received, le.ZERO)), balance=lo.order_balance(order, received),
        bar=_bar(order, prog),
    )  # fmt: skip


RISK_ORDER = {"late": 0, "at_risk": 1, "on_track": 2}


def all_orders(ledgers: list[ContractorLedger], today: dt.date) -> list[OrderSummary]:
    """Open orders, the ones in trouble first, then by due date."""
    found = links(ledgers)
    rows = [
        summarize_order(o, x.contractor.name, found, today)
        for x in ledgers
        if x.kind == "buyer"
        for o in x.order_inputs()
        if not o.closed
    ]
    return sorted(rows, key=lambda o: (RISK_ORDER[o.risk], o.due, o.id))


def estimate(order_id: int, ledgers: list[ContractorLedger]) -> lo.Margin | None:
    """Margin for one order (a placeholder id works too), for the confirm sheet's
    "andaaza" row."""
    found = links(ledgers)
    for x in ledgers:
        for o in x.order_inputs():
            if o.id == order_id:
                return lo.order_margin(o, found.batches.get(o.id, []), found.costs.get(o.id, []))
    return None


@dataclass(frozen=True)
class KarkhanaHome:
    name: str
    lena: Decimal
    dena: Decimal
    at_risk: list[OrderSummary]
    recent: list[ActivityRow]
    speech: str = ""
    materials: list["MaterialRow"] = field(default_factory=list)
    # What Home shows: at most two, one of each kind first, so a late order never hides
    # material still out (or the other way round). The Alerts page lists all.
    top_orders: list[OrderSummary] = field(default_factory=list)
    top_materials: list["MaterialRow"] = field(default_factory=list)

    @property
    def attention_total(self) -> int:
        return len(self.at_risk) + len(self.materials)


def buyer_dues(ledgers: list[ContractorLedger]) -> dict[int, Decimal]:
    return {
        x.id: lo.buyer_due(x.order_inputs(), [p.amount for p in x.payments])
        for x in ledgers
        if x.kind == "buyer"
    }


def karigar_dues(ledgers: list[ContractorLedger]) -> dict[int, Decimal]:
    return {
        x.id: le.summarize(x.batch_inputs(), x.payment_inputs()).due
        for x in ledgers
        if x.kind == "karigar"
    }


def karkhana_home(
    ledgers: list[ContractorLedger], name: str, t: Strings, today: dt.date
) -> KarkhanaHome:
    lena = lo.receivables(buyer_dues(ledgers).values())
    dena = lo.payables(karigar_dues(ledgers).values())
    risky = [o for o in all_orders(ledgers, today) if o.risk != "on_track"]
    ts = speech_strings(t)
    said = ts["say_lena_dena"].format(lena=speech.money(lena, ts), dena=speech.money(dena, ts))
    materials = unreturned_materials(ledgers, t)
    orders_n, materials_n = _home_mix(len(risky), len(materials))
    return KarkhanaHome(name, lena, dena, risky, recent_activity(ledgers, t)[:HOME_RECENT],
                        said, materials, risky[:orders_n], materials[:materials_n])  # fmt: skip


HOME_ATTENTION = 2


def _home_mix(orders: int, materials: int) -> tuple[int, int]:
    """How many orders and material rows Home shows: one of each first, then fill."""
    take_o, take_m = min(orders, 1), min(materials, 1)
    room = HOME_ATTENTION - take_o - take_m
    extra_o = min(orders - take_o, room)
    return take_o + extra_o, take_m + min(materials - take_m, room - extra_o)


def recent_activity(ledgers: list[ContractorLedger], t: Strings) -> list[ActivityRow]:
    rows: list[tuple[tuple, ActivityRow]] = []
    for x in ledgers:
        rows += _buyer_rows(x, t) if x.kind == "buyer" else _karigar_rows(x, t)
    rows.sort(key=lambda pair: pair[0], reverse=True)
    return [row for _, row in rows]


def _karigar_rows(x: ContractorLedger, t: Strings) -> list[tuple[tuple, ActivityRow]]:
    name, cid, rows = x.contractor.name, x.id, []
    for b in x.batches:
        text = t["event_given"].format(karigar=name, pieces=b.pieces_in, item=b.item)
        rows.append(((b.date, 0, b.id), ActivityRow(b.date, "received", text, cid)))
    for r in x.returns:
        text = t["event_returned_by"].format(karigar=name, pieces=r.pieces_returned)
        rows.append(((r.date, 1, r.id), ActivityRow(r.date, "returned", text, cid)))
    for h in x.handbacks:
        text = t["event_handed_back_by"].format(karigar=name, pieces=h.pieces)
        rows.append(((h.date, 1, h.id), ActivityRow(h.date, "handed_back", text, cid)))
    for r in x.rejections:
        text = t["event_rejected_from"].format(karigar=name, pieces=r.pieces)
        rows.append(((r.date, 2, r.id), ActivityRow(r.date, "rejected", text, cid)))
    for p in x.payments:
        text = t["event_paid_to"].format(karigar=name, amount=format_inr(p.amount))
        rows.append(((p.date, 3, p.id), ActivityRow(p.date, "payment", text, cid)))
    return rows


def _buyer_rows(x: ContractorLedger, t: Strings) -> list[tuple[tuple, ActivityRow]]:
    name, cid, rows = x.contractor.name, x.id, []
    for o in x.orders:
        text = t["event_order"].format(buyer=name, quantity=o.quantity, item=o.item)
        rows.append(((o.created_at, 0, o.id), ActivityRow(o.created_at, "order", text, cid)))
    for p in x.payments:
        text = t["event_paid_by"].format(buyer=name, amount=format_inr(p.amount))
        rows.append(((p.date, 3, p.id), ActivityRow(p.date, "payment", text, cid)))
    return rows


@dataclass(frozen=True)
class OrderBatchRow:
    karigar: str
    karigar_id: int
    date: dt.date
    pieces_in: int
    returned: int
    rejected: int
    pending: int
    rate: Decimal


@dataclass(frozen=True)
class OrderDetail:
    order: OrderSummary
    batches: list[OrderBatchRow]
    payments: list[tuple[dt.date, Decimal]]
    costs: list[tuple[dt.date, str, Decimal]]
    speech: str = ""


def order_detail(
    ledgers: list[ContractorLedger], order_id: int, t: Strings, today: dt.date
) -> OrderDetail | None:
    summary = next((o for o in all_orders_any(ledgers, today) if o.id == order_id), None)
    if summary is None:
        return None
    rows = [
        OrderBatchRow(
            x.contractor.name,
            x.id,
            b.date,
            b.pieces_in,
            le.returned(bi),
            le.rejected(bi),
            le.pending(bi),
            b.rate_per_piece,
        )
        for x in ledgers
        for b, bi in zip(x.batches, x.batch_inputs(), strict=True)
        if b.order_id == order_id
    ]
    buyer = next(x for x in ledgers if x.id == summary.buyer_id)
    payments = [(p.date, p.amount) for p in buyer.payments if p.order_id == order_id]
    costs = [(c.date, c.description, c.amount) for c in buyer.costs if c.order_id == order_id]
    ts = speech_strings(t)
    said = ts["say_order"].format(
        buyer=summary.buyer, ready=summary.progress.ready, quantity=summary.quantity,
        profit=speech.money(max(summary.margin.profit, le.ZERO), ts),
    )  # fmt: skip
    return OrderDetail(summary, rows, payments, costs, said)


def all_orders_any(ledgers: list[ContractorLedger], today: dt.date) -> list[OrderSummary]:
    """Every order, closed ones included (for the detail page)."""
    found = links(ledgers)
    return [
        summarize_order(o, x.contractor.name, found, today)
        for x in ledgers
        if x.kind == "buyer"
        for o in x.order_inputs()
    ]


@dataclass(frozen=True)
class BuyerCard:
    id: int
    name: str
    open_orders: int
    due: Decimal


def buyer_cards(ledgers: list[ContractorLedger], query: str = "") -> list[BuyerCard]:
    dues, wanted = buyer_dues(ledgers), query.strip().casefold()
    cards = [
        BuyerCard(
            x.id, x.contractor.name, sum(1 for o in x.orders if o.closed_at is None), dues[x.id]
        )
        for x in ledgers
        if x.kind == "buyer" and wanted in x.contractor.name.casefold()
    ]
    return sorted(cards, key=lambda c: (-c.due, c.name))


@dataclass(frozen=True)
class MaterialRow:
    """Material given with one batch: how much went out, came back, is still out."""

    id: int
    karigar: str
    karigar_id: int
    material: str
    given: str  # "20 meter"
    back: str
    left: str
    batch: str  # "Aari embroidery · 24 Nov"
    flagged: bool  # the batch is finished but some material is still out (amber)
    settled: bool
    still_out: bool  # some is neither back nor marked as used
    alert: str = ""


def _qty(amount: Decimal, unit: str) -> str:
    return f"{format_qty(amount)} {unit}".strip()


def material_rows(x: ContractorLedger, t: Strings) -> list[MaterialRow]:
    batches = {b.id: b for b in x.batch_inputs()}
    flagged = {m.id for m in lm.unreturned(x.material_inputs(), batches)}
    rows = []
    for m in x.material_inputs():
        b = batches[m.batch_id]
        left = _qty(lm.outstanding(m), m.unit)
        when = format_date(b.on, t["_lang"])
        alert = t["material_alert"].format(karigar=x.contractor.name, left=left,
                                           material=m.material, item=b.item, date=when)  # fmt: skip
        rows.append(MaterialRow(
            m.id, x.contractor.name, x.id, m.material, _qty(m.quantity, m.unit),
            _qty(m.returned, m.unit), left, f"{b.item} · {when}", m.id in flagged, m.settled,
            lm.outstanding(m) > 0, alert,
        ))  # fmt: skip
    return rows


def unreturned_materials(ledgers: list[ContractorLedger], t: Strings) -> list[MaterialRow]:
    """Every karigar's flagged material, for his Home and the morning brief."""
    return [r for x in ledgers if x.kind == "karigar" for r in material_rows(x, t) if r.flagged]
