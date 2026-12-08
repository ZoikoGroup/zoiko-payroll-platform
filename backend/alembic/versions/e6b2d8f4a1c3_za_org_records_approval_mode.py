"""ZA employer registrations and tax directives: how each approval was made (SELF_APPROVED | SECOND_USER) and the confirmation tick

Revision ID: e6b2d8f4a1c3
Revises: d5a1c7e3b9f2
Create Date: 2026-12-08 00:00:00.000000

An Org Admin may approve a ZA employer registration or tax directive they entered themselves, after a confirmation (same approach as
Japan d5a1c7e3b9f2). approved_by_id / approved_at already exist; this adds approval_mode and approval_confirmed. Additive and nullable:
every existing row keeps NULL. Downgrade REFUSES while any row carries an approval mode, unless ZA_APPROVAL_DOWNGRADE_CONFIRMED=1.
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e6b2d8f4a1c3'
down_revision: Union[str, Sequence[str], None] = 'd5a1c7e3b9f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ('payroll_za_employer_registrations', 'payroll_za_tax_directives')


def _columns(table: str) -> set:
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table in TABLES:
        have = _columns(table)
        if 'approval_mode' not in have:
            op.add_column(table, sa.Column('approval_mode', sa.String(length=20), nullable=True))
        if 'approval_confirmed' not in have:
            op.add_column(table, sa.Column('approval_confirmed', sa.Boolean(), nullable=True))


def downgrade() -> None:
    if os.environ.get('ZA_APPROVAL_DOWNGRADE_CONFIRMED') != '1':
        recorded = 0
        for table in TABLES:
            if 'approval_mode' in _columns(table):
                recorded += int(op.get_bind().execute(sa.text(f"SELECT count(*) FROM {table} WHERE approval_mode IS NOT NULL")).scalar() or 0)
        if recorded:
            raise RuntimeError(
                f"Refusing to downgrade e6b2d8f4a1c3: {recorded} ZA record(s) carry an approval mode that would be lost. "
                "Export the payroll_za_* record tables, then set ZA_APPROVAL_DOWNGRADE_CONFIRMED=1.")
    for table in TABLES:
        have = _columns(table)
        for col in ('approval_confirmed', 'approval_mode'):
            if col in have:
                op.drop_column(table, col)
