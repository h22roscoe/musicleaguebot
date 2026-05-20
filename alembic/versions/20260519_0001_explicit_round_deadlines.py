"""Make duration and start_at columns nullable for explicit-deadline leagues.

Revision ID: 20260519_0001
Revises: 20260127_0001
Create Date: 2026-05-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260519_0001"
down_revision = "20260127_0001"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("leagues") as batch_op:
        batch_op.alter_column(
            "submission_duration_minutes",
            existing_type=sa.Integer(),
            nullable=True,
        )
        batch_op.alter_column(
            "voting_duration_minutes",
            existing_type=sa.Integer(),
            nullable=True,
        )
        batch_op.alter_column(
            "start_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=True,
        )


def downgrade():
    op.execute(
        "UPDATE leagues SET submission_duration_minutes = 0 "
        "WHERE submission_duration_minutes IS NULL"
    )
    op.execute(
        "UPDATE leagues SET voting_duration_minutes = 0 "
        "WHERE voting_duration_minutes IS NULL"
    )
    op.execute(
        "UPDATE leagues SET start_at = CURRENT_TIMESTAMP WHERE start_at IS NULL"
    )
    with op.batch_alter_table("leagues") as batch_op:
        batch_op.alter_column(
            "submission_duration_minutes",
            existing_type=sa.Integer(),
            nullable=False,
        )
        batch_op.alter_column(
            "voting_duration_minutes",
            existing_type=sa.Integer(),
            nullable=False,
        )
        batch_op.alter_column(
            "start_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
        )
