"""one name per book, hand-backs and work shares

Revision ID: 7c3e9a1f2b64
Revises: 5e2b8c1d7a40
Create Date: 2026-12-12 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

from app.models import dedupe_keys

revision: str = "7c3e9a1f2b64"
down_revision: str | None = "5e2b8c1d7a40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("contractor", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("name_key", sqlmodel.sql.sqltypes.AutoString(), server_default="",
                      nullable=False)
        )  # fmt: skip
    _fill_name_keys()
    with op.batch_alter_table("contractor", schema=None) as batch_op:
        batch_op.create_unique_constraint("uq_contractor_name", ["worker_id", "kind", "name_key"])
    op.create_table(
        "handback",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("pieces", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["batch.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("handback", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_handback_batch_id"), ["batch_id"], unique=False)
    op.create_table(
        "workshare",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("helper", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("pieces", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=True),
        sa.Column("voice_log_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["batch_id"], ["batch.id"]),
        sa.ForeignKeyConstraint(["voice_log_id"], ["voicelog.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("workshare", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_workshare_batch_id"), ["batch_id"], unique=False)


def _fill_name_keys() -> None:
    """Existing rows get their key; an old duplicate keeps its own page ("key#id")."""
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, worker_id, kind, name FROM contractor")).all()
    for row_id, key in dedupe_keys([tuple(r) for r in rows]).items():
        conn.execute(sa.text("UPDATE contractor SET name_key = :k WHERE id = :i"),
                     {"k": key, "i": row_id})  # fmt: skip


def downgrade() -> None:
    with op.batch_alter_table("workshare", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_workshare_batch_id"))
    op.drop_table("workshare")
    with op.batch_alter_table("handback", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_handback_batch_id"))
    op.drop_table("handback")
    with op.batch_alter_table("contractor", schema=None) as batch_op:
        batch_op.drop_constraint("uq_contractor_name", type_="unique")
        batch_op.drop_column("name_key")
