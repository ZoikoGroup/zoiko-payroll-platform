"""payslip_items.calculation_warnings

Revision ID: c4e8a2d6f1b3
Revises: f7c3a9e1d5b2
Create Date: 2026-12-06 00:00:00.000000

Component-level skip-and-continue: the components a calculation skipped
(EMPLOYER_ONLY / OPTIONAL / CHECK, each with its reason) and the row warnings,
stored on the payslip for audit. Nullable JSON: every existing payslip keeps
NULL (nothing was skipped then).

Additive and idempotent (skipped when the column exists). Downgrade drops it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c4e8a2d6f1b3'
down_revision: Union[str, Sequence[str], None] = 'f7c3a9e1d5b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payslip_items'
COLUMN = 'calculation_warnings'


def _has_column() -> bool:
    inspector = sa.inspect(op.get_bind())
    return COLUMN in {c['name'] for c in inspector.get_columns(TABLE)}


def upgrade() -> None:
    if not _has_column():
        op.add_column(TABLE, sa.Column(COLUMN, sa.JSON(), nullable=True))


def downgrade() -> None:
    if _has_column():
        op.drop_column(TABLE, COLUMN)
