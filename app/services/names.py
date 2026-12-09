"""Names in her script: contractors, work types and her own name.

The stored `name` / `item` stays what she first said (matching, statements and the
contractor's side all use it). Screens and read-back in Gujarati or Hindi show the
display name for that script when there is one, and fall back to the stored name.
"""

import dataclasses
from typing import TYPE_CHECKING

from app.i18n import gu, hi
from app.ledger.engine import normalize_item
from app.models import Batch, Contractor, Worker

SCRIPT_LANGS = ("gu", "hi")
ITEM_TABLES = {"gu": gu.ITEM_NAMES, "hi": hi.ITEM_NAMES}

if TYPE_CHECKING:  # ledger_view imports this module
    from app.services.ledger_view import ContractorLedger


def _shown(row: Contractor | Worker, lang: str) -> str:
    own = getattr(row, f"display_name_{lang}", None) if lang in SCRIPT_LANGS else None
    return own or row.name


def contractor_name(contractor: Contractor, lang: str) -> str:
    return _shown(contractor, lang)


def worker_name(worker: Worker, lang: str) -> str:
    return _shown(worker, lang)


def item_name(item: str, lang: str) -> str:
    return ITEM_TABLES.get(lang, {}).get(normalize_item(item), item)


def spellings(contractor: Contractor) -> list[str]:
    """Every way her contractor's name may arrive from dictation (Latin or her script)."""
    found = [contractor.name, contractor.display_name_gu, contractor.display_name_hi]
    return list(dict.fromkeys(n for n in found if n))


def localized(ledgers: "list[ContractorLedger]", lang: str) -> "list[ContractorLedger]":
    """Copies of the ledgers with names and items in her script, for display only.

    The copies are new, detached rows, so nothing here can be written back to the DB.
    """
    if lang not in SCRIPT_LANGS:
        return ledgers
    return [_localize(x, lang) for x in ledgers]


def _localize(ledger: "ContractorLedger", lang: str) -> "ContractorLedger":
    c = ledger.contractor
    contractor = Contractor.model_validate({**c.model_dump(), "name": contractor_name(c, lang)})
    batches = [
        Batch.model_validate({**b.model_dump(), "item": item_name(b.item, lang)})
        for b in ledger.batches
    ]
    return dataclasses.replace(ledger, contractor=contractor, batches=batches)
