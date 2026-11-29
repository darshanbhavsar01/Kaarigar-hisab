"""Earnings over a rolling window, with the fair-wage benchmark comparison.

Rolling windows (last 7 / 30 days) rather than calendar months, so the numbers do not
jump to zero on the 1st and the demo looks the same on any judging day.
"""

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlmodel import Session, col, func, select

from app.i18n import Strings, speech_strings
from app.i18n.numbers import format_inr, format_percent
from app.ledger import alerts as al
from app.ledger import engine as le
from app.models import WorkDay
from app.services import speech
from app.services.ledger_view import load_ledgers

PERIODS = {"week": 7, "month": 30}


@dataclass(frozen=True)
class EarningsView:
    period: str
    days: int
    total: Decimal
    working_days: int
    average: Decimal
    fair: al.FairWage | None
    meter_pct: int  # her average as a share of the benchmark, capped at 100 for the bar
    sentence: str
    note: str
    by_contractor: list[tuple[str, Decimal]]
    speech: str


def _working_days(session: Session, worker_id: int, start: dt.date, end: dt.date) -> int:
    query = select(func.count(col(WorkDay.id))).where(
        WorkDay.worker_id == worker_id, WorkDay.date >= start, WorkDay.date <= end
    )
    return int(session.exec(query).one())


def earnings_view(
    session: Session, worker_id: int, period: str, t: Strings, today: dt.date
) -> EarningsView:
    period = period if period in PERIODS else "month"
    days = PERIODS[period]
    start = today - dt.timedelta(days=days - 1)
    ledgers = load_ledgers(session, worker_id)
    per = [
        (x.contractor.name, le.earnings_between(x.batch_inputs(), start, today)) for x in ledgers
    ]
    total = le.money(sum((amount for _, amount in per), Decimal("0")))
    working = _working_days(session, worker_id, start, today)
    fair = al.fair_wage(total, working, today)
    average = fair.daily_average if fair else (le.money(total / working) if working else total)
    sentence, note, spoken = _fair_wage_text(fair, t)
    ts = speech_strings(t)
    return EarningsView(
        period=period, days=days, total=total, working_days=working, average=average, fair=fair,
        meter_pct=min(int(fair.ratio * 100), 100) if fair else 0, sentence=sentence, note=note,
        by_contractor=sorted([p for p in per if p[1] > 0], key=lambda p: -p[1]),
        speech=" ".join(filter(None, [speech.earnings(days, total, average, ts), spoken])),
    )  # fmt: skip


def _fair_wage_text(fair: al.FairWage | None, t: Strings) -> tuple[str, str, str]:
    """(sentence on screen, benchmark note, sentence for the voice)."""
    if fair is None:
        return "", "", ""
    ts = speech_strings(t)
    pct = format_percent(fair.ratio)
    shown = t["fair_wage_sentence"].format(
        avg=format_inr(fair.daily_average),
        benchmark=format_inr(fair.benchmark.daily, always_paise=True),
        pct=pct,
    )
    spoken = ts["fair_wage_sentence"].format(
        avg=speech.money(fair.daily_average, ts), benchmark=speech.money(fair.benchmark.daily, ts),
        pct=pct,
    )  # fmt: skip
    note = t["fair_wage_note"].format(region=fair.benchmark.region, skill=t["skill_unskilled"])
    return shown, note, spoken
