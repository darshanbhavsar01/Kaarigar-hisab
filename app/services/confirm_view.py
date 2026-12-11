"""Builds the confirm sheet: big numbers, matched batch, and any alert it would trigger."""

import dataclasses
import datetime as dt

from app import clock
from app.i18n import Strings, format_date, speech_strings
from app.i18n.numbers import format_inr, format_percent, format_qty
from app.ledger import alerts as al
from app.ledger import engine as le
from app.schemas import AlertView, ConfirmCard, ConfirmRow, ConfirmView
from app.services import names, speech
from app.services.compose import PendingEvent
from app.services.duplicates import is_repeat
from app.services.karkhana_view import estimate
from app.services.ledger_view import ContractorLedger, alert_text, batch_labels
from app.services.stack import Step, depends_on, simulate

HER_KINDS = {"material_received", "work_returned", "rejected", "payment"}

TITLES = {
    "material_received": ("title_received", "package"),
    "work_returned": ("title_returned", "package-check"),
    "rejected": ("title_rejected", "package-x"),
    "payment": ("title_payment", "banknote"),
    "order_created": ("title_order", "file-text"),
    "order_cost": ("title_cost", "wallet"),
    "material_issued": ("title_material_issued", "package"),
    "material_back": ("title_material_back", "package-check"),
    "work_handed_back": ("title_handed_back", "package"),
}
# His book: the same events seen from the karkhana's side.
KARKHANA_TITLES = {
    ("material_received", "karigar"): ("title_given", "package"),
    ("work_returned", "karigar"): ("title_returned_by", "package-check"),
    ("rejected", "karigar"): ("title_rejected_by_him", "package-x"),
    ("work_handed_back", "karigar"): ("title_handed_back_by", "package"),
    ("payment", "karigar"): ("title_paid_out", "banknote"),
    ("payment", "buyer"): ("title_paid_in", "banknote"),
}


def _side(p: PendingEvent, ledger: ContractorLedger | None) -> str:
    """contractor (her book), karigar or buyer: whose row this event is on."""
    return ledger.kind if ledger is not None else p.new_kind


def build_confirm(
    steps: list[Step], t: Strings, lang: str, token: str, text: str,
    today: dt.date | None = None, note: str | None = None,
    final: list[ContractorLedger] | None = None, warning: tuple[str, str] | None = None,
) -> ConfirmView:  # fmt: skip
    """One sheet for every action of the sentence; one read-back that ends with one
    question ("Sahi hai?" / "Sab sahi hai?"). `warning`: (shown, spoken) text about a
    problem she must hear first, e.g. a number she said that went into no entry."""
    today = today or clock.today()
    cards, shown, ts = [], [], speech_strings(t)
    spoken: list[str] = [warning[1]] if warning else []  # the sheet shows it in its own box
    for step in steps:
        card = _card(step, t, lang, today, len(steps), final or step.ledgers)
        cards.append(card)
        spoken.append(speech.confirm(step.pending, card.contractor, ts, ask=False))
        shown.append(speech.confirm(step.pending, card.contractor, t, ask=False))
    last = "say_all_correct" if len(steps) > 1 else "say_is_correct"
    return ConfirmView(token=token, cards=cards, edit_text=text,
                       speech=" ".join([*spoken, ts[last]]), note=note,
                       readback=" ".join([*shown, t[last]]),
                       warning=warning[0] if warning else None)  # fmt: skip


