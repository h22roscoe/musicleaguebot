"""Add league description, kickoff post and prompts-up-front setting.

Revision ID: 20261208_0001
Revises: 20260519_0001
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261208_0001"
down_revision = "20260519_0001"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("leagues") as batch_op:
        batch_op.add_column(
            sa.Column("description", sa.String(length=1000), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "announce_prompts_up_front",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )
        batch_op.add_column(
            sa.Column("kickoff_ts", sa.String(length=40), nullable=True)
        )


def downgrade():
    with op.batch_alter_table("leagues") as batch_op:
        batch_op.drop_column("kickoff_ts")
        batch_op.drop_column("announce_prompts_up_front")
        batch_op.drop_column("description")
