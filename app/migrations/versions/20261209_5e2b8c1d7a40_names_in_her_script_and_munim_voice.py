"""names in her script and munim voice setting

Revision ID: 5e2b8c1d7a40
Revises: c4a1e7d2b9f3
Create Date: 2026-12-09 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "5e2b8c1d7a40"
down_revision: str | None = "c4a1e7d2b9f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("worker", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("display_name_gu", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("display_name_hi", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("munim_autospeak", sa.Boolean(), server_default="0", nullable=False)
        )
    with op.batch_alter_table("contractor", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("display_name_gu", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("display_name_hi", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("contractor", schema=None) as batch_op:
        batch_op.drop_column("display_name_hi")
        batch_op.drop_column("display_name_gu")
    with op.batch_alter_table("worker", schema=None) as batch_op:
        batch_op.drop_column("munim_autospeak")
        batch_op.drop_column("display_name_hi")
        batch_op.drop_column("display_name_gu")
