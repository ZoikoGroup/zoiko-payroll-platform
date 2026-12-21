"""Sweden (ZP-SE-ENG-001) service layer — seed, governance gates, readiness,
statutory-profile validation, canonical sync, the youth month accumulator,
sick-pay episodes, leave ledgers, the collective-agreement registry and the
migration's idempotency guards. SQLite `db` fixture only."""
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.exceptions import BadRequestException
from app.modules.payroll import service
from app.modules.payroll.models import (
    CollectiveAgreement, ContributionRate, JurisdictionPack, PayrollEmployee, PayrollRun, PayslipItem, TaxSlab,
)
from app.modules.payroll.schemas import (
    CollectiveAgreementUpsert, EmployeeStatutoryProfileCreate, SwedenCalculationPreviewRequest,
    SwedenLeaveLedgerUpsert, SwedenSickEpisodeUpsert,
)
from scripts import seed_sweden_canonical_packs as seed

MAKER, CHECKER, ACTIVATOR = 101, 202, 303


@pytest.fixture()
def seeded(db):
    out = seed.seed_sweden(db)
    db.commit()
    return out


def _pack(db, pack_id="SE-PAYROLL-2026"):
    return db.query(JurisdictionPack).filter(JurisdictionPack.pack_id == pack_id).one()


def _se_employee(db, org, code="SE1", country="SE", **kw):
    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Employee {code}", country_code=country,
                          ctc=D("480000"), date_of_birth=date(1990, 3, 3),
                          compliance_fields={"swedish_id_number": "19900303-1234"}, **kw)
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


# ── Seed ────────────────────────────────────────────────────────────────

def test_seed_creates_draft_packs_scaffolds_and_evidence(db, seeded):
    p26, p27 = _pack(db), _pack(db, "SE-PAYROLL-2027")
    assert (p26.status, p27.status) == ("Draft", "Draft")
    assert (p26.effective_from, p26.effective_to) == (date(2026, 1, 1), date(2026, 12, 31))
    assert p26.source_document_id == seeded["source_id"] and p26.currency == "SEK"
    rates = {r.component_key: r for r in db.query(ContributionRate).filter(ContributionRate.jurisdiction_pack_id == p26.id)}
    assert rates["se_sink"].employee_rate_pct == D("22.5")
    assert (rates["se_youth_reduced"].effective_from, rates["se_youth_reduced"].effective_to) == (date(2026, 4, 1), date(2027, 9, 30))
    slabs = db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == p26.id).all()
    assert len([s for s in slabs if s.rule_type == "SE_TAX_TABLE"]) == 14 * 6
    assert all(s.assessment_basis is None and s.flat_amount is None for s in slabs)
    rates27 = {r.component_key: r for r in db.query(ContributionRate).filter(ContributionRate.jurisdiction_pack_id == p27.id)}
    assert rates27["se_sink"].employee_rate_pct == D("20")
    assert "se_er_age_pension" not in rates27   # 2027 components not stated in the spec — blocked, never copied


def test_seed_is_idempotent(db, seeded):
    before = (db.query(ContributionRate).count(), db.query(TaxSlab).count())
    again = seed.seed_sweden(db)
    db.commit()
    assert all(c == {"inserted": 0, "deleted": 0} for ch in again["changes"] for c in ch.values())
    assert (db.query(ContributionRate).count(), db.query(TaxSlab).count()) == before


def test_seed_refuses_a_pack_that_left_draft(db, seeded):
    _pack(db).status = "In Review"
    db.commit()
    with pytest.raises(SystemExit):
        seed.seed_sweden(db)


def test_agi_calendar_rolls_weekends_and_holidays():
    dates = dict(seed.agi_due_dates(2026))
    assert dates[1] == date(2026, 2, 12)
    assert dates[3] == date(2026, 4, 13)    # 12 Apr 2026 is a Sunday
    assert dates[7] == date(2026, 8, 17)    # August declarations are due on the 17th
    assert dates[8] == date(2026, 9, 14)    # 12 Sep 2026 is a Saturday
    assert dates[12] == date(2027, 1, 18)   # January 17th (Sunday) → Monday


# ── Governance gates ────────────────────────────────────────────────────

def test_activation_requires_se_certification_pass(db, seeded):
    with pytest.raises(BadRequestException, match="golden-vector certification"):
        service.set_jurisdiction_pack_status(db, _pack(db).id, "Active", actor_id=ACTIVATOR)


