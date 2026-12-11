"""Voice composer: sentence -> (ask-back | confirm sheet | notice) -> confirmed save.

Routes only move data between HTTP and services; every decision is in app/services.
"""

import time
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response

from app import clock
from app.ai.extract import AIKeyMissing, ExtractionFailed, Extractor, get_extractor
from app.ai.stt import MAX_AUDIO_BYTES, SttFailed, SttKeyMissing, Transcribe, get_transcriber
from app.ai.vision import (
    IMAGE_TYPES,
    MAX_IMAGE_BYTES,
    MAX_REGISTER_ROWS,
    RegisterReader,
    get_register_reader,
)
from app.config import get_settings
from app.db import DbSession
from app.i18n import get_strings, speech_strings
from app.ledger.engine import LedgerError
from app.models import VoiceLog, Worker
from app.schemas import MAX_ACTIONS, ParsedActions, ParsedEvent
from app.services import compose, coverage, dictionary, queries, sharing, stack, tokens
from app.services.confirm_view import build_confirm
from app.services.events import AlreadySaved, RepeatEntry, apply_many
from app.services.ledger_view import ContractorLedger, load_ledgers
from app.services.stack import PendingStack, Stack
from app.web import current_worker, render

router = APIRouter(prefix="/compose")
CurrentWorker = Annotated[Worker, Depends(current_worker)]
ExtractorDep = Annotated[Extractor, Depends(get_extractor)]
TranscribeDep = Annotated[Transcribe, Depends(get_transcriber)]
RegisterDep = Annotated[RegisterReader, Depends(get_register_reader)]
EVENT_TYPES = {"material_received", "work_returned", "rejected", "payment", "work_handed_back"}
# His book also has orders, buyers' money and order costs.
KARKHANA_TYPES = EVENT_TYPES | {
    "order_created", "work_given", "payment_received", "order_cost", "material_issued",
    "material_back",
}  # fmt: skip


@dataclass(frozen=True)
class Heard:
    """Where the sentence came from: the text box (Wispr Flow or typing) or the in-app
    mic. An audio transcript is shown back to her as "Aapne kaha: ..."."""

    source: str = "wispr"
    stt_ms: int | None = None
    transcript: str = ""


def _wid(worker: Worker) -> int:
    assert worker.id is not None
    return worker.id


def _notice(request: Request, worker: Worker, key: str, severity: str = "info") -> HTMLResponse:
    text = get_strings(worker.language)[key]
    return render(request, "partials/compose_notice.html", worker.language, text=text,
                  severity=severity)  # fmt: skip


def _record(
    session: DbSession, worker: Worker, text: str, parsed: ParsedActions | None, heard: Heard
) -> int:
    """Audit trail: every transcript and parse is kept, confirmed or not."""
    kinds = [a.event_type for a in parsed.actions] if parsed else []
    log = VoiceLog(
        worker_id=_wid(worker), raw_text=text,
        event_type=(kinds[0] if len(kinds) == 1 else "multi") if kinds else None,
        parsed_json=parsed.model_dump_json() if parsed else None, source=heard.source,
        stt_ms=heard.stt_ms,
    )  # fmt: skip
    session.add(log)
    session.commit()
    assert log.id is not None
    return log.id


def _render_outcome(
    request: Request, worker: Worker, current: Stack, ledgers: list[ContractorLedger],
    heard: str = "", unclear: bool = False,
) -> HTMLResponse:  # fmt: skip
    """One question (with "2 / 3" when several actions), the confirm sheet, or a notice.
    `unclear`: her last answer had no clear number, so the same question comes again."""
    t, lang = get_strings(worker.language), worker.language
    match stack.resolve_stack(current, ledgers, t):
        case stack.StackAsk(ask=ask, index=i, total=n):
            asking = current.model_copy(update={"asking": i, "asking_field": ask.field})
            step = t["ask_step"].format(i=i + 1, n=n) if n > 1 else ""
            return render(request, "partials/compose_ask.html", lang, ask=ask, step=step,
                          draft=tokens.sign_stack(asking), heard=heard or current.text,
                          kind=current.drafts[i].event.event_type, unclear=unclear,
                          spoken=_spoken_question(current, ledgers, t, ask.question),
                          numeric=ask.field in stack.NUMERIC_FIELDS)  # fmt: skip
        case stack.StackReady(steps=steps, final=final):
            pending = PendingStack(log_id=current.log_id, items=[s.pending for s in steps])
            note, warning = _sheet_note(current, t), _unplaced_warning(current, t)
            token = tokens.sign_pending(pending)
            view = build_confirm(steps, t, lang, token, current.text, note=note, final=final,
                                 warning=warning)  # fmt: skip
            return render(request, "partials/confirm_sheet.html", lang, c=view, heard=heard)
        case compose.Notice() as notice:
            return render(request, "partials/compose_notice.html", lang, text=notice.text,
                          severity=notice.severity)  # fmt: skip


