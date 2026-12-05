"""The phone number of someone in her book. It opens their WhatsApp chat directly and
lets them log in to the contractor portal to see the hisaab she sends them."""

from sqlmodel import Session

from app.auth.phones import normalise_phone
from app.models import Contractor


def set_phone(session: Session, contractor: Contractor, raw: str) -> str:
    """Returns "saved" or "invalid". An empty field removes the number."""
    if not raw.strip():
        contractor.phone = None
    else:
        phone = normalise_phone(raw)
        if phone is None:
            return "invalid"
        contractor.phone = phone
    session.add(contractor)
    session.commit()
    return "saved"
