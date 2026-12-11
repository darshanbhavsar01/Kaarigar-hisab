"""The app's idea of "today": always India time.

Cloud Run (and most CI) runs on UTC, so date.today() there is still yesterday between
midnight and 05:30 in India; a payment logged at 1 am would land on the wrong day and the
vasooli queue would count days from a different "today" than the ledger. India has no
daylight saving, so a fixed +05:30 offset is exact.
"""

import datetime as dt

IST = dt.timezone(dt.timedelta(hours=5, minutes=30), "IST")


def now() -> dt.datetime:
    return dt.datetime.now(IST)


def today() -> dt.date:
    return now().date()


def local_date(moment: dt.datetime) -> dt.date:
    """The India date of a stored timestamp (naive ones are UTC, as SQLite returns them)."""
    aware = moment if moment.tzinfo else moment.replace(tzinfo=dt.UTC)
    return aware.astimezone(IST).date()
