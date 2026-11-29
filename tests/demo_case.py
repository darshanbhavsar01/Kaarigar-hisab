"""Sunita ben's demo ledger (docs/PRODUCT.md section 7) as plain ledger inputs."""

from datetime import date
from decimal import Decimal as D

from app.ledger.engine import BatchIn, PaymentIn, RejectionIn, ReturnIn

RAMESH = 1
SETHJI = 2

RAMESH_BATCHES = (
    BatchIn(
        1, RAMESH, "Aari embroidery", 200, D("3.00"), date(2026, 11, 2),
        returns=(ReturnIn(180, date(2026, 11, 4)),),
        rejections=(RejectionIn(20, material_returned=False, on=date(2026, 11, 4)),),
    ),
    BatchIn(
        2, RAMESH, "Zari border", 150, D("4.00"), date(2026, 11, 5),
        returns=(ReturnIn(150, date(2026, 11, 9)),),
    ),
    BatchIn(
        3, RAMESH, "Aari embroidery", 100, D("2.50"), date(2026, 11, 10),
        returns=(ReturnIn(80, date(2026, 11, 12)),),
    ),
)  # fmt: skip

RAMESH_PAYMENTS = (
    PaymentIn(RAMESH, D("400"), date(2026, 11, 6)),
    PaymentIn(RAMESH, D("300"), date(2026, 11, 11)),
)

# Previous month, so November's fair-wage figure stays Rameshbhai-only (PLAN.md decision 2).
SETHJI_BATCHES = (
    BatchIn(
        4, SETHJI, "Agarbatti", 1000, D("0.50"), date(2026, 10, 20),
        returns=(ReturnIn(1000, date(2026, 10, 24)),),
    ),
)  # fmt: skip
SETHJI_PAYMENTS = (PaymentIn(SETHJI, D("500"), date(2026, 10, 25)),)

NOVEMBER_WORKING_DAYS = 5
