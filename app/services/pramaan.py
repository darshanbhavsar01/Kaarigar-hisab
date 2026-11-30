""" "Aamdani Pramaan": a monthly income statement PDF she can give a lender or brand.

Numbers come from the ledger (last 30 days, same window as the Earnings screen). Each
PDF gets a code stored in IncomeProof, and /verify/{code} lets the reader check it.
"""

import datetime as dt
import secrets
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from fpdf import FPDF
from sqlmodel import Session

from app.i18n import Strings, format_date, get_strings
from app.i18n.numbers import format_inr
from app.ledger import engine as le
from app.models import IncomeProof, Worker
from app.services.earnings import earnings_view
from app.services.ledger_view import load_ledgers
from app.services.trust_view import acknowledgements

FONTS = Path(__file__).resolve().parent.parent / "assets" / "fonts"
DAYS = 30


@dataclass(frozen=True)
class ContractorLine:
    name: str
    items: str
    pieces: int
    earned: Decimal
    received: Decimal


def _lines(session: Session, worker_id: int, start: dt.date, end: dt.date) -> list[ContractorLine]:
    lines = []
    for x in load_ledgers(session, worker_id):
        pieces = sum(r.pieces for b in x.batch_inputs() for r in b.returns if start <= r.on <= end)
        earned = le.earnings_between(x.batch_inputs(), start, end)
        received = le.money(
            sum((p.amount for p in x.payments if start <= p.date <= end), Decimal(0))
        )
        if pieces or received:
            items = ", ".join(dict.fromkeys(b.item for b in x.batches))
            lines.append(ContractorLine(x.contractor.name, items, pieces, earned, received))
    return lines


def issue(session: Session, worker: Worker, today: dt.date) -> IncomeProof:
    """Record a new proof (the PDF itself is rebuilt from this record)."""
    assert worker.id is not None
    view = earnings_view(session, worker.id, "month", get_strings("en"), today)
    proof = IncomeProof(
        worker_id=worker.id, code=_new_code(),
        start=today - dt.timedelta(days=DAYS - 1), end=today, total=view.total,
        working_days=view.working_days,
    )  # fmt: skip
    session.add(proof)
    session.commit()
    return proof


def _new_code() -> str:
    return f"KH-{secrets.token_hex(3).upper()}-{secrets.token_hex(3).upper()}"


def _period(start: dt.date, end: dt.date) -> str:
    return f"{format_date(start, 'en')} {start.year} - {format_date(end, 'en')} {end.year}"


def _pdf() -> FPDF:
    pdf = FPDF(format="A4")
    for family, file in (("Noto", "NotoSans"), ("NotoGu", "NotoSansGujarati"),
                         ("NotoHi", "NotoSansDevanagari")):  # fmt: skip
        pdf.add_font(family, "", FONTS / f"{file}-Regular.ttf")
        pdf.add_font(family, "B", FONTS / f"{file}-Bold.ttf")
    pdf.set_fallback_fonts(["NotoGu", "NotoHi"])
    pdf.set_text_shaping(True)
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()
    return pdf


def label(key: str, lang: str) -> str:
    """English first (for the lender), then her language when it differs."""
    en, own = get_strings("en")[key], get_strings(lang)[key]
    return en if own == en else f"{en} / {own}"


def render(session: Session, worker: Worker, proof: IncomeProof, verify_url: str) -> bytes:
    lang = worker.language
    t = get_strings(lang)
    assert worker.id is not None
    lines = _lines(session, worker.id, proof.start, proof.end)
    pdf = _pdf()
    _header(pdf, worker, proof, lang)
    _totals(pdf, proof, lines, lang)
    _table(pdf, lines, lang)
    _acknowledged(pdf, session, worker.id, lang)
    _footer(pdf, t, lang, verify_url)
    return bytes(pdf.output())


