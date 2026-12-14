"""Multi-organization step M2: one email may have one user row per organization

Revision ID: e5b8c2a7d9f4
Revises: 9d4b6e2f7a1c
Create Date: 2026-12-12 00:00:00.000000

Replaces the single UNIQUE index on users.email with three narrower unique indexes:
  * uq_users_email_organization   (email, organization_id)   - one row per email per organization;
  * uq_users_email_platform       (email) WHERE organization_id IS NULL - platform accounts stay unique;
  * uq_users_identity_organization (identity_id, organization_id) - one row per person per organization.
ix_users_email is recreated as a plain (non-unique) index for look-ups.

No data changes: today every email has exactly one row, so all three indexes are satisfied. The application
still refuses a second row for an email unless the multi-organization flow adds it on purpose (model listener in
auth/models.py), and that flow is off unless MULTI_ORG_ENABLED is set.

Downgrade restores UNIQUE(users.email); it fails (and changes nothing) if an email already has rows in two
organizations - remove those memberships first.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e5b8c2a7d9f4'
down_revision: Union[str, Sequence[str], None] = '9d4b6e2f7a1c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PLATFORM_ONLY = sa.text('organization_id IS NULL')


def upgrade() -> None:
    op.drop_index('ix_users_email', table_name='users')
    op.create_index('ix_users_email', 'users', ['email'], unique=False)
    op.create_index('uq_users_email_organization', 'users', ['email', 'organization_id'], unique=True)
    op.create_index('uq_users_email_platform', 'users', ['email'], unique=True,
                    postgresql_where=_PLATFORM_ONLY, sqlite_where=_PLATFORM_ONLY)
    op.create_index('uq_users_identity_organization', 'users', ['identity_id', 'organization_id'], unique=True)


def downgrade() -> None:
    op.drop_index('uq_users_identity_organization', table_name='users')
    op.drop_index('uq_users_email_platform', table_name='users')
    op.drop_index('uq_users_email_organization', table_name='users')
    op.drop_index('ix_users_email', table_name='users')
    op.create_index('ix_users_email', 'users', ['email'], unique=True)
