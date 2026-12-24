"""Australia ATO BAS payments as statutory records (Australia reports P2)

Revision ID: e7b3c9a5d2f8
Revises: d6a2b9e4f1c3
Create Date: 2026-12-24 12:00:00.000000

Widens ck_statutory_record_type on payroll_statutory_records to allow
'AU_BAS_PAYMENT' (a payment the employer made to the ATO for a BAS period's
PAYG withholding). Typed in from the employer's own documents; nothing in
payroll reads it. No data change. Downgrade REFUSES while any such row exists.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e7b3c9a5d2f8'
down_revision: Union[str, Sequence[str], None] = 'd6a2b9e4f1c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payroll_statutory_records'
_NAME = 'ck_statutory_record_type'
_OLD = ("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT', "
        "'UK_PAYE_PAYMENT', 'CA_RQ_REMITTANCE_PAYMENT', 'CA_T4A_PAYMENT')")
_NEW = ("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT', "
        "'UK_PAYE_PAYMENT', 'CA_RQ_REMITTANCE_PAYMENT', 'CA_T4A_PAYMENT', 'AU_BAS_PAYMENT')")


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
            f"SELECT COUNT(*) FROM {_TABLE} WHERE record_type = 'AU_BAS_PAYMENT'")).scalar():
        raise RuntimeError("ATO BAS payment records exist; downgrading would make them invalid. Remove them first.")
    _swap(_OLD)
