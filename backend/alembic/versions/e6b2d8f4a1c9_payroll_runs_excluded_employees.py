"""payroll_runs.excluded_employees: who a real run left out, and why

Revision ID: e6b2d8f4a1c9
Revises: a7c3e9f1b2d4
Create Date: 2026-12-04 00:00:00.000000

A real payroll run never drops anybody silently. Employees the admin unticks, and employees the run leaves out because they are
inactive or join after the period starts, are recorded here as [{employeeId, name, reason, kind}] with kind one of UNTICKED, INACTIVE,
JOINS_AFTER_PERIOD_START. Additive and idempotent (skipped when the column exists).

Downgrade drops the column, so it REFUSES while any run holds a recorded exclusion, or any France PAS rate is AWAITING_APPROVAL /
REJECTED (those statuses are written by the org-entry + approval flow; code from before it ignores them, so a rate entered but not yet
approved would silently vanish from view). Export first, then set EXCLUDED_EMPLOYEES_DOWNGRADE_CONFIRMED=1 to proceed.
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e6b2d8f4a1c9'
down_revision: Union[str, Sequence[str], None] = 'a7c3e9f1b2d4'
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


def _scalar(sql: str) -> int:
    return int(op.get_bind().execute(sa.text(sql)).scalar() or 0)


def downgrade() -> None:
    if os.environ.get('EXCLUDED_EMPLOYEES_DOWNGRADE_CONFIRMED') != '1':
        insp = sa.inspect(op.get_bind())
        tables = set(insp.get_table_names())
        recorded = _scalar(f"SELECT count(*) FROM {TABLE} WHERE {COLUMN} IS NOT NULL") if (TABLE in tables and _has_column()) else 0
        pas = (_scalar("SELECT count(*) FROM payroll_fr_pas_rates WHERE status IN ('AWAITING_APPROVAL', 'REJECTED')")
               if 'payroll_fr_pas_rates' in tables else 0)
        if recorded or pas:
            raise RuntimeError(
                f"Refusing to downgrade e6b2d8f4a1c9: {recorded} run(s) hold recorded exclusions and {pas} France PAS rate(s) are "
                "awaiting approval or rejected. Export them, then set EXCLUDED_EMPLOYEES_DOWNGRADE_CONFIRMED=1.")
    if _has_column():
        op.drop_column(TABLE, COLUMN)
