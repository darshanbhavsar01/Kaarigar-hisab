"""Failover chain over LLM providers.

Order: Vertex AI Gemini across each Flash model (when GCP_PROJECT is set), then the
primary Gemini key across the same models, then the secondary key, then Groq. A
provider that returns 429 (quota) is skipped for a cooldown so later requests don't
waste time on it. Output is always validated by Pydantic;
invalid JSON counts as a failure and moves on to the next provider.
"""

import logging
import time
from collections.abc import Callable
from functools import lru_cache
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.ai.providers import GeminiProvider, GroqProvider, Image, ProviderError, QuotaError
from app.config import Settings, get_settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
# A daily quota says "retry in 21h"; check again hourly in case it resets sooner.
MAX_COOLDOWN_S = 3600.0


class Provider(Protocol):
    @property
    def label(self) -> str: ...

    def generate(self, system: str, user: str, schema: type[BaseModel]) -> str: ...


class AllProvidersFailed(Exception):
    """Every provider failed or was cooling down; the UI shows "Dobara boliye"."""


class NoProviderConfigured(AllProvidersFailed):
    """No AI key is set at all, so the UI can say that instead of "Dobara boliye"."""


class LLMChain:
    def __init__(
        self,
        providers: list[Provider],
        cooldown_s: float,
        total_budget_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.providers = providers
        self.cooldown_s = cooldown_s
        self.total_budget_s = total_budget_s
        self.clock = clock
        self._blocked_until: dict[str, float] = {}

    def generate(self, system: str, user: str, schema: type[T], image: Image | None = None) -> T:
        if not self.providers:
            raise NoProviderConfigured
        deadline = self.clock() + self.total_budget_s
        # Only pass `image` when there is one, so text-only providers keep a simple signature.
        extra = {"image": image} if image is not None else {}
        for provider in self.providers:
            if self.clock() >= deadline:
                break
            if self._blocked_until.get(provider.label, 0) > self.clock():
                continue
            try:
                return schema.model_validate_json(provider.generate(system, user, schema, **extra))
            except QuotaError as exc:
                wait = min(max(exc.retry_after_s or 0, self.cooldown_s), MAX_COOLDOWN_S)
                self._blocked_until[provider.label] = self.clock() + wait
                log.warning("quota exhausted on %s, failing over", provider.label)
            except ProviderError as exc:
                # A timeout or 5xx often repeats for a while (seen live: a model hanging
                # 10 s per request), so rest it briefly instead of retrying next time.
                self._blocked_until[provider.label] = self.clock() + self.cooldown_s
                log.warning("%s failed (%s), failing over", provider.label, type(exc).__name__)
            except ValidationError:
                log.warning("%s returned invalid JSON, failing over", provider.label)
        raise AllProvidersFailed


def build_providers(settings: Settings, timeout_s: float | None = None) -> list[Provider]:
    timeout = timeout_s or settings.llm_timeout_s
    providers: list[Provider] = []
    if settings.gcp_project:
        providers += [
            GeminiProvider(
                "",
                model,
                timeout,
                "vertex",
                settings.gcp_project,
                settings.vertex_location,
            )
            for model in settings.gemini_model_list
        ]
    keys = [
        ("primary", settings.gemini_api_key_primary),
        ("secondary", settings.gemini_api_key_secondary),
    ]
    for key_label, key in keys:
        if not key:
            continue
        for model in settings.gemini_model_list:
            providers.append(GeminiProvider(key, model, timeout, key_label))
    if settings.groq_api_key:
        providers.append(GroqProvider(settings.groq_api_key, settings.groq_model, timeout))
    return providers


@lru_cache
def get_chain() -> LLMChain:
    settings = get_settings()
    return LLMChain(build_providers(settings), settings.llm_cooldown_s, settings.llm_total_budget_s)


@lru_cache
def get_vision_chain() -> LLMChain:
    """The same providers with photo-sized time limits (Groq cannot read images)."""
    settings = get_settings()
    return LLMChain(
        build_providers(settings, settings.vision_timeout_s),
        settings.llm_cooldown_s,
        settings.vision_total_budget_s,
    )
