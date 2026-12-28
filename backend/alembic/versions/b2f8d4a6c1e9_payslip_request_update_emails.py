"""Payslip settings: switch for emailing employees about request and payslip updates

Revision ID: b2f8d4a6c1e9
Revises: f1c7a3e9b5d2
Create Date: 2026-12-28 12:00:00.000000

Adds payslip_settings.email_request_updates (nullable boolean). NULL, or no settings row, means ON: employees are
emailed when they raise a payslip request, when payroll answers it, and when a published payslip is cancelled.
No data change; nothing in payroll calculation reads it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b2f8d4a6c1e9'
down_revision: Union[str, Sequence[str], None] = 'f1c7a3e9b5d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payslip_settings'
_COLUMN = 'email_request_updates'


def _columns() -> set:
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(_TABLE)}


def upgrade() -> None:
    if _COLUMN not in _columns():
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.Boolean(), nullable=True))


def downgrade() -> None:
    if _COLUMN in _columns():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