def _spoken_question(
    current: Stack, ledgers: list[ContractorLedger], t: dict[str, str], shown: str
) -> str:
    """The same question in the voice's language (Hinglish is spoken from Hindi)."""
    ts = speech_strings(t)
    if ts["_lang"] == t["_lang"]:
        return shown
    again = stack.resolve_stack(current, ledgers, ts)
    return again.ask.question if isinstance(again, stack.StackAsk) else shown


def _sheet_note(current: Stack, t: dict[str, str]) -> str | None:
    if current.rows_cut:
        return t["khata_rows_cut"].format(n=MAX_REGISTER_ROWS, cut=current.rows_cut)
    return t["question_skipped"] if current.question_skipped else None


def _unplaced_warning(current: Stack, t: dict[str, str]) -> tuple[str, str] | None:
    """(shown, spoken) when a number she said went into no entry; a photo has no sentence."""
    if current.source == "photo":
        return None
    missed = coverage.unplaced_numbers(current.text, [d.event for d in current.drafts])
    if not missed:
        return None
    numbers = ", ".join(missed)
    return (t["warn_unplaced"].format(numbers=numbers),
            speech_strings(t)["warn_unplaced"].format(numbers=numbers))  # fmt: skip


def _names_items(ledgers: list[ContractorLedger]) -> tuple[list[str], list[str]]:
    names = [x.contractor.name for x in ledgers]
    return names, list(dict.fromkeys(b.item for x in ledgers for b in x.batches))


def _process(
    request: Request, worker: Worker, session: DbSession, extractor: Extractor, text: str,
    draft: str, heard: Heard, hint: str = "",
) -> HTMLResponse:  # fmt: skip
    """One sentence, typed, dictated or transcribed, through the same pipeline."""
    previous = tokens.read_stack(draft) if draft else None
    ledgers = load_ledgers(session, _wid(worker))
    if previous is not None and (len(previous.drafts) > 1 or previous.source == "photo"):
        # An answer to one of several actions is read for that field only; extracting
        # the whole sentence again could reorder or merge the actions.
        t = get_strings(worker.language)
        updated = stack.typed_answer(previous, text, ledgers, t, clock.today())
        return _render_outcome(request, worker, updated or previous, ledgers, heard.transcript)
    # An answer given after a question is read together with the original sentence.
    full = f"{previous.text}. {text}" if previous else text
    try:
        # Only karkhana mode passes `mode`, so simple extractors (and test fakes) that
        # take (text, names, items) keep working for her book.
        extra = {"mode": "karkhana"} if worker.mode == "karkhana" else {}
        if hint in EVENT_TYPES and worker.mode != "karkhana":
            extra["hint"] = hint  # the picture she tapped; passed only when there is one
        parsed = ParsedActions.of(extractor(full, *_names_items(ledgers), **extra))
    except AIKeyMissing:
        _record(session, worker, full, None, heard)
        return _notice(request, worker, "ai_key_missing", "warning")
    except ExtractionFailed:
        _record(session, worker, full, None, heard)
        return _notice(request, worker, "err_say_again", "warning")
    log_id = _record(session, worker, full, parsed, heard)
    earlier = previous.drafts[0] if previous and previous.drafts else None
    current = stack.new_stack(full, log_id, _events(parsed, worker.mode), earlier, worker.mode)
    return _start(request, worker, session, current, parsed, ledgers, heard)


def _events(parsed: ParsedActions, mode: str) -> list[ParsedEvent]:
    wanted = KARKHANA_TYPES if mode == "karkhana" else EVENT_TYPES
    return [a for a in parsed.actions if a.event_type in wanted]


