"""in-app notifications (the bell): one row per user per event

Revision ID: d8b4f2a6c1e3
Revises: c7a3e1d9f5b4
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "d8b4f2a6c1e3"
down_revision = "c7a3e1d9f5b4"
branch_labels = None
depends_on = None


def upgrade():
    if "inapp_notifications" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "inapp_notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("link", sa.String(300), nullable=True),
        sa.Column("dedupe_key", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("read_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("user_id", "dedupe_key", name="uq_inapp_notification_user_key"),
    )
    op.create_index("ix_inapp_notifications_user_unread", "inapp_notifications", ["user_id", "read_at"])
    op.create_index("ix_inapp_notifications_organization_id", "inapp_notifications", ["organization_id"])


def downgrade():
    op.drop_table("inapp_notifications")
