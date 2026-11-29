"""4-digit PIN for shared phones: hashing, checking, and a brake on guessing.

A 4-digit PIN has only 10,000 values, so the slow hash alone is not enough: after
MAX_ATTEMPTS wrong tries the worker is locked out for LOCKOUT_S. Attempts are kept in
memory, which is right for the single Cloud Run instance (max-instances 1); a restart
clears them, which is acceptable for this threat (someone else in the household).
"""

import hashlib
import hmac
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field

PIN_PATTERN = re.compile(r"^\d{4}$")
ITERATIONS = 200_000
MAX_ATTEMPTS = 5
LOCKOUT_S = 300


def valid_pin(pin: str) -> bool:
    return bool(PIN_PATTERN.match(pin))


def hash_pin(pin: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        _, iterations, salt, expected = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), int(iterations))
    except ValueError:
        return False
    return hmac.compare_digest(digest.hex(), expected)


@dataclass
class Attempts:
    failures: int = 0
    locked_until: float = 0.0


@dataclass
class PinGuard:
    """Counts wrong PINs per worker and locks them out for a while after too many."""

    clock: Callable[[], float] = time.monotonic
    _state: dict[int, Attempts] = field(default_factory=dict)

    def _now(self) -> float:
        return self.clock()

    def seconds_locked(self, worker_id: int) -> int:
        remaining = self._state.get(worker_id, Attempts()).locked_until - self._now()
        return max(int(remaining + 0.999), 0)

    def check(self, worker_id: int, pin: str, stored: str) -> bool | None:
        """True = correct, False = wrong, None = locked out (PIN not even checked)."""
        if self.seconds_locked(worker_id):
            return None
        if verify_pin(pin, stored):
            self._state.pop(worker_id, None)
            return True
        state = self._state.setdefault(worker_id, Attempts())
        state.failures += 1
        if state.failures >= MAX_ATTEMPTS:
            state.failures = 0
            state.locked_until = self._now() + LOCKOUT_S
        return False

    def tries_left(self, worker_id: int) -> int:
        return MAX_ATTEMPTS - self._state.get(worker_id, Attempts()).failures


guard = PinGuard()
