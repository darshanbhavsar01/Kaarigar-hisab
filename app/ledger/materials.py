"""Material issued with a batch (karkhana mode): what is still out, and when to flag it.

Pure functions, Decimal quantities, 100% covered by tests. A batch that is finished
(no pieces pending) while some of its material is neither back nor marked as used up is
flagged amber.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from app.ledger import engine as le


@dataclass(frozen=True)
class MaterialIn:
    id: int
    batch_id: int
    material: str
    unit: str
    quantity: Decimal
    returned: Decimal
    settled: bool = False

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise le.LedgerError("material quantity must be positive")
        if self.returned < 0 or self.returned > self.quantity:
            raise le.LedgerError("more material back than was given")


def outstanding(m: MaterialIn) -> Decimal:
    """Still with the karigar: zero once it is all back or he marked the rest as used."""
    return le.ZERO if m.settled else le.money(m.quantity - m.returned)


def check_return(m: MaterialIn, quantity: Decimal) -> None:
    if quantity <= 0:
        raise le.LedgerError("returned quantity must be positive")
    if quantity > outstanding(m):
        raise le.LedgerError("more material back than is out")


def unreturned(
    materials: Iterable[MaterialIn], batches: Mapping[int, le.BatchIn]
) -> list[MaterialIn]:
    """Material still out on batches that are finished (the amber alert)."""
    return [
        m
        for m in materials
        if outstanding(m) > 0 and m.batch_id in batches and le.pending(batches[m.batch_id]) == 0
    ]
