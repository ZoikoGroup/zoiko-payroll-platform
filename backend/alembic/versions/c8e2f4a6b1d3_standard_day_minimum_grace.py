"""payroll policy: minimum hours and grace for the standard working day

Revision ID: c8e2f4a6b1d3
Revises: b7d3f1a9c5e2
Create Date: 2026-12-29 12:00:00.000000

Plan C (2026-12-29). "Working hours come from" is one switch on Policy > Employee Categories
(stored in payroll_policy_overtime_rules.threshold_source). On "Standard working day" the
attendance marks and short days use the standard day with these two values:

  * standard_minimum_minutes: below it a present day is a half day / short day.
    NULL = half the standard working day.
  * standard_grace_minutes: a day this many minutes under the standard day still counts
    in full. NULL = 10 minutes.

Additive (both nullable, no backfill). Running it again changes nothing.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c8e2f4a6b1d3'
down_revision: Union[str, Sequence[str], None] = 'b7d3f1a9c5e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_policies'
COLUMNS = ('standard_minimum_minutes', 'standard_grace_minutes')


def _columns():
    inspector = sa.inspect(op.get_bind())
    if TABLE not in inspector.get_table_names():
        return None
    return {c['name'] for c in inspector.get_columns(TABLE)}


def upgrade() -> None:
    existing = _columns()
    if existing is None:
        return
    for column in COLUMNS:
        if column not in existing:
            op.add_column(TABLE, sa.Column(column, sa.Integer(), nullable=True))


def downgrade() -> None:
    existing = _columns()
    if existing is None:
        return
    with op.batch_alter_table(TABLE) as batch:
        for column in reversed(COLUMNS):
            if column in existing:
                batch.drop_column(column)
