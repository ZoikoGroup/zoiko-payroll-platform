"""email delivery tracking: provider message id + delivery status on communication_events,
the address suppression list and the provider-event ledger

Additive only: nullable columns and two new tables, so no existing row can break.

Revision ID: f1d6b4c8e2a3
Revises: e9c5a3b7d1f2
Create Date: 2026-12-16
"""
from alembic import op
import sqlalchemy as sa

revision = "f1d6b4c8e2a3"
down_revision = "e9c5a3b7d1f2"
branch_labels = None
depends_on = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if "provider_message_id" not in {c["name"] for c in insp.get_columns("communication_events")}:
        with op.batch_alter_table("communication_events") as b:
            b.add_column(sa.Column("provider_message_id", sa.String(255), nullable=True))
            b.add_column(sa.Column("delivery_status", sa.String(20), nullable=True))
            b.add_column(sa.Column("delivery_status_at", sa.DateTime(), nullable=True))
            b.add_column(sa.Column("delivery_reason", sa.String(300), nullable=True))
            b.create_index("ix_communication_events_provider_message_id", ["provider_message_id"])
    tables = set(insp.get_table_names())
    if "email_suppressions" not in tables:
        op.create_table(
            "email_suppressions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("email", sa.String(200), nullable=False),
            sa.Column("reason", sa.String(20), nullable=False),
            sa.Column("detail", sa.String(300), nullable=True),
            sa.Column("organization_id", sa.Integer(), nullable=True),
            sa.Column("source_event_id", sa.String(200), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("cleared_at", sa.DateTime(), nullable=True),
            sa.Column("cleared_by_user_id", sa.Integer(), nullable=True),
            sa.Column("clear_reason", sa.String(300), nullable=True),
        )
        op.create_index("ix_email_suppressions_email", "email_suppressions", ["email"], unique=True)
        op.create_index("ix_email_suppressions_organization_id", "email_suppressions", ["organization_id"])
    if "email_webhook_events" not in tables:
        op.create_table(
            "email_webhook_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("event_id", sa.String(200), nullable=False),
            sa.Column("message_id", sa.String(255), nullable=True),
            sa.Column("event_type", sa.String(30), nullable=False),
            sa.Column("result", sa.String(30), nullable=False),
            sa.Column("received_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_email_webhook_events_event_id", "email_webhook_events", ["event_id"], unique=True)
        op.create_index("ix_email_webhook_events_message_id", "email_webhook_events", ["message_id"])


def downgrade():
    op.drop_table("email_webhook_events")
    op.drop_table("email_suppressions")
    with op.batch_alter_table("communication_events") as b:
        b.drop_index("ix_communication_events_provider_message_id")
        for name in ("delivery_reason", "delivery_status_at", "delivery_status", "provider_message_id"):
            b.drop_column(name)