def test_2026_table_scaffolds_do_not_block_because_the_official_tables_are_in_code(db, seeded):
    # Option A: Skatteverket's 2026 tables are built into the engine, so the pack's scaffold rows are never read.
    assert service.se_tables_held_in_code(_pack(db)) == 2026
    assert service.se_activation_blockers(db, _pack(db)) == []


def test_activation_refused_while_2027_tax_table_scaffolds_remain(db, seeded):
    assert service.se_tables_held_in_code(_pack(db, "SE-PAYROLL-2027")) is None
    service.run_golden_test_certification(db, jurisdiction_country="SE", actor_id=CHECKER)
    with pytest.raises(BadRequestException, match="not complete enough"):
        service.set_jurisdiction_pack_status(db, _pack(db, "SE-PAYROLL-2027").id, "Active", actor_id=ACTIVATOR)
    assert _pack(db, "SE-PAYROLL-2027").status == "Draft"


def test_activation_blockers_list_2027_missing_components(db, seeded):
    blockers = service.se_activation_blockers(db, _pack(db, "SE-PAYROLL-2027"))
    assert any("se_er_age_pension" in b for b in blockers)
    assert any("se_older_cohort_max_birth_year" in b for b in blockers)
    assert any("unfilled Draft scaffolds" in b for b in blockers)


def test_filled_pack_has_no_content_blockers(db, seeded, monkeypatch):
    monkeypatch.setattr(service, "se_tables_held_in_code", lambda pack: None)   # exercise the configured-rows check
    pack = _pack(db)
    for s in db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id):
        s.assessment_basis, s.flat_amount = "AMOUNT", D("1000")
    db.commit()
    assert service.se_activation_blockers(db, pack) == []


def test_sweden_hotfix_activation_is_never_allowed(db, seeded):
    with pytest.raises(BadRequestException, match="hotfix activation is not permitted"):
        service.activate_jurisdiction_pack_hotfix(db, _pack(db).id, "INC-1", "urgent", actor_id=MAKER)


def test_sweden_is_opted_into_every_sg_level_gate():
    for name in ("_APPROVER_NOT_ACTIVATOR_COUNTRIES", "_SELF_APPROVAL_REFUSED_COUNTRIES", "_REFUSAL_AUDIT_COUNTRIES",
                 "_PACK_TRANSITION_GRAPH_COUNTRIES", "_HOTFIX_DISTINCT_REVIEWER_COUNTRIES"):
        assert "SE" in getattr(service, name), name


# ── Readiness + preview ─────────────────────────────────────────────────

def test_readiness_is_never_ready_on_seeded_content(db, seeded):
    r = service.get_se_readiness(db, _pack(db).id)
    items = {i["key"]: i for i in r["items"]}
    assert r["ready"] is False and r["packId"] is not None
    assert items["source_evidence"]["complete"] and items["parameters"]["complete"]
    assert items["agi_calendar"]["complete"] and items["agi_template"]["complete"]
    assert items["tax_tables"]["complete"] and "built into the payroll engine" in items["tax_tables"]["detail"]
    for key in ("certification", "specialist_review", "agi_xml", "parallel_payroll"):
        assert not items[key]["complete"], key


def test_preview_uses_official_2026_table_over_scaffold_and_computes_youth_relief(db, seeded):
    pack = _pack(db)
    # The seeded SE_TAX_TABLE rows are unfilled scaffolds; 2026 reads Skatteverket's tables held in code.
    official = service.preview_sweden_calculation(db, SwedenCalculationPreviewRequest(
        jurisdictionPackId=pack.id, payDate=date(2026, 5, 25), gross=D("40000"), dateOfBirth=date(1990, 1, 1),
        taxTable="32", taxColumn="1"))
    assert not official["blocked"]
    assert official["sweden"]["withholding"]["amount"] == "8151.00"      # table 32 column 1, 39,801–40,000
    ok = service.preview_sweden_calculation(db, SwedenCalculationPreviewRequest(
        jurisdictionPackId=pack.id, payDate=date(2026, 5, 25), gross=D("40000"), dateOfBirth=date(2005, 1, 1),
        incomeRole="SUPPLEMENTARY_INCOME"))
    assert not ok["blocked"]
    assert ok["sweden"]["employer"]["amount"] == "9915.50"   # 25,000 @ 20.81% + 15,000 @ 31.42%
    assert ok["sweden"]["withholding"]["amount"] == "12000.00"


