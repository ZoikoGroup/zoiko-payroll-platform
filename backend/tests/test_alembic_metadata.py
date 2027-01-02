"""Metadata-only checks for the checked-in Alembic revision graph.

The graph must have one head, no duplicate revision IDs, and retain the
known Germany migration chain wiring. These tests inspect the files directly
and also load the real Alembic ScriptDirectory without touching a database.
The current graph has head ``c4d5e6f7a8b9`` (drop the Ireland Revenue
submission + monthly return tables, undoing ``9f8e7d6c5b4a``) on top of
``7c3e1a9d5f20`` (merge of main's
``998877665544`` orphan IE/FR column drop with venu's chain, re-adding those
columns if missing) on top of ``998877665544`` (itself on ``f0b1c2d3e4f5``,
making that a branchpoint) and ``a1b2c3d4e5f7`` (add composite index on
payroll_attendance_records for attendance queries, Phase 1.1) on top of
``9f8e7d6c5b4a`` (recreate Ireland Revenue
submission + monthly return tables, ZP-IE-ENG-001 WP2, since dropped again by
``c4d5e6f7a8b9``) on top of
``2c7d9e0f3a5b`` (merge
payroll_ie_ytd_accumulators into payroll_ytd_accumulators, ZP-IE-ENG-001,
7 IE tables -> 3) on top of ``f6b2c4d8e1a3`` (drop the three dead Ireland
tables, same task) on top of ``e5a1c7b9d204`` (add
payroll_ie_statutory_sick_leave_records, ZP-IE-ENG-001 §11/IE-037) on top of
``c7d4e9f1a2b3`` (add ie_calculation_snapshot to payslip_items, also
ZP-IE-ENG-001) on top of ``4b13831d574b`` (ensure
communication_events, itself on top of merge ``5ae06cfda828``), and 160
revisions — the
merge of venu's branch (PR withholding certificates -> France compliance
tables -> France establishments/editable fields -> Ireland) with main's
(communication_events -> drop orphan SGP columns), which forked at
``d4e5f6a7c8b9`` (Rugvedh's auth_email_events table).

Note ``c4d5e6f7a8b9``, ``a1b2c3d4e5f7``, ``9f8e7d6c5b4a``, ``2c7d9e0f3a5b``,
``f6b2c4d8e1a3``, ``e5a1c7b9d204`` and ``c7d4e9f1a2b3`` are plain
single-parent revisions, so they
add no branchpoint: ``test_alembic_branchpoints_are_only_the_known_existing_ones``
is unchanged by them and keeps its own hardcoded list.
"""

import re
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parent.parent
_VERSIONS_DIR = _BACKEND_ROOT / "alembic" / "versions"

_REVISION_RE = re.compile(
    r"^revision\s*(?::\s*str\s*=\s*|=)\s*['\"]([0-9a-f]{12})['\"]", re.MULTILINE
)
_DOWN_REVISION_RAW_RE = re.compile(
    r"^down_revision[^=]*=\s*(?:\(([^)]*)\)|['\"]([0-9a-f]{12})['\"])",
    re.MULTILINE,
)


