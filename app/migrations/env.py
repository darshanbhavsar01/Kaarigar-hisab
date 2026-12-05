"""Alembic environment: migrates the database named by DATABASE_URL (or the connection
the app hands over at startup) to match app.models."""

from alembic import context
from sqlalchemy import Connection, create_engine, text
from sqlmodel import SQLModel

from app import models  # noqa: F401  (registers tables on SQLModel.metadata)
from app.config import get_settings
from app.db import normalise_url

# Any fixed number works; it only has to be the same in every instance of the app.
MIGRATION_LOCK = 482_017


def _configure(connection: Connection | None = None, url: str | None = None) -> None:
    dialect = connection.dialect.name if connection is not None else str(url).split(":")[0]
    context.configure(
        connection=connection,
        url=url,
        target_metadata=SQLModel.metadata,
        # SQLite cannot ALTER most things; batch mode rebuilds the table instead.
        render_as_batch=dialect.startswith("sqlite"),
        literal_binds=connection is None,
    )


def _migrate(connection: Connection) -> None:
    # Two Cloud Run instances starting together must not both run the same migration.
    postgres = connection.dialect.name == "postgresql"
    if postgres:
        connection.execute(text(f"SELECT pg_advisory_xact_lock({MIGRATION_LOCK})"))
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


def run_offline() -> None:
    """`alembic upgrade head --sql`: print the SQL instead of running it."""
    _configure(url=normalise_url(get_settings().database_url))
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    connection = context.config.attributes.get("connection")
    if connection is not None:
        _migrate(connection)
        return
    engine = create_engine(normalise_url(get_settings().database_url))
    with engine.begin() as connection:
        _migrate(connection)


if context.is_offline_mode():
    run_offline()
else:
    run_online()
