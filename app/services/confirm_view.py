"""Builds the confirm sheet: big numbers, matched batch, and any alert it would trigger."""

import dataclasses
import datetime as dt

from app.i18n import Strings, format_date, speech_strings
from app.i18n.numbers import format_inr
from app.ledger import alerts as al
from app.ledger import engine as le
from app.schemas import AlertView, ConfirmCard, ConfirmRow, ConfirmView
from app.services import speech
from app.services.compose import PendingEvent
from app.services.ledger_view import ContractorLedger, alert_text, batch_labels
from app.services.stack import Step, depends_on

TITLES = {
    "material_received": ("title_received", "package"),
    "work_returned": ("title_returned", "package-check"),
    "rejected": ("title_rejected", "package-x"),
    "payment": ("title_payment", "banknote"),
}


def build_confirm(
    steps: list[Step], t: Strings, lang: str, token: str, text: str,
    today: dt.date | None = None, note: str | None = None,
) -> ConfirmView:  # fmt: skip
    """One sheet for every action of the sentence; one read-back that ends with one
    question ("Sahi hai?" / "Sab sahi hai?")."""
    today = today or dt.date.today()
    cards, spoken, ts = [], [], speech_strings(t)
    for step in steps:
        card = _card(step, t, lang, today, len(steps))
        cards.append(card)
        spoken.append(speech.confirm(step.pending, card.contractor, ts, ask=False))
    spoken.append(ts["say_all_correct"] if len(steps) > 1 else ts["say_is_correct"])
    return ConfirmView(token=token, cards=cards, edit_text=text, speech=" ".join(spoken),
                       note=note)  # fmt: skip


def _card(step: Step, t: Strings, lang: str, today: dt.date, total: int) -> ConfirmCard:
    pending, ledgers = step.pending, step.ledgers
    ledger = next((x for x in ledgers if x.id == pending.contractor_id), None)
    title_key, icon = TITLES[pending.kind]
    name = ledger.contractor.name if ledger else (pending.new_contractor or "")
    when, base = pending.date, depends_on(pending)
    return ConfirmCard(
        slot=pending.slot,
        step=t["ask_step"].format(i=pending.slot + 1, n=total) if total > 1 else "",
        title=t[title_key],
        icon=icon,
        rows=_rows(pending, t),
        contractor=name,
        # A contractor first named earlier in this same sentence is still new.
        contractor_new=ledger is None or ledger.id < 0,
        batch_line=_batch_line(pending, ledger, t, lang),
        alerts=_alerts(pending, ledger, t),
        deduction_question=pending.deduction > 0,
        date_label=format_date(when, lang) if when and when != today else None,
        depends_note=t["depends_note"].format(base=base + 1) if base is not None else None,
    )


def _rows(p: PendingEvent, t: Strings) -> list[ConfirmRow]:
    if p.kind == "material_received":
        rate = format_inr(p.rate or le.ZERO, always_paise=True)
        return [
            ConfirmRow(str(p.pieces), t["unit_pieces"], note=p.item),
            ConfirmRow(rate, t["per_piece"], badge=t["suggested"] if p.rate_suggested else None),
        ]
    if p.kind == "payment":
        rows = [ConfirmRow(format_inr(p.amount or le.ZERO), t["label_paid"])]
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
    rows = []
    if p.pieces:
        rows.append(ConfirmRow(str(p.pieces), t["label_returned"], tone="success"))
    if p.rejected_pieces:
        material = t["material_back"] if p.material_returned else t["material_kept"]
        rows.append(
            ConfirmRow(
                str(p.rejected_pieces),
                t["label_rejected"],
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
        item=batch.item, date=format_date(batch.on, lang), pending=le.pending(batch)
    )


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
    today = dt.date.today()
    returns = batch.returns + ((le.ReturnIn(p.pieces, today),) if p.pieces else ())
    rejection = le.RejectionIn(p.rejected_pieces, bool(p.material_returned), today)
    return dataclasses.replace(batch, returns=returns, rejections=(*batch.rejections, rejection))
