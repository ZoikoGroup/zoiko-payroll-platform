"""billing documents + document sequences; communication_events.billing_document_id

Revision ID: d304f3ca7228
Revises: b6d41e9a2c73
Create Date: 2026-12-01 00:00:00.000000

billing_document_sequences: last Zoiko document number per (kind, year).
billing_documents: every billing document an organization received - Zoiko
issued (order form, credit note, manually billed invoice: number + stored
PDF) or a Stripe card invoice (indexed only; Stripe's copy is the legal one).
communication_events.billing_document_id: which document an email delivered.

Additive and idempotent (each table / column is skipped when it exists).
Downgrade drops the two tables and the column. Issued PDFs live only in
billing_documents.pdf_bytes, so downgrade REFUSES while any Zoiko-issued
document exists, unless BILLING_DOCUMENTS_DOWNGRADE_CONFIRMED=1 is set (export
them first - see docs/billing/ROLLBACK_PLAN.md).
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd304f3ca7228'
down_revision: Union[str, Sequence[str], None] = 'b6d41e9a2c73'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SEQ_TABLE = 'billing_document_sequences'
DOC_TABLE = 'billing_documents'
COMM_TABLE = 'communication_events'
COMM_COLUMN = 'billing_document_id'


def _inspector():
    return sa.inspect(op.get_bind())


def _is_postgres():
    return op.get_bind().dialect.name == 'postgresql'


def upgrade() -> None:
    if _is_postgres():
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    tables = set(_inspector().get_table_names())

    if SEQ_TABLE not in tables:
        op.create_table(
            'billing_document_sequences',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('kind', sa.String(20), nullable=False),
            sa.Column('year', sa.Integer(), nullable=False),
            sa.Column('last_number', sa.Integer(), nullable=False, server_default='0'),
            sa.UniqueConstraint('kind', 'year', name='uq_billing_document_sequence_kind_year'),
        )
        op.create_index('ix_billing_document_sequences_id', SEQ_TABLE, ['id'])

    if DOC_TABLE not in tables:
        op.create_table(
            'billing_documents',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('organization_id', sa.Integer(), nullable=False),
            sa.Column('kind', sa.String(20), nullable=False),
            sa.Column('number', sa.String(40), nullable=True),
            sa.Column('source', sa.String(20), nullable=False, server_default='zoiko'),
            sa.Column('billing_invoice_id', sa.Integer(), sa.ForeignKey('billing_invoices.id'), nullable=True),
            sa.Column('credit_note_id', sa.Integer(), sa.ForeignKey('billing_credit_notes.id'), nullable=True),
            sa.Column('order_form_id', sa.Integer(), sa.ForeignKey('enterprise_order_forms.id'), nullable=True),
            sa.Column('stripe_object_id', sa.String(100), nullable=True),
            sa.Column('currency', sa.String(3), nullable=False),
            sa.Column('subtotal', sa.Numeric(12, 2), nullable=True),
            sa.Column('tax_amount', sa.Numeric(12, 2), nullable=True),
            sa.Column('total', sa.Numeric(12, 2), nullable=True),
            sa.Column('issued_at', sa.DateTime(), nullable=False),
            sa.Column('pdf_bytes', sa.LargeBinary(), nullable=True),
            sa.Column('pdf_sha256', sa.String(64), nullable=True),
            sa.Column('status', sa.String(20), nullable=False, server_default='issued'),
            sa.Column('created_by_user_id', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint('number', name='uq_billing_documents_number'),
        )
        op.create_index('ix_billing_documents_id', DOC_TABLE, ['id'])
        op.create_index('ix_billing_documents_organization_id', DOC_TABLE, ['organization_id'])
        op.create_index('ix_billing_documents_kind', DOC_TABLE, ['kind'])
        op.create_index('ix_billing_documents_billing_invoice_id', DOC_TABLE, ['billing_invoice_id'])

    if COMM_TABLE in tables:
        columns = {c['name'] for c in _inspector().get_columns(COMM_TABLE)}
        if COMM_COLUMN not in columns:
            op.add_column(COMM_TABLE, sa.Column(COMM_COLUMN, sa.Integer(), nullable=True))
            op.create_index('ix_communication_events_billing_document_id', COMM_TABLE, [COMM_COLUMN])


def downgrade() -> None:
    if _is_postgres():
        op.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    inspector = _inspector()
    tables = set(inspector.get_table_names())

    if DOC_TABLE in tables and os.environ.get('BILLING_DOCUMENTS_DOWNGRADE_CONFIRMED') != '1':
        issued = op.get_bind().execute(
            sa.text(f"SELECT COUNT(*) FROM {DOC_TABLE} WHERE source = 'zoiko'")
        ).scalar()
        if issued:
            raise RuntimeError(
                f"{issued} Zoiko-issued billing document(s) exist; their PDFs would be lost. Export them "
                "(docs/billing/ROLLBACK_PLAN.md), then set BILLING_DOCUMENTS_DOWNGRADE_CONFIRMED=1."
            )

    if COMM_TABLE in tables:
        columns = {c['name'] for c in inspector.get_columns(COMM_TABLE)}
        if COMM_COLUMN in columns:
            indexes = {i['name'] for i in inspector.get_indexes(COMM_TABLE)}
            if 'ix_communication_events_billing_document_id' in indexes:
                op.drop_index('ix_communication_events_billing_document_id', table_name=COMM_TABLE)
            with op.batch_alter_table(COMM_TABLE) as batch:
                batch.drop_column(COMM_COLUMN)
    if DOC_TABLE in tables:
        op.drop_table(DOC_TABLE)
    if SEQ_TABLE in tables:
        op.drop_table(SEQ_TABLE)