def test_preview_before_youth_window_is_not_blocked(db, seeded):
    """The youth rows are absent before 1 Apr 2026; that must not block."""
    out = service.preview_sweden_calculation(db, SwedenCalculationPreviewRequest(
        jurisdictionPackId=_pack(db).id, payDate=date(2026, 2, 25), gross=D("40000"), dateOfBirth=date(2005, 1, 1),
        incomeRole="SUPPLEMENTARY_INCOME"))
    assert not out["blocked"] and out["sweden"]["employer"]["cohort"] == "STANDARD"


# ── Canonical → org sync keeps Sweden's discriminators ──────────────────

def test_sync_propagates_table_column_basis_and_youth_window(db, seeded, organization):
    pack = _pack(db)
    for s in db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id):
        s.assessment_basis, s.flat_amount = "AMOUNT", D("1000")
    pack.status = "Active"
    db.commit()
    out = service.sync_org_rates_from_canonical(db, organization.id, "SE", payroll_date=date(2026, 5, 1))
    assert out["synced"]
    org_slab = db.query(TaxSlab).filter(TaxSlab.organization_id == organization.id,
                                        TaxSlab.tax_table_number == "32", TaxSlab.tax_column == "1").one()
    assert org_slab.assessment_basis == "AMOUNT"
    youth = db.query(ContributionRate).filter(ContributionRate.organization_id == organization.id,
                                              ContributionRate.component_key == "se_youth_reduced").one()
    assert (youth.effective_from, youth.effective_to) == (date(2026, 4, 1), date(2027, 9, 30))


# ── Statutory profile validation ────────────────────────────────────────

def _profile(**kw):
    return EmployeeStatutoryProfileCreate(effectiveFrom=date(2026, 1, 1), **kw)


@pytest.mark.parametrize("kwargs,fragment", [
    (dict(seTaxStatus="A-TAX"), "se_tax_status must be one of"),
    (dict(seTaxStatus="A_TAX", seIncomeRole="MAIN_INCOME"), "needs se_tax_table and se_tax_column"),
    (dict(seTaxStatus="SINK"), "se_sink_status is required"),
    (dict(seTaxTable="12"), "29–42"),
    (dict(seDecisionOverride=True), "se_skatteverket_decision_id is required"),
    (dict(seDecisionOverride=True, seSkatteverketDecisionId="D1", seDecisionEffectiveFrom=date(2026, 1, 1),
          reason="r"), "needs se_decision_monthly_withholding or se_decision_rate_pct"),
    (dict(seCbaStatus="SECTOR"), "se_cba_id is required"),
    (dict(seCbaStatus="NONE", seCbaId=4), "must be empty"),
])
def test_profile_validation_refuses_uncalculable_states(kwargs, fragment):
    errors = service._se_profile_field_errors(_profile(**kwargs))
    assert any(fragment in e for e in errors), errors


def test_profile_validation_accepts_a_complete_a_tax_profile():
    assert service._se_profile_field_errors(_profile(
        seTaxStatus="A_TAX", seIncomeRole="MAIN_INCOME", seTaxTable="32", seTaxColumn="1", seCbaStatus="NONE")) == []


# ── Youth month accumulator ─────────────────────────────────────────────

def test_month_to_date_counts_only_committed_runs_in_the_payment_month(db, organization):
    emp = _se_employee(db, organization)

    def run(pay_date, status, gross):
        r = PayrollRun(organization_id=organization.id, period_label=str(pay_date), period_start=pay_date.replace(day=1),
                       period_end=pay_date, pay_date=pay_date, status=status)
        db.add(r)
        db.flush()
        db.add(PayslipItem(payroll_run_id=r.id, employee_id=emp.id, organization_id=organization.id,
                           employee_name=emp.name, gross_pay=gross))
        db.commit()
        return r

    run(date(2026, 5, 10), "Approved", D("15000"))
    run(date(2026, 5, 15), "Draft", D("9000"))       # not yet payroll
    run(date(2026, 4, 25), "Paid", D("7000"))        # a different payment month
    current = run(date(2026, 5, 25), "Approved", D("5000"))
    prior = service._se_month_to_date_prior(db, organization.id, emp.id, date(2026, 5, 25), exclude_run_id=current.id)
    assert prior == D("15000")


# ── Sick-pay episodes ───────────────────────────────────────────────────

def _sick(db, org, emp, start, end, **kw):
    data = SwedenSickEpisodeUpsert(employeeId=emp.id, episodeStart=start, episodeEnd=end,
                                   expectedWeeklySickPay=kw.pop("weekly", D("5000")), qualifyingDeductionPct=D("20"), **kw)
    return service.upsert_se_sick_episode(db, org.id, data, actor_id=MAKER)


