"""Payroll Policy: "Allow payroll before the period ends" switch

Revision ID: c0f6d2b8e4a5
Revises: b9e5c1a7d3f4
Create Date: 2026-12-15 00:00:00.000000

Adds payroll_policies.allow_payroll_before_period_end (boolean, default false). OFF (every existing row): a payroll run can only be created for a
period whose END date is on or before today. ON: the current period (started, not yet ended) is also allowed - never a future period.
Additive. Downgrade drops the column (it only restores the stricter default).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c0f6d2b8e4a5'
down_revision: Union[str, Sequence[str], None] = 'b9e5c1a7d3f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_policies'
COLUMN = 'allow_payroll_before_period_end'


def _columns() -> set:
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def upgrade() -> None:
    if COLUMN not in _columns():
        op.add_column(TABLE, sa.Column(COLUMN, sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    if COLUMN in _columns():
        op.drop_column(TABLE, COLUMN)
