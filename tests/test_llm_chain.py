"""Failover chain tests with fake providers (no network)."""

import pytest
from pydantic import BaseModel

from app.ai.llm import AllProvidersFailed, LLMChain, build_providers
from app.ai.providers import ProviderError, QuotaError
from app.config import Settings


class Out(BaseModel):
    pieces: int


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Fake:
    def __init__(
        self,
        label: str,
        result: str | Exception,
        cost_s: float = 0.0,
        clock: FakeClock | None = None,
    ) -> None:
        self.label = label
        self.result = result
        self.calls = 0
        self.cost_s = cost_s
        self.clock = clock

    def generate(self, system: str, user: str, schema: type[BaseModel]) -> str:
        self.calls += 1
        if self.clock:
            self.clock.now += self.cost_s
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def chain(providers: list, clock: FakeClock | None = None, budget: float = 100) -> LLMChain:
    return LLMChain(providers, cooldown_s=60, total_budget_s=budget, clock=clock or FakeClock())


def test_first_provider_wins() -> None:
    a, b = Fake("a", '{"pieces": 180}'), Fake("b", '{"pieces": 1}')
    assert chain([a, b]).generate("s", "u", Out).pieces == 180
    assert b.calls == 0


@pytest.mark.parametrize(
    "failure", [QuotaError("429"), ProviderError("500"), "not json", '{"pieces": "many"}']
)
def test_fails_over_to_next(failure: str | Exception) -> None:
    a, b = Fake("a", failure), Fake("b", '{"pieces": 20}')
    assert chain([a, b]).generate("s", "u", Out).pieces == 20


def test_quota_error_puts_provider_on_cooldown() -> None:
    clock = FakeClock()
    a, b = Fake("a", QuotaError("429")), Fake("b", '{"pieces": 5}')
    c = chain([a, b], clock)
    c.generate("s", "u", Out)
    c.generate("s", "u", Out)
    assert a.calls == 1
    clock.now = 61
    c.generate("s", "u", Out)
    assert a.calls == 2


def test_timeout_rests_the_provider_for_the_cooldown() -> None:
    clock = FakeClock()
    a, b = Fake("a", ProviderError("timeout")), Fake("b", '{"pieces": 5}')
    c = chain([a, b], clock)
    c.generate("s", "u", Out)
    c.generate("s", "u", Out)
    assert a.calls == 1
    clock.now = 61
    c.generate("s", "u", Out)
    assert a.calls == 2


def test_invalid_json_is_retried_next_request() -> None:
    a, b = Fake("a", "not json"), Fake("b", '{"pieces": 5}')
    c = chain([a, b])
    c.generate("s", "u", Out)
    c.generate("s", "u", Out)
    assert a.calls == 2


def test_all_failed_raises() -> None:
    with pytest.raises(AllProvidersFailed):
        chain([Fake("a", QuotaError("429")), Fake("b", ProviderError("x"))]).generate("s", "u", Out)


def test_total_budget_stops_failover() -> None:
    clock = FakeClock()
    a = Fake("a", ProviderError("slow"), cost_s=25, clock=clock)
    b = Fake("b", '{"pieces": 1}')
    with pytest.raises(AllProvidersFailed):
        chain([a, b], clock, budget=20).generate("s", "u", Out)
    assert b.calls == 0


def test_build_order_primary_then_secondary_then_groq() -> None:
    s = Settings(
        _env_file=None,
        gemini_api_key_primary="p",
        gemini_api_key_secondary="s",
        groq_api_key="g",
        gemini_models="m1, m2",
    )
    labels = [p.label for p in build_providers(s)]
    assert labels == [
        "gemini:primary:m1",
        "gemini:primary:m2",
        "gemini:secondary:m1",
        "gemini:secondary:m2",
        "groq:openai/gpt-oss-120b",
    ]


def test_build_skips_missing_keys() -> None:
    s = Settings(
        _env_file=None, gemini_api_key_primary="", gemini_api_key_secondary="", groq_api_key="g"
    )
    assert [p.label for p in build_providers(s)] == ["groq:openai/gpt-oss-120b"]


def test_quota_retry_delay_extends_cooldown_up_to_an_hour() -> None:
    clock = FakeClock()
    a, b = Fake("a", QuotaError("429", retry_after_s=78540)), Fake("b", '{"pieces": 5}')
    c = chain([a, b], clock)
    c.generate("s", "u", Out)
    clock.now = 3599
    c.generate("s", "u", Out)
    assert a.calls == 1
    clock.now = 3601
    c.generate("s", "u", Out)
    assert a.calls == 2


def test_classify_reads_gemini_retry_delay() -> None:
    from app.ai.providers import _classify

    err = _classify(429, "{'@type': 'RetryInfo', 'retryDelay': '78540s'}")
    assert isinstance(err, QuotaError) and err.retry_after_s == 78540
    assert _classify(429, "slow down").retry_after_s is None
    assert not isinstance(_classify(500, "boom"), QuotaError)


def test_gemini_stops_waiting_after_its_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    from app.ai import providers

    class SlowModels:
        def generate_content(self, **kwargs: object) -> None:
            time.sleep(1)

    class SlowClient:
        def __init__(self, **kwargs: object) -> None:
            self.models = SlowModels()

    monkeypatch.setattr(providers.genai, "Client", SlowClient)
    slow = providers.GeminiProvider("k", "gemini-2.5-flash", 0.05, "primary")
    started = time.monotonic()
    with pytest.raises(ProviderError, match="no answer"):
        slow.generate("s", "u", Out)
    assert time.monotonic() - started < 0.5


def test_gemini_gets_the_schema_as_instructions_not_constrained_decoding(monkeypatch) -> None:
    """Schema-constrained decoding made Gemini 2.5 Flash return every optional number as
    null on multi-action sentences; the schema now goes in the instructions instead."""
    from types import SimpleNamespace

    from app.ai import providers
    from app.schemas import ParsedActions

    seen = {}

    def fake_call(client, model, contents, config, timeout_s):
        seen["config"] = config
        return SimpleNamespace(text='{"actions": []}')

    monkeypatch.setattr(providers, "call_gemini", fake_call)
    monkeypatch.setattr(providers.GeminiProvider, "client", lambda self: None)
    p = providers.GeminiProvider("k", "gemini-2.5-flash", 5, "primary")
    assert p.generate("SYSTEM", "text", ParsedActions) == '{"actions": []}'
    config = seen["config"]
    assert config.response_schema is None and config.response_mime_type == "application/json"
    assert config.system_instruction.startswith("SYSTEM\n")
    assert '"rate_per_piece"' in config.system_instruction
