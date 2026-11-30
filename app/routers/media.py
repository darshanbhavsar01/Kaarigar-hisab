"""Spoken audio for "Suno" and the WhatsApp statement preview."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from app.ai.tts import SpeechFailed, get_speaker
from app.db import DbSession
from app.i18n import LANGUAGES
from app.models import Worker
from app.services.ledger_view import load_ledgers
from app.services.statements import (
    build_link_message,
    build_private_note,
    build_statement,
    whatsapp_link,
)
from app.web import current_worker, read_tts_key, render

router = APIRouter()
CurrentWorker = Annotated[Worker, Depends(current_worker)]
LANG_CODES = {code for code, _ in LANGUAGES}


@router.get("/tts")
def tts(key: str) -> Response:
    decoded = read_tts_key(key)
    if decoded is None:
        raise HTTPException(status_code=404)
    try:
        audio = get_speaker().audio(*decoded)
    except SpeechFailed as exc:
        raise HTTPException(status_code=503) from exc
    return Response(
        audio, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"}
    )


@router.get("/share/{contractor_id}", response_class=HTMLResponse)
def share(
    request: Request, contractor_id: int, worker: CurrentWorker, session: DbSession,
    lang: str = "", to: str = "",
) -> HTMLResponse:  # fmt: skip
    assert worker.id is not None
    ledger = next((x for x in load_ledgers(session, worker.id) if x.id == contractor_id), None)
    if ledger is None:
        raise HTTPException(status_code=404)
    statement_lang = lang if lang in LANG_CODES else worker.language
    private = to == "organiser"
    text = (
        build_private_note(ledger, worker.name, statement_lang)
        if private
        else build_statement(ledger, worker.name, statement_lang, worker.upi_id)
    )
    # Preview only: the real link (and its id) is made when she taps Send.
    preview_url = f"{request.base_url}p/…"
    return render(
        request, "pages/share.html", worker.language, nav="contractors",
        contractor=ledger.contractor, text=text, statement_lang=statement_lang,
        languages=LANGUAGES, private=private,
        link=whatsapp_link(text, None if private else ledger.contractor.phone),
        link_text=build_link_message(ledger, worker.name, statement_lang, preview_url),
    )  # fmt: skip
