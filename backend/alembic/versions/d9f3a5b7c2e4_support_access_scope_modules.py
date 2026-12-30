"""support access: the Org Admin modules a grant covers

Revision ID: d9f3a5b7c2e4
Revises: c8e2f4a6b1d3
Create Date: 2026-12-30 12:00:00.000000

Support Access scope by module (2026-12-30). A support request now lists the
Organization Admin modules it needs (Employees, Payslips, Compliance, ...);
the organization can narrow them on approval and the temporary login may only
READ routes of those modules (support_access/modules.py).

  * support_access_grants.scope_modules: JSON list of module keys. NULL for
    every older grant (diagnostics / entity / pay group / named employees /
    break-glass), which keep their own scope rules.

Additive (nullable, no backfill). Running it again changes nothing.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd9f3a5b7c2e4'
down_revision: Union[str, Sequence[str], None] = 'c8e2f4a6b1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'support_access_grants'
COLUMN = 'scope_modules'


def _columns():
    inspector = sa.inspect(op.get_bind())
    if TABLE not in inspector.get_table_names():
        return None
    return {c['name'] for c in inspector.get_columns(TABLE)}


def upgrade() -> None:
    existing = _columns()
    if existing is not None and COLUMN not in existing:
        op.add_column(TABLE, sa.Column(COLUMN, sa.JSON(), nullable=True))


def downgrade() -> None:
    existing = _columns()
    if existing is not None and COLUMN in existing:
        with op.batch_alter_table(TABLE) as batch:
            batch.drop_column(COLUMN)
