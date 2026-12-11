"""Database engine and the per-request session dependency."""

import logging
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import models  # also registers every table on SQLModel.metadata
from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    url = get_settings().database_url
    if url == "sqlite://":
        # In-memory DB (tests): one shared connection, or each session sees an empty DB.
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url, connect_args={"check_same_thread": False})


def init_db() -> None:
    engine = get_engine()
    SQLModel.metadata.create_all(engine)
    add_missing_columns(engine)
    unique_contractor_names(engine)


log = logging.getLogger(__name__)


def unique_contractor_names(engine: Engine) -> bool:
    """Fill name_key on rows from before it existed, then enforce one person per name
    per book. If an old database already holds two rows for one name, the index is
    skipped (and logged) rather than failing startup; new rows still reuse the first."""
    with Session(engine) as session:
        for row in session.exec(select(models.Contractor)).all():
            if row.name_key != models.name_key(row.name):
                row.name_key = models.name_key(row.name)
                session.add(row)
        session.commit()
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_contractor_name "
                "ON contractor (worker_id, kind, name_key)"
            ))  # fmt: skip
    except IntegrityError:
        log.warning("duplicate contractor names exist; unique index not created")
        return False
    return True


def add_missing_columns(engine: Engine) -> list[str]:
    """Tiny forward-only migration: add columns that models gained since the table was
    created (create_all never alters existing tables). New columns must be nullable or
    have a server default, which every added column in this app does."""
    added = []
    existing_tables = inspect(engine).get_table_names()
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            have = {c["name"] for c in inspect(conn).get_columns(table.name)}
            for column in table.columns:
                if column.name in have:
                    continue
                ddl = column.type.compile(dialect=engine.dialect)
                default = column.server_default.arg if column.server_default is not None else None
                suffix = f" DEFAULT {default}" if default is not None else ""
                conn.execute(
                    text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {ddl}{suffix}')
                )
                added.append(f"{table.name}.{column.name}")
    return added


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session


DbSession = Annotated[Session, Depends(get_session)]
