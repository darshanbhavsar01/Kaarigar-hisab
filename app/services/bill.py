"""A plain bill PDF for one order (karkhana mode): items, money received, balance, and a
UPI QR for the balance. Not a GST or tax invoice, and it never says it is one.

All numbers come from app/ledger/orders.py via the order summary; the QR amount is the
ledger balance, never anything typed or extracted.
"""

import datetime as dt
import io

import segno
from fpdf import FPDF

from app.i18n import format_date
from app.i18n.numbers import format_inr
from app.ledger.engine import ZERO
from app.models import Worker
from app.services import upi
from app.services.karkhana_view import OrderSummary
from app.services.pramaan import _pdf, label


def bill_upi(worker: Worker, order: OrderSummary) -> str | None:
    """UPI link for the order balance, when he has a UPI ID and money is due."""
    if not worker.upi_id or order.balance <= 0 or not upi.valid_vpa(worker.upi_id):
        return None
    seller = worker.business_name or worker.name
    return upi.upi_uri(worker.upi_id, seller, order.balance, f"Order {order.id} {order.item}",
                       f"KHO{order.id}")  # fmt: skip


def render_bill(worker: Worker, order: OrderSummary, lang: str, today: dt.date) -> bytes:
    pdf = _pdf()
    _head(pdf, worker, order, lang, today)
    _lines(pdf, order, lang)
    uri = bill_upi(worker, order)
    if uri:
        _qr(pdf, uri, lang)
    pdf.ln(6)
    pdf.set_font("Noto", "", 9)
    pdf.multi_cell(0, 5, label("bill_note", lang), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def _date(day: dt.date) -> str:
    return f"{format_date(day, 'en')} {day.year}"


def _head(pdf: FPDF, worker: Worker, order: OrderSummary, lang: str, today: dt.date) -> None:
    pdf.set_font("Noto", "B", 18)
    pdf.cell(0, 10, worker.business_name or worker.name, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Noto", "", 12)
    pdf.cell(0, 8, label("bill_title", lang), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_font("Noto", "", 10)
    for key, value in (("bill_to", order.buyer), ("bill_date", _date(today)),
                       ("bill_order", f"#{order.id}"), ("bill_due", _date(order.due))):  # fmt: skip
        pdf.cell(55, 6, label(key, lang))
        pdf.cell(0, 6, value, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)


def _lines(pdf: FPDF, order: OrderSummary, lang: str) -> None:
    heads = [label(k, lang) for k in ("bill_item", "bill_qty", "bill_rate", "bill_amount")]
    with pdf.table(col_widths=(40, 14, 18, 20),
                   text_align=("LEFT", "RIGHT", "RIGHT", "RIGHT")) as table:  # fmt: skip
        table.row(heads)
        table.row([order.item, str(order.quantity), format_inr(order.sell_rate, always_paise=True),
                   format_inr(order.margin.revenue)])  # fmt: skip
    pdf.ln(3)
    pdf.set_font("Noto", "", 11)
    for key, amount in (("bill_total", order.margin.revenue), ("bill_received", order.received)):
        pdf.cell(130, 7, label(key, lang), align="R")
        pdf.cell(0, 7, format_inr(amount), align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Noto", "B", 14)
    pdf.cell(130, 9, label("bill_balance", lang), align="R")
    # An overpaid order shows ₹0 due, not a negative balance.
    pdf.cell(0, 9, format_inr(max(order.balance, ZERO)), align="R", new_x="LMARGIN", new_y="NEXT")


def _qr(pdf: FPDF, uri: str, lang: str) -> None:
    """PNG QR (segno writes PNG itself) so any UPI app on a phone can scan the bill."""
    image = io.BytesIO()
    segno.make(uri, error="m").save(image, kind="png", scale=8, border=2)
    image.seek(0)
    pdf.ln(4)
    pdf.set_font("Noto", "", 10)
    pdf.cell(0, 6, label("bill_scan", lang), new_x="LMARGIN", new_y="NEXT")
    pdf.image(image, w=45)
