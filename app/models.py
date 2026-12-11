"""Database tables (SQLModel). Rows only; all maths lives in app/ledger."""

import datetime as dt
from decimal import Decimal

from sqlalchemy import Column, String, UniqueConstraint, event, text
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, SQLModel


class DecimalText(TypeDecorator[Decimal]):
    """Stores Decimal as exact text; SQLite would otherwise round-trip through float."""

    impl = String(32)
    cache_ok = True

    def process_bind_param(self, value: Decimal | None, dialect: object) -> str | None:
        return None if value is None else str(value)

    def process_result_value(self, value: str | None, dialect: object) -> Decimal | None:
        return None if value is None else Decimal(value)


def money_column(nullable: bool = False) -> Column:
    return Column(DecimalText(), nullable=nullable)


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class Worker(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    phone: str | None = None
    language: str = "hinglish"  # gu | hi | hinglish | en
    pin_hash: str | None = None
    upi_id: str | None = None
    is_demo: bool = False
    # Phase 7. Server defaults let add_missing_columns() upgrade older databases.
    area: str | None = None  # cluster for the organiser view, e.g. "Ahmedabad"
    share_with_organiser: bool = Field(default=False, sa_column_kwargs={"server_default": "0"})
    # Anonymous sample workers that give the organiser view enough data in the demo.
    is_sample: bool = Field(default=False, sa_column_kwargs={"server_default": "0"})
    # Phase 11: "karigar" keeps her own book; "karkhana" runs a workshop ("Malik" in the UI).
    mode: str = Field(default="karigar", sa_column_kwargs={"server_default": text("'karigar'")})
    business_name: str | None = None  # karkhana: shown on bills, e.g. "Ramesh Embroidery Works"
    created_at: dt.datetime = Field(default_factory=utcnow)


def name_key(name: str) -> str:
    """One spelling per person: "Ramesh bhai", "rameshbhai" and "Ramesh-Bhai" are one
    contractor. Letters of every script are kept; spaces and punctuation are not."""
    return "".join(ch for ch in name.casefold() if ch.isalnum())


class Contractor(SQLModel, table=True):
    """The other side of a book: her contractor, or (karkhana mode) a karigar or a buyer."""

    # The same person twice in one book splits her dues across two pages; db.init_db
    # adds this as a unique index on databases created before the column existed.
    __table_args__ = (UniqueConstraint("worker_id", "kind", "name_key"),)
    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    name: str
    name_key: str = Field(default="", sa_column_kwargs={"server_default": text("''")})
    phone: str | None = None
    # contractor (her book) | karigar | buyer (his book). Karigar rows use the same
    # Batch / Return / Rejection / Payment maths; only the labels change direction.
    kind: str = Field(default="contractor",
                      sa_column_kwargs={"server_default": text("'contractor'")})  # fmt: skip
    created_at: dt.datetime = Field(default_factory=utcnow)


@event.listens_for(Contractor, "before_insert")
@event.listens_for(Contractor, "before_update")
def _set_name_key(mapper: object, connection: object, row: Contractor) -> None:
    row.name_key = name_key(row.name)


class CustomerOrder(SQLModel, table=True):
    """A buyer's order to the karkhana."""

    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    buyer_id: int = Field(foreign_key="contractor.id", index=True)
    item: str
    quantity: int
    sell_rate: Decimal = Field(sa_column=money_column())
    due_date: dt.date
    created_at: dt.date
    closed_at: dt.date | None = None


class OrderCost(SQLModel, table=True):
    """Material, thread, transport spent on one order (no stock tracking)."""

    id: int | None = Field(default=None, primary_key=True)
    order_id: int = Field(foreign_key="customerorder.id", index=True)
    description: str
    amount: Decimal = Field(sa_column=money_column())
    date: dt.date


class Batch(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    contractor_id: int = Field(foreign_key="contractor.id", index=True)
    item: str
    pieces_in: int
    rate_per_piece: Decimal = Field(sa_column=money_column())
    date: dt.date
    order_id: int | None = Field(default=None, foreign_key="customerorder.id")


class ReturnEntry(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    batch_id: int = Field(foreign_key="batch.id", index=True)
    pieces_returned: int
    date: dt.date


class MaterialIssue(SQLModel, table=True):
    """Material a karkhana gave out with a batch (silk, zari thread): what went out, what
    came back, and when he marked the rest as used up."""

    id: int | None = Field(default=None, primary_key=True)
    batch_id: int = Field(foreign_key="batch.id", index=True)
    material: str
    quantity: Decimal = Field(sa_column=money_column())
    unit: str = ""
    returned_quantity: Decimal = Field(default=Decimal("0"), sa_column=money_column())
    date: dt.date
    settled_at: dt.date | None = None  # the rest was used in the work


class Rejection(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    batch_id: int = Field(foreign_key="batch.id", index=True)
    pieces: int
    reason: str | None = None
    material_returned: bool = False
    date: dt.date


class HandBack(SQLModel, table=True):
    """Pieces given back unworked ("time nahi tha, 5 wapas kar diye"). They leave the
    batch without earning anything and are not a rejection of her work."""

    id: int | None = Field(default=None, primary_key=True)
    batch_id: int = Field(foreign_key="batch.id", index=True)
    pieces: int
    date: dt.date


class WorkShare(SQLModel, table=True):
    """Her informal split of one batch with fellow workers ("150 Asha ko, 50 Meena ko").
    Kept beside her book, never in it: her contractor still owes her for the whole batch."""

    id: int | None = Field(default=None, primary_key=True)
    batch_id: int = Field(foreign_key="batch.id", index=True)
    helper: str
    pieces: int
    date: dt.date
    paid_on: dt.date | None = None  # when she handed the helper her share of the money
    voice_log_id: int | None = Field(default=None, foreign_key="voicelog.id")


class Payment(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    contractor_id: int = Field(foreign_key="contractor.id", index=True)
    amount: Decimal = Field(sa_column=money_column())
    deduction_amount: Decimal = Field(default=Decimal("0"), sa_column=money_column())
    deduction_reason: str | None = None
    deduction_agreed: bool = True
    date: dt.date
    # A buyer's advance or settlement against one order (karkhana mode).
    order_id: int | None = Field(default=None, foreign_key="customerorder.id")


class WorkDay(SQLModel, table=True):
    """One row per day she logged anything; the fair-wage denominator."""

    __table_args__ = (UniqueConstraint("worker_id", "date"),)
    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    date: dt.date


class VoiceLog(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    raw_text: str
    parsed_json: str | None = None
    event_type: str | None = None
    confirmed: bool = False
    # "wispr": the sentence arrived in the text box (we cannot tell Wispr Flow dictation
    # from typing, so this means "dictated or typed"); "browser_audio": the in-app mic;
    # "photo": a register page read from a photo (the photo itself is never stored).
    # Empty on rows from before Phase 9.
    source: str | None = None
    stt_ms: int | None = None  # transcription time, browser audio only
    created_at: dt.datetime = Field(default_factory=utcnow)


class IncomeProof(SQLModel, table=True):
    """Each "Aamdani Pramaan" PDF issued, so a lender can check its code online."""

    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    code: str = Field(index=True, unique=True)
    start: dt.date
    end: dt.date
    total: Decimal = Field(sa_column=money_column())
    working_days: int
    created_at: dt.datetime = Field(default_factory=utcnow)


class ShareLink(SQLModel, table=True):
    """A Digital Parchi link she chose to send. It freezes the numbers she sent
    (snapshot + SHA-256), so "agreed" always means agreed to exactly those numbers."""

    id: int | None = Field(default=None, primary_key=True)
    public_id: str = Field(index=True, unique=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    contractor_id: int = Field(foreign_key="contractor.id", index=True)
    kind: str = "statement"  # "bill" arrives with karkhana mode
    lang: str
    snapshot_json: str
    snapshot_hash: str
    created_at: dt.datetime = Field(default_factory=utcnow)
    expires_at: dt.datetime
    revoked_at: dt.datetime | None = None
    first_viewed_at: dt.datetime | None = None
    response: str | None = None  # agreed | disputed
    reasons_json: str | None = None
    note: str | None = None
    responded_at: dt.datetime | None = None
    # When she saw the reply on Home, so the toast shows once.
    response_seen_at: dt.datetime | None = None


class PaymentClaim(SQLModel, table=True):
    """The other side says "I paid". Never a Payment until she confirms receipt."""

    id: int | None = Field(default=None, primary_key=True)
    share_link_id: int = Field(foreign_key="sharelink.id", index=True)
    amount: Decimal = Field(sa_column=money_column())
    utr: str | None = None
    created_at: dt.datetime = Field(default_factory=utcnow)
    status: str = "open"  # open | confirmed | dismissed
    # The VoiceLog her confirm sheet was opened with; confirming it settles the claim.
    voice_log_id: int | None = Field(default=None, foreign_key="voicelog.id")
