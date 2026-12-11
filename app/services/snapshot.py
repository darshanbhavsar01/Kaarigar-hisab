"""Frozen copy of the numbers she shares in a Digital Parchi link, plus its SHA-256.

The public page shows this snapshot, not the live ledger, so the contractor agrees to
exactly what she sent. Every number comes from app/ledger; values are stored as text
so the JSON (and its hash) is identical on every machine.
"""

import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.ledger import engine as le
from app.ledger.verify import Fingerprint, fingerprint
from app.services.ledger_view import ContractorLedger

Snapshot = dict[str, Any]


def build_snapshot(ledger: ContractorLedger, worker_name: str) -> Snapshot:
    batches = sorted(ledger.batch_inputs(), key=lambda b: (b.on, b.id))
    s = le.summarize(batches, ledger.payment_inputs())
    payments = sorted(ledger.payments, key=lambda p: (p.date, p.id or 0))
    # Only deductions she agreed to reduce what is due, so only those are shown as agreed.
    agreed_cut = {id(p): p.deduction_amount if p.deduction_agreed else Decimal(0) for p in payments}
    return {
        "worker": worker_name,
        "contractor": ledger.contractor.name,
        "batches": [_batch(b) for b in batches],
        "payments": [
            {
                "date": p.date.isoformat(), "amount": str(le.money(p.amount)),
                "deduction": str(le.money(agreed_cut[id(p)])),
            }
            for p in payments
        ],
        "totals": {
            "earned": str(s.earned), "paid": str(le.money(s.paid + s.agreed_deductions)),
            "due": str(s.due),
        },
    }  # fmt: skip


def _batch(b: le.BatchIn) -> dict[str, object]:
    row: dict[str, object] = {
        "id": b.id, "item": b.item, "date": b.on.isoformat(), "pieces_in": b.pieces_in,
        "returned": le.returned(b), "rejected": le.rejected(b), "pending": le.pending(b),
        "rate": str(le.money(b.rate)), "earned": str(le.earned(b)),
    }  # fmt: skip
    # Only when there are some, so links sent before hand-backs existed keep their shape.
    if le.handed_back(b):
        row["handed_back"] = le.handed_back(b)
    return row


def canonical_json(snapshot: Snapshot) -> str:
    return json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def snapshot_hash(snapshot: Snapshot) -> str:
    return hashlib.sha256(canonical_json(snapshot).encode()).hexdigest()


def agreed_fingerprints(snapshot: Snapshot) -> dict[int, Fingerprint]:
    return {
        int(b["id"]): fingerprint(
            b["item"], b["date"], b["pieces_in"], b["returned"], b["rejected"], b["rate"]
        )
        for b in snapshot["batches"]
    }


@dataclass(frozen=True)
class SnapBatch:
    item: str
    date: dt.date
    pieces_in: int
    returned: int
    rejected: int
    pending: int
    rate: Decimal
    earned: Decimal


@dataclass(frozen=True)
class SnapPayment:
    date: dt.date
    amount: Decimal
    deduction: Decimal


@dataclass(frozen=True)
class SnapView:
    """The snapshot as typed values for the public page."""

    worker: str
    contractor: str
    batches: list[SnapBatch]
    payments: list[SnapPayment]
    earned: Decimal
    paid: Decimal
    due: Decimal


def snapshot_view(snapshot: Snapshot) -> SnapView:
    day = dt.date.fromisoformat
    batches = [
        SnapBatch(
            b["item"],
            day(b["date"]),
            b["pieces_in"],
            b["returned"],
            b["rejected"],
            b["pending"],
            Decimal(b["rate"]),
            Decimal(b["earned"]),
        )
        for b in snapshot["batches"]
    ]
    payments = [
        SnapPayment(day(p["date"]), Decimal(p["amount"]), Decimal(p["deduction"]))
        for p in snapshot["payments"]
    ]
    totals = snapshot["totals"]
    return SnapView(
        snapshot["worker"], snapshot["contractor"], batches, payments,
        Decimal(totals["earned"]), Decimal(totals["paid"]), Decimal(totals["due"]),
    )  # fmt: skip
