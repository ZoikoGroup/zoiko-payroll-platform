"""Japan org-level records: how each approval was made (SELF_APPROVED | SECOND_USER) and the confirmation tick

Revision ID: d5a1c7e3b9f2
Revises: c9d4e1a7b3f5
Create Date: 2026-12-08 00:00:00.000000

An Org Admin may approve a Japan record they created themselves, after a confirmation (same approach as the France PAS rates,
a9d4c6e2f1b8). approved_by_id / approved_at already exist on these tables; this adds approval_mode and approval_confirmed to the six
org-level Japan record tables. Additive and nullable: every existing row keeps NULL.

Downgrade drops the columns, which would forget who self-approved what, so it REFUSES while any row carries an approval mode, unless
JP_APPROVAL_DOWNGRADE_CONFIRMED=1 is set (export the tables first).
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd5a1c7e3b9f2'
down_revision: Union[str, Sequence[str], None] = 'c9d4e1a7b3f5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ('payroll_jp_employer_registrations', 'payroll_jp_work_conditions', 'payroll_jp_worker_tax_profiles',
          'payroll_jp_social_insurance_enrollments', 'payroll_jp_employment_insurance_profiles',
          'payroll_jp_resident_tax_assessments')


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
    if os.environ.get('JP_APPROVAL_DOWNGRADE_CONFIRMED') != '1':
        recorded = 0
        for table in TABLES:
            if 'approval_mode' in _columns(table):
                recorded += int(op.get_bind().execute(sa.text(f"SELECT count(*) FROM {table} WHERE approval_mode IS NOT NULL")).scalar() or 0)
        if recorded:
            raise RuntimeError(
                f"Refusing to downgrade d5a1c7e3b9f2: {recorded} Japan record(s) carry an approval mode that would be lost. "
                "Export the payroll_jp_* record tables, then set JP_APPROVAL_DOWNGRADE_CONFIRMED=1.")
    for table in TABLES:
        have = _columns(table)
        for col in ('approval_confirmed', 'approval_mode'):
            if col in have:
                op.drop_column(table, col)
