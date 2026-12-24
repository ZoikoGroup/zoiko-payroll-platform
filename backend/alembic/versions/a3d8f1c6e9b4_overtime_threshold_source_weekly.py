"""overtime rule: where overtime starts (standard day or category hours) and weekly overtime

Revision ID: a3d8f1c6e9b4
Revises: e7c3a9f2b5d1
Create Date: 2026-12-24 01:00:00.000000

Attendance phase 2 (2026-12-24). Two Payroll Policy overtime settings, used only where the
country's pack sets no overtime thresholds of its own:

  * threshold_source: "standard_day" (default, unchanged behaviour) = overtime after the
    standard working day for everyone; "category_hours" = after each employee's category
    expected hours (Part Time 4h -> overtime after 4h);
  * weekly_overtime_enabled (default false): also count hours above the category's weekly
    hours, minus what was already counted per day.

Additive; every existing policy keeps today's behaviour. Running it again changes nothing.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a3d8f1c6e9b4'
down_revision: Union[str, Sequence[str], None] = 'e7c3a9f2b5d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_policy_overtime_rules'


def _columns():
    inspector = sa.inspect(op.get_bind())
    if TABLE not in inspector.get_table_names():
        return None
    return {c['name'] for c in inspector.get_columns(TABLE)}


def upgrade() -> None:
    existing = _columns()
    if existing is None:
        return
    if 'threshold_source' not in existing:
        op.add_column(TABLE, sa.Column('threshold_source', sa.String(20), nullable=False, server_default='standard_day'))
    if 'weekly_overtime_enabled' not in existing:
        op.add_column(TABLE, sa.Column('weekly_overtime_enabled', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    existing = _columns()
    if existing is None:
        return
    with op.batch_alter_table(TABLE) as batch:
        for column in ('weekly_overtime_enabled', 'threshold_source'):
            if column in existing:
                batch.drop_column(column)
