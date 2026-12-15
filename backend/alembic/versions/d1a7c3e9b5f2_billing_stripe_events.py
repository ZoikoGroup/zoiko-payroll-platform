"""billing_stripe_events: insert-first Stripe webhook ledger

Revision ID: d1a7c3e9b5f2
Revises: c0f6d2b8e4a5
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "d1a7c3e9b5f2"
down_revision = "c0f6d2b8e4a5"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if "billing_stripe_events" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "billing_stripe_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_id", sa.String(100), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("livemode", sa.Boolean(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="processing"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_billing_stripe_events_id", "billing_stripe_events", ["id"])
    op.create_index("ix_billing_stripe_events_event_id", "billing_stripe_events", ["event_id"], unique=True)
    op.create_index("ix_billing_stripe_events_event_type", "billing_stripe_events", ["event_type"])
    op.create_index("ix_billing_stripe_events_status", "billing_stripe_events", ["status"])


def downgrade():
    op.drop_table("billing_stripe_events")
