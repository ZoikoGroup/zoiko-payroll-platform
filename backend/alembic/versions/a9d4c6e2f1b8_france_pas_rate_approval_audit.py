"""payroll_fr_pas_rates: who approved a PAS rate, when, how (self / second user) and the confirmation tick

Revision ID: a9d4c6e2f1b8
Revises: f7c3a9e1d5b2
Create Date: 2026-12-07 00:00:00.000000

An Org Admin / Payroll Admin may approve a PAS rate they entered themselves, after a confirmation. The approval is recorded on the row:
approved_by_id, approved_at, approval_mode (SELF_APPROVED | SECOND_USER) and approval_confirmed (the "I have checked this against the DGFiP
rate return" tick). The person who entered it is the existing created_by_id. Additive, all columns nullable: every existing row keeps NULL
(it was never approved through this path), so nothing about existing rates changes.

Downgrade drops the four columns, which would forget who approved which rate, so it REFUSES while any row carries an approval record,
unless PAS_APPROVAL_DOWNGRADE_CONFIRMED=1 is set (export payroll_fr_pas_rates first).
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a9d4c6e2f1b8'
down_revision: Union[str, Sequence[str], None] = 'f7c3a9e1d5b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'payroll_fr_pas_rates'


def _columns() -> set:
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}


def upgrade() -> None:
    have = _columns()
    if 'approved_by_id' not in have:
        op.add_column(TABLE, sa.Column('approved_by_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True))
    if 'approved_at' not in have:
        op.add_column(TABLE, sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True))
    if 'approval_mode' not in have:
        op.add_column(TABLE, sa.Column('approval_mode', sa.String(length=20), nullable=True))
    if 'approval_confirmed' not in have:
        op.add_column(TABLE, sa.Column('approval_confirmed', sa.Boolean(), nullable=True))


def downgrade() -> None:
    have = _columns()
    if 'approval_mode' in have and os.environ.get('PAS_APPROVAL_DOWNGRADE_CONFIRMED') != '1':
        recorded = int(op.get_bind().execute(sa.text(f"SELECT count(*) FROM {TABLE} WHERE approval_mode IS NOT NULL")).scalar() or 0)
        if recorded:
            raise RuntimeError(
                f"Refusing to downgrade a9d4c6e2f1b8: {recorded} PAS rate(s) carry an approval record that would be lost. "
                "Export payroll_fr_pas_rates, then set PAS_APPROVAL_DOWNGRADE_CONFIRMED=1.")
    for col in ('approval_confirmed', 'approval_mode', 'approved_at', 'approved_by_id'):
        if col in have:
            op.drop_column(TABLE, col)