def _card(
    step: Step, t: Strings, lang: str, today: dt.date, total: int,
    final: list[ContractorLedger],
) -> ConfirmCard:  # fmt: skip
    pending, ledgers = step.pending, step.ledgers
    ledger = next((x for x in ledgers if x.id == pending.contractor_id), None)
    title_key, icon = KARKHANA_TITLES.get((pending.kind, _side(pending, ledger)),
                                          TITLES[pending.kind])  # fmt: skip
    name = (
        names.contractor_name(ledger.contractor, lang) if ledger else (pending.new_contractor or "")
    )
    when, base = pending.date, depends_on(pending)
    preview = _preview(step, t, today)
    return ConfirmCard(
        slot=pending.slot,
        step=t["ask_step"].format(i=pending.slot + 1, n=total) if total > 1 else "",
        title=t[title_key],
        icon=icon,
        rows=_rows(pending, t, lang, _side(pending, ledger)) + _estimate(pending, t, final),
        contractor=name,
        # A contractor first named earlier in this same sentence is still new.
        contractor_new=ledger is None or ledger.id < 0,
        batch_line=_batch_line(pending, ledger, t, lang),
        alerts=_alerts(pending, ledger, t),
        deduction_question=pending.deduction > 0,
        repeat=is_repeat(pending, ledgers, today),
        date_label=format_date(when, lang) if when and when != today else None,
        depends_note=t["depends_note"].format(base=base + 1) if base is not None else None,
        kind=pending.kind,
        contractor_id=ledger.id if ledger else 0,
        preview_label=preview[0] if preview else None,
        preview_before=preview[1] if preview else "",
        preview_after=preview[2] if preview else "",
    )


def _preview(step: Step, t: Strings, today: dt.date) -> tuple[str, str, str] | None:
    """(label, before, after) for her book: what saving this action would change, read
    from the ledger before it and from the ledger with it applied in memory."""
    p = step.pending
    before = next((x for x in step.ledgers if x.id == p.contractor_id), None)
    if p.kind not in HER_KINDS or before is None or before.kind != "contractor":
        return None
    after = next(x for x in simulate(step.ledgers, p, today) if x.id == before.id)
    if p.kind == "payment":
        due = [le.summarize(x.batch_inputs(), x.payment_inputs()).due for x in (before, after)]
        return t["preview_due"], format_inr(due[0]), format_inr(due[1])
    if p.kind == "material_received":
        home = [le.summarize(x.batch_inputs(), []).pending for x in (before, after)]
    else:
        home = [
            le.pending(b) for x in (before, after) for b in x.batch_inputs() if b.id == p.batch_id
        ]
    return t["preview_pending"], str(home[0]), str(home[1])


def _order_rows(p: PendingEvent, t: Strings, lang: str) -> list[ConfirmRow]:
    if p.kind == "order_cost":
        return [ConfirmRow(format_inr(p.amount or le.ZERO), t["label_cost"], note=p.description,
                           tone="warning")]  # fmt: skip
    assert p.due is not None
    return [
        ConfirmRow(str(p.pieces), t["unit_pieces"], note=p.item),
        ConfirmRow(format_inr(p.rate or le.ZERO, always_paise=True), t["per_piece_sell"]),
        ConfirmRow(format_date(p.due, lang), t["label_due_date"]),
    ]


def _estimate(p: PendingEvent, t: Strings, final: list[ContractorLedger]) -> list[ConfirmRow]:
    """For a new order: the margin it would have with the work given out in the same
    sentence, computed by app/ledger/orders.py and labelled as an estimate."""
    if p.kind != "order_created":
        return []
    margin = estimate(-(p.slot + 1), final)
    if margin is None:
        return []
    ratio = format_percent(margin.ratio) if margin.ratio is not None else "-"
    note = t["estimate_note"].format(revenue=format_inr(margin.revenue),
                                     labour=format_inr(margin.labour), ratio=ratio)  # fmt: skip
    tone = "success" if margin.profit >= 0 else "danger"
    return [ConfirmRow(format_inr(margin.profit), t["label_estimate"], note=note, tone=tone)]


