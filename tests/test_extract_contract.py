"""Contract tests: real LLM outputs (recorded in tests/fixtures/extract) still fit the
schema and still mean what the ledger expects. No network."""

import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.ai import extract as ex
from app.ai.llm import AllProvidersFailed, NoProviderConfigured
from app.ai.prompts import build_system_prompt
from app.schemas import ParsedEvent, ParsedSplit, SplitShare

FIXTURES = Path(__file__).parent / "fixtures" / "extract"


def load(name: str) -> ParsedEvent:
    data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return ParsedEvent.model_validate(data["output"])


def test_every_fixture_validates() -> None:
    files = sorted(FIXTURES.glob("*.json"))
    assert len(files) >= 12
    for f in files:
        ParsedEvent.model_validate(json.loads(f.read_text(encoding="utf-8"))["output"])


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("received_gu", {"event_type": "material_received", "contractor_name": "Rameshbhai",
                         "pieces": 200, "rate_per_piece": 3.0}),
        ("returned_messy", {"event_type": "work_returned", "pieces": 180, "rejected_pieces": 20,
                            "material_returned": False}),
        ("payment_deduction", {"event_type": "payment", "amount": 400.0,
                               "deduction_amount": 100.0}),
        ("received_hi_words", {"contractor_name": "Rameshbhai", "item": "Zari border",
                               "pieces": 150, "rate_per_piece": 4.0}),
        ("received_gu_script", {"contractor_name": "Rameshbhai", "pieces": 200,
                                "rate_per_piece": 2.5}),
        ("received_no_rate", {"pieces": 100, "rate_per_piece": None}),
        ("received_no_pieces", {"pieces": None, "rate_per_piece": 2.5}),
        ("rejected_only", {"event_type": "rejected", "pieces": 10, "material_returned": True}),
        ("returned_gu_words", {"event_type": "work_returned", "pieces": 150}),
        ("unknown", {"event_type": "unknown"}),
        ("query_due", {"event_type": "query", "query_type": "due"}),
        ("query_month", {"event_type": "query", "query_type": "earnings_month"}),
        ("query_reject", {"event_type": "query", "query_type": "top_rejection"}),
        ("received_en", {"event_type": "material_received", "contractor_name": "Rameshbhai",
                         "pieces": 200, "rate_per_piece": 3.0, "language_detected": "en"}),
        ("payment_en", {"event_type": "payment", "amount": 400.0, "deduction_amount": 100.0,
                        "deduction_reason": "advance"}),
        ("returned_en", {"event_type": "work_returned", "pieces": 150, "rejected_pieces": 10,
                         "material_returned": False}),
        ("query_due_en", {"event_type": "query", "query_type": "due",
                          "contractor_name": "Rameshbhai"}),
    ],
)  # fmt: skip
def test_fixture_meaning(name: str, expected: dict) -> None:
    event = load(name).model_dump()
    assert {k: event[k] for k in expected} == expected


def test_prompt_includes_known_names_only_when_present() -> None:
    with_names = build_system_prompt(["Rameshbhai"], ["Zari border"])
    assert "Her contractors" in with_names and "Zari border" in with_names
    assert "Her contractors" not in build_system_prompt([], [])
    assert '"event_type":"work_returned"' in with_names  # braces survived .format()


class _FakeChain:
    def __init__(self, result: BaseModel | Exception) -> None:
        self.result = result

    def generate(self, system: str, user: str, schema: type[BaseModel]) -> BaseModel:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_extract_uses_chain_and_maps_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    event = ParsedEvent(event_type="unknown")
    monkeypatch.setattr(ex, "get_chain", lambda: _FakeChain(event))
    assert ex.get_extractor()("hello", [], []) is event
    monkeypatch.setattr(ex, "get_chain", lambda: _FakeChain(AllProvidersFailed()))
    with pytest.raises(ex.ExtractionFailed):
        ex.extract("hello", [], [])


def test_split_extract_uses_chain_and_maps_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    split = ParsedSplit(shares=[SplitShare(helper="Asha", pieces=150)])
    monkeypatch.setattr(ex, "get_chain", lambda: _FakeChain(split))
    assert ex.get_split_extractor()("150 Asha ko", ["Asha"]) is split
    for failure, raised in ((NoProviderConfigured(), ex.AIKeyMissing),
                            (AllProvidersFailed(), ex.ExtractionFailed)):  # fmt: skip
        monkeypatch.setattr(ex, "get_chain", lambda f=failure: _FakeChain(f))
        with pytest.raises(raised):
            ex.extract_split("150 Asha ko", [])
