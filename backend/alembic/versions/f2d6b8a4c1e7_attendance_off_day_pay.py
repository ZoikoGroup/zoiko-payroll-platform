"""attendance record: how work on a public holiday or weekly off is paid

Revision ID: f2d6b8a4c1e7
Revises: e5c9a3f7b2d4
Create Date: 2027-01-01 20:00:00.000000

Bug 3 (2027-01-01). A present day on a public holiday or weekly off is kept as holiday / off-day
work (HW / WW), never deducted. In bulk attendance (manual entry, clock in/out, Summary) the admin
chooses how it is paid: "normal" (default, nothing extra), "ot_full" (+1 day's salary) or
"ot_half" (+half a day's salary). Default "normal" = today's behaviour for every existing record.
Running it again changes nothing.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f2d6b8a4c1e7'
down_revision: Union[str, Sequence[str], None] = 'e5c9a3f7b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_attendance_records'


def _columns():
    inspector = sa.inspect(op.get_bind())
    if TABLE not in inspector.get_table_names():
        return None
    return {c['name'] for c in inspector.get_columns(TABLE)}


def upgrade() -> None:
    existing = _columns()
    if existing is None:
        return
    if 'off_day_pay' not in existing:
        op.add_column(TABLE, sa.Column('off_day_pay', sa.String(10), nullable=False, server_default='normal'))


def downgrade() -> None:
    existing = _columns()
    if existing is None or 'off_day_pay' not in existing:
        return
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column('off_day_pay')
