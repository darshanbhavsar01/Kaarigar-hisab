"""Sentence -> ParsedActions (one or more events) via the LLM failover chain.
No business decisions here."""

from collections.abc import Callable

from app.ai.llm import AllProvidersFailed, NoProviderConfigured, get_chain
from app.ai.prompts import build_split_prompt, build_system_prompt
from app.schemas import ParsedActions, ParsedEvent, ParsedSplit

MAX_TEXT = 500

# (text, contractor names, item names) -> ParsedActions. A single ParsedEvent is also
# accepted (wrapped by ParsedActions.of). Routes depend on this type so
# tests can swap in a fake without any network.
Extractor = Callable[[str, list[str], list[str]], ParsedActions | ParsedEvent]
# (text, helper names she used before) -> ParsedSplit; swapped for a fake in tests.
SplitExtractor = Callable[[str, list[str]], ParsedSplit]


class ExtractionFailed(Exception):
    """Every provider failed; the UI asks her to say it again."""


class AIKeyMissing(ExtractionFailed):
    """No LLM key is configured (e.g. a fresh Docker run); the UI says so plainly."""


def extract(
    text: str, contractors: list[str], items: list[str], mode: str = "karigar", hint: str = ""
) -> ParsedActions:
    """`hint`: the event picture she tapped before speaking (it only helps, see prompts)."""
    system = build_system_prompt(contractors, items, mode, hint)
    try:
        return get_chain().generate(system, text[:MAX_TEXT], ParsedActions)
    except NoProviderConfigured as exc:
        raise AIKeyMissing from exc
    except AllProvidersFailed as exc:
        raise ExtractionFailed from exc


def get_extractor() -> Extractor:
    return extract


def extract_split(text: str, helpers: list[str]) -> ParsedSplit:
    try:
        return get_chain().generate(build_split_prompt(helpers), text[:MAX_TEXT], ParsedSplit)
    except NoProviderConfigured as exc:
        raise AIKeyMissing from exc
    except AllProvidersFailed as exc:
        raise ExtractionFailed from exc


def get_split_extractor() -> SplitExtractor:
    return extract_split
