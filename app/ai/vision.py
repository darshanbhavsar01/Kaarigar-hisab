"""Reads photos: a contractor's parchi (paper chit), or a page of her own register.

Same contract as text extraction: the model only transcribes what is written; Python
compares it with her ledger. The photo is processed in memory and never stored.
"""

from collections.abc import Callable

from pydantic import BaseModel, Field

from app.ai.extract import AIKeyMissing, ExtractionFailed
from app.ai.llm import AllProvidersFailed, NoProviderConfigured, get_vision_chain
from app.ai.prompts import build_system_prompt
from app.schemas import ParsedActions

MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}


class ParchiLine(BaseModel):
    item: str | None = None
    pieces: int | None = Field(None, description="pieces written on this line")
    rate_per_piece: float | None = None
    amount: float | None = Field(None, description="money written on this line")


class ParchiData(BaseModel):
    readable: bool = Field(True, description="false if the photo is not a parchi or unreadable")
    contractor_name: str | None = None
    date: str | None = Field(None, description="date as written, if any")
    lines: list[ParchiLine] = Field(default_factory=list)
    total_amount: float | None = None
    paid_amount: float | None = None


PARCHI_PROMPT = """\
The image is a handwritten or printed parchi (chit) a contractor gives a home-based
piece-rate worker in India. Text may be Gujarati, Hindi, English or mixed; digits may be
Gujarati digits, Devanagari digits or Latin digits.

Transcribe ONLY what is written:
- One entry in `lines` per work line: item (Latin script, e.g. "Aari embroidery"),
  pieces, rate_per_piece, amount. Leave a field null if it is not written.
- total_amount: the written total, if any. paid_amount: money written as paid/given.
- contractor_name in Latin script if written (e.g. "Rameshbhai").
- Never calculate, never fill in a number that is not on the paper.
- If the image is not a parchi or cannot be read, set readable=false.
{context}"""

ParchiReader = Callable[[bytes, str, list[str], list[str]], ParchiData]


def read_parchi(image: bytes, mime: str, contractors: list[str], items: list[str]) -> ParchiData:
    context = ""
    if contractors or items:
        context = f"Her contractors: {', '.join(contractors)}. Her items: {', '.join(items)}."
    try:
        return get_vision_chain().generate(
            PARCHI_PROMPT.format(context=context), "Read this parchi.", ParchiData, (image, mime)
        )
    except NoProviderConfigured as exc:
        raise AIKeyMissing from exc
    except AllProvidersFailed as exc:
        raise ExtractionFailed from exc


def get_parchi_reader() -> ParchiReader:
    return read_parchi


# --- Paper khata import: a page of her own register becomes ledger entries ---

MAX_REGISTER_ROWS = 10

REGISTER_PROMPT = """
THE INPUT IS A PHOTO of a page from the speaker's own paper register (khata), not a
sentence. Read it with the same rules and event types as above:
- One action per written entry row, in the order written, at most {limit}. Skip
  headings, running totals and crossed-out rows.
- date_said: the date written on the row exactly as written ("12/11", "12 Nov"), else
  the last date written above it on the page, else null.
- Names and items in Latin script. Never calculate, never fill in a number that is not
  written. A field that is not readable is null and goes in missing_fields.
- What the speaker said about the page (may be empty) tells whose page it is or what
  the rows are; a row without a name uses the name said there.
"""

RegisterReader = Callable[[bytes, str, str, list[str], list[str], str], ParsedActions]


def read_register(
    image: bytes, mime: str, said: str, contractors: list[str], items: list[str],
    mode: str = "karigar",
) -> ParsedActions:  # fmt: skip
    system = build_system_prompt(contractors, items, mode)
    system += REGISTER_PROMPT.format(limit=MAX_REGISTER_ROWS)
    user = f"What the speaker said about this page: {said}" if said else "Read this page."
    try:
        return get_vision_chain().generate(system, user, ParsedActions, (image, mime))
    except NoProviderConfigured as exc:
        raise AIKeyMissing from exc
    except AllProvidersFailed as exc:
        raise ExtractionFailed from exc


def get_register_reader() -> RegisterReader:
    return read_register
