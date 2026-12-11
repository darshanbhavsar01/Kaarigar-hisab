"""The polite WhatsApp statement she sends to a contractor.

Factual and neutral by design: batches, payments and the balance. No alert wording,
no blame words, and deductions she did not agree to are not mentioned here.
"""

from urllib.parse import quote

from app.i18n import format_date, get_strings
from app.i18n.numbers import format_inr, format_percent
from app.ledger import alerts as al
from app.ledger import engine as le
from app.services.ledger_view import ContractorLedger, alert_text, batch_labels


def build_statement(
    ledger: ContractorLedger, worker_name: str, lang: str, upi_id: str | None = None
) -> str:
    t = get_strings(lang)
    lines = [
        t["stmt_greeting"].format(name=ledger.contractor.name),
        t["stmt_intro"].format(worker=worker_name),
        "",
        t["stmt_work"],
    ]
    for b in sorted(ledger.batch_inputs(), key=lambda b: (b.on, b.id)):
        rejected, pending, back = le.rejected(b), le.pending(b), le.handed_back(b)
        extra = (
            (t["stmt_rejected"].format(n=rejected) if rejected else "")
            + (t["stmt_handed_back"].format(n=back) if back else "")
            + (t["stmt_pending"].format(n=pending) if pending else "")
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
    ]
    if upi_id and s.due > 0:
        lines.append(t["stmt_upi"].format(upi=upi_id))
    lines += ["", t["stmt_thanks"]]
    return "\n".join(lines)


def build_link_message(ledger: ContractorLedger, worker_name: str, lang: str, url: str) -> str:
    """Short WhatsApp text for a Digital Parchi link: the balance and where to agree."""
    t = get_strings(lang)
    s = le.summarize(ledger.batch_inputs(), ledger.payment_inputs())
    summary = t["stmt_due"].format(amount=format_inr(s.due)) if s.due > 0 else t["stmt_settled"]
    return t["link_message"].format(
        contractor=ledger.contractor.name, worker=worker_name, summary=summary, link=url
    )


def build_private_note(ledger: ContractorLedger, worker_name: str, lang: str) -> str:
    """For her organiser only: the same totals plus what the polite statement leaves out
    (rejection share, rate cuts, kept material, deductions she did not agree to)."""
    t = get_strings(lang)
    s = le.summarize(ledger.batch_inputs(), ledger.payment_inputs())
    lines = [
        t["note_greeting"],
        t["note_intro"].format(worker=worker_name, contractor=ledger.contractor.name),
        "",
        t["stmt_total_work"].format(amount=format_inr(s.earned)),
        t["stmt_total_paid"].format(amount=format_inr(s.paid + s.agreed_deductions)),
        t["stmt_due"].format(amount=format_inr(s.due)) if s.due > 0 else t["stmt_settled"],
    ]
    if s.rejection_rate:
        lines.append(t["note_rejection"].format(rate=format_percent(s.rejection_rate)))
    if s.disputed_deductions:
        lines.append(t["note_disputed"].format(amount=format_inr(s.disputed_deductions)))
    issues = al.contractor_alerts(ledger.id, ledger.batch_inputs())
    if issues:
        labels = batch_labels(ledger, t)
        lines += ["", t["note_issues"], *("• " + alert_text(a, t, labels) for a in issues)]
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
