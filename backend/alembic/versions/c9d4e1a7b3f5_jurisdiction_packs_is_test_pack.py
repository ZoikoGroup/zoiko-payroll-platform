"""payroll_jurisdiction_packs.is_test_pack: a synthetic TEST pack that only test organizations can use

Revision ID: c9d4e1a7b3f5
Revises: b8e2d5a7c3f9
Create Date: 2026-12-08 00:00:00.000000

Japan TEST mode: a pack flagged is_test_pack holds clearly labelled synthetic values and is resolved ONLY for organizations marked
organizations.is_test_org. For every other organization it is invisible (never selected, never counted as an overlapping Active pack).
Additive and idempotent: NOT NULL with a false default, so every existing pack stays a normal pack.

Downgrade drops the column, which would make a test pack look like a real one, so it REFUSES while any pack is flagged.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c9d4e1a7b3f5'
down_revision: Union[str, Sequence[str], None] = 'b8e2d5a7c3f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_jurisdiction_packs'
COLUMN = 'is_test_pack'


def _has_column() -> bool:
    insp = sa.inspect(op.get_bind())
    return COLUMN in {c['name'] for c in insp.get_columns(TABLE)}


def upgrade() -> None:
    if not _has_column():
        op.add_column(TABLE, sa.Column(COLUMN, sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    if not _has_column():
        return
    flagged = int(op.get_bind().execute(sa.text(f"SELECT count(*) FROM {TABLE} WHERE {COLUMN} IS TRUE")).scalar() or 0)
    if flagged:
        raise RuntimeError(f"Refusing to downgrade c9d4e1a7b3f5: {flagged} test pack(s) exist; delete them first.")
    op.drop_column(TABLE, COLUMN)
