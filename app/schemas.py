"""AI extraction contract, compose-flow state, and view models for templates.

View models are built by app/services, never by routes.
"""

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.ledger.engine import ContractorSummary

EventType = Literal[
    "material_received", "work_returned", "rejected", "payment", "query", "unknown",
    "work_handed_back",
    # Karkhana mode (a workshop owner's book)
    "order_created", "work_given", "payment_received", "order_cost",
    "material_issued", "material_back",
]  # fmt: skip
QueryType = Literal[
    "due", "earnings_month", "top_rejection", "who_owes_most",
    # Karkhana mode (Aaj Ka Munim)
    "late_orders", "profit_month", "best_karigar",
]  # fmt: skip


class ParsedEvent(BaseModel):
    """What the LLM extracts from one sentence. Only what was said; never computed.

    Numbers are floats here because that is what the LLM JSON schema supports; they are
    converted to Decimal (via str, so 2.5 stays exactly 2.50) before any ledger use.
    """

    event_type: EventType
    contractor_name: str | None = None
    item: str | None = None
    pieces: int | None = Field(
        None, description="pieces received, returned, rejected, given out, or ordered"
    )
    rejected_pieces: int | None = Field(
        None, description="only for work_returned: pieces rejected in the same sentence"
    )
    rejected_included: bool | None = Field(
        None,
        description="work_returned only: true when rejected_pieces are PART OF pieces "
        '("111 diye, jisme se 19 reject" / "out of which"); false when they are extra',
    )
    rate_per_piece: float | None = Field(
        None, description="rupees per piece (for an order: the price charged to the buyer)"
    )
    amount: float | None = Field(None, description="payment amount actually handed over")
    deduction_amount: float | None = None
    deduction_reason: str | None = None
    material_returned: bool | None = Field(
        None, description="for rejections: did the contractor give the rejected material back"
    )
    query_type: QueryType | None = None
    buyer_name: str | None = Field(None, description="karkhana: the customer who ordered or paid")
    order_ref: str | None = Field(
        None, description='karkhana: which order: "this" for "ismein se / iske liye", or a buyer'
    )
    due_said: str | None = Field(
        None, description='karkhana: delivery day as said ("15 Dec tak", "parso tak")'
    )
    description: str | None = Field(None, description="karkhana order_cost: what it was for")
    material: str | None = Field(None, description='karkhana: material given or back ("silk")')
    quantity: float | None = Field(None, description="karkhana: how much material (20)")
    unit: str | None = Field(None, description='karkhana: unit as said ("meter", "kg")')
    date_said: str | None = Field(
        None, description='day exactly as said ("kal", "parso", "10 Dec", "somvar"), else null'
    )
    missing_fields: list[str] = Field(default_factory=list)
    language_detected: str | None = None
    confidence: float = 0.0


MAX_ACTIONS = 6


class ParsedActions(BaseModel):
    """Everything in one breath: one entry per event, in the order she said them."""

    actions: list[ParsedEvent] = Field(
        default_factory=list, description=f"one per event, in spoken order (at most {MAX_ACTIONS})"
    )
    language_detected: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _wrap_single(cls, data: object) -> object:
        # A bare single event (older fixtures, or a model that skips the wrapper).
        if isinstance(data, dict) and "event_type" in data:
            return {"actions": [data], "language_detected": data.get("language_detected")}
        return data

    @classmethod
    def of(cls, parsed: "ParsedActions | ParsedEvent") -> "ParsedActions":
        if isinstance(parsed, ParsedEvent):
            return cls(actions=[parsed], language_detected=parsed.language_detected)
        return parsed


class SplitShare(BaseModel):
    """One helper's part of a batch, exactly as said ("150 Asha ko")."""

    helper: str | None = Field(None, description="the fellow worker's name, in Latin script")
    pieces: int | None = Field(None, description="pieces given to her; null if not said")


