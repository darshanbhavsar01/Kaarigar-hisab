"""login pin instead of otp

Revision ID: c4a1e7d2b9f3
Revises: 93fdab455dee
Create Date: 2026-12-08 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "c4a1e7d2b9f3"
down_revision: str | None = "93fdab455dee"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("account", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("pin_hash", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("pin_failures", sa.Integer(), server_default="0", nullable=False)
        )
        batch_op.add_column(
            sa.Column("pin_locked_until", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True)
        )

    with op.batch_alter_table("otpchallenge", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_otpchallenge_phone"))
        batch_op.drop_index(batch_op.f("ix_otpchallenge_ip"))
        batch_op.drop_index(batch_op.f("ix_otpchallenge_created_at"))
    op.drop_table("otpchallenge")


def downgrade() -> None:
    op.create_table(
        "otpchallenge",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("phone", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("channel", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("provider", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("code_hash", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("status", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("ip", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("expires_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("verified_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("otpchallenge", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_otpchallenge_created_at"), ["created_at"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_otpchallenge_ip"), ["ip"], unique=False)
        batch_op.create_index(batch_op.f("ix_otpchallenge_phone"), ["phone"], unique=False)

    with op.batch_alter_table("account", schema=None) as batch_op:
        batch_op.drop_column("pin_locked_until")
        batch_op.drop_column("pin_failures")
        batch_op.drop_column("pin_hash")