def _rows(
    p: PendingEvent, t: Strings, lang: str = "en", side: str = "contractor"
) -> list[ConfirmRow]:
    if p.kind in {"order_created", "order_cost"}:
        return _order_rows(p, t, lang)
    if p.kind in {"material_issued", "material_back"}:
        quantity = f"{format_qty(p.quantity or le.ZERO)} {p.unit}".strip()
        label = "label_material_out" if p.kind == "material_issued" else "label_material_in"
        return [ConfirmRow(quantity, t[label], note=p.material)]
    mine = side == "contractor"  # her book: labels read as one phrase ("60 pieces back")
    if p.kind == "material_received":
        rate = format_inr(p.rate or le.ZERO, always_paise=True)
        item = names.item_name(p.item or "", lang) if mine else p.item
        return [
            ConfirmRow(
                str(p.pieces), t["key_pieces_received" if mine else "unit_pieces"], note=item
            ),
            ConfirmRow(rate, t["per_piece"], badge=t["suggested"] if p.rate_suggested else None),
        ]
    if p.kind == "payment":
        label = {"karigar": "label_paid_out", "buyer": "label_paid_in"}.get(side, "label_paid")
        rows = [ConfirmRow(format_inr(p.amount or le.ZERO), t[label])]
        if p.deduction:
            rows.append(
                ConfirmRow(
                    format_inr(p.deduction),
                    t["label_deducted"],
                    note=p.deduction_reason,
                    tone="warning",
                )
            )
        return rows
    if p.kind == "work_handed_back":
        return [ConfirmRow(str(p.pieces), t["label_handed_back"], note=t["handed_back_note"])]
    rows = []
    if p.said_total:
        rows.append(ConfirmRow(str(p.said_total), t["label_given_total"]))
    if p.pieces:
        label = t["key_pieces_returned" if mine else "label_returned"]
        rows.append(ConfirmRow(str(p.pieces), label, tone="success"))
    if p.rejected_pieces:
        material = t["material_back"] if p.material_returned else t["material_kept"]
        rows.append(
            ConfirmRow(
                str(p.rejected_pieces),
                t["key_pieces_rejected" if mine else "label_rejected"],
                note=material,
                tone="success" if p.material_returned else "danger",
            )
        )
    return rows


def _batch_line(
    p: PendingEvent, ledger: ContractorLedger | None, t: Strings, lang: str
) -> str | None:
    batch = _batch(p, ledger)
    if batch is None:
        return None
    return t["batch_line"].format(
        item=names.item_name(batch.item, lang), date=format_date(batch.on, lang),
        pending=le.pending(batch),
    )  # fmt: skip


def _batch(p: PendingEvent, ledger: ContractorLedger | None) -> le.BatchIn | None:
    if ledger is None or p.batch_id is None:
        return None
    return next((b for b in ledger.batch_inputs() if b.id == p.batch_id), None)


def _alerts(p: PendingEvent, ledger: ContractorLedger | None, t: Strings) -> list[AlertView]:
    if ledger is None:
        return []
    found: list[al.Alert] = []
    if p.kind == "material_received" and p.rate is not None and p.item:
        cut = al.rate_cut_for_new(ledger.batch_inputs(), ledger.id, p.item, p.rate)
        found += [cut] if cut else []
    batch = _batch(p, ledger)
    if batch is not None and p.rejected_pieces:
        after = _batch_after(batch, p)
        found += [a for a in al.rejection_alerts(ledger.id, [after]) if a.batch_id is not None]
    items, spoken = batch_labels(ledger, t), batch_labels(ledger, speech_strings(t))
    return [
        AlertView(
            a.severity.value,
            alert_text(a, t, items),
            ledger.id,
            ledger.contractor.name,
            a.batch_id,
            speech=alert_text(a, speech_strings(t), spoken),
            kind=type(a).__name__,
        )
        for a in found
    ]


def _batch_after(batch: le.BatchIn, p: PendingEvent) -> le.BatchIn:
    """The batch as it would look after this event, so the sheet can warn before saving."""
    today = clock.today()
    returns = batch.returns + ((le.ReturnIn(p.pieces, today),) if p.pieces else ())
    rejection = le.RejectionIn(p.rejected_pieces, bool(p.material_returned), today)
    return dataclasses.replace(batch, returns=returns, rejections=(*batch.rejections, rejection))
