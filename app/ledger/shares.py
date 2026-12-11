"""Her informal split of a batch with fellow workers, checked so it always tallies.

She took 300 pieces and says "150 Asha ko, 50 Meena ko, 20 Rekha ko, 80 Kamla ko": the
pieces shared out (now and earlier) may never exceed what she received, less anything
handed back unworked. 250 of 300 is fine; 350 of 300 is refused. Each helper's money is
her pieces x the batch rate. Pure functions; the contractor's book is never touched.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.ledger import engine as le


@dataclass(frozen=True)
class SplitCheck:
    limit: int  # pieces she can share out
    already: int  # shared out before this sentence
    asked: int  # shared out in this sentence

    @property
    def total(self) -> int:
        return self.already + self.asked

    @property
    def over(self) -> int:
        """How many pieces too many (0 when it tallies)."""
        return max(self.total - self.limit, 0)

    @property
    def left(self) -> int:
        """Pieces still with her after this split (never below zero)."""
        return max(self.limit - self.total, 0)

    @property
    def ok(self) -> bool:
        return self.over == 0


def shareable(batch: le.BatchIn) -> int:
    """What she can share: everything received, less pieces handed back unworked."""
    return batch.pieces_in - le.handed_back(batch)


def check_split(batch: le.BatchIn, earlier: Sequence[int], asked: Sequence[int]) -> SplitCheck:
    """Raises LedgerError for an empty split or a share that is not a positive count."""
    if not asked or any(n <= 0 for n in asked):
        raise le.LedgerError("every share needs a positive piece count")
    return SplitCheck(shareable(batch), sum(earlier), sum(asked))


def helper_amount(pieces: int, rate: Decimal) -> Decimal:
    """What a helper earns for her share, at the rate the contractor pays."""
    if pieces <= 0:
        raise le.LedgerError("pieces must be positive")
    return le.money(pieces * rate)
