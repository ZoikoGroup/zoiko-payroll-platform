"""tests/test_preview_blocked_rows_and_de_registration.py
----------------------------------------------------------
2026-12-03 production fixes.

1. One blocked employee no longer empties the whole run. Every country's
   "calculation blocked" error (Malaysia, Japan, New Zealand, Poland, …) used
   to abort the preview and the real run for EVERY employee — a Malaysian run
   with one employee missing a statutory profile showed 0 employees and RM 0.
   The preview now shows that employee blocked with the reason; the real run
   records a FAILED payslip with the reason and generates the rest. Mexico
   keeps its own coded refusal.
2. German sign-up requires the Steuernummer (the ID German payroll files
   wage tax under) instead of marking the USt-IdNr. (a VAT ID) as required.

Imports are lazy — see conftest.
"""
from datetime import date
from decimal import Decimal

import pytest

PERIOD = (date(2026, 3, 1), date(2026, 3, 31))


def _employee(db, org, code, country):
    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code=country,
                          ctc=Decimal("600000"), compliance_fields={})
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _tag_contexts(monkeypatch):
    """PayrollContext carries no generic employee id: tag each one so the fake
    calculation below can tell employees apart."""
    from app.modules.payroll.engine import resolver

    real_build = resolver.build_context_from_employee

    def _build(employee, *args, **kwargs):
        ctx = real_build(employee, *args, **kwargs)
        ctx._test_employee_id = employee.id
        return ctx

    monkeypatch.setattr(resolver, "build_context_from_employee", _build)


def _fake_calculation(monkeypatch, errors):
    """calculate_payroll returns a small result, except for the employees in
    `errors` ({employee_id: exception factory}) whose calculation raises —
    standing in for a country engine's own block."""
    from app.modules.payroll.engine import resolver
    from app.modules.payroll.engine.base import PayrollResult

    _tag_contexts(monkeypatch)

    def _calc(ctx, mode=None, *args, **kwargs):
        factory = errors.get(getattr(ctx, "_test_employee_id", None))
        if factory is not None:
            raise factory()
        return PayrollResult(gross=Decimal("1000"), net_pay=Decimal("900"))

    monkeypatch.setattr(resolver, "calculate_payroll", _calc)


def _preview(db, org, employees, country):
    from app.modules.payroll.service import preview_payroll_run

    return preview_payroll_run(db, org.id, [e.id for e in employees], country, *PERIOD, pay_date=PERIOD[1])


@pytest.mark.parametrize("country, error_path, error_name", [
    ("MY", "app.modules.payroll.engine.jurisdictions.malaysia.errors", "MYCalculationBlockedError"),
    ("JP", "app.modules.payroll.engine.jurisdictions.japan.errors", "JapanCalculationBlockedError"),
    ("NZ", "app.modules.payroll.engine.jurisdictions.new_zealand.errors", "NZCalculationBlockedError"),
    ("PL", "app.modules.payroll.engine.jurisdictions.poland.errors", "PLCalculationBlockedError"),
])
def test_one_blocked_employee_does_not_empty_the_preview(db, organization, monkeypatch, country, error_path, error_name):
    import importlib

    from app.modules.payroll import jurisdiction_hooks

    error_cls = getattr(importlib.import_module(error_path), error_name)
    ok, blocked = _employee(db, organization, "OK1", "IN"), _employee(db, organization, "BL1", "IN")

    def _blocked_error():
        try:
            return error_cls(f"{country}_PROFILE_MISSING", "no statutory profile in force on the pay date", organization.id)
        except TypeError:
            return error_cls(f"{country}_PROFILE_MISSING", country, organization.id)

    _fake_calculation(monkeypatch, {blocked.id: _blocked_error})
    monkeypatch.setattr(jurisdiction_hooks, "call", lambda *a, **k: {})
    out = _preview(db, organization, [ok, blocked], "IN")

    rows = {r["employeeId"]: r for r in out["employees"]}
    assert not rows[ok.id].get("blocked")
    assert rows[blocked.id]["blocked"] is True
    assert rows[blocked.id]["blockedReasonCode"].startswith(f"{country}_PROFILE_MISSING")
    assert rows[blocked.id]["blockedReasonMessage"]
    assert out["totals"]["count"] == 1                     # the blocked row is not in the totals


