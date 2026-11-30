"""Database tables (SQLModel). Rows only; all maths lives in app/ledger."""

import datetime as dt
from decimal import Decimal

from sqlalchemy import Column, String, UniqueConstraint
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
    created_at: dt.datetime = Field(default_factory=utcnow)


class Contractor(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    name: str
    phone: str | None = None
    created_at: dt.datetime = Field(default_factory=utcnow)


class Batch(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    contractor_id: int = Field(foreign_key="contractor.id", index=True)
    item: str
    pieces_in: int
    rate_per_piece: Decimal = Field(sa_column=money_column())
    date: dt.date


class ReturnEntry(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    batch_id: int = Field(foreign_key="batch.id", index=True)
    pieces_returned: int
    date: dt.date


class Rejection(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    batch_id: int = Field(foreign_key="batch.id", index=True)
    pieces: int
    reason: str | None = None
    material_returned: bool = False
    date: dt.date


class Payment(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    contractor_id: int = Field(foreign_key="contractor.id", index=True)
    amount: Decimal = Field(sa_column=money_column())
    deduction_amount: Decimal = Field(default=Decimal("0"), sa_column=money_column())
    deduction_reason: str | None = None
    deduction_agreed: bool = True
    date: dt.date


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
