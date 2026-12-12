"""Unexpected errors: a calm screen in her language, and one log line we can find again.

Every crash gets a short reference code. She sees the code; the log line carries the same
code with the path and traceback, written as JSON so Cloud Logging files it under the
right severity and Error Reporting groups repeats of the same bug.
"""

import json
import logging
import secrets
import sys
import traceback

from fastapi import Request
from fastapi.responses import HTMLResponse, Response
from sqlmodel import Session

from app import web
from app.db import get_engine

log = logging.getLogger("app.errors")

FALLBACK_LANG = "hinglish"
# Cloud Logging reads these as the entry's own fields instead of plain text.
_FIELDS = ("error_ref", "path", "method")


class JsonFormatter(logging.Formatter):
    """One JSON object per line: severity, message, extra fields, traceback."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
        }
        entry.update({k: getattr(record, k) for k in _FIELDS if hasattr(record, k)})
        if record.exc_info:
            # Error Reporting spots a Python traceback in "stack_trace".
            entry["stack_trace"] = "".join(traceback.format_exception(*record.exc_info))
        return json.dumps(entry, ensure_ascii=False, default=str)


def setup_logging(as_json: bool) -> None:
    """App loggers to stdout at INFO; JSON in production, readable text locally."""
    handler = logging.StreamHandler(sys.stdout)
    fmt = "%(levelname)s %(name)s: %(message)s"
    handler.setFormatter(JsonFormatter() if as_json else logging.Formatter(fmt))
    app_log = logging.getLogger("app")
    app_log.handlers[:] = [handler]
    app_log.setLevel(logging.INFO)
    app_log.propagate = False


def new_ref() -> str:
    """Six characters she can read out on the phone (no 0/O or 1/I mix-ups)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(6))


def _language(request: Request) -> str:
    """Her language if her book can still be read; the error may be the database itself."""
    try:
        with Session(get_engine()) as session:
            return web.cookie_worker(request, session).language
    except Exception:  # any failure here falls back, never raises again
        return FALLBACK_LANG


def server_error(request: Request, exc: Exception) -> Response:
    ref = new_ref()
    extra = {"error_ref": ref, "path": request.url.path, "method": request.method}
    log.error("unhandled error %s on %s", ref, request.url.path, exc_info=exc, extra=extra)

    hx = "HX-Request" in request.headers
    try:
        lang = _language(request)
        if hx:  # lands in the sheet slot every page has, above the nav
            reply = web.render(request, "partials/error_notice.html", lang, ref=ref)
            reply.headers.update({"HX-Retarget": "#sheet-root", "HX-Reswap": "innerHTML"})
        else:
            reply = web.render(request, "pages/error.html", lang, ref=ref)
        reply.status_code = 500
        return reply
    except Exception:  # the templates themselves may be what broke
        log.exception("error page failed for %s", ref, extra=extra)
        return HTMLResponse(f"Something went wrong. Code {ref}", status_code=500)
