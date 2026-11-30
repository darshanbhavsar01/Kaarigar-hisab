"""Which batches the contractor has agreed to, through a shared Digital Parchi link.

Pure functions, no I/O. A batch is "verified" only if an agreed snapshot holds the
batch with exactly today's numbers; if any number moved since, it is "changed since
agreed", so an old agreement can never vouch for new numbers.
"""

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from enum import StrEnum

from app.ledger import engine as le

Fingerprint = tuple[str, ...]
# One agreed snapshot: batch id -> fingerprint of that batch when it was agreed.
Agreed = Mapping[int, Fingerprint]


class Verification(StrEnum):
    VERIFIED = "verified"
    CHANGED = "changed_since_agreed"
    NOT_SHARED = "not_shared"


def fingerprint(
    item: str, on: date | str, pieces_in: int, returned: int, rejected: int, rate: Decimal | str
) -> Fingerprint:
    """Canonical text form of the numbers that make up a batch's money."""
    day = on if isinstance(on, str) else on.isoformat()
    return (
        le.normalize_item(item), day, str(int(pieces_in)), str(int(returned)),
        str(int(rejected)), str(le.money(Decimal(rate))),
    )  # fmt: skip


def batch_fingerprint(b: le.BatchIn) -> Fingerprint:
    return fingerprint(b.item, b.on, b.pieces_in, le.returned(b), le.rejected(b), b.rate)


def batch_verification(
    current: Sequence[le.BatchIn], agreed: Sequence[Agreed]
) -> dict[int, Verification]:
    result: dict[int, Verification] = {}
    for b in current:
        now = batch_fingerprint(b)
        seen = [snap[b.id] for snap in agreed if b.id in snap]
        if now in seen:
            result[b.id] = Verification.VERIFIED
        elif seen:
            result[b.id] = Verification.CHANGED
        else:
            result[b.id] = Verification.NOT_SHARED
    return result


def verified_total(current: Sequence[le.BatchIn], agreed: Sequence[Agreed]) -> Decimal:
    """Earnings on batches whose current numbers the contractor agreed to."""
    status = batch_verification(current, agreed)
    total = sum(
        (le.earned(b) for b in current if status[b.id] == Verification.VERIFIED), Decimal(0)
    )
    return le.money(total)
