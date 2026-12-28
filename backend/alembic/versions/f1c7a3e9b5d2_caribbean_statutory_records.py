"""Dominican Republic, Barbados, Bahamas and Cayman Islands payment and item records as statutory records (Caribbean reports P1)

Revision ID: f1c7a3e9b5d2
Revises: d9e4b7a2c6f3
Create Date: 2026-12-27 10:00:00.000000

Widens ck_statutory_record_type on payroll_statutory_records to allow the Caribbean records typed in from the
employer's own documents: DGII and TSS payments and IR-17 items (Dominican Republic), PAYE and NIS payments
(Barbados), NIB payments and arrears items (The Bahamas), pension remittances and health premium payments (Cayman
Islands). Nothing in payroll reads them. No data change. Downgrade REFUSES while any such row exists.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f1c7a3e9b5d2'
down_revision: Union[str, Sequence[str], None] = 'd9e4b7a2c6f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payroll_statutory_records'
_NAME = 'ck_statutory_record_type'
_OLD = ("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT', "
        "'UK_PAYE_PAYMENT', 'CA_RQ_REMITTANCE_PAYMENT', 'CA_T4A_PAYMENT', 'AU_BAS_PAYMENT', "
        "'AU_SUPER_FUND_RESPONSE', 'US_FEDERAL_DEPOSIT', 'US_STATE_WH_DEPOSIT', 'US_LOCAL_TAX_PAYMENT')")
_ADDED = ("('DO_DGII_PAYMENT', 'DO_TSS_PAYMENT_RECORD', 'DO_IR17_ITEM', 'BB_PAYE_PAYMENT', 'BB_NIS_PAYMENT', "
          "'BS_NIB_PAYMENT', 'BS_NIB_ARREARS_ITEM', 'KY_PENSION_REMITTANCE', 'KY_HEALTH_PREMIUM_PAYMENT')")
_NEW = ("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT', "
        "'UK_PAYE_PAYMENT', 'CA_RQ_REMITTANCE_PAYMENT', 'CA_T4A_PAYMENT', 'AU_BAS_PAYMENT', "
        "'AU_SUPER_FUND_RESPONSE', 'US_FEDERAL_DEPOSIT', 'US_STATE_WH_DEPOSIT', 'US_LOCAL_TAX_PAYMENT', "
        "'DO_DGII_PAYMENT', 'DO_TSS_PAYMENT_RECORD', 'DO_IR17_ITEM', 'BB_PAYE_PAYMENT', 'BB_NIS_PAYMENT', "
        "'BS_NIB_PAYMENT', 'BS_NIB_ARREARS_ITEM', 'KY_PENSION_REMITTANCE', 'KY_HEALTH_PREMIUM_PAYMENT')")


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
        raise RuntimeError("Caribbean payment or item records exist; downgrading would make them invalid. "
                           "Remove them first.")
    _swap(_OLD)