def _parse_revisions() -> dict:
    """Parse only the `revision` / `down_revision` identifier fields from
    every migration file on disk. Returns {revision_id: list-of-parent-ids}.

    A hand-rolled parser rather than `alembic.script.ScriptDirectory` mainly
    so this test can assert on plain dicts without needing a configured
    Alembic `Config`/env — the graph itself is fully loadable via the real
    API too (see `test_real_alembic_script_directory_loads_single_head`)."""
    revs: dict = {}
    for path in sorted(_VERSIONS_DIR.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        rev_matches = list(_REVISION_RE.finditer(text))
        if not rev_matches:
            continue
        # The `# revision identifiers` block is the final `revision:` /
        # `down_revision:` occurrence in every generated file; taking the
        # last match is resilient against docstrings that quote the words
        # verbatim inside prose.
        rev_id = rev_matches[-1].group(1)
        parents: list = []
        down_matches = list(_DOWN_REVISION_RAW_RE.finditer(text))
        if down_matches:
            down_match = down_matches[-1]
            if down_match.group(1):
                parents = re.findall(r"['\"]([0-9a-f]{12})['\"]", down_match.group(1))
            elif down_match.group(2):
                parents = [down_match.group(2)]
        revs[rev_id] = parents
    return revs


def _children_map(revs: dict) -> dict:
    children: dict = {}
    for rev, parents in revs.items():
        for parent in parents:
            children.setdefault(parent, []).append(rev)
    return children


def test_alembic_heads_is_single_head():
    revs = _parse_revisions()
    children = _children_map(revs)
    heads = sorted(r for r in revs if r not in children)
    # R2 (2026-09-29): origin/main's d4e5f6a7c8b9 -> e7f1a2b3c4d5 ->
    # f0b1c2d3e4f5 -> 998877665544 are carried byte-identically, and the
    # Singapore chain's first revision c3d9e1f4a7b2 now sits on 998877665544,
    # so the graph is linear and identical to the merged main + Singapore one.
    # cd62503afe26 (2026-09-30, Hong Kong ZP-HK-ENG-001): hk_* statutory
    # profile columns, payslip_items.hk_calculation_trace and the seven hk_
    # registries, down_revision 917a54ed2347 (re-parented from 445abd6a9083 at the
    # main integrations — linear, no new branchpoint).
    # 445abd6a9083 (2026-09-29, SG G3 IR8A Revision/Amendment): the
    # sgp_ir8a_modifications table models.SgpIr8aModification declares,
    # down_revision b8e3d5f2a9c7 (was parked on a release-line merge that
    # no longer exists; see the migration docstring).
    # b8e3d5f2a9c7 (2026-09-25, Phase 5.5 SG-018): sgp_pwm_overtime_schedules,
    # down_revision a7c2e9f4b1d6.
    # a7c2e9f4b1d6 (2026-09-24, Phase 5 S1): payroll_employees.sgp_wp_sector /
    # sgp_wp_skill_level / sgp_wp_levy_tier, down_revision f6a1b4c8d3e5
    # f6a1b4c8d3e5 (2026-09-24): sgp_ir21_cases, down_revision e5f9a3b7c2d4
    # (payroll_employees.sgp_work_pass_issue/end_date, on d4e8f2a6b9c1 —
    # payslip_items.sgp_calculation_trace, on c3d9e1f4a7b2 — which added the
    # Singapore CPF employee columns on a5f6e7d8c9b0).
    # 66072e2d80a9 (2026-09-29): merge of that Singapore head with venu's
    # c4d5e6f7a8b9 (Ireland Revenue tables, on 7c3e1a9d5f20 -> 998877665544).
    # e8f1a2b3c4d5 (2026-09-30, ZP-SE-ENG-001): Sweden jurisdiction support
    # (collective agreements, sick episodes, leave ledgers, se_* profile
    # columns), down_revision 66072e2d80a9 — idempotency-guarded.
    # 7a1b2c3d4e5f (ZP-IT-ENG-001): Italy jurisdiction support — Italy
    # employer profile + filing outbox tables, fifteen it_* profile columns,
    # payslip_items.it_calculation_snapshot; down_revision e8f1a2b3c4d5 —
    # idempotency-guarded, and it adds NO new branchpoint (single child of
    # e8f1a2b3c4d5, so the branchpoint list below is unchanged).
    # 917a54ed2347 (ZP-IT-ENG-001 P2): Italy ledgers — CCNL level terms, TFR
    # ledger, F24 lines, LUL entries + it_contractual_weekly_hours; single child
    # of 7a1b2c3d4e5f, so no new branchpoint.
# c9d8e7f6a5b4 (ZP-IT-ENG-001 3A): Italy F24 causale catalog
    # (payroll_it_f24_causales, seeded EMPTY — IT-043 forbids inventing causali)
    # plus uq_it_f24_line_identity on payroll_it_f24_lines; re-parented onto
    # cd62503afe26 (Hong Kong) when venu merged main (2026-10-06), so the chain
    # is linear: 917a54ed2347 -> cd62503afe26 -> c9d8e7f6a5b4 -> d7e6f5a4b3c2.
    # d7e6f5a4b3c2 (ZP-IT-ENG-001 3C): Italy LUL registered content — payload,
    # event_kind, method, registered_reference on payroll_it_lul_entries; single
    # child of c9d8e7f6a5b4, so no new branchpoint.
    # 3baddbaa011a (CH jurisdiction support): Switzerland data model — seven
    # payroll_ch_* tables, 29 nullable ch_* profile columns, five taxability-rule
    # lifecycle columns, CollectiveAgreement.jurisdiction_state,
    # payslip_items.ch_calculation_snapshot; single child of d7e6f5a4b3c2, so no
    # new branchpoint.
    # 376bb8637603 (CH Step 5): payroll_ch_entity_profiles versioned (unique
    # per organization + effective_from instead of per organization) and
    # payroll_ch_idempotency_records; single child of 3baddbaa011a, so no new
    # branchpoint.
    # c5981cbcbe13 (2026-10-06, attendance gate): payroll_policies attendance
    # settings + payroll_runs attendance override audit; single child of
    # 376bb8637603, so no new branchpoint.
    # cd62503afe26 (2026-09-30, Hong Kong ZP-HK-ENG-001), re-parented onto
    # 917a54ed2347 (Italy ledgers) when nikhil integrated main — linear, single head.
    # 2d0cdeeeecc4 (2026-10-05, Hong Kong remediation gap 6): partial unique
    # indexes on the hk_ tenant workflows, single child of cd62503afe26.
    # f898189cb4e3 (2026-10-06): merge of main's 2d0cdeeeecc4 (HK convergence)
    # with venu's c5981cbcbe13 (Italy 3A/3C -> CH -> attendance gate); both
    # chains grow from cd62503afe26. Pure graph merge, no schema change.
    # 6b5a4c3d2e1f (CH Step 14 ELM payload column) -> b08f04497195 (Saudi
    # Arabia foundation), brought from venu byte-identical because production
    # is already at b08f04497195; linear on f898189cb4e3.
    # 6b5a4c3d2e1f (2026-10-07, CH Step 14): payroll_ch_elm_submissions gains
    # the nullable payload_xml body column; single child of f898189cb4e3, so
    # no new branchpoint.
    # b08f04497195 (2026-10-08, Saudi Arabia foundation): one additive migration
    # with sa_* profile columns, payslip_items SA columns, and 7 new SA tables;
    # single child of 6b5a4c3d2e1f, so no new branchpoint.
    # 43662178315b -> ac68f3723174 -> 774eeaf9b33c -> 972ecd8c1dba ->
    # 1080702411b1 -> 2ad71ebff6b5 -> 2f905bb1c296 (2026-10-12/13, Netherlands
    # M1-M7): a straight single-child chain from c7d3e8f1a2b4, so no new branchpoint.
    # 8b14824fb575 (2026-10-13, HK launch readiness controls): additive; written
    # on b08f04497195 and re-parented onto main's 2f905bb1c296 when main was
    # merged into nikhil (2026-10-14), so the chain stays linear.
    # 3b4e5c6d7e8f -> 4c5d6e7f8a9b (2026-10-14, Netherlands M8 loonaangifte /
    # Digipoort / payment, M9 jaaropgaaf / SEPA): single children on top of
    # 8b14824fb575, so no new branchpoint.
    # 08f0f142574e (2026-10-14, reconcile partial NL schema): replays the
    # c7d3e8f1a2b4..4c5d6e7f8a9b DDL create-if-missing; single child.
    # d1e5a7c3b9f2 (2026-10-14, G5 F-5/F-6): auth audit table + append-only
    # audit triggers; additive. Written on 8b14824fb575 and re-parented onto
    # main's 08f0f142574e when main was merged into nikhil (2026-10-15) — it was
    # never on main nor applied to production — so the chain stays linear.
    # e3a9c1f7b2d4 (2026-10-14, HK D-A): contractual overtime columns; additive,
    # single child of d1e5a7c3b9f2. f4b8d2a6c9e1 (HK D-C): pre-transition wage
    # overrides table; additive, single child of e3a9c1f7b2d4.
    # 5d2c8f1a7b3e (2026-10-15, Mexico mx_foundation_m1): earning
    # classifications + CFDI schema releases / catalog entries; additive and
    # guarded, single child of f4b8d2a6c9e1.
    # 6e4a1d9c3f27 (2026-10-16, Mexico mx_employer_m2): employer onboarding
    # tables; additive and guarded, single child of 5d2c8f1a7b3e.
    # 8b2f6d4e1a93 (2026-10-16, Mexico mx_employee_m3): mx_* profile columns +
    # INFONAVIT notices; additive, guarded, lock_timeout.
    # b7a1c9e3d5f2 (2026-10-15, Brazil ZP-BR-ENG-001 Phase 0): the four
    # payroll_br_* foundation tables + br_* payslip snapshot columns; additive
    # and guarded, single child of 8b2f6d4e1a93 (re-parented at the merge of
    # main into venu — never applied anywhere, so the chain stays linear) —
    # single head.
    # c4f7a2d9e6b1 (2026-10-17, Mexico mx_run_m4): run snapshot / approval
    # columns + run ledgers + approved hours; additive, guarded, lock_timeout,
    # shared ALTERs last in their own transactions; single child of b7a1c9e3d5f2.
    # d8b3e5f1a2c7 (2026-10-17, Mexico mx_cfdi_m5): CFDI documents / outbox /
    # events — new tables only, lock_timeout; single child of c4f7a2d9e6b1.
    # e3b9c2d7f4a1 (2026-10-19, Mexico mx_authorities_m6): IMSS movements,
    # authority liabilities + sources, SUA periods / differences, ISN returns,
    # events — new tables only, lock_timeout; single child of d8b3e5f1a2c7.
    # f5c1a8d3e9b2 (2026-10-19, Mexico mx_corrections_m7): correction runs —
    # one new table, lock_timeout; single child of e3b9c2d7f4a1.
    # a6d2f9c4b8e1 (2026-10-19, Mexico mx_benefits_m8): vacation records —
    # one new table, lock_timeout; single child of f5c1a8d3e9b2.
    # ZP-PRIV-VERIFY-001 (2026-10-15/19), also a child of f5c1a8d3e9b2:
    # a7c3e91f2b60 (PDP denial audit) -> b2f4d6a8c0e1 (roles, temporary users,
    # pay groups, user scope) -> c5e7a9b1d3f4 (MFA, refresh rotation, JIT
    # support access) -> d7f9b1c3e5a6 (PostgreSQL row-level security) ->
    # e1a3c5e7f9b2 (security events, alerts, machine clients, DSAR, data
    # region). Already applied to the shared database before M8, so it is
    # joined to M8 by merge c3e5a7b9d1f4 rather than re-parented - single head.
    # b4d6f8a0c2e3 (organization_jurisdictions, country entitlement ledger)
    # is the second child of the merge point; a final no-op merge migration
    # joins the country ledger with main's current migration chain.
    # b4d8f2c6a9e3 (2026-10-21, Mexico mx_terminations_m9): terminations - one new
    # table + its RLS policy only, lock_timeout; single child of c3e5a7b9d1f4.
    # c6e1a9d4f2b7 (2026-10-21, Mexico mx_ptu_m10): PTU cycles + allocations - two
    # new tables + their RLS policies only, lock_timeout; single child of b4d8f2c6a9e3.
    # e7a2c4f9b1d6 (2026-10-21, Mexico mx_annual_adjustment_m11): annual ISR
    # adjustments - one new table + its RLS policy only; child of c6e1a9d4f2b7.
    # f84626be0cb1 (2026-10-21, NL expat recorded_by): single child of e7a2c4f9b1d6.
    # a1d5e8c2f7b4 (2026-10-21, Mexico mx_payments_m12): payment batches + items -
    # two new tables + their RLS policies only; child of f84626be0cb1 (re-parented
    # onto the NL revision before either reached production together - never applied).
    # b3f7c1e9d5a2 (2026-10-22, Mexico mx_journal_m13): journal mappings + exports -
    # two new tables + their RLS policies only; child of a1d5e8c2f7b4.
    # d2a7c9e4f1b8 (2026-10-22, Mexico mx_pilot_m14): pilot grants + master copies -
    # two new tables + their RLS policies only; child of b3f7c1e9d5a2.
    # e5b1d8f3a7c2 (2026-10-22, Mexico mx_transfer_m15): master-data releases + the copy's
    # release_id - one new table (two-party RLS) + one nullable Mexico-only column; child of d2a7c9e4f1b8.
    # a8e4c1f7d3b5 (2026-10-23, Mexico mx_cfdi_system_concepts_m17): SAT codes for engine-produced
    # amounts - one new platform table (no RLS); child of f6c2a9d1e4b7.
    # a6ca8aab2043 (2026-10-19, Brazil br_employer_reshape, Phase 3): the
    # employer / establishment tables of b7a1c9e3d5f2 (already on main, so
    # never edited in place) to the versioned Phase 3 shape; refuses on data,
    # single child of a8e4c1f7d3b5 (re-parented at the 2026-10-21, 2026-10-22
    # and 2026-10-23 merges of main; never applied anywhere).
    # 64424fd61652 (2026-10-16, Brazil br_employer_m2, Phase 3): risk by year,
    # CPRB options and credential references; additive, guarded, single child
    # of a6ca8aab2043.
    # b9f3a7c2e5d1 (2026-10-19, Brazil br_employee_m3, Phase 4b): the ten br_*
    # employee statutory-profile columns (+ establishment FK) on the shared
    # payroll_employee_statutory_profiles, the concurrent-INSS / alimony / VT
    # tables, and the drop of the empty payroll_br_statutory_profiles; additive
    # and guarded, single child of 64424fd61652.
    # e4ba9fc8c17c (2026-10-19, Brazil br_run_approval_fingerprint, Phase 6):
    # nullable payroll_runs.br_approval_fingerprint; single child of
    # b9f3a7c2e5d1.
    # 135dbbeb9818 (2026-10-22, widen payroll_tax_slabs.rate_pct to numeric(7,4)
    # for Brazil's 100% overtime premium): single child of e4ba9fc8c17c.
    # 8f90dde5f7b5 (2026-10-23, NL SEPA file storage + payroll_runs.payment_channel,
    # Phase 4.2): additive nullable columns; single child of 135dbbeb9818.
    # b9f3d5a1c7e2 (2026-10-23, Mexico mx_overtime_dates_m18): one nullable column on
    # payroll_mx_approved_hours; child of 8f90dde5f7b5 (re-parented when main was merged).
    # c7d2e9a4f1b6 (2026-10-27, Mexico mx_imss_rcv_authority_m19, gap A18): widens one CHECK
    # constraint on payroll_mx_authority_liabilities; single child of b9f3d5a1c7e2.
    # d3f8b2a6c1e9 (2026-10-27, Mexico mx_final_mile_m20, final mile X1): one new platform table,
    # payroll_mx_decisions; single child of c7d2e9a4f1b6.
    # 447f57564983 (2026-10-26, South Africa za_foundation, ZP-ZA-ENG-001 Phase 2):
    # za_* profile columns, za_ snapshot / fingerprint, four payroll_za_* tables +
    # their RLS policies; additive and guarded. Written on 8f90dde5f7b5, re-parented
    # onto b9f3d5a1c7e2 (2026-10-26 merge) and onto main's c7d2e9a4f1b6 (2026-10-27
    # merge) - never applied anywhere, so the chain stays linear.
    # c15d5b87d6f5 (2026-10-27, South Africa Phase 8): SARS payments + approved
    # reconciliation variances - two new tables + their RLS policies; additive and
    # guarded, single child of 447f57564983.
    # 92c67cab49fc (2026-10-28): empty merge of the two chains above, which both grow from
    # c7d2e9a4f1b6 (PR #138 merged them into main with two heads; its deploy failed at the test
    # stage, so neither chain is applied anywhere).
    # 3880223bfaa0 (2026-10-27, South Africa Phase 9): payroll_za_payroll_overrides
    # + its RLS policy, nullable za_authority_type / za_evidence_ref on
    # payroll_court_ordered_deductions and za_journal_accounts on
    # payroll_za_employer_registrations; additive and guarded. Written on
    # c15d5b87d6f5, re-parented (never applied) onto 92c67cab49fc.
    # 67c8d7454716 (2026-10-28, South Africa Phase 10): payroll_za_parallel_imports
    # (TENANT) + payroll_za_parallel_differences (WORKER org) for the G6 parallel
    # payroll cycles; additive and guarded, single child of 3880223bfaa0.
    # rugvedh's country entitlement chain (d4c8f1a7b2e9 -> f8d2c6a0b4e1) also
    # grows from 3880223bfaa0; merge c2e7a4f9b1d8 rejoins the two - single head.
    # f686d5128f8a (2026-10-30, Japan Phase 2 jp_foundation): eight payroll_jp_*
    # tables + their RLS policies, jp_calculation_snapshot and
    # jp_approval_fingerprint; additive and guarded, re-parented onto the
    # merge c2e7a4f9b1d8 when origin/main was merged into venu - single head.
    # 668472e4eb72 (2026-10-30): organizations.timezone, single child of f686d5128f8a.
    # 9c1d7e4a2b6f (2026-11-02, Japan P5): nullable payroll_runs.jp_payment_kind.
    # a7c4e9d1b2f8 (2026-11-02, Japan P6): payroll_jp_work_conditions + RLS;
    # single child of 9c1d7e4a2b6f - single head.
    # a1a748b50902 (2026-11-02, Japan P6 correction): work calendar columns +
    # payroll_jp_attendance_approvals; single child of a7c4e9d1b2f8.
    # 41a1fafbbfdc (2026-11-02, Japan P8): run-exception approvals, obligations,
    # year-end declarations and cases; single child of a1a748b50902.
    # b8bd939fffca (2026-11-02, Japan P9): parallel cycles; child of 41a1fafbbfdc.
    # 0e697c2388bf (2026-11-03, New Zealand P2): nz_foundation; child of b8bd939fffca.
    # ac08988ecd3a (2026-11-04, New Zealand P5): nz_holidays_act; child of 0e697c2388bf.
    # c6ea8c6c35ce (2026-11-04, New Zealand P6): nz_leave_pay; child of ac08988ecd3a.
    # 9f1e2d3c4b5a and 7a3c9e1f2b4d add Google OAuth columns and pending state.
    # 5739c5ccf50c merges the Google OAuth and New Zealand leave-pay heads.
    # dd8a60634320 (New Zealand P8 nz_filings) is the single child of 5739c5ccf50c;
    # a8cde2482ef0 (New Zealand P9 nz_parallel_cycles) is its single child;
    # 1ee3bbde33bb (2026-11-05, Poland P2 pl_foundation) is the single child of a8cde2482ef0;
    # e11c2c36df17 (Poland P6 pl_incapacity_episodes) is its single child;
    # e75b9219e1f8 (Poland P8 pl_filing_settlement) is the single child of that;
    # e7ec6c1933b4 (Poland P9 pl_parallel_cycles) is its single child.
    # efc56f3235e2 (Mexico mx_decision_inputs_m21, sweep S1): seven nullable columns the
    # decision options read (terminations, labour policies, statutory profiles); written on
    # 3880223bfaa0, re-parented (never applied) onto e7ec6c1933b4.
    # rugvedh's Mexico + Malaysia merge (d6b2e8f4a1c9) and main's Belgium Block K
    # (b7e4c2a9d5f1, on merge cf348b09db2b) are joined by the final no-op merge e3f9a7c1b5d2.
    # a4c7e1f9b3d8 (2026-11-17) widens report-field source_column to VARCHAR(100) on e9c4b7a2d6f3.
    # c3e8a1d5f7b2 (2026-11-18) widens payroll_tax_slabs.tax_regime to VARCHAR(40) on a4c7e1f9b3d8 (Belgian seed).
    # d7a3f1c9e5b2 (2026-11-18) adds payroll_report_templates.content_editor_id on c3e8a1d5f7b2 (four-eyes).
    # UAE (ZP-AE-ENG-001) ad01fc67ce44 adds payslip_items.ae_calculation_snapshot on c3e8a1d5f7b2.
    # Both grow from c3e8a1d5f7b2; the no-op merge b5f3e8a1c6d9 joins them (PR #179 two-heads deploy failure).
    # Spain (ZP-ES-ENG-001) 86f1ec062709 (payslip_items.es_calculation_snapshot) and e4b7c2a9d1f3
    # (certification runs tied to a pack) both grow from merge b5f3e8a1c6d9; the no-op merge
    # c8d2f6a4e1b9 joins them; d3f5a7c9e2b1 (social sign-in) grows from it and the Payslips /
    # India CTC chain (9ffb5ff78e85 ... c7e2a9d4f1b6) then employee bank holder/branch 49a6301fb17b,
    # then billing signup intent + scheduled plan b6d41e9a2c73, then billing documents d304f3ca7228, then the run
    # pay schedule a7c3e9f1b2d4 (payroll_runs.pay_schedule), then run exclusions e6b2d8f4a1c9
    # (payroll_runs.excluded_employees), then organizations.is_test_org f7c3a9e1d5b2, then
    # payslip_items.calculation_warnings c4e8a2d6f1b3 and PAS approval audit a9d4c6e2f1b8, joined by merge b8e2d5a7c3f9, then payroll_jurisdiction_packs.is_test_pack c9d4e1a7b3f5 and Japan record approval mode d5a1c7e3b9f2: the single head.
    # Then Poland one-person approval f3a8c6e1d4b7 (2026-12-10) on e6b2d8f4a1c3, then Malaysia b4d7e2a9c6f1, then Belgium one-person approval c2e7a4b9d1f3 (2026-12-11), then login identities 9d4b6e2f7a1c (2026-12-12), then multi-org memberships e5b8c2a7d9f4 (2026-12-12).
    assert heads == ["f2d6b8a4c1e7"]


def test_real_alembic_script_directory_loads_single_head():
    """Exercises the actual Alembic API (not the hand-rolled parser above) to
    confirm the graph is genuinely loadable."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND_ROOT / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    assert list(script.get_heads()) == ["f2d6b8a4c1e7"]   # Holiday work pay (2027-01-01); NZ/IE/HK/AE statutory records (2027-01-01); Payslip templates removed (2026-12-30); Support Access scope by module (2026-12-30); Working hours switch (2026-12-29); Jurisdiction pause switch (2026-12-29); Support Access one approval (2026-12-28); PR/TT/JM/GY statutory records (2026-12-28); Email integration switch reset (2026-12-28); payslip request update emails (2026-12-28); Caribbean statutory records (2026-12-27); payslip template assignment scopes (2026-12-26); US deposit records (2026-12-24); short days review (2026-12-24); overtime threshold source (2026-12-24); payslip unpaid days hold half days (2026-12-24); AU BAS payment records (2026-12-24); UK / Canada statutory records (2026-12-18); India Form 138 filings (2026-12-18); India Forms 122/123/124 detail (2026-12-18); India TDS ledger (2026-12-17); login identities, on Belgium one-person approval
    assert script.get_revision("c8f2a6d4e1b7").down_revision == "b5e2d7a9c4f1"   # US deposit records
    assert script.get_revision("f1c7a3e9b5d2").down_revision == "d9e4b7a2c6f3"   # Caribbean statutory records
    assert script.get_revision("b2f8d4a6c1e9").down_revision == "f1c7a3e9b5d2"   # payslip request update emails
    assert script.get_revision("c8e2f4a6b1d3").down_revision == "b7d3f1a9c5e2"   # Working hours switch (standard minimum / grace)
    assert script.get_revision("d9f3a5b7c2e4").down_revision == "c8e2f4a6b1d3"   # Support Access scope by module
    assert script.get_revision("f2d6b8a4c1e7").down_revision == "e5c9a3f7b2d4"   # Holiday work pay
    assert script.get_revision("e5c9a3f7b2d4").down_revision == "b3f7d1a9c5e2"   # NZ/IE/HK/AE statutory records
    assert script.get_revision("b3f7d1a9c5e2").down_revision == "d9f3a5b7c2e4"   # payslip templates removed
    assert script.get_revision("b7d3f1a9c5e2").down_revision == "e4a7c1f9b3d6"   # Jurisdiction pause switch
    assert script.get_revision("e4a7c1f9b3d6").down_revision == "a8e4c2f6d1b9"   # Support Access one approval
    assert script.get_revision("a8e4c2f6d1b9").down_revision == "c7e3a9f1d5b8"   # PR/TT/JM/GY statutory records
    assert script.get_revision("c7e3a9f1d5b8").down_revision == "b2f8d4a6c1e9"   # Email integration switch reset
    assert script.get_revision("d9e4b7a2c6f3").down_revision == "c8f2a6d4e1b7"   # payslip template assignment scopes
    assert script.get_revision("b5e2d7a9c4f1").down_revision == "a3d8f1c6e9b4"   # short days review
    assert script.get_revision("a3d8f1c6e9b4").down_revision == "e7c3a9f2b5d1"   # overtime threshold source + weekly overtime
    assert script.get_revision("e7c3a9f2b5d1").down_revision == "e7b3c9a5d2f8"   # payslip unpaid days hold half days
    assert script.get_revision("e7b3c9a5d2f8").down_revision == "d6a2b9e4f1c3"   # AU BAS payment records
    assert script.get_revision("d6a2b9e4f1c3").down_revision == "c5f1a8d3e7b2"   # filing calendar follows Active template
    assert script.get_revision("c5f1a8d3e7b2").down_revision == "b3e8d1f4a6c2"   # India PF on full Basic
    assert script.get_revision("e5b8c2a7d9f4").down_revision == "9d4b6e2f7a1c"   # multi-org memberships (M2)
    assert script.get_revision("9d4b6e2f7a1c").down_revision == "c2e7a4b9d1f3"   # login identities (multi-org M1)
    assert script.get_revision("c2e7a4b9d1f3").down_revision == "b4d7e2a9c6f1"   # Belgium one-person approval
    assert script.get_revision("b4d7e2a9c6f1").down_revision == "f3a8c6e1d4b7"
    assert script.get_revision("f3a8c6e1d4b7").down_revision == "e6b2d8f4a1c3"
    assert script.get_revision("c4e8a2d6f1b3").down_revision == "f7c3a9e1d5b2"
    assert script.get_revision("a9d4c6e2f1b8").down_revision == "f7c3a9e1d5b2"
    assert set(script.get_revision("b8e2d5a7c3f9").down_revision) == {"c4e8a2d6f1b3", "a9d4c6e2f1b8"}
    assert script.get_revision("a7c3e9f1b2d4").down_revision == "d304f3ca7228"
    assert script.get_revision("d304f3ca7228").down_revision == "b6d41e9a2c73"
    assert script.get_revision("e6b2d8f4a1c9").down_revision == "a7c3e9f1b2d4"
    assert script.get_revision("f7c3a9e1d5b2").down_revision == "e6b2d8f4a1c9"
    assert script.get_revision("a9d4c6e2f1b8").down_revision == "f7c3a9e1d5b2"
    assert script.get_revision("b6d41e9a2c73").down_revision == "49a6301fb17b"
    assert script.get_revision("d3f5a7c9e2b1").down_revision == "c8d2f6a4e1b9"
    assert script.get_revision("9ffb5ff78e85").down_revision == "d3f5a7c9e2b1"
    assert script.get_revision("c8d2f6a4e1b9").down_revision == ("86f1ec062709", "e4b7c2a9d1f3")
    assert script.get_revision("e4b7c2a9d1f3").down_revision == "b5f3e8a1c6d9"
    assert script.get_revision("86f1ec062709").down_revision == "b5f3e8a1c6d9"
    assert script.get_revision("b5f3e8a1c6d9").down_revision == ("ad01fc67ce44", "d7a3f1c9e5b2")
    assert script.get_revision("d7a3f1c9e5b2").down_revision == "c3e8a1d5f7b2"
    assert script.get_revision("ad01fc67ce44").down_revision == "c3e8a1d5f7b2"
    assert script.get_revision("c3e8a1d5f7b2").down_revision == "a4c7e1f9b3d8"
    assert script.get_revision("a4c7e1f9b3d8").down_revision == "e9c4b7a2d6f3"
    assert script.get_revision("e9c4b7a2d6f3").down_revision == "e3f9a7c1b5d2"   # Belgium Block M-ECWC on the merge


def test_alembic_branchpoints_are_only_the_known_existing_ones():
    """Branch points == revisions with more than one child. Reconciliation
    adds the known branchpoints where independently-developed histories fork
    and later rejoin; every other branchpoint
    here is pre-existing on `main`'s own independently-evolved graph, plus
    the commercial billing fork points on `1dc04f15a9b7` and `a3f5c9d1b2e4`,
    and `d4e5f6a7c8b9` where venu's France/Ireland chain and main's
    communications chain fork (rejoined by merge `5ae06cfda828`), and
    `f0b1c2d3e4f5` where main's `998877665544` and venu's chain fork
    (rejoined by merge `7c3e1a9d5f20`)."""
    revs = _parse_revisions()
    children = _children_map(revs)
    branchpoints = sorted(k for k, v in children.items() if len(v) > 1)
    assert branchpoints == [
        "1dc04f15a9b7", "2b3c4d5e6f70",
        # 3880223bfaa0: main's South Africa P10 (67c8d7454716) and rugvedh's
        # country entitlement merge (d4c8f1a7b2e9) both grow from it; rejoined
        # by merge c2e7a4f9b1d8.
        "3880223bfaa0",
        "40efec6cf8b7", "4b296dbd4181",
        "737e7bfa2d77",
        # 8a1f5ef9fa5d (Belgium Block C): rugvedh's Mexico CFDI lifecycle merge (4de7c091ab32)
        # and main's Malaysia merge (cf348b09db2b) both grow from it; rejoined by d6b2e8f4a1c9.
        "8a1f5ef9fa5d",
        # 998877665544: main's Singapore chain (c3d9e1f4a7b2) and venu's
        # 7c3e1a9d5f20 both grow from it; rejoined by merge 66072e2d80a9.
        "998877665544",
        "a3f5c9d1b2e4",
        # a8cde2482ef0: rugvedh's Mexico CFDI lifecycle (b5e1c7d9a3f2) and main's Poland
        # chain (1ee3bbde33bb) both grow from it; rejoined by merge 2defe5c4edd6.
        "a8cde2482ef0",
        # b5f3e8a1c6d9: Spain foundation 86f1ec062709 (main) and certification runs tied to a pack
        # e4b7c2a9d1f3 (nikhil) both grow from it; rejoined by merge c8d2f6a4e1b9.
        "b5f3e8a1c6d9",
        "b6c7d8e9f0a1",
        # b8bd939fffca: Google OAuth and New Zealand leave-pay both descend
        # from Japan P9; merge 5739c5ccf50c rejoins their heads.
        "b8bd939fffca", "c1f5a9d22e10",
        # Country entitlement and main's M9 both branch from the prior merge;
        # d4c8f1a7b2e9 reunites them.
        "c3e5a7b9d1f4",
        # c3e8a1d5f7b2: UAE ad01fc67ce44 and the report-template content editor d7a3f1c9e5b2 both
        # grow from it; rejoined by merge b5f3e8a1c6d9.
        "c3e8a1d5f7b2",
        # c7d2e9a4f1b6: Mexico's final mile (d3f8b2a6c1e9) and South Africa's
        # 447f57564983 both grow from it; rejoined by merge 92c67cab49fc.
        "c7d2e9a4f1b6",
        # cd62503afe26: main's 2d0cdeeeecc4 (HK convergence) and venu's
        # c9d8e7f6a5b4 (Italy F24 causale) both grow from it; rejoined by
        # merge f898189cb4e3.
        "cd62503afe26",
        # cf348b09db2b: main's Belgium Block K (b7e4c2a9d5f1) and rugvedh's merge d6b2e8f4a1c9
        # both grow from it; rejoined by merge e3f9a7c1b5d2.
        "cf348b09db2b",
        "d4e5f6a7c8b9", "d6e7f8a9b0c1", "d7e2f4a91b53", "dde9b427b6bf",
        "f0b1c2d3e4f5", "f1b78410d568",
        # f3a9c1d7e2b4 (payslip templates): main's Belgium chain (1d76678ef1a1), venu's
        # Malaysia chain (13574b996ccf) and rugvedh's Mexico merge (2defe5c4edd6) all grow
        # from it; rejoined by merges cf348b09db2b / d6b2e8f4a1c9.
        "f3a9c1d7e2b4",
        # f5c1a8d3e9b2: main's Mexico M8 (a6d2f9c4b8e1) and the ZP-PRIV chain
        # (a7c3e91f2b60) both grow from it; rejoined by merge c3e5a7b9d1f4.
        "f5c1a8d3e9b2",
        # f7c3a9e1d5b2: main's payslip calculation warnings (c4e8a2d6f1b3) and nikhil's PAS approval audit
        # (a9d4c6e2f1b8) both grow from it; rejoined by merge b8e2d5a7c3f9.
        "f7c3a9e1d5b2",
        "fbfe6d7eeb2e",
    ]


def test_no_duplicate_revision_ids_in_versions_directory():
    revs = _parse_revisions()
    assert len(revs) == len(set(revs))
    assert len(revs) == 346   # ... + Holiday work pay f2d6b8a4c1e7 + NZ/IE/HK/AE statutory records e5c9a3f7b2d4 + payslip templates removed b3f7d1a9c5e2 + Support Access scope by module d9f3a5b7c2e4 + Working hours switch c8e2f4a6b1d3 + Jurisdiction pause switch b7d3f1a9c5e2 + Support Access one approval e4a7c1f9b3d6 + PR/TT/JM/GY statutory records a8e4c2f6d1b9 + Email integration switch reset c7e3a9f1d5b8 + payslip request update emails b2f8d4a6c1e9 + Caribbean statutory records f1c7a3e9b5d2 + payslip template assignment scopes d9e4b7a2c6f3 + US deposit records c8f2a6d4e1b7 + short days review b5e2d7a9c4f1 + overtime threshold source a3d8f1c6e9b4 + payslip unpaid half days e7c3a9f2b5d1 + AU BAS payment records e7b3c9a5d2f8 + filing calendar follows Active template d6a2b9e4f1c3 + India PF on full Basic c5f1a8d3e7b2 + CA Revenu Québec / T4A records b3e8d1f4a6c2 + filing calendar note widened a7d3e9f2c5b8 + UK PAYE payment records f6a2c8e4b1d7 + overtime hourly rates e4b7c2d9f1a6 + UK/CA statutory records c3e9a5d1f7b2 + India Form 138 filings b7d1f4a9c2e5 + India Forms 122/123/124 detail a4c8e2f6b1d3 + India TDS ledger / forms / calendar f3b8d2a6c4e1 + attendance overtime override d1a7e3c9f5b6 + order form acceptance e9c5a3b7d1f2 + in-app notifications d8b4f2a6c1e3 + invoice number/due/paid c7a3e1d9f5b4 + plan code format b6e2a8d4f0c1 + maker-checker a5d1f7c3e9b2 + credit note integrity f3c9e5a7b1d4 + billing dunning notices e2b8d4f6a1c3 + billing stripe events d1a7c3e9b5f2 ... + payroll-before-period-end switch c0f6d2b8e4a5 + overtime rate and approvals b9e5c1a7d3f4 + policy standard day a8d4b0f2e6c1 + multi-org memberships e5b8c2a7d9f4 + login identities 9d4b6e2f7a1c + Belgium one-person approval c2e7a4b9d1f3 + Malaysia one-person approval b4d7e2a9c6f1 + Poland one-person approval f3a8c6e1d4b7 + Japan record approval mode d5a1c7e3b9f2 + payroll_jurisdiction_packs.is_test_pack c9d4e1a7b3f5 + merge of PAS approval audit and payslip warnings b8e2d5a7c3f9 + PAS approval audit a9d4c6e2f1b8 + payslip calculation warnings c4e8a2d6f1b3 + organizations.is_test_org f7c3a9e1d5b2 + run exclusions e6b2d8f4a1c9 + run pay schedule a7c3e9f1b2d4 + billing documents d304f3ca7228 + billing signup intent/scheduled plan b6d41e9a2c73 + employee bank holder/branch 49a6301fb17b + social sign-in d3f5a7c9e2b1 (main) + CTC policy 9ffb5ff78e85 + run status events f6a9c4a63f0d + payslip distributions 3c8e1a5f7b20 + employee links 7d2b9e4c1a60 + revisions 9a4f6c2d8b31 + settings/audit c7e2a9d4f1b6
                              # + Spain es_foundation 86f1ec062709; rugvedh's 272 (Mexico lifecycle + Belgium + Malaysia + merges) + UAE ad01fc67ce44
                              # + Belgium Block K b7e4c2a9d5f1 + merge e3f9a7c1b5d2 + Belgium M-ECWC e9c4b7a2d6f3
                              # + report-field source_column widening a4c7e1f9b3d8
                              # + tax_slabs.tax_regime widening c3e8a1d5f7b2
                              # + report-template content editor d7a3f1c9e5b2
                              # + merge b5f3e8a1c6d9 (UAE + content editor)
                              # + certification runs tied to a pack e4b7c2a9d1f3


def test_germany_head_chain_wiring_is_intact():
    revs = _parse_revisions()

    # main's canonical merge point -> nikhil's chain-recovery graft
    # (re-parented during Phase 8DT reconciliation) -> the elstam
    # uniqueness migration.
    assert revs.get("b7c8d9e0f2a3") == ["65bc3ca96fd6"]
    assert revs.get("d3e4f5a6b7c8") == ["b7c8d9e0f2a3"]

    # The shared fork point -> Germany's schema-only migrations.
    assert revs.get("13ce5f1cf7a1") == ["2b3c4d5e6f70"]
    assert revs.get("abaca1105dbb") == ["13ce5f1cf7a1"]

    # The final reconciliation merge unifies main's own two heads with
    # Germany's tip.
    assert sorted(revs.get("752aa7829541") or []) == sorted(
        ["1dc04f15a9b7", "a3f5c9d1b2e4", "abaca1105dbb"]
    )


def test_no_active_revision_uses_nikhils_dropped_duplicate_rename_ids():
    """`nikhil` had independently renamed the same 4 shared collision points
    to IDs different from `main`'s own choices. Reconciliation adopted
    `main`'s canonical IDs throughout and dropped `nikhil`'s duplicates —
    none of the 4 dropped IDs should appear as an ACTIVE revision or
    down_revision anywhere. (`c7d8e9f0a1b2`/`f61cb4b650f4` are intentionally
    NOT checked here: both are legitimately reused by real, unrelated `main`
    migrations post-reconciliation — `add_payroll_ytd_accumulators_table_
    widen_tax_year` and `add_us_w4_step2_checkbox` respectively — historical
    docstring mentions of the old Germany-side meaning are expected.)"""
    dropped_ids = {"a6b7c8d9e0f2", "a4dcd30e7ec1", "cda89a810e94", "824bb1b61dc2"}
    revs = _parse_revisions()
    assert not (set(revs) & dropped_ids)
    for rev, parents in revs.items():
        assert not (set(parents) & dropped_ids), (
            f"{rev} still references a dropped duplicate rename id "
            f"{sorted(set(parents) & dropped_ids)} as down_revision"
        )
