"""Widen the filing calendar's variation note to 300 characters

Revision ID: a7d3e9f2c5b8
Revises: f6a2c8e4b1d7
Create Date: 2026-12-22 19:00:00.000000

payroll_statutory_filing_calendar.variation was VARCHAR(50). The seeded notes
for the UK P11D date (65 characters: Class 1A payment dates) and the Canada
PD7A / T4 / T4 Summary / RL-1 dates (81 and 160) do not fit, so PostgreSQL
refused the P11D row in the production "Seed report templates" run
(2026-12-22). SQLite ignores VARCHAR lengths, which is why tests passed.
Widened to 300, the same as adjustment_source on this table. No data change;
on PostgreSQL widening a VARCHAR keeps every row and is metadata-only.
Downgrade REFUSES while any note is longer than 50 characters.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a7d3e9f2c5b8'
down_revision: Union[str, Sequence[str], None] = 'f6a2c8e4b1d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payroll_statutory_filing_calendar'
_COLUMN = 'variation'


def _has_column() -> bool:
    inspector = sa.inspect(op.get_bind())
    return inspector.has_table(_TABLE) and any(c['name'] == _COLUMN for c in inspector.get_columns(_TABLE))


def upgrade() -> None:
    if not _has_column():
        return
    with op.batch_alter_table(_TABLE) as batch:
        batch.alter_column(_COLUMN, existing_type=sa.String(50), type_=sa.String(300), existing_nullable=True)


def downgrade() -> None:
    if not _has_column():
        return
    bind = op.get_bind()
    if bind.execute(sa.text(f"SELECT COUNT(*) FROM {_TABLE} WHERE LENGTH({_COLUMN}) > 50")).scalar():
        raise RuntimeError("Filing calendar notes longer than 50 characters exist; shorten them before downgrading.")
    with op.batch_alter_table(_TABLE) as batch:
        batch.alter_column(_COLUMN, existing_type=sa.String(300), type_=sa.String(50), existing_nullable=True)
