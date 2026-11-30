"""A fresh run with no AI or voice keys (e.g. `docker compose up`) says so plainly."""

import pytest
from fastapi.testclient import TestClient

from app import web
from app.ai import extract as extract_module
from app.ai.extract import AIKeyMissing, extract
from app.ai.llm import LLMChain, NoProviderConfigured
from app.ai.tts import build_tts_providers
from app.config import Settings
from app.i18n import get_strings
from app.main import app
from app.schemas import ParsedEvent

NO_KEYS = {
    "gemini_api_key_primary": "",
    "gemini_api_key_secondary": "",
    "groq_api_key": "",
    "cloud_tts_enabled": False,
}


def test_settings_without_keys_are_not_ready() -> None:
    s = Settings(_env_file=None, **NO_KEYS)
    assert not s.ai_ready and not s.voice_ready
    assert build_tts_providers(s) == []


def test_settings_readiness_per_key() -> None:
    assert Settings(_env_file=None, **{**NO_KEYS, "groq_api_key": "g"}).ai_ready
    groq_only = Settings(_env_file=None, **{**NO_KEYS, "groq_api_key": "g"})
    assert not groq_only.voice_ready  # Groq has no TTS
    assert Settings(_env_file=None, **{**NO_KEYS, "cloud_tts_enabled": True}).voice_ready
    gemini = Settings(_env_file=None, **{**NO_KEYS, "gemini_api_key_primary": "k"})
    assert gemini.ai_ready and gemini.voice_ready


def test_empty_chain_raises_no_provider() -> None:
    with pytest.raises(NoProviderConfigured):
        LLMChain([], 60, 20).generate("s", "u", ParsedEvent)


def test_extract_without_keys_raises_key_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extract_module, "get_chain", lambda: LLMChain([], 60, 20))
    with pytest.raises(AIKeyMissing):
        extract("Rameshbhai pase thi 200 piece", [], [])


def _no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = Settings(_env_file=None, **NO_KEYS)
    monkeypatch.setattr(web, "get_settings", lambda: keys)


def test_home_shows_key_notices_without_keys(
    demo_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_keys(monkeypatch)
    html = demo_client.get("/").text
    t = get_strings("hinglish")
    assert t["ai_key_missing"] in html
    assert t["voice_key_missing"] in html and "/tts?key=" not in html
    assert "₹640" in html  # the ledger itself still works


def test_compose_without_keys_says_key_missing(demo_client: TestClient) -> None:
    def no_key(text: str, contractors: list[str], items: list[str]) -> ParsedEvent:
        raise AIKeyMissing

    app.dependency_overrides[extract_module.get_extractor] = lambda: no_key
    try:
        html = demo_client.post("/compose", data={"text": "200 piece lidha"}).text
    finally:
        app.dependency_overrides.pop(extract_module.get_extractor)
    assert get_strings("hinglish")["ai_key_missing"] in html


def test_with_keys_no_notice(demo_client: TestClient) -> None:
    html = demo_client.get("/").text
    assert get_strings("hinglish")["ai_key_missing"] not in html and "/tts?key=" in html
