"""Live voice checks against real APIs. Run: pytest -m live -k voice"""

import pytest

from app.ai.extract import extract
from app.ai.llm import LLMChain, build_providers
from app.ai.stt import Transcriber, build_stt_providers
from app.ai.tts import Speaker, build_tts_providers
from app.config import get_settings


@pytest.mark.live
def test_voice_vertex_extracts(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    if not s.gcp_project:
        pytest.skip("GCP_PROJECT not set")
    vertex_only = [p for p in build_providers(s) if p.label.startswith("vertex:")]
    chain = LLMChain(vertex_only, s.llm_cooldown_s, s.llm_total_budget_s)
    monkeypatch.setattr("app.ai.extract.get_chain", lambda: chain)
    event = extract("Rameshbhai pase thi 200 piece lidha, 3 rupiya bhaav", ["Rameshbhai"], [])
    assert event.pieces == 200 and event.rate_per_piece == 3


@pytest.mark.live
def test_voice_round_trip_speech_to_text(tmp_path) -> None:
    """Speak a sentence with our TTS, then transcribe it back through the STT chain."""
    s = get_settings()
    if not (s.voice_ready and s.ai_ready):
        pytest.skip("needs TTS and STT keys")
    wav = Speaker(build_tts_providers(s), tmp_path, 60).audio(
        "Rameshbhai se do sau piece liye, teen rupaye bhaav.", "hi"
    )
    text = Transcriber(build_stt_providers(s), 60)(wav, ["Rameshbhai"])
    assert "200" in text or "दो सौ" in text or "do sau" in text.lower()
