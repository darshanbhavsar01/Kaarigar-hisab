"""Karkhana mode screens: orders, one order, its bill PDF, and sending the bill."""

import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.db import DbSession
from app.i18n import LANGUAGES, get_strings
from app.i18n.numbers import format_inr
from app.ledger.engine import ZERO, LedgerError
from app.models import Worker, utcnow
from app.services import events, karkhana_view, sharing, trust_view
from app.services.bill import render_bill
from app.services.karkhana_view import OrderDetail
from app.services.ledger_view import load_ledgers
from app.services.statements import whatsapp_link
from app.web import current_worker, render

router = APIRouter()
CurrentWorker = Annotated[Worker, Depends(current_worker)]
LANG_CODES = {code for code, _ in LANGUAGES}


def _owner(worker: Worker) -> int:
    """Only a karkhana book has orders."""
    if worker.mode != "karkhana" or worker.id is None:
        raise HTTPException(status_code=404)
    return worker.id


def _detail(session: DbSession, worker: Worker, order_id: int) -> OrderDetail:
    t = get_strings(worker.language)
    detail = karkhana_view.order_detail(
        load_ledgers(session, _owner(worker)), order_id, t, dt.date.today()
    )
    if detail is None:
        raise HTTPException(status_code=404)
    return detail


@router.get("/orders", response_class=HTMLResponse)
def orders(request: Request, worker: CurrentWorker, session: DbSession) -> HTMLResponse:
    rows = karkhana_view.all_orders(load_ledgers(session, _owner(worker)), dt.date.today())
    return render(request, "pages/orders.html", worker.language, nav="orders", orders=rows)


@router.get("/orders/{order_id}", response_class=HTMLResponse)
def order(
    request: Request, order_id: int, worker: CurrentWorker, session: DbSession
) -> HTMLResponse:
    detail = _detail(session, worker, order_id)
    t = get_strings(worker.language)
    reply = trust_view.order_reply(session, _owner(worker), order_id, detail.order.buyer, t)
    return render(request, "pages/order_detail.html", worker.language, nav="orders",
                  d=detail, reply=reply)  # fmt: skip


@router.get("/orders/{order_id}/bill.pdf")
def bill_pdf(order_id: int, worker: CurrentWorker, session: DbSession) -> Response:
    detail = _detail(session, worker, order_id)
    pdf = render_bill(worker, detail.order, worker.language, dt.date.today())
    disposition = f'inline; filename="bill-{order_id}.pdf"'
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": disposition})  # fmt: skip


@router.post("/orders/{order_id}/send")
def send_bill(
    request: Request, order_id: int, worker: CurrentWorker, session: DbSession,
    lang: Annotated[str, Form()] = "",
) -> RedirectResponse:  # fmt: skip
    """The bill link is created only when he taps Send; WhatsApp opens with it."""
    detail = _detail(session, worker, order_id)
    lang = lang if lang in LANG_CODES else worker.language
    link = sharing.create_bill_link(session, worker, detail.order, lang, utcnow())
    url = str(request.url_for("public_parchi", public_id=link.public_id))
    t, o = get_strings(lang), detail.order
    text = t["bill_message"].format(
        buyer=o.buyer, seller=worker.business_name or worker.name, item=o.item,
        quantity=o.quantity, balance=format_inr(max(o.balance, ZERO)), link=url,
    )  # fmt: skip
    buyer = next(x for x in load_ledgers(session, _owner(worker)) if x.id == o.buyer_id)
    return RedirectResponse(whatsapp_link(text, buyer.contractor.phone), status_code=303)


@router.post("/materials/{material_id}/settle")
def settle_material(
    material_id: int, worker: CurrentWorker, session: DbSession
) -> RedirectResponse:
    """The rest was used: that material stops counting as out with the karigar."""
    try:
        karigar_id = events.settle_material(session, _owner(worker), material_id, dt.date.today())
    except LedgerError as exc:
        raise HTTPException(status_code=404) from exc
    return RedirectResponse(f"/contractors/{karigar_id}", status_code=303)
