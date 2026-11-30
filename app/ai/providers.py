"""One class per LLM backend. Each turns (system, user, schema) into a JSON string.

Providers only talk to the network and translate failures into two exception types,
so the failover chain in `llm.py` can decide what to do without knowing any SDK.
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
Image = tuple[bytes, str]  # (data, mime type), e.g. a parchi photo
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="gemini")


class ProviderError(Exception):
    """The call failed; try the next provider."""


class QuotaError(ProviderError):
    """Rate limit or quota exhausted; skip this provider for a cooldown period."""

    def __init__(self, detail: str, retry_after_s: float | None = None) -> None:
        super().__init__(detail)
        # Gemini says how long to wait ("retryDelay": "78540s" for a daily limit).
        self.retry_after_s = retry_after_s


def gemini_client(api_key: str, project: str, location: str, timeout_s: float) -> genai.Client:
    """Vertex AI when a GCP project is given (service-account auth, no key), else AI Studio."""
    # The Gemini API rejects deadlines under 10 s.
    http = types.HttpOptions(timeout=int(max(timeout_s, 10.0) * 1000))
    if project:
        return genai.Client(vertexai=True, project=project, location=location, http_options=http)
    return genai.Client(api_key=api_key, http_options=http)


def call_gemini(
    client: genai.Client, model: str, contents: list, config: types.GenerateContentConfig,
    timeout_s: float,
) -> types.GenerateContentResponse:  # fmt: skip
    """One Gemini call with our own deadline, failures mapped to ProviderError."""
    call = _POOL.submit(client.models.generate_content, model=model, contents=contents,
                        config=config)  # fmt: skip
    try:
        # Gemini won't accept a deadline under 10 s, so we stop waiting ourselves; a
        # stalled model then fails over after timeout_s (the thread finishes on its own).
        return call.result(timeout=timeout_s)
    except FutureTimeout as exc:
        raise ProviderError(f"no answer in {timeout_s:.0f} s") from exc
    except genai_errors.APIError as exc:
        raise _classify(exc.code, str(exc)) from exc
    except Exception as exc:  # timeouts and connection errors
        raise ProviderError(str(exc)) from exc


@dataclass
class GeminiProvider:
    api_key: str
    model: str
    timeout_s: float
    key_label: str
    project: str = ""  # set -> Vertex AI
    location: str = "global"

    @property
    def label(self) -> str:
        if self.project:
            return f"vertex:{self.model}"
        return f"gemini:{self.key_label}:{self.model}"

    def client(self) -> genai.Client:
        return gemini_client(self.api_key, self.project, self.location, self.timeout_s)

    def generate(
        self, system: str, user: str, schema: type[BaseModel], image: Image | None = None
    ) -> str:
        # The schema goes in the instructions, not in response_schema: with schema-
        # constrained decoding (and thinking off) Gemini 2.5 Flash returned every optional
        # number as null on multi-action sentences. Pydantic still validates the reply,
        # and an invalid reply fails over to the next provider.
        config = types.GenerateContentConfig(
            system_instruction=f"{system}\n{schema_instruction(schema)}",
            temperature=0,
            response_mime_type="application/json",
            thinking_config=_thinking_for(self.model),
        )
        contents: list = [user]
        if image is not None:
            contents.insert(0, types.Part.from_bytes(data=image[0], mime_type=image[1]))
        response = call_gemini(self.client(), self.model, contents, config, self.timeout_s)
        if not response.text:
            raise ProviderError("empty response")
        return response.text


def schema_instruction(schema: type[BaseModel]) -> str:
    shape = json.dumps(schema.model_json_schema(), separators=(",", ":"))
    return f"Reply with one JSON object that matches this JSON Schema:\n{shape}"


def _thinking_for(model: str) -> types.ThinkingConfig:
    # Extraction is simple; minimal thinking keeps latency inside the per-call timeout.
    if model.startswith("gemini-2.5"):
        return types.ThinkingConfig(thinking_budget=0)
    return types.ThinkingConfig(thinking_level="low")


@dataclass
class GroqProvider:
    api_key: str
    model: str
    timeout_s: float

    @property
    def label(self) -> str:
        return f"groq:{self.model}"

    def generate(
        self, system: str, user: str, schema: type[BaseModel], image: Image | None = None
    ) -> str:
        if image is not None:
            raise ProviderError("this Groq model cannot read images")
        schema_text = json.dumps(schema.model_json_schema())
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": f"{system}\n\nReply with JSON only, matching "
                    f"this JSON Schema:\n{schema_text}",
                },
                {"role": "user", "content": user},
            ],
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            r = httpx.post(GROQ_URL, json=payload, headers=headers, timeout=self.timeout_s)
        except httpx.HTTPError as exc:
            raise ProviderError(str(exc)) from exc
        if r.status_code != 200:
            raise _classify(r.status_code, r.text[:200])
        return r.json()["choices"][0]["message"]["content"]


def _classify(status: int | None, detail: str) -> ProviderError:
    if status == 429:
        match = re.search(r"retryDelay'?\"?:\s*'?\"?(\d+)s", detail)
        return QuotaError(detail, float(match.group(1)) if match else None)
    return ProviderError(f"HTTP {status}: {detail}")
