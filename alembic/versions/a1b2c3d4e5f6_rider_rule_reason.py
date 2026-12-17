"""rider name rule reason

Revision ID: a1b2c3d4e5f6
Revises: d2f8a03b1c44
Create Date: 2026-12-17 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.participants.domain.normalisation_reason import infer_rider_normalisation_reason

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "d2f8a03b1c44"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("rider_name_rules", schema=None) as batch_op:
        batch_op.add_column(sa.Column("reason", sa.String(), nullable=True))

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            """
            SELECT id, raw_last_name, raw_first_name, canonical_last_name, canonical_first_name
            FROM rider_name_rules
            """
        )
    ).fetchall()
    for row in rows:
        inferred = infer_rider_normalisation_reason(
            row.raw_last_name,
            row.raw_first_name,
            row.canonical_last_name,
            row.canonical_first_name,
        )
        if inferred is None:
            continue
        bind.execute(
            sa.text("UPDATE rider_name_rules SET reason = :reason WHERE id = :id"),
            {"reason": inferred.value, "id": row.id},
        )


def downgrade() -> None:
    with op.batch_alter_table("rider_name_rules", schema=None) as batch_op:
        batch_op.drop_column("reason")