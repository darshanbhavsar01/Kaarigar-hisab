"""Phase 9: Vertex AI provider, browser-audio fallback (conversion, STT failover, route)."""

import io
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import av
import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlmodel import Session, select

from app import web
from app.ai import providers, stt
from app.ai.extract import get_extractor
from app.ai.llm import build_providers
from app.ai.providers import GeminiProvider, ProviderError, QuotaError, gemini_client
from app.ai.stt import (
    BadAudio,
    GeminiSTT,
    GroqWhisper,
    SttFailed,
    SttKeyMissing,
    Transcriber,
    build_stt_providers,
    get_transcriber,
    to_flac,
)
from app.ai.tts import build_tts_providers
from app.config import Settings
from app.i18n import get_strings
from app.main import app
from app.models import VoiceLog
from app.routers import compose as compose_router
from app.schemas import ParsedEvent

WEBM = (Path(__file__).parent / "fixtures" / "audio" / "tone.webm").read_bytes()
HOME = {"HX-Request": "true", "HX-Current-URL": "http://testserver/"}
T = get_strings("hinglish")
BASE = {"gemini_api_key_primary": "", "gemini_api_key_secondary": "", "groq_api_key": "",
        "cloud_tts_enabled": False, "gcp_project": ""}  # fmt: skip


def settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **{**BASE, **overrides})  # type: ignore[arg-type]


# --- Audio conversion ---


def test_webm_becomes_16k_mono_flac() -> None:
    flac = to_flac(WEBM)
    assert flac[:4] == b"fLaC"
    with av.open(io.BytesIO(flac)) as f:
        stream = f.streams.audio[0]
        assert (stream.rate, stream.layout.name) == (16000, "mono")


def test_garbage_is_bad_audio() -> None:
    with pytest.raises(BadAudio):
        to_flac(b"not audio at all")


# --- Provider order (Vertex first) ---


def test_vertex_comes_first_in_every_chain() -> None:
    s = settings(gcp_project="proj", gemini_api_key_primary="k", groq_api_key="g",
                 gemini_models="m1")  # fmt: skip
    assert [p.label for p in build_providers(s)] == [
        "vertex:m1", "gemini:primary:m1", "groq:openai/gpt-oss-120b",
    ]  # fmt: skip
    assert [p.label for p in build_stt_providers(s)] == [
        "stt-vertex:m1", "stt-gemini:primary:m1", "groq-stt:whisper-large-v3",
    ]  # fmt: skip
    tts_labels = [
        p.label for p in build_tts_providers(settings(gcp_project="proj", tts_models="t1"))
    ]
    assert tts_labels == ["vertex-tts:t1"]
    assert settings(gcp_project="proj").ai_ready and settings(gcp_project="proj").voice_ready


class FakeClient:
    """Stands in for google.genai.Client: records how it was built and what was sent."""

    made: ClassVar[list[dict]] = []

    def __init__(self, **kwargs: object) -> None:
        FakeClient.made.append(kwargs)
        self.sent: list = []
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, model: str, contents: list, config: object) -> SimpleNamespace:
        FakeClient.sent = contents  # type: ignore[assignment]
        return SimpleNamespace(text=FakeClient.reply)

    reply = '{"pieces": 5}'


@pytest.fixture
def fake_genai(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[FakeClient]]:
    FakeClient.made = []
    monkeypatch.setattr(providers.genai, "Client", FakeClient)
    yield FakeClient


def test_gemini_client_uses_vertex_without_key(fake_genai: type[FakeClient]) -> None:
    gemini_client("", "proj", "global", 6)
    gemini_client("key", "", "global", 6)
    vertex, studio = fake_genai.made
    assert vertex["vertexai"] is True and vertex["project"] == "proj"
    assert vertex["location"] == "global" and "api_key" not in vertex
    assert studio["api_key"] == "key" and "vertexai" not in studio


class Out(BaseModel):
    pieces: int


def test_vertex_provider_generates_with_fake_client(fake_genai: type[FakeClient]) -> None:
    provider = GeminiProvider("", "gemini-2.5-flash", 6, "vertex", "proj", "asia-south1")
    assert provider.generate("sys", "user", Out) == '{"pieces": 5}'
    assert fake_genai.made[0]["location"] == "asia-south1"


def test_gemini_stt_sends_flac(fake_genai: type[FakeClient]) -> None:
    fake_genai.reply = "  Rameshbhai pase thi 200 piece  "
    gem = GeminiSTT(GeminiProvider("", "m", 6, "vertex", "proj"))
    assert gem.transcribe(b"fLaC-bytes", ["Rameshbhai"]) == "Rameshbhai pase thi 200 piece"
    audio, prompt = fake_genai.sent
    assert audio.inline_data.mime_type == "audio/flac" and "Rameshbhai" in prompt
    fake_genai.reply = '{"pieces": 5}'