def _start(
    request: Request, worker: Worker, session: DbSession, current: Stack,
    parsed: ParsedActions, ledgers: list[ContractorLedger], heard: Heard,
) -> HTMLResponse:  # fmt: skip
    """Ledger events become a stack; a question alone is answered; else say it again."""
    t, lang = get_strings(worker.language), worker.language
    questions = [a for a in parsed.actions if a.event_type == "query"]
    if not current.drafts and questions:
        day = clock.today()
        reply = queries.answer(session, _wid(worker), questions[0], t, day, current.text,
                               worker.mode)  # fmt: skip
        return render(request, "partials/query_answer.html", lang, a=reply,
                      heard=heard.transcript)  # fmt: skip
    if not current.drafts:
        return _notice(request, worker, "err_not_understood")
    if len(current.drafts) > MAX_ACTIONS:
        return _notice(request, worker, "err_too_many_actions", "warning")
    current = current.model_copy(update={"question_skipped": bool(questions)})
    return _render_outcome(request, worker, current, ledgers, heard.transcript)


@router.post("", response_class=HTMLResponse)
def submit(
    request: Request, worker: CurrentWorker, session: DbSession, extractor: ExtractorDep,
    text: Annotated[str, Form()] = "", draft: Annotated[str, Form()] = "",
    hint: Annotated[str, Form()] = "",
) -> HTMLResponse:  # fmt: skip
    """`hint`: the event picture tapped before speaking (Listening screen), if any."""
    text = text.strip()
    if not text:
        return _notice(request, worker, "err_empty")
    return _process(request, worker, session, extractor, text, draft, Heard(), hint)


@router.post("/reply", response_class=HTMLResponse)
def reply(
    request: Request, worker: CurrentWorker, session: DbSession, extractor: ExtractorDep,
    draft: Annotated[str, Form()], pad: Annotated[str, Form()] = "",
    said: Annotated[str, Form()] = "",
) -> HTMLResponse:  # fmt: skip
    """Her answer on the Ask screen: digits from the number pad, or what she said.
    A number is read here in Python, never by the AI; no clear number asks again."""
    current = tokens.read_stack(draft)
    if current is None:
        return _notice(request, worker, "err_expired", "warning")
    text = (pad or said).strip()
    ledgers = load_ledgers(session, _wid(worker))
    if current.asking_field not in stack.NUMERIC_FIELDS:
        if not text:
            return _render_outcome(request, worker, current, ledgers)
        return _process(request, worker, session, extractor, text, draft, Heard())
    t = get_strings(worker.language)
    updated = stack.typed_answer(current, text, ledgers, t, clock.today())
    if updated is None:
        return _render_outcome(request, worker, current, ledgers, unclear=True)
    return _render_outcome(request, worker, updated, ledgers)


def _read_audio(audio: UploadFile) -> bytes | None:
    data = audio.file.read(MAX_AUDIO_BYTES + 1)
    kind = (audio.content_type or "").split(";")[0].strip()
    if not kind.startswith("audio/") or not data or len(data) > MAX_AUDIO_BYTES:
        return None
    return data


@router.post("/audio", response_class=HTMLResponse)
def submit_audio(
    request: Request, worker: CurrentWorker, session: DbSession, extractor: ExtractorDep,
    transcribe: TranscribeDep, audio: UploadFile, draft: Annotated[str, Form()] = "",
) -> HTMLResponse:  # fmt: skip
    """Fallback for phones without Wispr Flow: audio -> transcript -> same pipeline.
    The audio is only held in memory for this request."""
    if not get_settings().in_app_mic:
        raise HTTPException(status_code=404)
    data = _read_audio(audio)
    if data is None:
        return _notice(request, worker, "err_audio_bad", "warning")
    hints = dictionary.words(*_names_items(load_ledgers(session, _wid(worker))))
    started = time.perf_counter()
    try:
        text = transcribe(data, hints)
    except SttKeyMissing:
        return _notice(request, worker, "ai_key_missing", "warning")
    except SttFailed:
        return _notice(request, worker, "err_say_again", "warning")
    heard = Heard("browser_audio", round((time.perf_counter() - started) * 1000), text)
    return _process(request, worker, session, extractor, text, draft, heard)


