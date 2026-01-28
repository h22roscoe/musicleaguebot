"""Add submission description column.

Revision ID: 20260127_0001
Revises: 
Create Date: 2026-01-27 19:10:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260127_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("submissions") as batch_op:
        batch_op.add_column(sa.Column("description", sa.String(length=1000), nullable=True))


def downgrade():
    with op.batch_alter_table("submissions") as batch_op:
        batch_op.drop_column("description")
