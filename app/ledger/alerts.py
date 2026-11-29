"""Insights computed from the ledger: rate cuts, unreturned rejections, fair-wage check.

Each alert is a small dataclass carrying the numbers the UI and read-back need; the
wording lives in app/i18n so the same alert can be shown or spoken in any language.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from itertools import pairwise
from typing import ClassVar

from app.config import REJECTION_ALERT_THRESHOLD, WAGE_TABLE, WageRate
from app.ledger.engine import (
    RATIO_PLACES,
    BatchIn,
    batch_rejection_rate,
    latest_rate,
    money,
    normalize_item,
    rejected,
    rejection_rate,
    returned,
)


class Severity(StrEnum):
    WARNING = "warning"  # amber: worth noticing
    DANGER = "danger"  # red: money or material at risk


@dataclass(frozen=True)
class RateCut:
    contractor_id: int
    item: str
    previous_rate: Decimal
    new_rate: Decimal
    batch_id: int | None = None  # None when checking a batch not saved yet
    severity: ClassVar[Severity] = Severity.WARNING


@dataclass(frozen=True)
class UnreturnedMaterial:
    contractor_id: int
    batch_id: int
    pieces: int
    severity: ClassVar[Severity] = Severity.DANGER


@dataclass(frozen=True)
class HighRejection:
    contractor_id: int
    ratio: Decimal
    batch_id: int | None = None  # None means across all of the contractor's batches
    severity: ClassVar[Severity] = Severity.DANGER


Alert = RateCut | UnreturnedMaterial | HighRejection


def rate_cut_for_new(
    batches: Iterable[BatchIn], contractor_id: int, item: str, rate: Decimal
) -> RateCut | None:
    """Check a batch about to be confirmed against the last rate for the same item."""
    previous = latest_rate(batches, contractor_id, item)
    if previous is None or rate >= previous:
        return None
    return RateCut(contractor_id, item, previous, rate)


def rate_cuts(batches: Iterable[BatchIn]) -> list[RateCut]:
    """Every batch whose rate is lower than the batch before it (same contractor + item)."""
    groups: dict[tuple[int, str], list[BatchIn]] = defaultdict(list)
    for b in sorted(batches, key=lambda b: (b.on, b.id)):
        groups[(b.contractor_id, normalize_item(b.item))].append(b)
    cuts = []
    for series in groups.values():
        for prev, cur in pairwise(series):
            if cur.rate < prev.rate:
                cuts.append(RateCut(cur.contractor_id, cur.item, prev.rate, cur.rate, cur.id))
    return cuts


def rejection_alerts(
    contractor_id: int,
    batches: Sequence[BatchIn],
    threshold: Decimal = REJECTION_ALERT_THRESHOLD,
) -> list[UnreturnedMaterial | HighRejection]:
    """Red flags: material kept after rejection, or rejection share at/above threshold."""
    found: list[UnreturnedMaterial | HighRejection] = []
    for b in batches:
        kept = sum(r.pieces for r in b.rejections if not r.material_returned)
        if kept:
            found.append(UnreturnedMaterial(contractor_id, b.id, kept))
        ratio = batch_rejection_rate(b)
        if ratio is not None and ratio >= threshold:
            found.append(HighRejection(contractor_id, ratio, b.id))
    overall = rejection_rate(sum(returned(b) for b in batches), sum(rejected(b) for b in batches))
    if overall is not None and overall >= threshold:
        found.append(HighRejection(contractor_id, overall))
    return found


def contractor_alerts(contractor_id: int, batches: Sequence[BatchIn]) -> list[Alert]:
    """All alerts for one contractor, red before amber."""
    alerts: list[Alert] = [*rejection_alerts(contractor_id, batches), *rate_cuts(batches)]
    return sorted(alerts, key=lambda a: a.severity != Severity.DANGER)


@dataclass(frozen=True)
class FairWage:
    daily_average: Decimal
    benchmark: WageRate
    # daily_average / benchmark.daily, e.g. 0.5110 means about half the minimum wage.
    ratio: Decimal


def wage_rate_on(
    on: date, skill: str = "unskilled", table: Sequence[WageRate] = WAGE_TABLE
) -> WageRate | None:
    for row in table:
        if row.skill == skill and row.start <= on <= row.end:
            return row
    return None


def fair_wage(
    earned_in_period: Decimal,
    working_days: int,
    on: date,
    skill: str = "unskilled",
    table: Sequence[WageRate] = WAGE_TABLE,
) -> FairWage | None:
    """Daily average vs the minimum-wage benchmark; None if no days or no benchmark."""
    benchmark = wage_rate_on(on, skill, table)
    if working_days <= 0 or benchmark is None:
        return None
    average = money(earned_in_period / working_days)
    ratio = (average / benchmark.daily).quantize(RATIO_PLACES, rounding=ROUND_HALF_UP)
    return FairWage(average, benchmark, ratio)
