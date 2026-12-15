"""name rule active flags

Revision ID: d2f8a03b1c44
Revises: b8e4c1a06d22
Create Date: 2026-12-06 16:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d2f8a03b1c44"
down_revision: Union[str, None] = "b8e4c1a06d22"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for table in ("rider_name_rules", "club_name_rules"):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(
                sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False)
            )
            batch_op.add_column(sa.Column("deactivated_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    for table in ("rider_name_rules", "club_name_rules"):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column("deactivated_at")
            batch_op.drop_column("is_active")