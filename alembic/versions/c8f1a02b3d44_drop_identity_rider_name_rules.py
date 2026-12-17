"""drop identity rider name rules (raw equals canonical)

Revision ID: c8f1a02b3d44
Revises: a1b2c3d4e5f6
Create Date: 2026-12-17 21:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c8f1a02b3d44"
down_revision: Union[str, None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    # No-op merge rules are not applied by build_stored_maps; they only clutter admin.
    bind.execute(
        sa.text(
            """
            DELETE FROM rider_name_rules
            WHERE UPPER(TRIM(raw_last_name)) = UPPER(TRIM(canonical_last_name))
              AND UPPER(TRIM(raw_first_name)) = UPPER(TRIM(canonical_first_name))
            """
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            INSERT INTO rider_name_rules (
                raw_last_name, raw_first_name,
                canonical_last_name, canonical_first_name,
                category, source, reason, is_active
            )
            SELECT 'MERRINGTON', 'Hannah', 'MERRINGTON', 'Hannah', '', 'predefined', NULL, 1
            WHERE NOT EXISTS (
                SELECT 1 FROM rider_name_rules
                WHERE UPPER(TRIM(raw_last_name)) = 'MERRINGTON'
                  AND UPPER(TRIM(raw_first_name)) = 'HANNAH'
                  AND category = ''
                  AND event_id IS NULL
            )
            """
        )
    )