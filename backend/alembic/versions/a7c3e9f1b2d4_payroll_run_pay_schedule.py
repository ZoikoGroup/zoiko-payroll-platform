"""payroll_runs.pay_schedule

Revision ID: a7c3e9f1b2d4
Revises: d304f3ca7228
Create Date: 2026-12-03 00:00:00.000000

The pay schedule picked in the run wizard (Monthly / Weekly / Fortnightly /
SemiMonthly). It used to be sent by the frontend and dropped, so every run
was calculated monthly. Nullable: existing runs keep NULL, which the service
reads as Monthly (exactly how they were calculated).

Additive and idempotent (skipped when the column exists). Downgrade drops it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7c3e9f1b2d4'
down_revision: Union[str, Sequence[str], None] = 'd304f3ca7228'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_runs'
COLUMN = 'pay_schedule'


def _has_column() -> bool:
    inspector = sa.inspect(op.get_bind())
    return COLUMN in {c['name'] for c in inspector.get_columns(TABLE)}


def upgrade() -> None:
    if not _has_column():
        op.add_column(TABLE, sa.Column(COLUMN, sa.String(length=20), nullable=True))


def downgrade() -> None:
    if _has_column():
        op.drop_column(TABLE, COLUMN)
