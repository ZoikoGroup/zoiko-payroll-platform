"""Multi-organization step M1: login identities (one per person), linked from users

Revision ID: 9d4b6e2f7a1c
Revises: c2e7a4b9d1f3
Create Date: 2026-12-12 00:00:00.000000

Additive only - nothing anyone sees changes:
  * new table login_identities (id, email, email_normalized UNIQUE, timestamps) - the person behind one or more
    login users. It holds no organization data.
  * users.identity_id (nullable, FK RESTRICT) - which person a login user is.
  * backfill: one identity per existing email (lower-cased, trimmed). Emails are already unique on users; if two
    rows differ only in letter case they are BOTH left unlinked (identity_id NULL), never joined - such rows keep
    working exactly as before, and the count is printed for review.
users.email stays UNIQUE (a second organization for the same email arrives only in a later step, behind a flag).
Passwords, MFA and sign-in links are unchanged.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '9d4b6e2f7a1c'
down_revision: Union[str, Sequence[str], None] = 'c2e7a4b9d1f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FK_NAME = 'fk_users_identity_id_login_identities'


def upgrade() -> None:
    op.create_table(
        'login_identities',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('email', sa.String(length=200), nullable=False),
        sa.Column('email_normalized', sa.String(length=200), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_login_identities_id', 'login_identities', ['id'])
    op.create_index('ix_login_identities_email_normalized', 'login_identities', ['email_normalized'], unique=True)

    op.add_column('users', sa.Column('identity_id', sa.Integer(), nullable=True))
    op.create_index('ix_users_identity_id', 'users', ['identity_id'])
    bind = op.get_bind()
    if bind.dialect.name != 'sqlite':
        op.create_foreign_key(FK_NAME, 'users', 'login_identities', ['identity_id'], ['id'], ondelete='RESTRICT')

    users = sa.table('users', sa.column('id', sa.Integer), sa.column('email', sa.String),
                     sa.column('identity_id', sa.Integer))
    identities = sa.table('login_identities', sa.column('id', sa.Integer), sa.column('email', sa.String),
                          sa.column('email_normalized', sa.String), sa.column('created_at', sa.DateTime),
                          sa.column('updated_at', sa.DateTime))
    groups = {}
    for user_id, email in bind.execute(sa.select(users.c.id, users.c.email)).fetchall():
        normalized = str(email or '').strip().lower()
        if normalized:
            groups.setdefault(normalized, []).append((user_id, str(email).strip()))
    now = sa.func.now()
    linked = left_unlinked = 0
    for normalized, rows in groups.items():
        if len(rows) != 1:
            left_unlinked += len(rows)            # case-variant duplicates: never joined
            continue
        user_id, email = rows[0]
        identity_id = bind.execute(identities.insert().values(email=email, email_normalized=normalized,
                                                              created_at=now, updated_at=now)
                                   .returning(identities.c.id)).scalar_one()
        bind.execute(users.update().where(users.c.id == user_id).values(identity_id=identity_id))
        linked += 1
    print(f"[login_identities] linked {linked} user(s); left {left_unlinked} case-variant duplicate row(s) unlinked")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != 'sqlite':
        op.drop_constraint(FK_NAME, 'users', type_='foreignkey')
    op.drop_index('ix_users_identity_id', table_name='users')
    op.drop_column('users', 'identity_id')
    op.drop_index('ix_login_identities_email_normalized', table_name='login_identities')
    op.drop_index('ix_login_identities_id', table_name='login_identities')
    op.drop_table('login_identities')
