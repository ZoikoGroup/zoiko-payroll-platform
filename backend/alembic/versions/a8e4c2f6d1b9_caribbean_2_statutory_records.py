"""Puerto Rico, Trinidad and Tobago, Jamaica and Guyana payments as statutory records (Caribbean reports 2, P1)

Revision ID: a8e4c2f6d1b9
Revises: c7e3a9f1d5b8
Create Date: 2026-12-28 16:00:00.000000

Widens ck_statutory_record_type on payroll_statutory_records to allow the payments typed in from the employer's own
documents: Hacienda and IRS deposits (Puerto Rico), BIR and NIB payments (Trinidad and Tobago), the SO1 payment to
TAJ (Jamaica), GRA and NIS payments (Guyana). Nothing in payroll reads them. No data change. Downgrade REFUSES while
any such row exists.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a8e4c2f6d1b9'
down_revision: Union[str, Sequence[str], None] = 'c7e3a9f1d5b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payroll_statutory_records'
_NAME = 'ck_statutory_record_type'
_OLD = ("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT', "
        "'UK_PAYE_PAYMENT', 'CA_RQ_REMITTANCE_PAYMENT', 'CA_T4A_PAYMENT', 'AU_BAS_PAYMENT', "
        "'AU_SUPER_FUND_RESPONSE', 'US_FEDERAL_DEPOSIT', 'US_STATE_WH_DEPOSIT', 'US_LOCAL_TAX_PAYMENT', "
        "'DO_DGII_PAYMENT', 'DO_TSS_PAYMENT_RECORD', 'DO_IR17_ITEM', 'BB_PAYE_PAYMENT', 'BB_NIS_PAYMENT', "
        "'BS_NIB_PAYMENT', 'BS_NIB_ARREARS_ITEM', 'KY_PENSION_REMITTANCE', 'KY_HEALTH_PREMIUM_PAYMENT')")
_ADDED = ("('PR_HACIENDA_DEPOSIT', 'PR_IRS_DEPOSIT', 'TT_BIR_PAYMENT', 'TT_NIB_PAYMENT', 'JM_SO1_PAYMENT', "
          "'GY_GRA_PAYMENT', 'GY_NIS_PAYMENT')")
_NEW = _OLD[:-1] + ", " + _ADDED[1:]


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
        raise RuntimeError("Puerto Rico, Trinidad and Tobago, Jamaica or Guyana payment records exist; downgrading "
                           "would make them invalid. Remove them first.")
    _swap(_OLD)
