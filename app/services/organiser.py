"""Anonymised cluster view for an organiser (e.g. a SEWA-style union worker).

Only workers who switched on "share with organiser" are counted, no worker is ever
named, and any group with fewer than K_MIN workers is hidden so one person's numbers
cannot be picked out.
"""

import statistics
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from sqlmodel import Session, select

from app.ledger import alerts as al
from app.ledger import engine as le
from app.models import Worker
from app.services.ledger_view import ContractorLedger, load_ledgers

K_MIN = 3


@dataclass(frozen=True)
class ItemRow:
    item: str
    workers: int
    rate_min: Decimal
    rate_median: Decimal
    rate_max: Decimal
    rejection: Decimal | None


@dataclass(frozen=True)
class ContractorRow:
    name: str
    workers: int
    rate_cut_workers: int
    unreturned_workers: int
    rejection: Decimal | None


@dataclass(frozen=True)
class OrganiserView:
    workers_sharing: int
    items: list[ItemRow]
    contractors: list[ContractorRow]
    hidden_groups: int


def _sharing_ledgers(session: Session) -> list[list[ContractorLedger]]:
    workers = session.exec(select(Worker).where(Worker.share_with_organiser)).all()
    return [load_ledgers(session, w.id) for w in workers if w.id is not None]


def _rate(values: list[Decimal]) -> tuple[Decimal, Decimal, Decimal]:
    return min(values), le.money(Decimal(statistics.median(values))), max(values)


def _items(per_worker: list[list[ContractorLedger]]) -> tuple[list[ItemRow], int]:
    rates: dict[str, list[Decimal]] = defaultdict(list)
    counts: dict[str, list[tuple[int, int]]] = defaultdict(list)
    names: dict[str, str] = {}
    for ledgers in per_worker:
        batches = [b for x in ledgers for b in x.batch_inputs()]
        for key in {le.normalize_item(b.item) for b in batches}:
            mine = sorted((b for b in batches if le.normalize_item(b.item) == key),
                          key=lambda b: (b.on, b.id))  # fmt: skip
            names.setdefault(key, mine[-1].item)
            rates[key].append(mine[-1].rate)  # her latest rate for this item
            counts[key].append((sum(le.returned(b) for b in mine),
                                sum(le.rejected(b) for b in mine)))  # fmt: skip
    rows = [
        ItemRow(names[k], len(v), *_rate(v),
                le.rejection_rate(sum(r for r, _ in counts[k]), sum(j for _, j in counts[k])))
        for k, v in rates.items() if len(v) >= K_MIN
    ]  # fmt: skip
    return sorted(rows, key=lambda r: r.item), sum(len(v) < K_MIN for v in rates.values())


def _contractors(per_worker: list[list[ContractorLedger]]) -> tuple[list[ContractorRow], int]:
    seen: dict[str, list[tuple[bool, bool, int, int]]] = defaultdict(list)
    names: dict[str, str] = {}
    for ledgers in per_worker:
        for x in ledgers:
            key = x.contractor.name.casefold()
            names.setdefault(key, x.contractor.name)
            batches = x.batch_inputs()
            flags = al.rejection_alerts(x.id, batches)
            seen[key].append((
                bool(al.rate_cuts(batches)),
                any(isinstance(a, al.UnreturnedMaterial) for a in flags),
                sum(le.returned(b) for b in batches), sum(le.rejected(b) for b in batches),
            ))  # fmt: skip
    rows = [
        ContractorRow(names[k], len(v), sum(c for c, *_ in v), sum(u for _, u, *_ in v),
                      le.rejection_rate(sum(r for *_, r, _ in v), sum(j for *_, j in v)))
        for k, v in seen.items() if len(v) >= K_MIN
    ]  # fmt: skip
    return sorted(rows, key=lambda r: -r.workers), sum(len(v) < K_MIN for v in seen.values())


def organiser_view(session: Session) -> OrganiserView:
    per_worker = _sharing_ledgers(session)
    items, hidden_items = _items(per_worker)
    contractors, hidden_contractors = _contractors(per_worker)
    return OrganiserView(len(per_worker), items, contractors, hidden_items + hidden_contractors)
