"""payroll_runs.excluded_employees: who a real run left out, and why

Revision ID: e6b2d8f4a1c9
Revises: d304f3ca7228
Create Date: 2026-12-04 00:00:00.000000

A real payroll run never drops anybody silently. Employees the admin unticks, and employees the run leaves out because they are
inactive or join after the period starts, are recorded here as [{employeeId, name, reason, kind}] with kind one of UNTICKED, INACTIVE,
JOINS_AFTER_PERIOD_START. Additive and idempotent (skipped when the column exists); downgrade drops the column.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e6b2d8f4a1c9'
down_revision: Union[str, Sequence[str], None] = 'd304f3ca7228'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_runs'
COLUMN = 'excluded_employees'


def _has_column() -> bool:
    insp = sa.inspect(op.get_bind())
    return COLUMN in {c['name'] for c in insp.get_columns(TABLE)}


def upgrade() -> None:
    if not _has_column():
        op.add_column(TABLE, sa.Column(COLUMN, sa.JSON(), nullable=True))


def downgrade() -> None:
    if _has_column():
        op.drop_column(TABLE, COLUMN)
