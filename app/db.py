"""Database engine and the per-request session dependency."""

from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends
from sqlalchemy import Engine, inspect, text
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import models  # also registers every table on SQLModel.metadata
from app.config import get_settings

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def normalise_url(url: str) -> str:
    """Neon and Supabase hand out `postgres://` / `postgresql://` URLs; SQLAlchemy needs
    the driver named, and psycopg 3 is the one installed."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


def is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


@lru_cache
def get_engine() -> Engine:
    url = normalise_url(get_settings().database_url)
    if url == "sqlite://":
        # In-memory DB (tests): one shared connection, or each session sees an empty DB.
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        return create_engine(url, connect_args={"check_same_thread": False})
    # Serverless Postgres (Neon, Supabase) closes idle connections: test each one before
    # use and recycle well inside their idle timeout.
    return create_engine(url, pool_pre_ping=True, pool_recycle=300, pool_size=5, max_overflow=5)


def init_db() -> None:
    """SQLite (local, tests, the old Litestream deploy) builds tables from the models;
    Postgres is only ever changed by Alembic migrations."""
    engine = get_engine()
    if is_sqlite(engine.url.drivername):
        SQLModel.metadata.create_all(engine)
        add_missing_columns(engine)
        unique_contractor_names(engine)
    else:
        run_migrations(engine)


def run_migrations(engine: Engine) -> None:
    from alembic import command
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def unique_contractor_names(engine: Engine) -> None:
    """SQLite path (no Alembic): fill name_key on rows from before it existed, then
    enforce one person per name per book. Old duplicates keep their own "#id" key (see
    models.dedupe_keys); Postgres gets the same through migration 7c3e9a1f2b64."""
    with Session(engine) as session:
        rows = session.exec(select(models.Contractor)).all()
        keys = models.dedupe_keys([(r.id or 0, r.worker_id, r.kind, r.name) for r in rows])
        for row in rows:
            if row.name_key != keys[row.id or 0]:
                row.name_key = keys[row.id or 0]
                session.add(row)
        session.commit()
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_contractor_name "
            "ON contractor (worker_id, kind, name_key)"
        ))  # fmt: skip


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