class ParsedSplit(BaseModel):
    """How she shares one batch out among fellow workers. Only what was said; the app
    checks that it adds up."""

    shares: list[SplitShare] = Field(default_factory=list, description="one per helper, in order")
    language_detected: str | None = None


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
    speech: str = ""  # same alert in the speech language, for "Suno"
    kind: str = ""  # RateCut | UnreturnedMaterial | HighRejection
    short: str = ""  # one short line for her Home: name and the fact, no percentage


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
    material_out: int = 0  # rejected pieces whose material she has not got back
    rate_cut: tuple[Decimal, Decimal] | None = None  # (previous rate, this rate)

    @property
    def settled(self) -> bool:
        """Nothing left at home and nothing to flag: shown as one short row."""
        return self.pending == 0 and self.alert_severity is None

    handed_back: int = 0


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
    speech: str = ""
    rejected: int = 0  # rejected pieces (her side shows counts, not a percentage)


@dataclass(frozen=True)
class ContractorDetail:
    card: ContractorCard
    summary: ContractorSummary
    alerts: list[AlertView]
    batches: list[BatchRow]
    payments: list[PaymentRow]
    speech: str = ""  # the whole hisaab with this contractor, alerts included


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
    speech: str = ""
    dues: list[ContractorCard] = field(default_factory=list)  # who owes her, biggest first
    alerts_total: int = 0  # all alerts; Home shows the first two
    contractors: list["ContractorCard"] = field(default_factory=list)  # most due first
    contractors_total: int = 0


@dataclass(frozen=True)
class MunimStrip:
    """Top of her Home: one line from Aaj Ka Munim, and what it says aloud."""

    line: str
    speech: str


@dataclass(frozen=True)
class QueryAnswer:
    """Answer to a spoken question: one big value, a line or two, and the spoken form."""

    title: str
    value: str
    lines: list[str] = field(default_factory=list)
    speech: str = ""
    link: str | None = None
    link_label: str | None = None


@dataclass(frozen=True)
class ConfirmRow:
    value: str  # the giant number, already formatted
    label: str
    note: str | None = None
    badge: str | None = None  # e.g. "suggested" for a pre-filled rate
    tone: str | None = None  # success | warning | danger


@dataclass(frozen=True)
class ConfirmCard:
    """One action on the confirm sheet."""

    slot: int
    step: str  # "1 / 3" when the sentence had several actions, else ""
    title: str
    icon: str
    rows: list[ConfirmRow]
    contractor: str
    contractor_new: bool
    batch_line: str | None
    alerts: list[AlertView]
    deduction_question: bool
    date_label: str | None = None  # only when it is not today
    depends_note: str | None = None  # "saved only with entry 1"
    kind: str = ""  # event type, for the picture and "say it again" with the same hint
    contractor_id: int = 0  # for the avatar colour; placeholder (< 0) when new
    # What saving would change, from the ledger: "Pieces at home 200 -> 140".
    preview_label: str | None = None
    preview_before: str = ""
    preview_after: str = ""
    repeat: bool = False  # the same entry is already saved (same person, numbers, day)


@dataclass(frozen=True)
class ConfirmView:
    token: str
    cards: list[ConfirmCard]
    edit_text: str
    speech: str = ""
    note: str | None = None  # e.g. her question in the same sentence was not answered
    readback: str = ""  # the read-back in her display language, shown in the strip
    warning: str | None = None  # e.g. "you also said 111; it is in no entry"

    @property
    def multi(self) -> bool:
        return len(self.cards) > 1


@dataclass(frozen=True)
class SplitRow:
    """One helper on the split confirm sheet."""

    helper: str
    pieces: int
    amount: Decimal  # her share of the money at the batch rate


@dataclass(frozen=True)
class ShareRow:
    id: int
    helper: str
    pieces: int
    amount: Decimal
    date: dt.date
    paid_on: dt.date | None


@dataclass(frozen=True)
class BatchPage:
    """One batch on its own page: the numbers with the contractor, then the helpers."""

    batch_id: int
    contractor_id: int
    contractor: str
    item: str
    date_label: str
    rate: Decimal
    pieces_in: int
    returned: int
    rejected: int
    handed_back: int
    pending: int
    earned: Decimal
    shares: list[ShareRow]
    shared: int  # pieces shared out with helpers
    can_share: int  # pieces she can still share
    helpers_owed: Decimal  # helpers' money not yet handed over
    splittable: bool  # only her own book; a karkhana gives work out through the composer
    speech: str = ""
