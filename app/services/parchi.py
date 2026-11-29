"""Compares a read parchi with her own ledger, line by line, in plain Python.

Nothing is saved: the audit only shows where the contractor's paper and her record agree
or differ, so she can ask about it (or share it with her organiser).
"""

from dataclasses import dataclass
from decimal import Decimal

from app.ai.vision import ParchiData, ParchiLine
from app.i18n import Strings
from app.i18n.numbers import format_inr
from app.ledger import engine as le
from app.services.compose import fuzzy_contractors, snap_item, to_money
from app.services.ledger_view import ContractorLedger


@dataclass(frozen=True)
class AuditRow:
    item: str
    on_parchi: str  # "200 x ₹2.50"
    in_record: str  # "200 x ₹3.00" or "-"
    status: str  # match | differs | missing
    note: str


@dataclass(frozen=True)
class ParchiAudit:
    readable: bool
    contractor: str | None
    rows: list[AuditRow]
    parchi_total: str | None
    record_earned: str | None
    record_due: str | None
    differences: int


def _describe(pieces: int | None, rate: Decimal | None) -> str:
    left = str(pieces) if pieces is not None else "?"
    return f"{left} x {format_inr(rate, always_paise=True)}" if rate is not None else left


def _closest_batch(line: ParchiLine, batches: list[le.BatchIn], item: str) -> le.BatchIn | None:
    """Same item; prefer a batch whose pieces (given or returned) equal the parchi's."""
    same = [b for b in batches if le.normalize_item(b.item) == le.normalize_item(item)]
    for b in same:
        if line.pieces in (b.pieces_in, le.returned(b)):
            return b
    return max(same, key=lambda b: (b.on, b.id), default=None)


def _row(line: ParchiLine, ledger: ContractorLedger | None, t: Strings) -> AuditRow:
    known = [b.item for b in ledger.batches] if ledger else []
    item = snap_item(line.item, known) if line.item else "?"
    rate = to_money(line.rate_per_piece) if line.rate_per_piece is not None else None
    shown = _describe(line.pieces, rate)
    batch = _closest_batch(line, ledger.batch_inputs(), item) if ledger else None
    if batch is None:
        return AuditRow(item, shown, "-", "missing", t["parchi_not_in_record"])
    record = _describe(line.pieces if line.pieces in (batch.pieces_in, le.returned(batch))
                       else batch.pieces_in, batch.rate)  # fmt: skip
    notes = []
    if rate is not None and rate != batch.rate:
        parchi_rate = format_inr(rate, always_paise=True)
        record_rate = format_inr(batch.rate, always_paise=True)
        notes.append(t["parchi_rate_differs"].format(parchi=parchi_rate, record=record_rate))
    if line.pieces is not None and line.pieces not in (batch.pieces_in, le.returned(batch)):
        notes.append(t["parchi_pieces_differ"].format(
            parchi=line.pieces, given=batch.pieces_in, returned=le.returned(batch)
        ))  # fmt: skip
    status = "differs" if notes else "match"
    return AuditRow(item, shown, record, status, " ".join(notes) or t["parchi_matches"])


def audit(
    data: ParchiData, ledgers: list[ContractorLedger], t: Strings, contractor_id: int | None
) -> ParchiAudit:
    if not data.readable:
        return ParchiAudit(False, None, [], None, None, None, 0)
    ledger = next((x for x in ledgers if x.id == contractor_id), None)
    if ledger is None and data.contractor_name:
        found = fuzzy_contractors(data.contractor_name, ledgers)
        ledger = found[0] if len(found) == 1 else None
    rows = [_row(line, ledger, t) for line in data.lines]
    summary = le.summarize(ledger.batch_inputs(), ledger.payment_inputs()) if ledger else None
    return ParchiAudit(
        readable=True,
        contractor=ledger.contractor.name if ledger else data.contractor_name,
        rows=rows,
        parchi_total=format_inr(to_money(data.total_amount)) if data.total_amount else None,
        record_earned=format_inr(summary.earned) if summary else None,
        record_due=format_inr(summary.due) if summary else None,
        differences=sum(r.status != "match" for r in rows),
    )