def _header(pdf: FPDF, worker: Worker, proof: IncomeProof, lang: str) -> None:
    pdf.set_font("Noto", "B", 18)
    pdf.cell(0, 10, label("pramaan_title", lang), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Noto", "", 11)
    period = _period(proof.start, proof.end)
    rows = [
        (label("pramaan_name", lang), worker.name),
        (label("pramaan_area", lang), worker.area or "-"),
        (label("pramaan_period", lang), period),
        (label("pramaan_code", lang), proof.code),
    ]
    for key, value in rows:
        pdf.set_text_color(107, 104, 98)
        pdf.cell(70, 7, key)
        pdf.set_text_color(28, 27, 26)
        pdf.cell(0, 7, value, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)


def _totals(pdf: FPDF, proof: IncomeProof, lines: list[ContractorLine], lang: str) -> None:
    average = le.money(proof.total / proof.working_days) if proof.working_days else Decimal(0)
    received = le.money(sum((x.received for x in lines), Decimal(0)))
    boxes = [
        (label("pramaan_total", lang), format_inr(proof.total)),
        (label("pramaan_days", lang), str(proof.working_days)),
        (label("daily_average", lang), format_inr(average)),
        (label("pramaan_received", lang), format_inr(received)),
    ]
    width = (pdf.w - pdf.l_margin - pdf.r_margin) / 2
    for i, (key, value) in enumerate(boxes):
        x = pdf.l_margin + (i % 2) * width
        y = pdf.get_y() if i % 2 == 0 else pdf.get_y() - 18
        pdf.set_xy(x, y)
        pdf.set_font("Noto", "", 9)
        pdf.cell(width, 6, key)
        pdf.set_xy(x, y + 6)
        pdf.set_font("Noto", "B", 16)
        pdf.cell(width, 12, value, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)


def _table(pdf: FPDF, lines: list[ContractorLine], lang: str) -> None:
    pdf.set_font("Noto", "", 10)
    heads = [label(k, lang) for k in ("pramaan_contractor", "pramaan_work", "pramaan_pieces",
                                       "earned", "pramaan_received")]  # fmt: skip
    with pdf.table(col_widths=(28, 30, 14, 14, 14), text_align=("LEFT", "LEFT", "RIGHT", "RIGHT",
                                                                   "RIGHT")) as table:  # fmt: skip
        table.row(heads)
        for x in lines:
            table.row(
                [x.name, x.items, str(x.pieces), format_inr(x.earned), format_inr(x.received)]
            )
    pdf.ln(6)


def _acknowledged(pdf: FPDF, session: Session, worker_id: int, lang: str) -> None:
    """Honest wording: a contractor agreed through a shared link, not an identity check."""
    acks = acknowledgements(session, worker_id)
    if not acks:
        return
    pdf.ln(4)
    pdf.set_font("Noto", "B", 11)
    pdf.cell(0, 7, label("pramaan_ack_title", lang), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Noto", "", 10)
    en = get_strings("en")
    for a in acks:
        text = en["pramaan_ack"].format(
            contractor=a.contractor, acknowledged=format_inr(a.acknowledged),
            total=format_inr(a.earned), date=f"{format_date(a.agreed_on, 'en')} {a.agreed_on.year}",
        )  # fmt: skip
        pdf.multi_cell(0, 6, text, new_x="LMARGIN", new_y="NEXT")


def _footer(pdf: FPDF, t: Strings, lang: str, verify_url: str) -> None:
    pdf.set_font("Noto", "", 9)
    pdf.set_text_color(107, 104, 98)
    for key in ("pramaan_note",):
        pdf.multi_cell(0, 5, get_strings("en")[key], new_x="LMARGIN", new_y="NEXT")
        if lang != "en" and t[key] != get_strings("en")[key]:
            pdf.multi_cell(0, 5, t[key], new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_text_color(55, 48, 163)
    pdf.cell(0, 6, f"{get_strings('en')['pramaan_verify']}: {verify_url}", link=verify_url)
