"""004: tabla processed_messages para deduplicar webhooks Meta.

Revision ID: 004_processed_messages
Revises: 003_asociacion
Create Date: 2026-04-28
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "004_processed_messages"
down_revision = "003_asociacion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table("processed_messages"):
        return

    op.create_table(
        "processed_messages",
        sa.Column("message_id", sa.String(length=128), primary_key=True),
        sa.Column("wa_id", sa.String(length=20), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_processed_messages_wa_id",
        "processed_messages",
        ["wa_id"],
        unique=False,
    )
    op.create_index(
        "ix_processed_messages_created_at",
        "processed_messages",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("processed_messages"):
        return

    indexes = {ix["name"] for ix in insp.get_indexes("processed_messages")}
    if "ix_processed_messages_created_at" in indexes:
        op.drop_index("ix_processed_messages_created_at", table_name="processed_messages")
    if "ix_processed_messages_wa_id" in indexes:
        op.drop_index("ix_processed_messages_wa_id", table_name="processed_messages")
    op.drop_table("processed_messages")