def test_malaysian_employee_without_profile_is_one_blocked_row(db, organization, monkeypatch):
    """The production case: Malaysia's own input resolution refuses an
    employee with no statutory profile — shown on that row only."""
    ok, my_emp = _employee(db, organization, "OK1", "IN"), _employee(db, organization, "MY1", "MY")
    _fake_calculation(monkeypatch, {})
    out = _preview(db, organization, [ok, my_emp], "IN")

    rows = {r["employeeId"]: r for r in out["employees"]}
    assert not rows[ok.id].get("blocked")
    assert rows[my_emp.id]["blocked"] is True
    # With no Active Malaysian pack in this test DB, the reason is the missing pack (MY).
    assert rows[my_emp.id]["blockedReasonCode"]
    assert "(MY)" in rows[my_emp.id]["blockedReasonMessage"] or "Malaysia" in rows[my_emp.id]["blockedReasonMessage"]


def test_ireland_block_and_unexpected_errors_become_blocked_rows(db, organization, monkeypatch):
    from app.modules.payroll.engine.countries.ireland import IrelandCalculationBlockedError

    ok = _employee(db, organization, "OK1", "IN")
    ie_block, broken = _employee(db, organization, "IE1", "IN"), _employee(db, organization, "BR1", "IN")
    _fake_calculation(monkeypatch, {
        ie_block.id: lambda: IrelandCalculationBlockedError("IE_RPN_MISSING", "no Revenue Payroll Notification"),
        broken.id: lambda: RuntimeError("boom"),
    })
    out = _preview(db, organization, [ok, ie_block, broken], "IN")

    rows = {r["employeeId"]: r for r in out["employees"]}
    assert rows[ie_block.id]["blockedReasonCode"] == "IE_RPN_MISSING"
    assert rows[broken.id]["blockedReasonCode"] == "UNEXPECTED_ERROR"
    assert "boom" not in rows[broken.id]["blockedReasonMessage"]          # internals stay in the log
    assert out["totals"]["count"] == 1


def test_whole_preview_refusals_still_refuse(db, organization, monkeypatch):
    """HTTP / Zoiko errors (e.g. an unsupported pay schedule) still refuse
    the whole preview rather than becoming a blocked row."""
    from app.core.exceptions import BadRequestException

    emp = _employee(db, organization, "OK1", "IN")
    _fake_calculation(monkeypatch, {emp.id: lambda: BadRequestException("refused as a whole")})
    with pytest.raises(BadRequestException, match="refused as a whole"):
        _preview(db, organization, [emp], "IN")


def test_real_run_records_failed_payslip_and_generates_the_rest(db, organization, monkeypatch):
    import app.core.code_generation as code_generation
    from app.modules.payroll import service

    # Payslip / run codes take a Postgres advisory lock SQLite lacks.
    monkeypatch.setattr(code_generation, "generate_business_code",
                        lambda db_, org_id, prefix, *a, **k: f"TEST{prefix}00001")
    from app.modules.payroll.engine.jurisdictions.malaysia.errors import MYCalculationBlockedError
    from app.modules.payroll.models import PayrollRun, PayslipItem, PayslipStatus

    ok, blocked = _employee(db, organization, "OK1", "IN"), _employee(db, organization, "BL1", "MY")
    run = PayrollRun(organization_id=organization.id, period_label="Mar 2026", period_start=PERIOD[0],
                     period_end=PERIOD[1], pay_date=PERIOD[1])
    db.add(run)
    db.commit()

    real_single = service._generate_single_payslip

    def _single(db_, run_, emp, **kwargs):
        if emp.id == blocked.id:
            raise MYCalculationBlockedError("MY_PROFILE_MISSING", "no statutory profile in force", organization.id)
        item = PayslipItem(payroll_run_id=run_.id, employee_id=emp.id, organization_id=run_.organization_id,
                           employee_name=emp.name, country_code="IN", status=PayslipStatus.PENDING)
        db_.add(item)
        db_.flush()
        return item

    monkeypatch.setattr(service, "_generate_single_payslip", _single)
    monkeypatch.setattr(service, "_resolve_payslip_generation_inputs",
                        lambda db_, run_, emp, org_id, **kw: {"employee": emp, "country": emp.country_code})
    assert real_single is not None
    service.generate_payslips_for_run(db, run, organization.id, employee_ids=[ok.id, blocked.id])

    items = {i.employee_id: i for i in db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id)}
    assert items[ok.id].status != PayslipStatus.FAILED
    assert items[blocked.id].status == PayslipStatus.FAILED
    assert items[blocked.id].notes.startswith("[MY_PROFILE_MISSING]")


# ── German registration ──────────────────────────────────────────────────

