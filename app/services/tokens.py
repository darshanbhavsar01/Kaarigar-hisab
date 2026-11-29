"""Signed, expiring tokens that carry compose state between requests.

Nothing is stored server-side until she confirms; the browser holds the token, and the
signature stops anyone from editing the numbers inside it.
"""

from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import ValidationError

from app.config import get_settings
from app.services.compose import Draft, PendingEvent

MAX_AGE_S = 15 * 60


def _serializer(purpose: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt=f"compose-{purpose}")


def sign_draft(draft: Draft) -> str:
    return _serializer("draft").dumps(draft.model_dump(mode="json"))


def read_draft(token: str) -> Draft | None:
    try:
        return Draft.model_validate(_serializer("draft").loads(token, max_age=MAX_AGE_S))
    except (BadData, ValidationError):
        return None


def sign_pending(pending: PendingEvent) -> str:
    return _serializer("pending").dumps(pending.model_dump(mode="json"))


def read_pending(token: str) -> PendingEvent | None:
    try:
        return PendingEvent.model_validate(_serializer("pending").loads(token, max_age=MAX_AGE_S))
    except (BadData, ValidationError):
        return None
