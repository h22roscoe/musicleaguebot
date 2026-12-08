"""Add vote_comments table for anonymous per-song comments.

Revision ID: 20261208_0002
Revises: 20261208_0001
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261208_0002"
down_revision = "20261208_0001"
branch_labels = None
depends_on = None


def upgrade():
    # The app's startup create_all() makes new tables itself, so on deploy the
    # table may already exist by the time this migration runs.
    if sa.inspect(op.get_bind()).has_table("vote_comments"):
        return
    op.create_table(
        "vote_comments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "round_id", sa.String(length=36), sa.ForeignKey("rounds.id"), nullable=False
        ),
        sa.Column(
            "submission_id",
            sa.String(length=36),
            sa.ForeignKey("submissions.id"),
            nullable=False,
        ),
        sa.Column("voter_user_id", sa.String(length=32), nullable=False),
        sa.Column("text", sa.String(length=500), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("round_id", "submission_id", "voter_user_id"),
    )


def downgrade():
    op.drop_table("vote_comments")
