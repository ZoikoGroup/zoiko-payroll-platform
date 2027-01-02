"""Ireland, Hong Kong and UAE payments and Hong Kong IR56M payees as statutory records (NZ / IE / HK / AE forms P1)

Revision ID: e5c9a3f7b2d4
Revises: b3f7d1a9c5e2
Create Date: 2027-01-01 12:00:00.000000

Widens ck_statutory_record_type on payroll_statutory_records to allow what the employer types in from its own
documents: Revenue payments (Ireland), MPF contribution payments and IR56M payees (Hong Kong), GPSSA payments (UAE).
Nothing in payroll reads them. No data change. Downgrade REFUSES while any such row exists.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e5c9a3f7b2d4'
down_revision: Union[str, Sequence[str], None] = 'b3f7d1a9c5e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payroll_statutory_records'
_NAME = 'ck_statutory_record_type'
_OLD = ("record_type IN ('UK_PREVIOUS_EMPLOYMENT', 'UK_P11D_BENEFIT', 'CA_ROE_DETAILS', 'CA_REMITTANCE_PAYMENT', "
        "'UK_PAYE_PAYMENT', 'CA_RQ_REMITTANCE_PAYMENT', 'CA_T4A_PAYMENT', 'AU_BAS_PAYMENT', "
        "'AU_SUPER_FUND_RESPONSE', 'US_FEDERAL_DEPOSIT', 'US_STATE_WH_DEPOSIT', 'US_LOCAL_TAX_PAYMENT', "
        "'DO_DGII_PAYMENT', 'DO_TSS_PAYMENT_RECORD', 'DO_IR17_ITEM', 'BB_PAYE_PAYMENT', 'BB_NIS_PAYMENT', "
        "'BS_NIB_PAYMENT', 'BS_NIB_ARREARS_ITEM', 'KY_PENSION_REMITTANCE', 'KY_HEALTH_PREMIUM_PAYMENT', "
        "'PR_HACIENDA_DEPOSIT', 'PR_IRS_DEPOSIT', 'TT_BIR_PAYMENT', 'TT_NIB_PAYMENT', 'JM_SO1_PAYMENT', "
        "'GY_GRA_PAYMENT', 'GY_NIS_PAYMENT')")
_ADDED = "('IE_REVENUE_PAYMENT', 'HK_MPF_PAYMENT', 'HK_IR56M_PAYEE', 'AE_GPSSA_PAYMENT')"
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
        raise RuntimeError("Ireland, Hong Kong or UAE statutory records exist; downgrading would make them invalid. "
                           "Remove them first.")
    _swap(_OLD)
