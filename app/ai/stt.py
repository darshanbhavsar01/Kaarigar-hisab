"""Browser audio -> transcript, for phones without Wispr Flow.

Browsers record webm/opus (Chrome) or mp4/aac (iPhone); Gemini wants wav, mp3, aac, ogg
or flac. PyAV (ffmpeg inside the wheel) converts any of them to 16 kHz mono FLAC in
memory. Then: Gemini on Vertex AI, Gemini on the AI Studio keys, and Groq Whisper last.
The audio is never written to disk or stored.
"""

import io
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

import av
import httpx
from google.genai import types

from app.ai.providers import (
    GeminiProvider,
    ProviderError,
    QuotaError,
    _classify,
    call_gemini,
)
from app.config import Settings, get_settings

log = logging.getLogger(__name__)
MAX_AUDIO_BYTES = 2 * 1024 * 1024
SAMPLE_RATE = 16000
GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
STT_TIMEOUT_S = 15.0

STT_PROMPT = """\
Transcribe this voice note from a home-based worker in India exactly as spoken.
Keep the language and script she used: Gujarati in Gujarati script, Hindi in Devanagari,
Hinglish and English in Latin script. Do not translate, summarise or add anything.
Numbers as digits. Words she often says: {hints}.
Reply with the transcript only."""


class SttFailed(Exception):
    """No provider could transcribe this audio; the UI asks her to say it again."""


class SttKeyMissing(SttFailed):
    """No speech provider is configured at all."""


class BadAudio(SttFailed):
    """The upload is not audio we can decode."""


def to_flac(data: bytes) -> bytes:
    """Any browser recording -> 16 kHz mono FLAC bytes."""
    out = io.BytesIO()
    try:
        with av.open(io.BytesIO(data)) as source, av.open(out, "w", format="flac") as sink:
            stream = sink.add_stream("flac", rate=SAMPLE_RATE, layout="mono")
            resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
            for frame in source.decode(audio=0):
                for converted in resampler.resample(frame):
                    sink.mux(stream.encode(converted))
            for converted in resampler.resample(None):  # flush the resampler
                sink.mux(stream.encode(converted))
            sink.mux(stream.encode(None))  # flush the encoder
    except (av.FFmpegError, IndexError, ValueError) as exc:
        raise BadAudio(str(exc)) from exc
    flac = out.getvalue()
    if len(flac) < 100:
        raise BadAudio("no audio frames")
    return flac


class SttProvider(Protocol):
    @property
    def label(self) -> str: ...

    def transcribe(self, flac: bytes, hints: list[str]) -> str: ...


@dataclass
class GeminiSTT:
    gemini: GeminiProvider  # reuses its Vertex / AI Studio client and label

    @property
    def label(self) -> str:
        return f"stt-{self.gemini.label}"

    def transcribe(self, flac: bytes, hints: list[str]) -> str:
        prompt = STT_PROMPT.format(hints=", ".join(hints[:60]) or "-")
        contents = [types.Part.from_bytes(data=flac, mime_type="audio/flac"), prompt]
        config = types.GenerateContentConfig(temperature=0)
        response = call_gemini(
            self.gemini.client(), self.gemini.model, contents, config, self.gemini.timeout_s
        )
        return (response.text or "").strip()


@dataclass
class GroqWhisper:
    api_key: str
    model: str

    @property
    def label(self) -> str:
        return f"groq-stt:{self.model}"

    def transcribe(self, flac: bytes, hints: list[str]) -> str:
        files = {"file": ("voice.flac", flac, "audio/flac")}
        # Whisper's prompt nudges spellings of her names and craft words.
        data = {"model": self.model, "prompt": ", ".join(hints[:40]), "response_format": "json"}
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            r = httpx.post(GROQ_STT_URL, files=files, data=data, headers=headers,
                           timeout=STT_TIMEOUT_S)  # fmt: skip
        except httpx.HTTPError as exc:
            raise ProviderError(str(exc)) from exc
        if r.status_code != 200:
            raise _classify(r.status_code, r.text[:200])
        return str(r.json().get("text", "")).strip()


class Transcriber:
    """Converts once, then tries providers in order; quota or failure rests a provider."""

    def __init__(
        self, providers: list[SttProvider], cooldown_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:  # fmt: skip
        self.providers = providers
        self.cooldown_s = cooldown_s
        self.clock = clock
        self._blocked_until: dict[str, float] = {}

    def __call__(self, audio: bytes, hints: list[str]) -> str:
        if not self.providers:
            raise SttKeyMissing
        flac = to_flac(audio)
        for provider in self.providers:
            if self._blocked_until.get(provider.label, 0) > self.clock():
                continue
            try:
                text = provider.transcribe(flac, hints)
            except QuotaError as exc:
                wait = min(max(exc.retry_after_s or 0, self.cooldown_s), 3600)
                self._blocked_until[provider.label] = self.clock() + wait
                log.warning("stt quota exhausted on %s", provider.label)
                continue
            except ProviderError:
                self._blocked_until[provider.label] = self.clock() + self.cooldown_s
                log.warning("stt failed on %s, failing over", provider.label)
                continue
            if text:
                log.info("stt by %s", provider.label)
                return text
        raise SttFailed


def build_stt_providers(settings: Settings) -> list[SttProvider]:
    gemini: list[GeminiProvider] = []
    if settings.gcp_project:
        gemini += [
            GeminiProvider(
                "", m, STT_TIMEOUT_S, "vertex", settings.gcp_project, settings.vertex_location
            )
            for m in settings.gemini_model_list
        ]
    for label, key in (("primary", settings.gemini_api_key_primary),
                       ("secondary", settings.gemini_api_key_secondary)):  # fmt: skip
        if key:
            gemini += [
                GeminiProvider(key, m, STT_TIMEOUT_S, label) for m in settings.gemini_model_list
            ]
    providers: list[SttProvider] = [GeminiSTT(g) for g in gemini]
    if settings.groq_api_key:
        providers.append(GroqWhisper(settings.groq_api_key, settings.groq_stt_model))
    return providers


# (audio bytes, hint words) -> transcript. Routes depend on this type so tests can fake it.
Transcribe = Callable[[bytes, list[str]], str]


@lru_cache
def _transcriber() -> Transcriber:
    s = get_settings()
    return Transcriber(build_stt_providers(s), s.llm_cooldown_s)


def get_transcriber() -> Transcribe:
    return _transcriber()
