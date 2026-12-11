"""Signed, expiring tokens that carry compose state between requests.

Nothing is stored server-side until she confirms; the browser holds the token, and the
signature stops anyone from editing the numbers inside it.
"""

from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import ValidationError

from app.config import get_settings
from app.services.split import SplitPlan
from app.services.stack import PendingStack, Stack

MAX_AGE_S = 15 * 60


def _serializer(purpose: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt=f"compose-{purpose}")


def sign_stack(stack: Stack) -> str:
    return _serializer("stack").dumps(stack.model_dump(mode="json"))


def read_stack(token: str) -> Stack | None:
    try:
        return Stack.model_validate(_serializer("stack").loads(token, max_age=MAX_AGE_S))
    except (BadData, ValidationError):
        return None


def sign_pending(pending: PendingStack) -> str:
    return _serializer("pending-stack").dumps(pending.model_dump(mode="json"))


def read_pending(token: str) -> PendingStack | None:
    try:
        data = _serializer("pending-stack").loads(token, max_age=MAX_AGE_S)
        return PendingStack.model_validate(data)
    except (BadData, ValidationError):
        return None


def sign_split(plan: SplitPlan) -> str:
    return _serializer("split").dumps(plan.model_dump(mode="json"))


def read_split(token: str) -> SplitPlan | None:
    try:
        return SplitPlan.model_validate(_serializer("split").loads(token, max_age=MAX_AGE_S))
    except (BadData, ValidationError):
        return None