def test_recurrence_within_five_days_shares_one_period_and_one_deduction(db, organization):
    emp = _se_employee(db, organization)
    first = _sick(db, organization, emp, date(2026, 3, 2), date(2026, 3, 6))
    assert first.qualifying_deduction_amount == D("1000.00")   # 20% × 5,000
    assert (first.employer_period_day_from, first.employer_period_day_to) == (1, 5)
    again = _sick(db, organization, emp, date(2026, 3, 10), date(2026, 3, 13))
    assert again.recurrence_group_id == first.id
    assert again.qualifying_deduction_amount == D("0") and again.employer_period_day_from == 6
    later = _sick(db, organization, emp, date(2026, 4, 20), date(2026, 4, 21))
    assert later.recurrence_group_id is None and later.qualifying_deduction_amount == D("1000.00")


def test_deduction_never_exceeds_payable_sick_pay_and_day_15_transfers(db, organization):
    emp = _se_employee(db, organization)
    ep = _sick(db, organization, emp, date(2026, 5, 4), date(2026, 5, 22), employerSickPayAmount=D("600"))
    assert ep.qualifying_deduction_amount == D("600")
    assert ep.employer_period_day_to == 14 and ep.transfer_to_forsakringskassan


def test_sick_episode_needs_a_deduction_percentage_source(db, organization):
    emp = _se_employee(db, organization)
    with pytest.raises(BadRequestException, match="qualifying-deduction percentage"):
        service.upsert_se_sick_episode(db, organization.id, SwedenSickEpisodeUpsert(
            employeeId=emp.id, episodeStart=date(2026, 6, 1), episodeEnd=date(2026, 6, 2),
            expectedWeeklySickPay=D("5000")))


def test_sick_episodes_are_sweden_only(db, organization):
    emp = _se_employee(db, organization, code="UK1", country="UK")
    with pytest.raises(BadRequestException, match="Sweden employee"):
        _sick(db, organization, emp, date(2026, 3, 2), date(2026, 3, 3))


# ── Leave ledgers ───────────────────────────────────────────────────────

def _ledger(**kw):
    base = dict(employeeId=0, entitlementYear="2026", paidDays=D("25"), unpaidDays=D("0"), savedDays=D("0"))
    base.update(kw)
    return SwedenLeaveLedgerUpsert(**base)


def test_leave_ledger_statutory_bounds(db, organization):
    emp = _se_employee(db, organization)
    row = service.upsert_se_leave_ledger(db, organization.id, _ledger(employeeId=emp.id, savedDays=D("5")), MAKER)
    assert (row.paid_days, row.saved_days) == (D("25"), D("5"))
    with pytest.raises(BadRequestException, match="25-day statutory entitlement"):
        service.upsert_se_leave_ledger(db, organization.id, _ledger(employeeId=emp.id, paidDays=D("26")), MAKER)
    with pytest.raises(BadRequestException, match="exceeding 20"):
        service.upsert_se_leave_ledger(db, organization.id, _ledger(employeeId=emp.id, paidDays=D("22"), savedDays=D("3")), MAKER)
    with pytest.raises(BadRequestException, match="cbaAgreementId"):
        service.upsert_se_leave_ledger(db, organization.id, _ledger(employeeId=emp.id, vacationPayMethod="CBA_OVERRIDE"), MAKER)
    with pytest.raises(BadRequestException, match="five years"):
        service.upsert_se_leave_ledger(db, organization.id, _ledger(employeeId=emp.id, carryoverExpiry=date(2032, 3, 31)), MAKER)


def test_leave_ledger_upserts_one_row_per_entitlement_year(db, organization):
    emp = _se_employee(db, organization)
    service.upsert_se_leave_ledger(db, organization.id, _ledger(employeeId=emp.id, paidDays=D("10")), MAKER)
    service.upsert_se_leave_ledger(db, organization.id, _ledger(employeeId=emp.id, paidDays=D("12")), MAKER)
    rows = service.list_se_leave_ledgers(db, organization.id, emp.id)
    assert len(rows) == 1 and rows[0].paid_days == D("12")


# ── Collective-agreement registry ───────────────────────────────────────

def _cba(**kw):
    base = dict(jurisdictionCountry="SE", agreementCode="SE-SECTOR-TEST", name="Test agreement",
                agreementType="SECTOR", modules=["overtime"], effectiveFrom=date(2026, 1, 1))
    base.update(kw)
    return CollectiveAgreementUpsert(**base)


