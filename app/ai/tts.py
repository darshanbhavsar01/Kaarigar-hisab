"""Text -> spoken audio (WAV), cached by text hash.

Providers: Google Cloud Text-to-Speech when CLOUD_TTS_ENABLED=true, then Gemini TTS on
Vertex AI when GCP_PROJECT is set, then Gemini TTS on the AI Studio keys. Same failover
idea as llm.py: a quota error puts that provider on cooldown; any failure moves on.
"""

import hashlib
import io
import logging
import re
import time
import wave
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from google.genai import errors as genai_errors
from google.genai import types

from app.ai.providers import ProviderError, QuotaError, _classify, gemini_client
from app.config import Settings, get_settings

log = logging.getLogger(__name__)
CLOUD_VOICES = {"gu": "gu-IN", "hi": "hi-IN", "en": "en-IN"}
MAX_TEXT = 400
TTS_TIMEOUT_S = 30.0


class SpeechFailed(Exception):
    """No provider could speak this text right now."""


class TTSProvider(Protocol):
    @property
    def label(self) -> str: ...

    def synthesize(self, text: str, lang: str) -> bytes: ...


def pcm_to_wav(pcm: bytes, rate: int = 24000) -> bytes:
    """Gemini returns raw 16-bit mono PCM for some models; browsers need a WAV header."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buffer.getvalue()


def to_wav(data: bytes, mime: str) -> bytes:
    if "wav" in mime.lower():
        return data
    match = re.search(r"rate=(\d+)", mime)
    return pcm_to_wav(data, int(match.group(1)) if match else 24000)


@dataclass
class GeminiTTS:
    api_key: str
    model: str
    voice: str
    key_label: str
    project: str = ""  # set -> Vertex AI
    location: str = "global"

    @property
    def label(self) -> str:
        if self.project:
            return f"vertex-tts:{self.model}"
        return f"gemini-tts:{self.key_label}:{self.model}"

    def synthesize(self, text: str, lang: str) -> bytes:
        voice = types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self.voice)
        )
        config = types.GenerateContentConfig(
            response_modalities=["AUDIO"], speech_config=types.SpeechConfig(voice_config=voice)
        )
        # Keep a reference: a client that is garbage-collected closes before the call.
        client = gemini_client(self.api_key, self.project, self.location, TTS_TIMEOUT_S)
        try:
            response = client.models.generate_content(
                model=self.model, contents=text, config=config
            )
            part = response.candidates[0].content.parts[0].inline_data  # type: ignore[index,union-attr]
        except genai_errors.APIError as exc:
            raise _classify(exc.code, str(exc)) from exc
        except Exception as exc:  # empty candidates, timeouts
            raise ProviderError(str(exc)) from exc
        if part is None or not part.data:
            raise ProviderError("no audio")
        return to_wav(part.data, part.mime_type or "")


@dataclass
class CloudTTS:
    @property
    def label(self) -> str:
        return "cloud-tts"

    def synthesize(self, text: str, lang: str) -> bytes:  # pragma: no cover - needs billing
        from google.cloud import texttospeech as tts

        try:
            response = tts.TextToSpeechClient().synthesize_speech(
                input=tts.SynthesisInput(text=text),
                voice=tts.VoiceSelectionParams(language_code=CLOUD_VOICES.get(lang, "hi-IN")),
                audio_config=tts.AudioConfig(audio_encoding=tts.AudioEncoding.LINEAR16),
            )
        except Exception as exc:
            raise ProviderError(str(exc)) from exc
        return response.audio_content


class Speaker:
    """Cache first (memory, then disk), then providers in order with cooldowns."""

    def __init__(self, providers: list[TTSProvider], cache_dir: Path, cooldown_s: float) -> None:
        self.providers = providers
        self.cache_dir = cache_dir
        self.cooldown_s = cooldown_s
        self._memory: dict[str, bytes] = {}
        self._blocked_until: dict[str, float] = {}

    def audio(self, text: str, lang: str) -> bytes:
        key = speech_hash(text, lang)
        if key in self._memory:
            return self._memory[key]
        path = self.cache_dir / f"{key}.wav"
        if path.exists():
            data = path.read_bytes()
        else:
            data = self._synthesize(text[:MAX_TEXT], lang)
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self._memory[key] = data
        return data

    def _synthesize(self, text: str, lang: str) -> bytes:
        for provider in self.providers:
            if self._blocked_until.get(provider.label, 0) > time.monotonic():
                continue
            try:
                return provider.synthesize(text, lang)
            except QuotaError as exc:
                wait = min(max(exc.retry_after_s or 0, self.cooldown_s), 3600)
                self._blocked_until[provider.label] = time.monotonic() + wait
                log.warning("tts quota exhausted on %s", provider.label)
            except ProviderError:
                log.warning("tts failed on %s, failing over", provider.label)
        raise SpeechFailed


def speech_hash(text: str, lang: str) -> str:
    return hashlib.sha256(f"{lang}|{text}".encode()).hexdigest()[:32]


def build_tts_providers(settings: Settings) -> list[TTSProvider]:
    providers: list[TTSProvider] = [CloudTTS()] if settings.cloud_tts_enabled else []
    if settings.gcp_project:
        providers += [
            GeminiTTS(
                "",
                model,
                settings.tts_voice,
                "vertex",
                settings.gcp_project,
                settings.vertex_location,
            )
            for model in settings.tts_model_list
        ]
    for key_label, key in (
        ("secondary", settings.gemini_api_key_secondary),
        ("primary", settings.gemini_api_key_primary),
    ):
        if key:
            providers += [
                GeminiTTS(key, model, settings.tts_voice, key_label)
                for model in settings.tts_model_list
            ]
    return providers


@lru_cache
def get_speaker() -> Speaker:
    s = get_settings()
    return Speaker(build_tts_providers(s), Path(s.tts_cache_dir), s.llm_cooldown_s)