def test_groq_whisper(monkeypatch: pytest.MonkeyPatch) -> None:
    def ok(*args: object, **kwargs: object) -> httpx.Response:
        return httpx.Response(200, json={"text": " 200 piece mile "})

    monkeypatch.setattr(stt.httpx, "post", ok)
    whisper = GroqWhisper("key", "whisper-large-v3")
    assert whisper.transcribe(b"flac", ["Rameshbhai"]) == "200 piece mile"
    monkeypatch.setattr(stt.httpx, "post", lambda *a, **k: httpx.Response(429, text="slow"))
    with pytest.raises(QuotaError):
        whisper.transcribe(b"flac", [])

    def down(*args: object, **kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(stt.httpx, "post", down)
    with pytest.raises(ProviderError):
        whisper.transcribe(b"flac", [])


# --- Transcriber failover ---


class FakeSTT:
    def __init__(self, label: str, result: str | Exception) -> None:
        self.label, self.result, self.calls = label, result, 0

    def transcribe(self, flac: bytes, hints: list[str]) -> str:
        self.calls += 1
        assert flac[:4] == b"fLaC"  # providers always get converted audio
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_transcriber_fails_over_and_rests_providers() -> None:
    now = [0.0]
    quota, broken, empty = (
        FakeSTT("a", QuotaError("429")),
        FakeSTT("b", ProviderError("x")),
        FakeSTT("c", ""),
    )
    good = FakeSTT("d", "Sethji ne 400 diye")
    transcribe = Transcriber([quota, broken, empty, good], 60, clock=lambda: now[0])
    assert transcribe(WEBM, []) == "Sethji ne 400 diye"
    transcribe(WEBM, [])
    assert (quota.calls, broken.calls, empty.calls) == (1, 1, 2)  # resting, empty retried
    now[0] = 61
    transcribe(WEBM, [])
    assert quota.calls == 2 and broken.calls == 2


def test_transcriber_without_providers_or_all_failing() -> None:
    with pytest.raises(SttKeyMissing):
        Transcriber([], 60)(WEBM, [])
    with pytest.raises(SttFailed):
        Transcriber([FakeSTT("a", ProviderError("x"))], 60)(WEBM, [])


def test_get_transcriber_builds_from_settings() -> None:
    assert callable(get_transcriber())


# --- /compose/audio route ---


class Script:
    def __init__(self, result: str | Exception) -> None:
        self.result = result
        self.hints: list[str] = []

    def __call__(self, audio: bytes, hints: list[str]) -> str:
        self.hints = hints
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


RECEIVED = ParsedEvent(event_type="material_received", contractor_name="Rameshbhai",
                       item="Aari embroidery", pieces=200, rate_per_piece=3)  # fmt: skip


@pytest.fixture
def overrides(demo_client: TestClient) -> Iterator[dict]:
    deps: dict = {}
    app.dependency_overrides[get_extractor] = lambda: lambda text, names, items: RECEIVED
    app.dependency_overrides[get_transcriber] = lambda: deps["stt"]
    yield deps
    app.dependency_overrides.pop(get_extractor)
    app.dependency_overrides.pop(get_transcriber)


def post_audio(client: TestClient, data: bytes = WEBM, kind: str = "audio/webm") -> str:
    files = {"audio": ("voice.webm", data, kind)}
    return client.post("/compose/audio", files=files, headers=HOME).text


def test_audio_reaches_the_same_confirm_sheet(
    demo_client: TestClient, overrides: dict, session: Session
) -> None:
    said = "Rameshbhai pase thi 200 piece aari embroidery lidha, 3 rupiya bhaav"
    overrides["stt"] = script = Script(said)
    html = post_audio(demo_client)
    assert T["you_said"] in html and said in html and 'name="token"' in html
    assert "Rameshbhai" in script.hints  # her names help the transcription
    log = session.exec(select(VoiceLog).order_by(VoiceLog.id.desc())).first()  # type: ignore[union-attr]
    assert log is not None and log.source == "browser_audio" and log.stt_ms is not None
    assert log.raw_text == said


def test_typed_sentence_is_logged_as_dictated_or_typed(
    demo_client: TestClient, overrides: dict, session: Session
) -> None:
    html = demo_client.post("/compose", data={"text": "200 piece"}, headers=HOME).text
    assert T["you_said"] not in html
    log = session.exec(select(VoiceLog).order_by(VoiceLog.id.desc())).first()  # type: ignore[union-attr]
    assert log is not None and log.source == "wispr" and log.stt_ms is None


@pytest.mark.parametrize(
    ("data", "kind", "result", "key"),
    [
        (WEBM, "text/plain", "x", "err_audio_bad"),
        (b"", "audio/webm", "x", "err_audio_bad"),
        (b"0" * (stt.MAX_AUDIO_BYTES + 1), "audio/webm", "x", "err_audio_bad"),
        (WEBM, "audio/webm", SttKeyMissing(), "ai_key_missing"),
        (WEBM, "audio/mp4", SttFailed(), "err_say_again"),
    ],
    ids=["not-audio", "empty", "too-big", "no-key", "stt-failed"],
)
def test_audio_problems_show_a_notice(
    demo_client: TestClient, overrides: dict, data: bytes, kind: str, result: object, key: str
) -> None:
    overrides["stt"] = Script(result)  # type: ignore[arg-type]
    assert T[key] in post_audio(demo_client, data, kind)


def test_mic_turned_off_hides_link_and_route(
    demo_client: TestClient, overrides: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = demo_client.get("/").text
    assert T["mic_fallback"] in home and "/static/js/mic.js" in home
    assert T["wispr_help_title"] in home and "/settings/dictionary.csv" in home
    off = Settings(gemini_api_key_primary="k", in_app_mic=False)
    monkeypatch.setattr(web, "get_settings", lambda: off)
    monkeypatch.setattr(compose_router, "get_settings", lambda: off)
    home = demo_client.get("/").text
    assert T["mic_fallback"] not in home and "mic.js" not in home
    assert T["wispr_help_title"] in home  # Wispr Flow path always visible
    overrides["stt"] = Script("x")
    files = {"audio": ("voice.webm", WEBM, "audio/webm")}
    assert demo_client.post("/compose/audio", files=files).status_code == 404