def test_no_national_default_agreement(db):
    with pytest.raises(BadRequestException, match="no national"):
        service.upsert_collective_agreement(db, _cba(agreementType="NATIONAL"), actor_id=MAKER)
    with pytest.raises(BadRequestException, match="Unknown agreement module"):
        service.upsert_collective_agreement(db, _cba(modules=["everything"]), actor_id=MAKER)


def test_agreement_lifecycle_is_four_eyes(db, seeded):
    row = service.upsert_collective_agreement(db, _cba(), actor_id=MAKER)
    service.set_collective_agreement_status(db, row.id, "In Review", actor_id=MAKER)
    with pytest.raises(BadRequestException, match="different Super Admin"):
        service.set_collective_agreement_status(db, row.id, "Approved", actor_id=MAKER)
    service.set_collective_agreement_status(db, row.id, "Approved", actor_id=CHECKER)
    with pytest.raises(BadRequestException, match="source artifact"):
        service.set_collective_agreement_status(db, row.id, "Active", actor_id=ACTIVATOR)
    db.query(CollectiveAgreement).filter(CollectiveAgreement.id == row.id).update(
        {"source_document_id": seeded["source_id"]})
    db.commit()
    with pytest.raises(BadRequestException, match="cannot also activate"):
        service.set_collective_agreement_status(db, row.id, "Active", actor_id=CHECKER)
    active = service.set_collective_agreement_status(db, row.id, "Active", actor_id=ACTIVATOR)
    assert active.status == "Active"
    with pytest.raises(BadRequestException, match="create a new"):
        service.upsert_collective_agreement(db, _cba(id=row.id), actor_id=MAKER)


def test_activating_a_new_version_supersedes_the_old(db, seeded):
    def activate(version):
        row = service.upsert_collective_agreement(db, _cba(version=version, sourceDocumentId=seeded["source_id"]), actor_id=MAKER)
        for status, actor in (("In Review", MAKER), ("Approved", CHECKER), ("Active", ACTIVATOR)):
            service.set_collective_agreement_status(db, row.id, status, actor_id=actor)
        return row.id

    v1 = activate("1.0")
    activate("2.0")
    assert db.get(CollectiveAgreement, v1).status == "Superseded"


# ── Snapshot + migration ────────────────────────────────────────────────

def test_payslip_snapshot_is_none_for_other_countries():
    assert service._se_payslip_snapshot(SimpleNamespace(se_employee_total=None)) is None


def test_payslip_lists_preliminary_tax_and_employee_pension_from_the_snapshot():
    """tds stays 0 for Sweden, so the payslip lines come from the frozen snapshot and add up to total deductions."""
    item = SimpleNamespace(se_calculation_snapshot={"withholding": {"amount": "14643.00"}, "pension": {"employee": "500.00"}})
    se = service._se_payslip_deductions(item)
    assert se == {"preliminaryTax": 14643.0, "pensionEmployee": 500.0}
    lines = service._snapshot_deduction_lines({"seDeductions": se}, "SE", with_codes=True)
    assert [(code, amount) for code, _label, amount in lines] == [
        ("snapshot_se_preliminary_tax", 14643.0), ("snapshot_se_pension_employee", 500.0)]
    assert service._se_payslip_deductions(SimpleNamespace(se_calculation_snapshot=None)) is None


def test_migration_is_idempotent_by_construction():
    text = (Path(__file__).resolve().parents[1] / "alembic" / "versions"
            / "e8f1a2b3c4d5_add_sweden_jurisdiction_support.py").read_text(encoding="utf-8")
    upgrade = text.split("def upgrade()")[1].split("def downgrade()")[0]
    for table in ("payroll_collective_agreements", "payroll_sweden_sick_episodes", "payroll_sweden_leave_ledgers"):
        assert f"if not _has_table('{table}')" in upgrade
    assert "op.add_column(" not in upgrade   # every column add goes through the _add_column guard


# ── Bug 34 (2026-12-16): AGI main statement, pension premium export, SLP reconciliation, AGI calendar ────────────────

def _activate_se(db, report_type):
    from app.modules.payroll.models import ReportTemplate
    from tests.test_report_templates import _make_user

    template = db.query(ReportTemplate).filter(ReportTemplate.jurisdiction_country == "SE",
                                               ReportTemplate.report_type == report_type).one()
    creator = _make_user(db, f"creator_se_{report_type.lower()}@test.example.com")
    approver = _make_user(db, f"approver_se_{report_type.lower()}@test.example.com")
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    return service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)


