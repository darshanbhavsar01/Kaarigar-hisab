"""Read-back sentences, audio caching/failover and the /tts route (no network)."""

import io
import wave
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ai import tts
from app.ai.providers import ProviderError, QuotaError
from app.config import Settings
from app.i18n import get_strings, speech_lang, speech_strings
from app.i18n.numbers import speak_inr
from app.routers import media
from app.services import speech
from app.services.compose import PendingEvent
from app.web import read_tts_key, tts_key

HI = get_strings("hi")
GU = get_strings("gu")


@pytest.mark.parametrize(
    ("amount", "lang", "text"),
    [("640", "hi", "640 रुपये"), ("2.50", "hi", "2 रुपये 50 पैसे"), ("1340", "gu", "1340 રૂપિયા")],
)
def test_speak_inr(amount: str, lang: str, text: str) -> None:
    t = get_strings(lang)
    assert speak_inr(D(amount), t["speak_rupees"], t["speak_rupees_paise"]) == text


def test_hinglish_is_spoken_from_hindi_strings() -> None:
    assert speech_lang("hinglish") == "hi"
    assert speech_strings(get_strings("hinglish"))["_lang"] == "hi"
    assert speech_strings(GU)["_lang"] == "gu"


def test_contractor_and_total_sentences() -> None:
    assert speech.total_due(D("640"), HI) == "कुल 640 रुपये बाकी हैं।"
    assert speech.contractor("Rameshbhai", D("640"), 20, GU) == (
        "Rameshbhai ના 640 રૂપિયા બાકી છે. 20 પીસ બાકી છે."
    )
    assert speech.contractor("Sethji", D("0"), 0, HI) == "Sethji का हिसाब साफ़ है।"


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        ({"kind": "material_received", "pieces": 200, "item": "Aari", "rate": D("3")},
         "Rameshbhai से 200 पीस Aari, भाव 3 रुपये। सही है?"),
        ({"kind": "work_returned", "pieces": 180, "rejected_pieces": 20},
         "Rameshbhai को 180 पीस वापस। 20 रिजेक्ट। सही है?"),
        ({"kind": "rejected", "rejected_pieces": 5}, "5 रिजेक्ट। सही है?"),
        ({"kind": "payment", "amount": D("400"), "deduction": D("100")},
         "Rameshbhai से 400 रुपये मिले। 100 रुपये काटे। सही है?"),
    ],
)  # fmt: skip
def test_confirm_readback(event: dict, expected: str) -> None:
    assert speech.confirm(PendingEvent(log_id=1, **event), "Rameshbhai", HI) == expected


def test_tts_key_round_trip_and_tamper() -> None:
    key = tts_key("कुल 640 रुपये", "hi")
    assert read_tts_key(key) == ("कुल 640 रुपये", "hi")
    assert read_tts_key(key + "x") is None


# --- Audio ---


def test_pcm_is_wrapped_as_wav_and_wav_passes_through() -> None:
    wav = tts.to_wav(b"\x00\x00" * 240, "audio/L16;codec=pcm;rate=24000")
    with wave.open(io.BytesIO(wav)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getnframes()) == (24000, 1, 240)
    assert tts.to_wav(b"RIFF...", "audio/wav") == b"RIFF..."
    with wave.open(io.BytesIO(tts.to_wav(b"\x00\x00", "audio/l16"))) as w:
        assert w.getframerate() == 24000


class FakeVoice:
    def __init__(self, label: str, result: bytes | Exception) -> None:
        self.label, self.result, self.calls = label, result, 0

    def synthesize(self, text: str, lang: str) -> bytes:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_speaker_fails_over_and_caches(tmp_path: Path) -> None:
    busy = FakeVoice("a", QuotaError("429", retry_after_s=100))
    broken = FakeVoice("b", ProviderError("x"))
    good = FakeVoice("c", b"WAV")
    speaker = tts.Speaker([busy, broken, good], tmp_path, cooldown_s=60)
    assert speaker.audio("नमस्ते", "hi") == b"WAV"
    assert speaker.audio("नमस्ते", "hi") == b"WAV"  # memory cache
    assert good.calls == 1
    again = tts.Speaker([good], tmp_path, cooldown_s=60)
    assert again.audio("नमस्ते", "hi") == b"WAV" and good.calls == 1  # disk cache
    assert speaker.audio("दूसरा", "hi") == b"WAV"
    assert busy.calls == 1  # still cooling down


def test_speaker_raises_when_all_fail(tmp_path: Path) -> None:
    with pytest.raises(tts.SpeechFailed):
        tts.Speaker([FakeVoice("a", ProviderError("x"))], tmp_path, 60).audio("x", "hi")


def test_provider_order_secondary_key_first_and_cloud_optional() -> None:
    s = Settings(_env_file=None, gemini_api_key_primary="p", gemini_api_key_secondary="s",
                 tts_models="m1,m2")  # fmt: skip
    assert [p.label for p in tts.build_tts_providers(s)] == [
        "gemini-tts:secondary:m1", "gemini-tts:secondary:m2",
        "gemini-tts:primary:m1", "gemini-tts:primary:m2",
    ]  # fmt: skip
    cloud = Settings(_env_file=None, cloud_tts_enabled=True, tts_models="m1")
    assert [p.label for p in tts.build_tts_providers(cloud)] == ["cloud-tts"]


# --- Route ---


class FakeSpeaker:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.asked: list[tuple[str, str]] = []

    def audio(self, text: str, lang: str) -> bytes:
        self.asked.append((text, lang))
        if self.fail:
            raise tts.SpeechFailed
        return b"RIFFwav"


def test_tts_route(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSpeaker()
    monkeypatch.setattr(media, "get_speaker", lambda: fake)
    response = client.get("/tts", params={"key": tts_key("कुल 640 रुपये बाकी हैं।", "hi")})
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert fake.asked == [("कुल 640 रुपये बाकी हैं।", "hi")]
    assert client.get("/tts", params={"key": "forged"}).status_code == 404
    fake.fail = True
    assert client.get("/tts", params={"key": tts_key("x", "hi")}).status_code == 503


def test_home_suno_speaks_hindi_for_hinglish_worker(demo_client: TestClient) -> None:
    html = demo_client.get("/").text
    keys = [k for k in __import__("re").findall(r"/tts\?key=([^']+)'", html)]
    spoken = [read_tts_key(k) for k in keys]
    assert ("कुल 640 रुपये बाकी हैं।", "hi") in spoken
    assert all(lang == "hi" for _, lang in spoken)
