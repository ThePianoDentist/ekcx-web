"""result_exports removed_at soft delete

Revision ID: f6a7b8c9d0e1
Revises: b1c2d3e4f5a6
Create Date: 2026-12-18 10:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "b1c2d3e4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("result_exports", schema=None) as batch_op:
        batch_op.add_column(sa.Column("removed_at", sa.DateTime(), nullable=True))
        batch_op.drop_constraint("uq_result_exports_event_filename", type_="unique")
    op.create_index(
        "uq_result_exports_event_filename_active",
        "result_exports",
        ["event_id", "filename"],
        unique=True,
        sqlite_where=sa.text("removed_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_result_exports_event_filename_active", table_name="result_exports")
    with op.batch_alter_table("result_exports", schema=None) as batch_op:
        batch_op.create_unique_constraint(
            "uq_result_exports_event_filename",
            ["event_id", "filename"],
        )
        batch_op.drop_column("removed_at")