def _se_payslip(db, org, employee, pay_date, *, status="Approved", gross=40000, tax=9000, cohort="STANDARD",
                er_amount=12568, plan=None, pension_ee=0, pension_er=0, slp=0):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(organization_id=org.id, period_label=str(pay_date), period_start=pay_date.replace(day=1),
                     period_end=pay_date, pay_date=pay_date, status=status)
    db.add(run)
    db.commit()
    db.add(PayslipItem(payroll_run_id=run.id, employee_id=employee.id, organization_id=org.id, employee_name=employee.name,
                       country_code="SE", gross_pay=gross, net_pay=gross - tax, total_deductions=tax,
                       se_calculation_snapshot={"withholding": {"amount": tax}, "slp": slp,
                                                "employer": {"amount": er_amount, "base": gross, "cohort": cohort},
                                                "pension": {"plan": plan, "employee": pension_ee, "employer": pension_er}}))
    db.commit()


def test_seed_adds_the_catalogue_templates_and_agi_main_calendar(db, seeded):
    from app.modules.payroll.models import ReportTemplate, StatutoryFilingCalendar

    types = {t.report_type for t in db.query(ReportTemplate).filter(ReportTemplate.jurisdiction_country == "SE")}
    assert {"AGI", "SE_AGI_MAIN", "SE_PENSION_PREMIUM", "SE_SLP_ANNUAL"} <= types
    rows = {r.period_key: r.due_date for r in db.query(StatutoryFilingCalendar).filter(
        StatutoryFilingCalendar.jurisdiction_country == "SE", StatutoryFilingCalendar.report_type == "SE_AGI_MAIN")}
    agi = {r.period_key: r.due_date for r in db.query(StatutoryFilingCalendar).filter(
        StatutoryFilingCalendar.jurisdiction_country == "SE", StatutoryFilingCalendar.report_type == "AGI")}
    assert len(rows) == 12 and rows == agi                                      # the same declaration, the same dates
    assert rows["2026-12"].month == 1 and rows["2026-12"].day >= 17             # January: the 17th (or later)


def test_agi_main_statement_totals_and_stored_due_date(db, seeded, organization):
    employee_a, employee_b = _se_employee(db, organization, "SEM1"), _se_employee(db, organization, "SEM2")
    _se_payslip(db, organization, employee_a, date(2026, 3, 25))
    _se_payslip(db, organization, employee_b, date(2026, 3, 25), gross=20000, tax=3000, cohort="YOUTH", er_amount=2096)
    _se_payslip(db, organization, employee_b, date(2026, 3, 10), status="Draft")
    template = _activate_se(db, "SE_AGI_MAIN")
    report = service.generate_se_agi_main(db, organization.id, template.id, 2026, 3, actor_id=None)
    totals = report.rendered_data["employerTotals"]
    assert totals["total_payees"] == 2 and totals["total_cash_remuneration"] == 60000.0
    assert totals["total_employer_contributions"] == 14664.0 and totals["total_preliminary_tax"] == 12000.0
    assert [c["cohort"] for c in report.rendered_data["employerContributionsByCohort"]] == ["STANDARD", "YOUTH"]
    assert report.rendered_data["dueDate"] == dict(seed.agi_due_dates(2026))[3].isoformat()


def test_pension_premium_and_slp_reconciliation(db, seeded, organization):
    employee = _se_employee(db, organization, "SEP1")
    other = _se_employee(db, organization, "SEP2")
    _se_payslip(db, organization, employee, date(2026, 3, 25), plan="ITP1", pension_ee=0, pension_er=1800, slp=436.68)
    _se_payslip(db, organization, employee, date(2026, 4, 25), plan="ITP1", pension_ee=0, pension_er=1800, slp=436.68)
    _se_payslip(db, organization, other, date(2026, 3, 25))                     # no plan: not in either report
    premium = service.generate_se_pension_premium(db, organization.id, _activate_se(db, "SE_PENSION_PREMIUM").id, 2026, 3,
                                                  actor_id=None)
    assert [(r["plan"], r["employer"]) for r in premium.rendered_data["employeeRows"]] == [("ITP1", 1800.0)]
    slp = service.generate_se_slp_annual(db, organization.id, _activate_se(db, "SE_SLP_ANNUAL").id, 2026, actor_id=None)
    assert slp.rendered_data["employerTotals"]["total_pension_cost"] == 3600.0
    assert slp.rendered_data["employerTotals"]["total_slp"] == 873.36
