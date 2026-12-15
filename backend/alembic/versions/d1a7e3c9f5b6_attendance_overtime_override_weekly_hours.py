"""Attendance: per-day overtime override; Policy: optional weekly hours per employee category

Revision ID: d1a7e3c9f5b6
Revises: e9c5a3b7d1f2
Create Date: 2026-12-15 12:00:00.000000

payroll_attendance_records.overtime_minutes (integer, nullable): NULL (every existing row) = overtime is worked out from the hours exactly as
before; 0 = no overtime for that day; n = at most n minutes (never more than the extra time actually worked, see payroll/overtime.py).
payroll_policy_employee_categories.expected_weekly_hours (numeric, nullable): NULL = working days x daily hours. Display only.
Additive, no backfill. Downgrade drops both columns: a saved override is lost and those days go back to automatic overtime.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd1a7e3c9f5b6'
down_revision: Union[str, Sequence[str], None] = 'e9c5a3b7d1f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = (
    ('payroll_attendance_records', 'overtime_minutes', sa.Integer()),
    ('payroll_policy_employee_categories', 'expected_weekly_hours', sa.Numeric(5, 2)),
)


def _has(table: str, column: str) -> bool:
    return column in {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table, column, type_ in COLUMNS:
        if not _has(table, column):
            op.add_column(table, sa.Column(column, type_, nullable=True))


def downgrade() -> None:
    for table, column, _type in reversed(COLUMNS):
        if _has(table, column):
            op.drop_column(table, column)
