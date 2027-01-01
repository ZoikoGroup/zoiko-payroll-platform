"""overtime rule: how work on a public holiday or weekly off is paid by default

Revision ID: f2d6b8a4c1e7
Revises: e5c9a3f7b2d4
Create Date: 2027-01-01 20:00:00.000000

Bug 3 (2027-01-01). Hours worked on a public holiday or a weekly off are saved as holiday /
off-day work. Each such day can be paid as a "normal" working day (nothing extra: the monthly
salary already covers it; only hours past the normal day follow the usual overtime rule) or as
"overtime" (every hour that day is overtime at the policy's rate). An admin chooses per day in
Day overrides; holiday_work_pay is the Policy default for days nobody decided.

Default "normal" = today's behaviour for every existing policy. Countries whose law sets a
holiday rate (ZA, AE) keep it. Running it again changes nothing.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f2d6b8a4c1e7'
down_revision: Union[str, Sequence[str], None] = 'e5c9a3f7b2d4'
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
    if 'holiday_work_pay' not in existing:
        op.add_column(TABLE, sa.Column('holiday_work_pay', sa.String(10), nullable=False, server_default='normal'))


def downgrade() -> None:
    existing = _columns()
    if existing is None or 'holiday_work_pay' not in existing:
        return
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column('holiday_work_pay')
