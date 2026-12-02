"""employee bank account holder name + bank branch

Revision ID: 49a6301fb17b
Revises: c7e2a9d4f1b6
Create Date: 2026-12-01 00:00:00.000000

payroll_employees.bank_account_holder_name and payroll_employees.bank_branch
(both VARCHAR(150), nullable): the name on the salary account and the bank's
branch, captured by the employee form and the bulk import.

Additive only (nullable, no backfill - existing rows are untouched); each
column is skipped when it already exists. Both directions are idempotent.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '49a6301fb17b'
down_revision: Union[str, Sequence[str], None] = 'c7e2a9d4f1b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_employees'
COLUMNS = ('bank_account_holder_name', 'bank_branch')


def _columns():
    inspector = sa.inspect(op.get_bind())
    if TABLE not in inspector.get_table_names():
        return None
    return {c['name'] for c in inspector.get_columns(TABLE)}


def upgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    existing = _columns()
    if existing is None:
        return
    for column in COLUMNS:
        if column not in existing:
            op.add_column(TABLE, sa.Column(column, sa.String(150), nullable=True))


def downgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    existing = _columns()
    if existing is None:
        return
    drop = [c for c in COLUMNS if c in existing]
    if drop:
        with op.batch_alter_table(TABLE) as batch:
            for column in drop:
                batch.drop_column(column)
