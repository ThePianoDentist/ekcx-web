"""rule export scope join tables

Revision ID: b1c2d3e4f5a6
Revises: c8f1a02b3d44
Create Date: 2026-12-17 22:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.orm import Session

revision: str = "b1c2d3e4f5a6"
down_revision: Union[str, None] = "c8f1a02b3d44"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "rider_name_rule_exports",
        sa.Column("rule_id", sa.Integer(), nullable=False),
        sa.Column("export_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["export_id"], ["result_exports.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rule_id"], ["rider_name_rules.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("rule_id", "export_id"),
    )
    op.create_index(
        "ix_rider_name_rule_exports_export_id",
        "rider_name_rule_exports",
        ["export_id"],
    )
    op.create_table(
        "club_name_rule_exports",
        sa.Column("rule_id", sa.Integer(), nullable=False),
        sa.Column("export_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["export_id"], ["result_exports.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rule_id"], ["club_name_rules.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("rule_id", "export_id"),
    )
    op.create_index(
        "ix_club_name_rule_exports_export_id",
        "club_name_rule_exports",
        ["export_id"],
    )

    bind = op.get_bind()
    session = Session(bind=bind)
    try:
        from app.participants.domain.rule_scope import backfill_rule_export_scopes

        backfill_rule_export_scopes(session)
    finally:
        session.close()


def downgrade() -> None:
    op.drop_index("ix_club_name_rule_exports_export_id", table_name="club_name_rule_exports")
    op.drop_table("club_name_rule_exports")
    op.drop_index("ix_rider_name_rule_exports_export_id", table_name="rider_name_rule_exports")
    op.drop_table("rider_name_rule_exports")
