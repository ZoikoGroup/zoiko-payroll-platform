"""Policy -> Integrations -> Email becomes the main switch for payroll emails: turn it ON once for every organisation

Revision ID: c7e3a9f1d5b8
Revises: b2f8d4a6c1e9
Create Date: 2026-12-28 14:00:00.000000

Until now the Email switch was stored but never read, so some organisations have it OFF without that ever
having stopped an email. From this release it stops every payroll email to employees, so it is set back to ON
for every organisation once; an organisation that really wants payroll emails off turns it off again.
Data only, no schema change; nothing in payroll calculation reads it. Downgrade does nothing (the earlier
values had no effect and are not kept).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c7e3a9f1d5b8'
down_revision: Union[str, Sequence[str], None] = 'b2f8d4a6c1e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = 'payroll_policy_integrations'


def upgrade() -> None:
    if _TABLE not in sa.inspect(op.get_bind()).get_table_names():
        return
    op.execute(sa.text(
        f"UPDATE {_TABLE} SET enabled = :on "
        "WHERE category = 'notifications' AND provider_key = 'email' AND enabled = :off"
    ).bindparams(on=True, off=False))


def downgrade() -> None:
    pass
