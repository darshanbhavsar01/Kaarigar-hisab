"""View models: exactly what templates render. Built by app/services, never by routes."""

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from app.ledger.engine import ContractorSummary


class Status(StrEnum):
    SETTLED = "settled"
    DUE = "due"
    AT_RISK = "at_risk"


@dataclass(frozen=True)
class AlertView:
    severity: str  # "warning" | "danger"
    text: str
    contractor_id: int
    contractor_name: str
    batch_id: int | None = None


@dataclass(frozen=True)
class BatchRow:
    id: int
    date: dt.date
    item: str
    pieces_in: int
    returned: int
    rejected: int
    pending: int
    rate: Decimal
    earned: Decimal
    # Widths (percent of pieces_in) for the returned / rejected / pending bar segments.
    bar: tuple[int, int, int]
    alert_severity: str | None = None


@dataclass(frozen=True)
class PaymentRow:
    date: dt.date
    amount: Decimal
    deduction: Decimal
    deduction_reason: str | None
    deduction_agreed: bool


@dataclass(frozen=True)
class ContractorCard:
    id: int
    name: str
    items: list[str]
    pending: int
    rejection_rate: Decimal | None
    due: Decimal
    status: Status


@dataclass(frozen=True)
class ContractorDetail:
    card: ContractorCard
    summary: ContractorSummary
    alerts: list[AlertView]
    batches: list[BatchRow]
    payments: list[PaymentRow]


@dataclass(frozen=True)
class ActivityRow:
    date: dt.date
    kind: str  # received | returned | rejected | payment
    text: str
    contractor_id: int
    severity: str | None = None


@dataclass(frozen=True)
class HomeView:
    worker_name: str
    total_due: Decimal
    contractors_with_due: int
    alerts: list[AlertView] = field(default_factory=list)
    recent: list[ActivityRow] = field(default_factory=list)
