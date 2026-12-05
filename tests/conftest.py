"""Test setup: an in-memory database and a client with the app's startup run."""

import os

# Must be set before app modules read settings (they are cached on first use).
# TEST_DATABASE_URL runs the same suite against Postgres (see docs/AUTH.md).
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite://")
os.environ["SEED_DEMO_DATA"] = "true"
os.environ["SECRET_KEY"] = "test-secret"

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlmodel import Session, SQLModel

from app import web
from app.auth.providers import ConsoleOtp, get_otp_provider
from app.config import Settings
from app.db import get_engine, is_sqlite, run_migrations
from app.main import app


@pytest.fixture(autouse=True)
def keys_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pages render as if AI and voice keys are set, whatever the local .env holds."""
    keys = Settings(gemini_api_key_primary="test-key", groq_api_key="test-key")
    monkeypatch.setattr(web, "get_settings", lambda: keys)


@pytest.fixture(autouse=True)
def otp_console() -> Iterator[ConsoleOtp]:
    """Login codes go to an in-memory console provider, never to a real phone."""
    console = ConsoleOtp()
    app.dependency_overrides[get_otp_provider] = lambda: console
    yield console
    app.dependency_overrides.pop(get_otp_provider, None)


@pytest.fixture
def engine():
    engine = get_engine()
    SQLModel.metadata.drop_all(engine)
    if is_sqlite(engine.url.drivername):
        SQLModel.metadata.create_all(engine)
    else:
        # Postgres is built by the migrations, as in production.
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        run_migrations(engine)
    return engine


@pytest.fixture
def session(engine) -> Iterator[Session]:
    with Session(engine) as s:
        yield s


@pytest.fixture
def client(engine) -> Iterator[TestClient]:
    # The context manager runs the lifespan, which seeds the demo worker.
    with TestClient(app) as c:
        yield c


@pytest.fixture
def demo_client(client: TestClient) -> TestClient:
    response = client.post("/onboarding/demo", follow_redirects=False)
    assert response.status_code == 303
    return client
