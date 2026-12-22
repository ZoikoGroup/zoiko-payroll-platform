"""Canada Revenu Québec payments and T4A contractor payments as statutory records (Canada reports P2/P4)

Revision ID: b3e8d1f4a6c2
Revises: a7d3e9f2c5b8
Create Date: 2026-12-22 22:00:00.000000

Widens ck_statutory_record_type on payroll_statutory_records to allow
'CA_RQ_REMITTANCE_PAYMENT' (a payment the employer made to Revenu Québec for a
month's source deductions) and 'CA_T4A_PAYMENT' (fees / commissions / other
income paid to a contractor in a year, for the T4A slip). Typed in from the
employer's own documents; nothing in payroll reads them.
No data change. Downgrade REFUSES while any row of either type exists.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b3e8d1f4a6c2'
down_revision: Union[str, Sequence[str], None] = 'a7d3e9f2c5b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payroll_statutory_records'
_NAME = 'ck_statutory_record_type'
_OLD = ("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT', "
        "'UK_PAYE_PAYMENT')")
_NEW = ("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT', "
        "'UK_PAYE_PAYMENT', 'CA_RQ_REMITTANCE_PAYMENT', 'CA_T4A_PAYMENT')")
_ADDED = ('CA_RQ_REMITTANCE_PAYMENT', 'CA_T4A_PAYMENT')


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
            f"SELECT COUNT(*) FROM {_TABLE} WHERE record_type IN ('CA_RQ_REMITTANCE_PAYMENT', 'CA_T4A_PAYMENT')")).scalar():
        raise RuntimeError("Revenu Québec payment or T4A records exist; downgrading would make them invalid. "
                           "Remove them first.")
    _swap(_OLD)