STATE_STEUERNUMMERN = [
    "93815/08152",      # Baden-Württemberg
    "181/815/08155",    # Bayern
    "21/815/08150",     # Berlin
    "048/815/08155",    # Brandenburg
    "75 815 08152",     # Bremen
    "02/815/08156",     # Hamburg
    "013 815 08153",    # Hessen
    "079/815/08151",    # Mecklenburg-Vorpommern
    "24/815/08151",     # Niedersachsen
    "133/8150/8159",    # Nordrhein-Westfalen
    "22/815/0815/4",    # Rheinland-Pfalz
    "010/815/08182",    # Saarland
    "201/123/12340",    # Sachsen
    "101/815/08154",    # Sachsen-Anhalt
    "29/815/08158",     # Schleswig-Holstein
    "151/815/08156",    # Thüringen
    "2893081508152",    # 13-digit ELSTER form
]


def test_german_schema_requires_the_steuernummer_only():
    from app.core.jurisdiction import JURISDICTION_TAX_SCHEMAS, primary_tax_value

    fields = {f["key"]: f for f in JURISDICTION_TAX_SCHEMAS["DE"]["fields"]}
    assert fields["steuernummer"].get("required") and fields["steuernummer"].get("primary")
    assert not fields["ust_idnr"].get("required") and not fields["ust_idnr"].get("primary")
    assert not fields["hrb"].get("required")
    assert primary_tax_value("DE", {"steuernummer": "143/123/45678", "ust_idnr": "DE312345678"}) == "143/123/45678"


@pytest.mark.parametrize("value", STATE_STEUERNUMMERN)
def test_every_state_steuernummer_format_is_accepted(value):
    from app.core.jurisdiction import validate_tax_identifiers

    normalized, errors = validate_tax_identifiers("DE", {"steuernummer": value})
    assert errors == [] and normalized["steuernummer"] == value


@pytest.mark.parametrize("value", ["123/45", "DE312345678", "12345678901234", "143//123/45678", "abc/123/45678"])
def test_wrong_steuernummer_is_refused(value):
    from app.core.jurisdiction import validate_tax_identifiers

    _, errors = validate_tax_identifiers("DE", {"steuernummer": value})
    assert errors


def test_registration_requires_steuernummer_but_compliance_save_does_not():
    from app.core.exceptions import BadRequestException
    from app.core.jurisdiction import require_registration_tax_identifiers, validate_tax_identifiers_or_raise

    with pytest.raises(BadRequestException, match="Steuernummer is required"):
        require_registration_tax_identifiers("Germany", {"ust_idnr": "DE312345678"})
    with pytest.raises(BadRequestException, match="Steuernummer is required"):
        require_registration_tax_identifiers("DE", None)
    require_registration_tax_identifiers("Germany", {"steuernummer": "143/123/45678"})
    # Other countries have no required ID (unchanged).
    require_registration_tax_identifiers("India", {})
    # The Company Compliance save path only checks formats — an existing German
    # organisation without a Steuernummer can still save its details.
    assert validate_tax_identifiers_or_raise("Germany", {"ust_idnr": "DE312345678"}) == {"ust_idnr": "DE312345678"}


# ── HTTP /runs/preview serialization & Japan canonical pack ──────────────


