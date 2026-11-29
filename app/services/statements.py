"""The polite WhatsApp statement she sends to a contractor.

Factual and neutral by design: batches, payments and the balance. No alert wording,
no blame words, and deductions she did not agree to are not mentioned here.
"""

from urllib.parse import quote

from app.i18n import format_date, get_strings
from app.i18n.numbers import format_inr
from app.ledger import engine as le
from app.services.ledger_view import ContractorLedger


def build_statement(ledger: ContractorLedger, worker_name: str, lang: str) -> str:
    t = get_strings(lang)
    lines = [
        t["stmt_greeting"].format(name=ledger.contractor.name),
        t["stmt_intro"].format(worker=worker_name),
        "",
        t["stmt_work"],
    ]
    for b in sorted(ledger.batch_inputs(), key=lambda b: (b.on, b.id)):
        rejected, pending = le.rejected(b), le.pending(b)
        extra = (t["stmt_rejected"].format(n=rejected) if rejected else "") + (
            t["stmt_pending"].format(n=pending) if pending else ""
        )
        lines.append("• " + t["stmt_batch"].format(
            date=format_date(b.on, lang), item=b.item, pieces_in=b.pieces_in,
            returned=le.returned(b), extra=extra, rate=format_inr(b.rate, always_paise=True),
        ))  # fmt: skip
    lines += _payment_lines(ledger, t, lang)
    s = le.summarize(ledger.batch_inputs(), ledger.payment_inputs())
    lines += [
        "",
        t["stmt_total_work"].format(amount=format_inr(s.earned)),
        t["stmt_total_paid"].format(amount=format_inr(s.paid + s.agreed_deductions)),
        t["stmt_due"].format(amount=format_inr(s.due)) if s.due > 0 else t["stmt_settled"],
        "",
        t["stmt_thanks"],
    ]
    return "\n".join(lines)


def _payment_lines(ledger: ContractorLedger, t: dict[str, str], lang: str) -> list[str]:
    if not ledger.payments:
        return []
    lines = ["", t["stmt_payments"]]
    for p in sorted(ledger.payments, key=lambda p: (p.date, p.id or 0)):
        line = t["stmt_payment"].format(date=format_date(p.date, lang), amount=format_inr(p.amount))
        if p.deduction_agreed and p.deduction_amount > 0:
            what = f"{format_inr(p.deduction_amount)} {p.deduction_reason or ''}".strip()
            line += t["stmt_deduction"].format(amount=what)
        lines.append("• " + line)
    return lines


def whatsapp_link(text: str, phone: str | None) -> str:
    """wa.me link; without a phone number WhatsApp lets her pick the chat."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    return f"https://wa.me/{digits}?text={quote(text)}"
