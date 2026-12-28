"""Support Access: one approval (the organization's) and a Start session step

Revision ID: e4a7c1f9b3d6
Revises: a8e4c2f6d1b9
Create Date: 2026-12-28 18:00:00.000000

* New grant status 'approved': the organization approved; the requester has 60 minutes (start_by_at) to
  press Start session. The temporary login and the 5/15/30-minute clock begin only then.
* 'approved' joins the status CHECK and the one-live-grant-per-operator partial unique index.
* The independent Zoiko approval is retired: grants still waiting for it with the organization's approval
  already given move to 'approved' (start window from now); every pending grant stops requiring it.
Downgrade: 'approved' grants become expired_unused, then the old CHECK/index return and start_by_at is dropped.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e4a7c1f9b3d6'
down_revision: Union[str, Sequence[str], None] = 'a8e4c2f6d1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_T = 'support_access_grants'
_CK = 'ck_support_grant_status'
_IX = 'uq_support_grant_one_live_per_operator'
_NEW_STATUSES = ("status IN ('pending_approval','approved','active','denied','cancelled','revoked',"
                 "'exited','expired','expired_unused')")
_OLD_STATUSES = ("status IN ('pending_approval','active','denied','cancelled','revoked','exited',"
                 "'expired','expired_unused')")
_NEW_LIVE = "status IN ('pending_approval','approved','active')"
_OLD_LIVE = "status IN ('pending_approval','active')"

# Same SQLite triggers the model installs (a batch table rebuild drops them).
_SQLITE_WINDOW_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS support_grant_window_ins BEFORE INSERT ON support_access_grants "
    "WHEN NEW.activated_at IS NOT NULL AND NEW.expires_at IS NOT NULL AND "
    "(julianday(NEW.expires_at) - julianday(NEW.activated_at)) * 1440.0 > 30.0001 "
    "BEGIN SELECT RAISE(ABORT, 'support access window exceeds 30 minutes'); END",
    "CREATE TRIGGER IF NOT EXISTS support_grant_window_upd BEFORE UPDATE ON support_access_grants "
    "WHEN NEW.activated_at IS NOT NULL AND NEW.expires_at IS NOT NULL AND "
    "(julianday(NEW.expires_at) - julianday(NEW.activated_at)) * 1440.0 > 30.0001 "
    "BEGIN SELECT RAISE(ABORT, 'support access window exceeds 30 minutes'); END",
)


def _swap(bind, check_sql: str, live_sql: str) -> None:
    op.drop_index(_IX, table_name=_T)
    if bind.dialect.name == 'sqlite':
        with op.batch_alter_table(_T, recreate='always') as batch:
            batch.drop_constraint(_CK, type_='check')
            batch.create_check_constraint(_CK, check_sql)
        for ddl in _SQLITE_WINDOW_TRIGGERS:
            op.execute(ddl)
    else:
        op.drop_constraint(_CK, _T, type_='check')
        op.create_check_constraint(_CK, _T, check_sql)
    op.create_index(_IX, _T, ['requested_by_user_id'], unique=True,
                    sqlite_where=sa.text(live_sql), postgresql_where=sa.text(live_sql))


def upgrade() -> None:
    bind = op.get_bind()
    if _T not in sa.inspect(bind).get_table_names():
        return
    op.add_column(_T, sa.Column('start_by_at', sa.DateTime(), nullable=True))
    _swap(bind, _NEW_STATUSES, _NEW_LIVE)
    # Retire the second approval for grants still waiting on it.
    op.execute(sa.text(
        f"UPDATE {_T} SET status = 'approved', start_by_at = CURRENT_TIMESTAMP + INTERVAL '60 minutes' "
        "WHERE status = 'pending_approval' AND approved_by_user_id IS NOT NULL"
    ) if bind.dialect.name == 'postgresql' else sa.text(
        f"UPDATE {_T} SET status = 'approved', start_by_at = datetime('now', '+60 minutes') "
        "WHERE status = 'pending_approval' AND approved_by_user_id IS NOT NULL"
    ))
    op.execute(sa.text(f"UPDATE {_T} SET zoiko_required = :f WHERE status IN ('pending_approval', 'approved')")
               .bindparams(f=False))


def downgrade() -> None:
    bind = op.get_bind()
    if _T not in sa.inspect(bind).get_table_names():
        return
    op.execute(sa.text(f"UPDATE {_T} SET status = 'expired_unused', ended_at = CURRENT_TIMESTAMP "
                       "WHERE status = 'approved'"))
    _swap(bind, _OLD_STATUSES, _OLD_LIVE)
    if bind.dialect.name == 'sqlite':
        with op.batch_alter_table(_T, recreate='always') as batch:
            batch.drop_column('start_by_at')
        for ddl in _SQLITE_WINDOW_TRIGGERS:
            op.execute(ddl)
    else:
        op.drop_column(_T, 'start_by_at')
