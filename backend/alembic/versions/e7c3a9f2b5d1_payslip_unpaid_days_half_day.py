"""payslip_items.unpaid_leave_days holds half days (Integer -> Numeric(5, 2))

Revision ID: e7c3a9f2b5d1
Revises: e7b3c9a5d2f8
Create Date: 2026-12-24 00:00:00.000000

From 2026-12-24 an unpaid half day counts 0.5 day (service._count_unpaid_leave_days);
it used to count a whole day, so an unpaid half day cut a full day's pay. The payslip's
unpaid-days figure therefore needs a fraction. Every stored whole number keeps its value
(2 becomes 2.00). Downgrade rounds a half day back to a whole day.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e7c3a9f2b5d1'
down_revision: Union[str, Sequence[str], None] = 'e7b3c9a5d2f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payslip_items'
COLUMN = 'unpaid_leave_days'


def _column_type(bind):
    if TABLE not in sa.inspect(bind).get_table_names():
        return None
    return next((c["type"] for c in sa.inspect(bind).get_columns(TABLE) if c["name"] == COLUMN), None)


def upgrade() -> None:
    bind = op.get_bind()
    current = _column_type(bind)
    if current is None or isinstance(current, sa.Numeric):
        return                                   # no table, or already widened: running it again changes nothing
    with op.batch_alter_table(TABLE) as batch:
        batch.alter_column(COLUMN, existing_type=sa.Integer(), type_=sa.Numeric(5, 2),
                           existing_nullable=True, existing_server_default=sa.text("0"))


def downgrade() -> None:
    bind = op.get_bind()
    current = _column_type(bind)
    if current is None or not isinstance(current, sa.Numeric) or isinstance(current, sa.Integer):
        return
    kwargs = {"postgresql_using": f"ROUND({COLUMN})::integer"} if bind.dialect.name == "postgresql" else {}
    with op.batch_alter_table(TABLE) as batch:
        batch.alter_column(COLUMN, existing_type=sa.Numeric(5, 2), type_=sa.Integer(),
                           existing_nullable=True, existing_server_default=sa.text("0"), **kwargs)
