"""US federal deposits, state withholding deposits and local tax payments as statutory records (US reports P1)

Revision ID: c8f2a6d4e1b7
Revises: b5e2d7a9c4f1
Create Date: 2026-12-24 18:00:00.000000

Widens ck_statutory_record_type on payroll_statutory_records to allow
'US_FEDERAL_DEPOSIT' (an EFTPS deposit of 941 or 940 taxes), 'US_STATE_WH_DEPOSIT'
(a state income tax withholding deposit) and 'US_LOCAL_TAX_PAYMENT' (a local
earned income tax / local services tax payment). Typed in from the employer's own
documents; nothing in payroll reads them. No data change. Downgrade REFUSES while
any such row exists.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c8f2a6d4e1b7'
down_revision: Union[str, Sequence[str], None] = 'b5e2d7a9c4f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payroll_statutory_records'
_NAME = 'ck_statutory_record_type'
_OLD = ("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT', "
        "'UK_PAYE_PAYMENT', 'CA_RQ_REMITTANCE_PAYMENT', 'CA_T4A_PAYMENT', 'AU_BAS_PAYMENT', "
        "'AU_SUPER_FUND_RESPONSE')")
_NEW = ("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT', "
        "'UK_PAYE_PAYMENT', 'CA_RQ_REMITTANCE_PAYMENT', 'CA_T4A_PAYMENT', 'AU_BAS_PAYMENT', "
        "'AU_SUPER_FUND_RESPONSE', 'US_FEDERAL_DEPOSIT', 'US_STATE_WH_DEPOSIT', 'US_LOCAL_TAX_PAYMENT')")
_ADDED = "('US_FEDERAL_DEPOSIT', 'US_STATE_WH_DEPOSIT', 'US_LOCAL_TAX_PAYMENT')"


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
            f"SELECT COUNT(*) FROM {_TABLE} WHERE record_type IN {_ADDED}")).scalar():
        raise RuntimeError("US deposit or local tax payment records exist; downgrading would make them invalid. "
                           "Remove them first.")
    _swap(_OLD)
