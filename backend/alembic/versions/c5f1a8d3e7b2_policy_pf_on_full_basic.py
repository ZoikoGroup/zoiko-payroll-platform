"""policy: India PF on full Basic (no ₹15,000 cap)

Revision ID: c5f1a8d3e7b2
Revises: b3e8d1f4a6c2
Create Date: 2026-12-23 00:00:00.000000

payroll_policies.pf_on_full_basic (default false).

Off (every organisation, unchanged): EPF is 12% of Basic up to the statutory
monthly wage ceiling (₹15,000 from the India pack), so employee and employer
PF stop at ₹1,800. On: EPF is 12% of the full Basic, for both the employee
and the employer share. EPS and EDLI keep their own ceilings either way.

Additive only; skipped when the column already exists. Both directions are
idempotent.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c5f1a8d3e7b2'
down_revision: Union[str, Sequence[str], None] = 'b3e8d1f4a6c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_policies'
COLUMN = 'pf_on_full_basic'


def _columns():
    inspector = sa.inspect(op.get_bind())
    if TABLE not in inspector.get_table_names():
        return None
    return {c['name'] for c in inspector.get_columns(TABLE)}


def upgrade() -> None:
    existing = _columns()
    if existing is not None and COLUMN not in existing:
        op.add_column(TABLE, sa.Column(COLUMN, sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    existing = _columns()
    if existing is not None and COLUMN in existing:
        with op.batch_alter_table(TABLE) as batch:
            batch.drop_column(COLUMN)
