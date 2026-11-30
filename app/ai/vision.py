"""Reads a photo of the contractor's parchi (paper chit) into structured lines.

Same contract as text extraction: the model only transcribes what is written; Python
compares it with her ledger. The photo is processed in memory and never stored.
"""

from collections.abc import Callable

from pydantic import BaseModel, Field

from app.ai.extract import AIKeyMissing, ExtractionFailed
from app.ai.llm import AllProvidersFailed, NoProviderConfigured, get_chain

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
        return get_chain().generate(
            PARCHI_PROMPT.format(context=context), "Read this parchi.", ParchiData, (image, mime)
        )
    except NoProviderConfigured as exc:
        raise AIKeyMissing from exc
    except AllProvidersFailed as exc:
        raise ExtractionFailed from exc


def get_parchi_reader() -> ParchiReader:
    return read_parchi