@router.post("/khata", response_class=HTMLResponse)
def khata(
    request: Request, worker: CurrentWorker, session: DbSession, reader: RegisterDep,
    photo: UploadFile, said: Annotated[str, Form()] = "",
) -> HTMLResponse:  # fmt: skip
    """A photo of her register page -> the same questions and stacked confirm sheet as a
    sentence (at most 10 rows). The photo is only held in memory for this request."""
    data = photo.file.read(MAX_IMAGE_BYTES + 1)
    if photo.content_type not in IMAGE_TYPES or not data or len(data) > MAX_IMAGE_BYTES:
        return _notice(request, worker, "parchi_bad_file", "warning")
    said = " ".join(said.split())[:300]
    ledgers = load_ledgers(session, _wid(worker))
    try:
        parsed = reader(data, photo.content_type, said, *_names_items(ledgers), worker.mode)
    except AIKeyMissing:
        return _notice(request, worker, "ai_key_missing", "warning")
    except ExtractionFailed:
        return _notice(request, worker, "err_say_again", "warning")
    log_id = _record(session, worker, f"[khata photo] {said}".strip(), parsed, Heard("photo"))
    rows = _events(parsed, worker.mode)
    if not rows:
        return _notice(request, worker, "khata_nothing", "warning")
    current = stack.new_stack(said, log_id, rows[:MAX_REGISTER_ROWS], None, worker.mode)
    cut = max(len(rows) - MAX_REGISTER_ROWS, 0)
    current = current.model_copy(update={"source": "photo", "rows_cut": cut})
    return _render_outcome(request, worker, current, ledgers)


@router.post("/answer", response_class=HTMLResponse)
def answer(
    request: Request, worker: CurrentWorker, session: DbSession,
    draft: Annotated[str, Form()], field: Annotated[str, Form()], value: Annotated[str, Form()],
) -> HTMLResponse:  # fmt: skip
    current = tokens.read_stack(draft)
    if current is None:
        return _notice(request, worker, "err_expired", "warning")
    try:
        updated = stack.answer(current, field, value)
    except (ValueError, IndexError) as exc:
        raise HTTPException(status_code=400) from exc
    ledgers = load_ledgers(session, _wid(worker))
    return _render_outcome(request, worker, updated, ledgers)


@router.post("/confirm", response_class=HTMLResponse)
def confirm(
    request: Request, worker: CurrentWorker, session: DbSession,
    token: Annotated[str, Form()], keep: Annotated[list[int] | None, Form()] = None,
    agreed: Annotated[list[int] | None, Form()] = None,
    deduction_agreed: Annotated[str, Form()] = "",
    again: Annotated[list[int] | None, Form()] = None,
) -> Response:  # fmt: skip
    """Saves the actions still ticked on the sheet ("keep"), all or nothing. `agreed`
    lists the actions whose deduction she accepts; `again` the ones she says are new
    although the same entry is already saved."""
    pending = tokens.read_pending(token)
    if pending is None:
        return _notice(request, worker, "err_expired", "warning")
    items = pending.items
    if len(items) > 1:
        items = [p for p in items if p.slot in set(keep or [])]
    if not items:
        return _notice(request, worker, "err_nothing_kept", "warning")
    broken = stack.broken_dependency(pending.items, {p.slot for p in items})
    if broken is not None:  # say exactly which entries belong together; save nothing
        text = get_strings(worker.language)["err_depends"].format(
            i=broken[0] + 1, base=broken[1] + 1
        )
        return render(request, "partials/compose_notice.html", worker.language, text=text,
                      severity="warning")  # fmt: skip
    ok = set(agreed or []) | ({pending.items[0].slot} if deduction_agreed == "yes" else set())
    try:
        today = clock.today()
        apply_many(session, _wid(worker), pending.log_id, [(p, p.slot in ok) for p in items],
                   today, frozenset(again or []))  # fmt: skip
        sharing.settle_claim_for_log(session, pending.log_id)
    except AlreadySaved:
        pass  # a double tap: the first one already saved it
    except RepeatEntry as exc:
        session.rollback()
        text = get_strings(worker.language)["err_repeat"].format(i=exc.slot + 1)
        notice = render(request, "partials/compose_notice.html", worker.language, text=text,
                        severity="warning", keep_sheet=True)  # fmt: skip
        notice.headers["HX-Retarget"] = "#sheet-error"  # the sheet stays open above it
        return notice
    except LedgerError:
        session.rollback()
        return _notice(request, worker, "err_save_failed", "warning")
    # Reload the page she is on so every number on it is fresh; the toast reads ?saved=1.
    path = urlparse(request.headers.get("HX-Current-URL", "/")).path
    path = path if path.startswith("/") and not path.startswith("//") else "/"
    return Response(status_code=204, headers={"HX-Redirect": f"{path}?saved=1"})
