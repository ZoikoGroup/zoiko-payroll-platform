"""Payroll Policy: organisation-wide standard working day (minutes)

Revision ID: a8d4b0f2e6c1
Revises: e5b8c2a7d9f4
Create Date: 2026-12-14 00:00:00.000000

Adds payroll_policies.standard_day_minutes. NULL (every existing row) means "use the country pack's day where it defines one, else
8 hours", so nothing changes until an admin sets it. Additive and nullable. Downgrade REFUSES while any policy carries a value,
unless POLICY_STANDARD_DAY_DOWNGRADE_CONFIRMED=1.
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a8d4b0f2e6c1'
down_revision: Union[str, Sequence[str], None] = 'e5b8c2a7d9f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_policies'


def _columns() -> set:
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def upgrade() -> None:
    if 'standard_day_minutes' not in _columns():
        op.add_column(TABLE, sa.Column('standard_day_minutes', sa.Integer(), nullable=True))


def downgrade() -> None:
    if 'standard_day_minutes' not in _columns():
        return
    if os.environ.get('POLICY_STANDARD_DAY_DOWNGRADE_CONFIRMED') != '1':
        n = int(op.get_bind().execute(sa.text(f"SELECT count(*) FROM {TABLE} WHERE standard_day_minutes IS NOT NULL")).scalar() or 0)
        if n:
            raise RuntimeError(
                f"Refusing to downgrade a8d4b0f2e6c1: {n} policy row(s) carry a standard working day that would be lost. "
                "Export payroll_policies, then set POLICY_STANDARD_DAY_DOWNGRADE_CONFIRMED=1.")
    op.drop_column(TABLE, 'standard_day_minutes')
