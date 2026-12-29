"""What the Mexico CFDI lifecycle migration b5e1c7d9a3f2 adds, as the deploy
drift filter (scripts/drift_pending_filter.pending_objects) reports it — shared
by the earlier migrations' "explains every pending object" tests."""

MX_LIFECYCLE_TABLES = {"payroll_mx_document_access_events"}
MX_LIFECYCLE_COLUMNS = {
    "payroll_mx_cfdi_documents": {"event_key", "document_subtype", "state_code", "snapshot_hash", "ruleset_version",
                                  "issuing_cert_token", "document_locale", "published_at", "delivery_status",
                                  "cancel_outcome", "employer_profile_id"},
    "payroll_mx_cfdi_schema_releases": {"effective_from", "effective_to"},
}

# Migration e4b7c2a9d1f3 (certification runs tied to a pack): the pack a run
# certified and its content fingerprint - pending on top of every earlier stamp.
CERT_RUN_PACK_COLUMNS = {"payroll_test_certification_runs": {"jurisdiction_pack_id", "content_fingerprint"}}

# Payslips module: run approval history (f6a9c4a63f0d) and payslip email
# delivery attempts (3c8e1a5f7b20), employee links / access events / requests
# (7d2b9e4c1a60), cancelled / superseded payslips (9a4f6c2d8b31), settings +
# audit (c7e2a9d4f1b6) - new tables pending on top of every earlier stamp.
PAYSLIPS_MODULE_TABLES = {"payroll_run_status_events", "payslip_distributions", "payslip_access_links",
                          "payslip_access_events", "payslip_requests", "payslip_revisions",
                          "payslip_settings", "payslip_audit_events",
                          # Overtime that calculates (b9e5c1a7d3f4): per-employee approval decisions - a new table pending on top of every
                          # earlier stamp, counted here because every drift-filter test already subtracts this set.
                          "payroll_overtime_approvals"}

# Microsoft / Apple sign-in and Company SSO domains (d3f5a7c9e2b1, from main):
# tables pending on top of every earlier stamp.
# Multi-organization M1 login identities (9d4b6e2f7a1c, 2026-12-12): one table + users.identity_id, pending on
# top of every earlier stamp; counted with the sign-in tables.
LOGIN_IDENTITY_TABLES = {"login_identities"}
LOGIN_IDENTITY_COLUMNS = {"users": {"identity_id"}}


# Batch A item 4 (f3c9e5a7b1d4): credit-note integrity columns on existing billing tables, pending on every earlier stamp.
_MC = {"created_by_user_id", "approved_by_user_id", "approved_at", "published_by_user_id"}   # maker-checker a5d1f7c3e9b2
BILLING_CREDIT_NOTE_COLUMNS = {"enterprise_order_forms": {"acceptance_status", "sent_at", "accepted_at"}, "billing_invoices": {"amount_credited", "amount_refunded", "number", "due_date", "paid_at", "subtotal"}, "billing_credit_notes": {"stripe_credit_note_id"},
                               "billing_plan_versions": set(_MC), "billing_price_catalog_items": _MC | {"replaces_item_id"}}


def pop_login_identity_columns(columns: dict) -> bool:
    """Remove users.identity_id (multi-org M1) from a pending-columns map; other pending users columns stay.
    Also drops the Batch A billing credit-note columns, which every caller of this helper has pending too."""
    for table, cols in BILLING_CREDIT_NOTE_COLUMNS.items():
        if table in columns:
            columns[table] -= cols
            if not columns[table]:
                del columns[table]
    users = columns.get("users")
    if not users or "identity_id" not in users:
        return False
    users.discard("identity_id")
    if not users:
        del columns["users"]
    return True
SOCIAL_SIGN_IN_TABLES = {"user_oauth_identities", "oauth_pending", "organization_sso_domains"} | LOGIN_IDENTITY_TABLES

# Billing overhaul P4 (d304f3ca7228): billing document center tables, pending
# on top of every earlier stamp.
# India TDS ledger (f3b8d2a6c4e1), India Form 138 filings (b7d1f4a9c2e5) and UK / Canada
# statutory records (c3e9a5d1f7b2): pending on top of every earlier stamp too.
STATUTORY_REPORT_TABLES = {"payroll_in_tds_liabilities", "payroll_in_tds_liability_sources", "payroll_in_tds_challans",
                           "payroll_in_form138_filings", "payroll_statutory_records",
                           "payroll_short_day_decisions",   # + attendance short days review (b5e2d7a9c4f1, 2026-12-24)
                           "payroll_jurisdiction_pauses"}   # + jurisdiction pause switch (b7d3f1a9c5e2, 2026-12-29)
BILLING_OVERHAUL_TABLES = {"billing_documents", "billing_document_sequences", "billing_stripe_events", "billing_dunning_notices", "inapp_notifications"} | STATUTORY_REPORT_TABLES  # + Batch A item 2 webhook ledger d1a7c3e9b5f2