def _preview_http_post(db, org, payload):
    import time
    from fastapi.testclient import TestClient

    from app.core.security import hash_password
    from app.database import get_db
    from app.main import app
    from app.modules.auth.models import User, UserRole
    from app.modules.auth.service import issue_access_token
    from app.modules.billing.entitlements import require_active_subscription

    user = db.query(User).filter(User.organization_id == org.id).first()
    if user is None:
        user = User(
            email=f"payroll-{org.id}@example.com",
            hashed_password=hash_password("Test-Password-1!"),
            role=UserRole.ORG_ADMIN,
            organization_id=org.id,
            first_name="Org",
            last_name="Admin",
            is_active=True,
            is_verified=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    token = issue_access_token(user, mfa_at=int(time.time()))
    saved = dict(app.dependency_overrides)
    app.dependency_overrides.update({
        get_db: lambda: db,
        require_active_subscription: lambda: None,
    })
    try:
        return TestClient(app).post(
            "/api/payroll/runs/preview",
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved)


def test_preview_blocked_japan_rows_serialize_over_http(db, organization):
    from app.modules.payroll import japan_service as jp

    jp_emp = _employee(db, organization, "JP-BL1", "JP")
    payload = {
        "employeeIds": [jp_emp.id],
        "country": "JP",
        "periodStart": "2026-06-01",
        "periodEnd": "2026-06-30",
        "payDate": "2026-06-30",
    }
    # Without an Active JP pack, FastAPI surfaces a clean 400 naming the missing pack.
    missing_pack = _preview_http_post(db, organization, payload)
    assert missing_pack.status_code == 400, missing_pack.text
    assert "active statutory pack" in missing_pack.json()["detail"]

    # With an Active JP pack but missing employee/employer records, FastAPI must
    # return 200 with blocked=True (not 500 ResponseValidationError).
    pack = jp.seed_japan_pack(db)
    pack.status = "Active"
    db.commit()

    resp = _preview_http_post(db, organization, payload)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["totals"]["count"] == 0
    assert body["totals"]["blockedCount"] == 1
    assert len(body["employees"]) == 1
    row = body["employees"][0]
    assert row["employeeId"] == jp_emp.id
    assert row["blocked"] is True
    assert row["blockedReasonCode"]
    assert row["blockedReasonMessage"]
    assert row["monthlyGross"] is None
    assert row["monthlyNet"] is None


def test_preview_mixed_calculated_and_blocked_rows_over_http(db, organization):
    in_emp = _employee(db, organization, "IN-OK1", "IN")
    jp_emp = _employee(db, organization, "JP-BL2", "JP")
    resp = _preview_http_post(db, organization, {
        "employeeIds": [in_emp.id, jp_emp.id],
        "country": "IN",
        "periodStart": "2026-06-01",
        "periodEnd": "2026-06-30",
        "payDate": "2026-06-30",
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["totals"]["count"] == 1, body
    assert body["totals"]["blockedCount"] == 1
    by_id = {r["employeeId"]: r for r in body["employees"]}
    assert by_id[in_emp.id]["blocked"] is False
    assert by_id[in_emp.id]["monthlyNet"] > 0
    assert by_id[jp_emp.id]["blocked"] is True
    assert by_id[jp_emp.id]["monthlyNet"] is None


def test_japan_preview_and_run_use_canonical_pack_without_org_sync(db, monkeypatch):
    import app.core.code_generation as code_generation
    from app.modules.organizations.models import Organization
    from app.modules.payroll import japan_service as jp
    from app.modules.payroll import service
    from app.modules.payroll.engine.countries import japan_content as content
    from app.modules.payroll.models import (
        ContributionRate, PayrollEmployee, PayrollRun, PayslipItem, TaxSlab,
    )

    monkeypatch.setattr(code_generation, "generate_business_code",
                        lambda db_, org_id, prefix, *a, **k: f"JP{prefix}00001")

    org = Organization(organization_name="Zoiko Japan Test", organization_code="ZOIKOJP",
                       country="Japan", currency="JPY")
    db.add(org)
    db.flush()

    pack = jp.seed_japan_pack(db)
    for row in db.query(ContributionRate).filter(
        ContributionRate.jurisdiction_pack_id == pack.id,
        ContributionRate.component_key.in_(("jp_wht_rounding", "jp_withholding_method")),
    ):
        row.text_value = "DOWN" if row.component_key == "jp_wht_rounding" else "TABLES_ONLY"
    for row in db.query(TaxSlab).filter(
        TaxSlab.jurisdiction_pack_id == pack.id,
        TaxSlab.rule_type == content.JP_EARNING_CLASS_RULE,
        TaxSlab.tax_regime.in_(("OT_BASE", "MIN_WAGE")),
    ):
        if row.filing_status == "SALARY":
            row.assessment_basis = "INCLUDED"
        elif row.filing_status == "OVERTIME":
            row.assessment_basis = "EXCLUDED"
    db.add_all([
        TaxSlab(
            jurisdiction_pack_id=pack.id, organization_id=None, jurisdiction_country="JP",
            rule_type=content.JP_WHT_MONTHLY_RULE, tax_column="PRIMARY", tax_table_number="0",
            min_amount=Decimal("0"), max_amount=Decimal("100000000"),
            rate_pct=Decimal("0"), flat_amount=Decimal("5000"),
            rate_label="Synthetic test WHT", tax_formula="test",
        ),
        TaxSlab(
            jurisdiction_pack_id=pack.id, organization_id=None, jurisdiction_country="JP",
            rule_type=content.JP_HEALTH_RATE_RULE, tax_regime="KYOKAI_KENPO", jurisdiction_state="13",
            min_amount=Decimal("0"), max_amount=None, rate_pct=Decimal("10"),
            rate_label="Synthetic test health", tax_formula="test",
        ),
        TaxSlab(
            jurisdiction_pack_id=pack.id, organization_id=None, jurisdiction_country="JP",
            rule_type=content.JP_MIN_WAGE_RULE, jurisdiction_state="13",
            min_amount=Decimal("0"), max_amount=None, rate_pct=Decimal("0"), flat_amount=Decimal("1000"),
            rate_label="Synthetic test min wage", tax_formula="test",
            effective_from=date(2026, 1, 1),
        ),
    ])
    pack.status = "Active"
    db.flush()

    emp = PayrollEmployee(
        organization_id=org.id, employee_code="JP-001", name="Kenji Watanabe",
        country_code="JP", ctc=Decimal("3600000"), compliance_fields={},
    )
    db.add(emp)
    db.flush()

    reg = jp.record_employer_registration(db, org.id, {
        "effective_from": date(2026, 1, 1),
        "health_insurer_type": "KYOKAI_KENPO",
        "health_insurer_prefecture": "13",
        "ei_industry_class": "GENERAL",
    }, 1)
    jp.approve_employer_registration(db, org.id, reg.id, 2)
    wc = jp.record_work_conditions(db, org.id, {
        "effective_from": date(2026, 1, 1),
        "working_time_system": "STANDARD",
        "week_start_day": 0,
        "scheduled_daily_minutes": 480,
        "scheduled_monthly_hours": Decimal("160"),
        "workplace_prefecture": "13",
        "scheduled_weekdays": "0,1,2,3,4",
        "statutory_day_off_weekday": 6,
        "public_holidays_off": True,
    }, 1)
    jp.approve_work_conditions(db, org.id, wc.id, 2)
    prof = jp.record_worker_tax_profile(db, org.id, emp.id, {
        "effective_from": date(2026, 1, 1),
        "residency_status": "RESIDENT",
        "declaration_class": "PRIMARY",
        "dependants_count": 0,
    }, 1)
    jp.approve_worker_tax_profile(db, org.id, prof.id, 2)
    enr = jp.record_social_insurance_enrollment(db, org.id, emp.id, {
        "effective_from": date(2026, 1, 1),
        "health_eligible": True,
        "pension_eligible": True,
        "smr_health_grade": 22,
        "smr_pension_grade": 22,
        "smr_health_amount": Decimal("300000"),
        "smr_pension_amount": Decimal("300000"),
        "care_state": "NOT_COVERED",
        "child_support_state": "EXEMPT",
    }, 1)
    jp.approve_social_insurance_enrollment(db, org.id, enr.id, 2)
    ei = jp.record_employment_insurance_profile(db, org.id, emp.id, {
        "effective_from": date(2026, 1, 1),
        "insured": True,
        "industry_class": "GENERAL",
    }, 1)
    jp.approve_employment_insurance_profile(db, org.id, ei.id, 2)
    notice = jp.record_resident_tax_assessment(db, org.id, emp.id, {
        "municipality_code": "131016",
        "fiscal_notice_year": 2026,
        "notice_id": "N-JP-1",
        "received_on": date(2026, 5, 20),
        "first_deduction_month": date(2026, 6, 1),
        "monthly_amounts": {
            f"{2026 + (5 + m) // 12}-{((5 + m) % 12) + 1:02d}": "10000"
            for m in range(12)
        },
        "total_amount": "120000",
        "source_hash": "a" * 64,
    }, 1)
    jp.approve_resident_tax_assessment(db, org.id, notice.id, 2)
    db.commit()

    # No CompanyComplianceDetails.active_pack_id was assigned — JP must read the
    # Active canonical pack directly. Also pass a payDate in the next month to
    # verify preview uses payDate rather than periodEnd.
    resp = _preview_http_post(db, org, {
        "employeeIds": [emp.id],
        "country": "JP",
        "periodStart": "2026-06-01",
        "periodEnd": "2026-06-30",
        "payDate": "2026-07-10",
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["totals"]["count"] == 1, body["employees"][0].get("blockedReasonMessage")
    assert body["totals"]["blockedCount"] == 0
    assert body["totalsByCountry"][0]["currency"] == "JPY"
    row = body["employees"][0]
    assert row["blocked"] is False
    assert row["monthlyGross"] == 300000.0
    assert row["monthlyTax"] == 5000.0
    assert row["monthlyNet"] > 0

    run = PayrollRun(
        organization_id=org.id, period_label="June 2026",
        period_start=date(2026, 6, 1), period_end=date(2026, 6, 30), pay_date=date(2026, 7, 10),
    )
    db.add(run)
    db.commit()
    service.generate_payslips_for_run(db, run, org.id, employee_ids=[emp.id])
    item = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id).one()
    assert float(item.net_pay) == row["monthlyNet"]
    assert item.jp_calculation_snapshot is not None
