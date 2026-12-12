"""Unexpected errors: a calm page or notice in her language, and one findable log line."""

import json
import logging
import sys
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app import errors, main, web
from app.config import Settings
from app.i18n import get_strings
from app.services import ledger_view

HX = {"HX-Request": "true"}


class Caught(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def caught() -> Iterator[Caught]:
    handler = Caught()
    logging.getLogger("app.errors").addHandler(handler)
    yield handler
    logging.getLogger("app.errors").removeHandler(handler)


@pytest.fixture
def broken(demo_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Her Home crashes; the client gets the response instead of the exception."""

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("ledger exploded")

    monkeypatch.setattr(ledger_view, "home_view", boom)
    quiet = TestClient(main.app, raise_server_exceptions=False)
    quiet.cookies = demo_client.cookies
    return quiet


def test_a_crash_shows_a_calm_page_with_a_code(broken: TestClient, caught: Caught) -> None:
    reply = broken.get("/")
    t = get_strings("hinglish")
    assert reply.status_code == 500
    assert t["err_title"] in reply.text and t["err_home"] in reply.text
    (record,) = caught.records
    assert record.error_ref in reply.text and record.path == "/"  # type: ignore[attr-defined]
    assert "ledger exploded" in str(record.exc_info[1])  # type: ignore[index]


def test_the_page_speaks_her_language(broken: TestClient) -> None:
    broken.post("/settings/language", data={"lang": "gu"})
    assert get_strings("gu")["err_title"] in broken.get("/").text


def test_a_failed_tap_shows_a_notice_in_the_sheet_slot(broken: TestClient) -> None:
    reply = broken.get("/", headers=HX)
    assert reply.status_code == 500 and reply.headers["HX-Retarget"] == "#sheet-root"
    assert 'role="alert"' in reply.text and "<html" not in reply.text


def test_htmx_is_told_to_show_500s(demo_client: TestClient) -> None:
    assert '{"code":"500","swap":true' in demo_client.get("/").text


def test_broken_templates_still_answer(broken: TestClient, monkeypatch) -> None:
    def no_render(*args: object, **kwargs: object) -> None:
        raise RuntimeError("templates broken")

    monkeypatch.setattr(web, "render", no_render)
    reply = broken.get("/")
    assert reply.status_code == 500 and reply.text.startswith("Something went wrong. Code ")


def test_without_a_book_the_language_falls_back(engine) -> None:
    scope = {"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""}
    assert errors._language(Request(scope)) == errors.FALLBACK_LANG


def test_codes_are_easy_to_read_aloud() -> None:
    codes = {errors.new_ref() for _ in range(200)}
    assert len(codes) > 190  # practically unique
    assert all(len(c) == 6 and not set(c) & set("01OI") for c in codes)


def test_log_lines_are_json_with_the_traceback() -> None:
    try:
        raise ValueError("bad")
    except ValueError:
        exc_info = sys.exc_info()
    record = logging.LogRecord(
        "app.errors", logging.ERROR, __file__, 1, "boom %s", ("X",), exc_info
    )
    record.error_ref, record.path = "ABC234", "/contractors/1"
    entry = json.loads(errors.JsonFormatter().format(record))
    assert entry["severity"] == "ERROR" and entry["message"] == "boom X"
    assert entry["error_ref"] == "ABC234" and entry["path"] == "/contractors/1"
    assert "ValueError: bad" in entry["stack_trace"] and "method" not in entry


def test_production_hides_the_api_map(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "get_settings", lambda: Settings(app_env="prod"))
    try:
        prod = TestClient(main.create_app())
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert prod.get(path).status_code == 404
        assert isinstance(logging.getLogger("app").handlers[0].formatter, errors.JsonFormatter)
    finally:
        errors.setup_logging(as_json=False)
    assert TestClient(main.app).get("/openapi.json").status_code == 200  # local keeps it
