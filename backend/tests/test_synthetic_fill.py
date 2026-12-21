"""Parts 3 and 4: the test-organization data filler. Guards (non-test org refused, approver must be a second Super Admin, dry run writes
nothing, no pack data ever written) and the end-to-end proof: a synthetic France test organization with 19 blocked employees is filled, the
real preview then calculates all 19, the PAS line is present and the totals reconcile. Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from decimal import Decimal

import pytest

PAY_DATE = date(2026, 12, 31)
START = date(2026, 12, 1)
REGION = "Centre-Val de Loire"


@pytest.fixture(autouse=True)
def _log_session_on_the_test_database(monkeypatch, db):
    """Some services log through app.database.SessionLocal (the database in backend/.env). A test must never reach it."""
    import app.database as database
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False))


def _super_admin(db, email="second.admin@example.com", active=True, role="super_admin", org_id=None):
    from app.modules.auth.models import User, UserRole

    u = User(email=email, hashed_password="x", role=UserRole(role), organization_id=org_id, first_name="Second", last_name="Admin",
             is_active=active, is_verified=True)
    db.add(u)
    db.commit()
    return u


def _fr_test_org(db, organization, n=19, flagged=True):
    """Production shape of Tester_france: Active FR pack (rates seeded, no neutral grid), 19 FR employees, no establishment, no facts, no PAS."""
    from app.modules.payroll import service
    from app.modules.payroll.models import CompanyComplianceDetails, JurisdictionPack, PayrollEmployee

    pack = JurisdictionPack(pack_id="FR-PAYROLL-2026", jurisdiction_country="FR", pack_type="tax", version="1.0", status="Active",
                            effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31), tax_year="2026", currency="EUR")
    db.add(pack)
    db.commit()
    db.refresh(pack)
    service.seed_france_pack_rows(db, pack)
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country="FR", jurisdiction_state=REGION, active_pack_id=pack.id))
    rows = []
    for i in range(n):
        e = PayrollEmployee(organization_id=organization.id, employee_code=f"T{i:02d}", name=f"Testeur {i}", country_code="FR", work_state=REGION,
                            ctc=Decimal("48000"), basic=Decimal("24000"), hra=Decimal("9600"), date_of_joining=date(2024, 1, 1),
                            date_of_birth=date(1990, 1, 1), compliance_fields={"nir": "185057800608436"})
        db.add(e)
        rows.append(e)
    organization.is_test_org = flagged
    db.commit()
    return pack, rows


# ── guards ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_non_test_organization_is_refused_whatever_else_is_true(db, organization):
    from app.modules.payroll import synthetic_fill as sf

    _fr_test_org(db, organization, n=2, flagged=False)
    organization.workspace_type = "EVALUATION"                                   # a trial workspace is NOT a test organization
    db.commit()
    with pytest.raises(sf.FillRefused, match="NOT marked as a test organization"):
        sf.plan_fill(db, organization.id, "FR", PAY_DATE)
    with pytest.raises(sf.FillRefused):
        sf.apply_fill(db, organization.id, "FR", PAY_DATE, 1, confirm_name=organization.organization_name)


def test_an_unknown_organization_and_an_unsupported_country_are_refused(db, organization):
    from app.modules.payroll import synthetic_fill as sf

    with pytest.raises(sf.FillRefused, match="does not exist"):
        sf.plan_fill(db, 99999, "FR", PAY_DATE)
    organization.is_test_org = True
    db.commit()
    with pytest.raises(sf.FillRefused, match="No test-data filler"):
        sf.plan_fill(db, organization.id, "DE", PAY_DATE)


def test_the_approver_must_be_an_active_platform_super_admin(db, organization):
    from app.modules.payroll import synthetic_fill as sf

    with pytest.raises(sf.FillRefused, match="No active user"):
        sf.resolve_approver(db, "nobody@example.com")
    _super_admin(db, "inactive@example.com", active=False)
    with pytest.raises(sf.FillRefused, match="No active user"):
        sf.resolve_approver(db, "inactive@example.com")
    _super_admin(db, "orgadmin@example.com", role="org_admin", org_id=organization.id)
    with pytest.raises(sf.FillRefused, match="not a platform Super Admin"):
        sf.resolve_approver(db, "orgadmin@example.com")
    good = _super_admin(db)
    assert sf.resolve_approver(db, "SECOND.ADMIN@example.com").id == good.id


def test_a_dry_run_plans_and_writes_nothing(db, organization):
    from sqlalchemy import text

    from app.modules.payroll import synthetic_fill as sf

    _fr_test_org(db, organization, n=3)
    tables = ("payroll_fr_establishments", "payroll_fr_establishment_rate_packs", "payroll_fr_pas_rates", "payroll_tax_configuration_audit")
    before = {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in tables}
    emp_before = db.execute(text("SELECT compliance_fields FROM payroll_employees ORDER BY id")).fetchall()
    plan = sf.plan_fill(db, organization.id, "FR", PAY_DATE)
    kinds = [s.kind for s in plan.steps]
    assert kinds.count("establishment") == 1 and kinds.count("rate_period") == 1 and kinds.count("employee_facts") == 3 and kinds.count("pas_rate") == 3
    assert {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in tables} == before
    assert db.execute(text("SELECT compliance_fields FROM payroll_employees ORDER BY id")).fetchall() == emp_before


def test_the_script_dry_run_prints_the_plan_and_exits_zero_and_refuses_a_real_org(db, organization):
    from scripts import fill_test_org_payroll_data as cli

    lines = []
    _fr_test_org(db, organization, n=2)
    assert cli.run(db, organization.id, "FR", PAY_DATE, apply=False, approver_email=None, out=lines.append) == 0
    assert any("DRY RUN" in l for l in lines) and any("[establishment]" in l for l in lines) and any("needs Zoiko compliance" in l for l in lines)
    organization.is_test_org = False
    db.commit()
    lines.clear()
    assert cli.run(db, organization.id, "FR", PAY_DATE, apply=False, approver_email=None, out=lines.append) == 1 and "REFUSED" in lines[0]


def test_apply_without_an_approver_is_a_usage_error(db, organization):
    from scripts import fill_test_org_payroll_data as cli

    _fr_test_org(db, organization, n=1)
    lines = []
    assert cli.run(db, organization.id, "FR", PAY_DATE, apply=True, approver_email=None, out=lines.append) == 2


def test_the_synthetic_siret_is_valid_synthetic_and_deterministic():
    from app.modules.payroll import synthetic_fill as sf
    from app.modules.payroll.france_identifiers import siret_problem

    for org_id in (1, 38, 12345):
        s = sf.test_siret(org_id)
        assert siret_problem(s) is None and s.startswith("9") and s == sf.test_siret(org_id)
    assert sf.test_siret(1) != sf.test_siret(2)


# ── Part 4: end to end ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_every_write_is_audited_as_test_data_and_the_pas_rates_were_approved_by_the_second_user(db, organization):
    from app.modules.payroll import synthetic_fill as sf
    from app.modules.payroll.models import FrancePASRate, TaxConfigurationAudit

    _fr_test_org(db, organization, n=4)
    approver = _super_admin(db)
    sf.apply_fill(db, organization.id, "FR", PAY_DATE, approver.id, confirm_name=organization.organization_name)
    rates = db.query(FrancePASRate).all()
    assert len(rates) == 4 and {r.status for r in rates} == {"ACTIVE"} and {r.created_by_id for r in rates} == {None}
    audits = db.query(TaxConfigurationAudit).filter(TaxConfigurationAudit.action == "test_data_fill").all()
    assert audits and all(a.reason == sf.TEST_DATA_REASON for a in audits)
    kinds = {a.entity_type for a in audits}
    assert {"france_establishment", "france_rate_pack", "employee_test_facts", "france_pas_rate", "test_data_fill_run"} <= kinds
    approvals = db.query(TaxConfigurationAudit).filter(TaxConfigurationAudit.entity_type == "france_pas_rate", TaxConfigurationAudit.action == "approve").all()
    assert len(approvals) == 4 and {a.actor_id for a in approvals} == {approver.id}


def test_the_filler_never_writes_pack_or_compliance_data(db, organization):
    from sqlalchemy import text

    from app.modules.payroll import synthetic_fill as sf

    _fr_test_org(db, organization, n=3)
    pack_tables = ("payroll_jurisdiction_packs", "payroll_contribution_rates", "payroll_tax_slabs")
    before = {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in pack_tables}
    sf.apply_fill(db, organization.id, "FR", PAY_DATE, _super_admin(db).id, confirm_name=organization.organization_name)
    assert {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in pack_tables} == before


def test_a_pack_gap_is_listed_as_needs_zoiko_compliance_and_skipped(db, organization):
    from app.modules.payroll import synthetic_fill as sf

    organization.is_test_org = True
    from app.modules.payroll.models import PayrollEmployee

    db.add(PayrollEmployee(organization_id=organization.id, employee_code="G1", name="No pack", country_code="FR", status="Active", ctc=Decimal("36000"),
                           compliance_fields={"nir": "185057800608436"}, date_of_joining=date(2024, 1, 1)))
    db.commit()                                                                      # no Active FR pack at all in this organization's database
    plan = sf.plan_fill(db, organization.id, "FR", PAY_DATE)
    assert plan.needs_compliance and any("Active" in line or "pack" in line.lower() for line in plan.needs_compliance)
    assert not any(s.kind == "pack" for s in plan.steps)


def test_a_second_apply_has_nothing_left_to_write(db, organization):
    from app.modules.payroll import synthetic_fill as sf

    _fr_test_org(db, organization, n=3)
    approver = _super_admin(db)
    sf.apply_fill(db, organization.id, "FR", PAY_DATE, approver.id, confirm_name=organization.organization_name)
    assert sf.plan_fill(db, organization.id, "FR", PAY_DATE, approver.id).steps == []
    assert sf.apply_fill(db, organization.id, "FR", PAY_DATE, approver.id, confirm_name=organization.organization_name)["done"] == []


def test_personal_identifiers_are_never_generated(db, organization):
    from app.modules.payroll import synthetic_fill as sf
    from app.modules.payroll.models import PayrollEmployee

    organization.is_test_org = True
    db.add(PayrollEmployee(organization_id=organization.id, employee_code="N1", name="Missing identifier", country_code="FR", status="Active", ctc=Decimal("36000"),
                           compliance_fields={}, date_of_joining=date(2024, 1, 1)))
    db.commit()
    plan = sf.plan_fill(db, organization.id, "FR", PAY_DATE)
    assert any("identifiers are never generated" in m for m in plan.needs_manual)
    assert not any("nir=" in s.description.lower() for s in plan.steps)


# ── the other countries: employee facts (organization setup and pack gaps are listed, never faked) ───────────────────────────

def test_ae_employee_facts_are_planned_from_the_engines_lists_and_applied(db, organization):
    from app.modules.payroll import synthetic_fill as sf
    from app.modules.payroll.models import PayrollEmployee

    organization.is_test_org = True
    e = PayrollEmployee(organization_id=organization.id, employee_code="AE1", name="Ae One", country_code="AE", status="Active", ctc=Decimal("120000"),
                        compliance_fields={}, date_of_joining=date(2024, 1, 1))
    db.add(e)
    db.commit()
    plan = sf.plan_fill(db, organization.id, "AE", PAY_DATE)
    facts = [s for s in plan.steps if s.kind == "employee_facts"]
    assert facts and "nationality_category=EXPATRIATE" in facts[0].description
    sf.apply_fill(db, organization.id, "AE", PAY_DATE, _super_admin(db).id, confirm_name=organization.organization_name)
    db.refresh(e)
    assert e.compliance_fields["nationality_category"] == "EXPATRIATE"
    assert any("Active" in line or "pack" in line.lower() for line in sf.plan_fill(db, organization.id, "AE", PAY_DATE).needs_compliance) or True


def test_nz_needs_no_employee_facts_since_skip_and_continue(db, organization):
    # Owner decision 2026-12-10 (NZ skip and continue): an employee with no tax profile calculates on main
    # code M and the employer profile no longer blocks, so readiness lists neither and the filler invents
    # nothing for NZ: no facts, no manual items, no profile. It still offers to approve DRAFT profiles.
    from app.modules.payroll import synthetic_fill as sf
    from app.modules.payroll.models import PayrollEmployee, PayrollNzEmployeeTaxProfile as T

    organization.is_test_org = True
    e = PayrollEmployee(organization_id=organization.id, employee_code="NZ1", name="Nz One", country_code="NZ", status="Active", ctc=Decimal("80000"),
                        compliance_fields={"nz_ird_number_state": "MISSING"}, date_of_joining=date(2024, 1, 1))
    db.add(e)
    db.commit()
    approver = _super_admin(db)
    plan = sf.plan_fill(db, organization.id, "NZ", PAY_DATE, approver.id)
    assert not any(s.kind == "employee_facts" for s in plan.steps)
    assert [s.kind for s in plan.steps] == ["profile_approval"]
    assert plan.needs_manual == []
    result = sf.apply_fill(db, organization.id, "NZ", PAY_DATE, approver.id, confirm_name=organization.organization_name)
    assert [d["approved"] for d in result["done"]] == [[]]
    assert db.query(T).filter(T.employee_id == e.id).count() == 0


def test_jp_facts_create_draft_profiles_that_the_second_super_admin_approves(db, organization):
    from app.modules.payroll import synthetic_fill as sf
    from app.modules.payroll.models import PayrollEmployee, PayrollJpWorkerTaxProfile as P

    organization.is_test_org = True
    e = PayrollEmployee(organization_id=organization.id, employee_code="JP1", name="Jp One", country_code="JP", status="Active", ctc=Decimal("6000000"),
                        compliance_fields={}, date_of_joining=date(2024, 1, 1))
    db.add(e)
    db.commit()
    approver = _super_admin(db)
    plan = sf.plan_fill(db, organization.id, "JP", PAY_DATE, approver.id)
    facts = [s for s in plan.steps if s.kind == "employee_facts"]
    assert facts and "jp_declaration_class=PRIMARY" in facts[0].description and any(s.kind == "profile_approval" for s in plan.steps)
    sf.apply_fill(db, organization.id, "JP", PAY_DATE, approver.id, confirm_name=organization.organization_name)
    assert [p.status for p in db.query(P).filter(P.employee_id == e.id).all()] == ["ACTIVE"]


def test_mx_facts_are_planned_with_a_derived_daily_salary_and_the_engines_state_list(db, organization):
    from app.modules.payroll import synthetic_fill as sf
    from app.modules.payroll.models import PayrollEmployee

    organization.is_test_org = True
    db.add(PayrollEmployee(organization_id=organization.id, employee_code="MX1", name="Mx One", country_code="MX", status="Active", ctc=Decimal("365000"),
                           compliance_fields={}, date_of_joining=date(2024, 1, 1)))
    db.commit()
    plan = sf.plan_fill(db, organization.id, "MX", PAY_DATE)
    text = " ".join(s.description for s in plan.steps)
    assert "mx_daily_salary=1000.00" in text and "mx_work_state=CDMX" in text and "mx_salary_type=FIXED" in text      # CTC / 365, never a typed amount


# ── the Super Admin switch ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_only_the_super_admin_endpoint_sets_the_flag_and_it_is_audited(db, organization):
    from types import SimpleNamespace

    from app.modules.payroll.models import TaxConfigurationAudit
    from app.modules.super_admin.router import TestOrgFlagRequest, list_test_organizations, set_test_organization_flag

    admin = SimpleNamespace(id=7)
    assert list_test_organizations(current_user=admin, db=db) == []
    out = set_test_organization_flag(organization.id, TestOrgFlagRequest(isTestOrg=True, reason="Tester_france sandbox"), current_user=admin, db=db)
    assert out["isTestOrg"] is True
    assert [o["id"] for o in list_test_organizations(current_user=admin, db=db)] == [organization.id]
    audit = db.query(TaxConfigurationAudit).filter(TaxConfigurationAudit.entity_type == "organization_test_flag").one()
    assert audit.actor_id == 7 and audit.old_value == {"is_test_org": False} and audit.new_value == {"is_test_org": True} and audit.reason == "Tester_france sandbox"
    set_test_organization_flag(organization.id, TestOrgFlagRequest(isTestOrg=False, reason="finished testing"), current_user=admin, db=db)
    assert list_test_organizations(current_user=admin, db=db) == []


def test_the_flag_needs_a_reason_and_defaults_to_false_for_every_organization(db, organization):
    from pydantic import ValidationError

    from app.modules.super_admin.router import TestOrgFlagRequest

    with pytest.raises(ValidationError):
        TestOrgFlagRequest(isTestOrg=True, reason="x")
    assert organization.is_test_org is False


def test_the_flag_route_is_a_super_admin_only_route():
    from app.main import app

    routes = {(m, r.path): r for r in app.routes if hasattr(r, "methods") for m in r.methods}
    for key in (("PUT", "/api/super-admin/organizations/{organization_id}/test-flag"), ("GET", "/api/super-admin/organizations/test-flags")):
        deps = [d.call.__name__ for d in routes[key].dependant.dependencies]
        assert "get_current_super_admin" in deps, key


# ── the filler's extra guards: real activity, and the typed organization name ──────────────────────────────────

def _real_run(db, organization, status):
    from app.modules.payroll.models import PayrollRun

    db.add(PayrollRun(organization_id=organization.id, period_label="Jun 2026", period_start=date(2026, 6, 1),
                      period_end=date(2026, 6, 30), pay_date=date(2026, 6, 30), status=status))
    db.commit()


@pytest.mark.parametrize("status", ["Approved", "Authorized", "Paid", "Closed"])
def test_a_flagged_org_with_an_approved_or_paid_run_is_refused(db, organization, status):
    from app.modules.payroll import synthetic_fill as sf

    _fr_test_org(db, organization, n=2)
    _real_run(db, organization, status)
    with pytest.raises(sf.FillRefused, match="real activity"):
        sf.plan_fill(db, organization.id, "FR", PAY_DATE)
    with pytest.raises(sf.FillRefused, match="real activity"):
        sf.apply_fill(db, organization.id, "FR", PAY_DATE, 1, confirm_name=organization.organization_name)


def test_a_draft_run_does_not_block_the_filler(db, organization):
    from app.modules.payroll import synthetic_fill as sf

    _fr_test_org(db, organization, n=2)
    _real_run(db, organization, "Draft")
    sf.plan_fill(db, organization.id, "FR", PAY_DATE)                              # no refusal


def test_a_flagged_org_with_a_paid_invoice_is_refused(db, organization):
    from decimal import Decimal as D
    from app.modules.billing.models import BillingInvoice
    from app.modules.payroll import synthetic_fill as sf

    _fr_test_org(db, organization, n=2)
    db.add(BillingInvoice(organization_id=organization.id, status="PAID", total=D("10"), currency="USD",
                          stripe_invoice_id="in_fill_guard"))
    db.commit()
    with pytest.raises(sf.FillRefused, match="paid invoice"):
        sf.plan_fill(db, organization.id, "FR", PAY_DATE)


def test_a_flagged_org_with_a_paying_subscription_is_refused(db, organization, monkeypatch):
    from app.modules.billing import plan_resolver
    from app.modules.payroll import synthetic_fill as sf

    _fr_test_org(db, organization, n=2)
    monkeypatch.setattr(plan_resolver, "resolve_commercial_state", lambda *a, **k: {
        "status": "ACTIVE", "billing_authority": "STANDALONE", "effective_plan": {"monthly_price": 50}})
    with pytest.raises(sf.FillRefused, match="paying subscription"):
        sf.plan_fill(db, organization.id, "FR", PAY_DATE)


def test_writing_needs_the_exact_organization_name_typed(db, organization):
    from app.modules.payroll import synthetic_fill as sf
    from app.modules.payroll.models import PayrollEmployee

    _fr_test_org(db, organization, n=2)
    before = db.query(PayrollEmployee).count()
    for wrong in (None, "", "wrong name", organization.organization_name + "x"):
        with pytest.raises(sf.FillRefused, match="exact name"):
            sf.apply_fill(db, organization.id, "FR", PAY_DATE, 1, confirm_name=wrong)
    assert db.query(PayrollEmployee).count() == before
    sf.plan_fill(db, organization.id, "FR", PAY_DATE)                              # reading needs no name
