"""organizations.is_test_org: an explicit test / sandbox marker only a Super Admin can set

Revision ID: f7c3a9e1d5b2
Revises: e6b2d8f4a1c9
Create Date: 2026-12-05 00:00:00.000000

The test-data filler (scripts/fill_test_org_payroll_data.py) writes synthetic payroll facts, so it must refuse every organization that is not
explicitly marked as a test organization. `workspace_type` cannot be that marker (EVALUATION is the self-registered trial). Additive and
idempotent: NOT NULL with a false default, so every existing organization stays a normal organization.

Downgrade drops the column, which would silently forget which organizations were marked as test organizations, so it REFUSES while any
organization is marked, unless IS_TEST_ORG_DOWNGRADE_CONFIRMED=1 is set (export the marks first).
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f7c3a9e1d5b2'
down_revision: Union[str, Sequence[str], None] = 'e6b2d8f4a1c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'organizations'
COLUMN = 'is_test_org'


def _has_column() -> bool:
    insp = sa.inspect(op.get_bind())
    return COLUMN in {c['name'] for c in insp.get_columns(TABLE)}


def upgrade() -> None:
    if not _has_column():
        op.add_column(TABLE, sa.Column(COLUMN, sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    if not _has_column():
        return
    if os.environ.get('IS_TEST_ORG_DOWNGRADE_CONFIRMED') != '1':
        marked = int(op.get_bind().execute(sa.text(f"SELECT count(*) FROM {TABLE} WHERE {COLUMN} IS TRUE")).scalar() or 0)
        if marked:
            raise RuntimeError(
                f"Refusing to downgrade f7c3a9e1d5b2: {marked} organization(s) are marked as test organizations and the marks would be "
                "lost. Export them, then set IS_TEST_ORG_DOWNGRADE_CONFIRMED=1.")
    op.drop_column(TABLE, COLUMN)
