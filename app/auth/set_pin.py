"""Set a login PIN from the server: the first PIN of an ADMIN_PHONES number, or a new
PIN for someone who forgot hers (after checking it is really her, e.g. on a call).

    python -m app.auth.set_pin 98250 12345

Runs against DATABASE_URL, so point it at the production database to use it there.
"""

import getpass
import sys

from sqlmodel import Session

from app.auth.phones import display_phone, normalise_phone
from app.auth.pin_login import set_pin
from app.db import get_engine, init_db
from app.models import utcnow


def main(argv: list[str]) -> int:
    phone = normalise_phone(" ".join(argv))
    if phone is None:
        print("Usage: python -m app.auth.set_pin <10-digit Indian mobile number>")
        return 2
    pin = getpass.getpass("New 4-digit PIN: ")
    if pin != getpass.getpass("Again: "):
        print("The two PINs differ; nothing changed.")
        return 1
    init_db()
    with Session(get_engine()) as session:
        try:
            account = set_pin(session, phone, pin, utcnow())
        except ValueError as exc:
            print(exc)
            return 1
        print(f"PIN set for {display_phone(phone)} (role: {account.role or 'not chosen yet'}).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
