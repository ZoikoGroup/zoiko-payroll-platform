"""UK HMRC PAYE payments as statutory records (UK reports specimen Phase 3)

Revision ID: f6a2c8e4b1d7
Revises: e4b7c2d9f1a6
Create Date: 2026-12-22 18:00:00.000000

Widens ck_statutory_record_type on payroll_statutory_records to allow
'UK_PAYE_PAYMENT': a payment the employer made to HMRC for a tax month (amount,
date paid, reference), typed in from their bank / HMRC record. The P32 and the
PAYE / NIC payment report show it as Paid; nothing in payroll reads it.
No data change. Downgrade REFUSES while any UK_PAYE_PAYMENT row exists.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f6a2c8e4b1d7'
down_revision: Union[str, Sequence[str], None] = 'e4b7c2d9f1a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payroll_statutory_records'
_NAME = 'ck_statutory_record_type'
_OLD = "record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT')"
_NEW = ("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT', "
        "'UK_PAYE_PAYMENT')")


def _swap(check: str) -> None:
    if not sa.inspect(op.get_bind()).has_table(_TABLE):
        return
    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_constraint(_NAME, type_='check')
        batch.create_check_constraint(_NAME, check)


def upgrade() -> None:
    _swap(_NEW)


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table(_TABLE) and bind.execute(sa.text(
            f"SELECT COUNT(*) FROM {_TABLE} WHERE record_type = 'UK_PAYE_PAYMENT'")).scalar():
        raise RuntimeError("UK_PAYE_PAYMENT records exist; downgrading would make them invalid. Remove them first.")
    _swap(_OLD)
