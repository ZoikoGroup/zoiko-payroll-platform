"""QA BUG 8: UAE payroll preview, production shape (org "tester_UAE", nine active AE employees, December 2026).

One employee (Hamad Al Shamsi, UAE_NATIONAL, gross AED 3,000) is below the AED 6,000 Emirati minimum. That refusal is
CORRECT and stays (engine/countries/uae.py _emirati_minimum). It used to abort the WHOLE run because the UAE's
AECalculationBlockedError was re-raised for every non-Mexico country; now it is that employee's blocked row and the
others calculate. The pack is the repo's own seed (scripts/seed_uae_canonical_pack.py, activated for the test); no
statutory value is invented here. work_state (emirate) is NULL for all nine, as in production.
Lazy imports only (tests/conftest.py explains why)."""
from datetime import date
from decimal import Decimal

import pytest

PERIOD_START, PAY_DATE = date(2026, 12, 1), date(2026, 12, 31)

# id, name, nationality, scheme, eos regime, extra compliance fields, joined, monthly gross
PRODUCTION = [
    ("Ahmed Hassan", "EXPATRIATE", "NONE", "SAVINGS_SCHEME",
     {"savings_enrollment_date": "2023-01-01", "savings_enrollment_basic_wage": "18000"}, date(2020, 11, 23), 25000),
    ("Fatima Al Hashimi", "UAE_NATIONAL", "ADPF_IN_SERVICE", None, {}, date(2021, 9, 1), 20000),
    ("Hamad Al Shamsi", "UAE_NATIONAL", "GPSSA_LAW_57_2023", None, {}, date(2026, 6, 1), 3000),
    ("Joseph Mathew", "EXPATRIATE", "NONE", "TRADITIONAL", {}, date(2025, 4, 14), 9000),
    ("Khalid Al Dosari", "GCC_NATIONAL", "GCC_EXTENSION", None, {"gcc_country": "SA"}, date(2022, 1, 10), 15000),
    ("Omar Al Mansoori", "UAE_NATIONAL", "GPSSA_LAW_57_2023", None, {}, date(2023, 3, 12), 18000),
    ("Priya Nair", "EXPATRIATE", "NONE", "TRADITIONAL", {}, date(2022, 7, 18), 12000),
    ("Rahul Sharma", "EXPATRIATE", "NONE", "SAVINGS_SCHEME",
     {"savings_enrollment_date": "2024-02-05", "savings_enrollment_basic_wage": "11000"}, date(2023, 5, 1), 14000),
    ("Sara Ibrahim", "EXPATRIATE", "NONE", "SAVINGS_SCHEME",
     {"savings_enrollment_date": "2025-08-25", "savings_enrollment_basic_wage": "5000"}, date(2024, 2, 1), 7000),
]


def _post_preview(db, org_id, employee_ids):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.modules.payroll import service
    from app.modules.payroll.schemas import PayrollRunPreviewResponse

    app = FastAPI()

    @app.post("/preview", response_model=PayrollRunPreviewResponse, response_model_by_alias=True)
    def preview():
        return service.preview_payroll_run(db, org_id, employee_ids, "AE", PERIOD_START, PAY_DATE, None, pay_date=PAY_DATE)

    return TestClient(app, raise_server_exceptions=False).post("/preview")


@pytest.fixture()
def ae(db, organization):
    from types import SimpleNamespace

    from app.modules.payroll.models import CompanyComplianceDetails, JurisdictionPack, PayrollEmployee
    from scripts.seed_uae_canonical_pack import seed_uae_pack

    pack = seed_uae_pack(db)
    pack.status = "Active"
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country="AE", active_pack_id=pack.id))
    db.commit()
    employees = {}
    for name, nationality, scheme, eos, extra, joined, gross in PRODUCTION:
        facts = {"nationality_category": nationality, "pension_scheme": scheme, **extra}
        if eos:
            facts["eos_regime"] = eos
        emp = PayrollEmployee(organization_id=organization.id, employee_code=name.split()[0].upper()[:6], name=name,
                              country_code="AE", work_state=None, ctc=Decimal(gross * 12), basic=Decimal(gross * 6),
                              hra=Decimal(gross * 3), date_of_joining=joined, date_of_birth=date(1985, 1, 1),
                              compliance_fields=facts)
        db.add(emp)
        employees[name] = emp
    db.commit()
    return SimpleNamespace(org=organization, pack=pack, emps=employees)


def _rows(db, ae):
    response = _post_preview(db, ae.org.id, [e.id for e in ae.emps.values()])
    assert response.status_code == 200, response.text[:400]
    body = response.json()
    by_name = {r["employeeName"]: r for r in body["employees"]}
    return body, by_name


def test_production_shape_returns_200_with_hamad_blocked_and_the_expatriates_calculated(db, ae):
    body, rows = _rows(db, ae)
    hamad = rows["Hamad Al Shamsi"]
    assert hamad["blocked"] is True and hamad["blockedReasonCode"] == "AE_EMIRATI_MINIMUM_SALARY"
    assert "below the AED" in hamad["blockedReasonMessage"] and "3000" in hamad["blockedReasonMessage"].replace(",", "")
    for name in ("Ahmed Hassan", "Joseph Mathew", "Priya Nair", "Rahul Sharma", "Sara Ibrahim"):      # the expatriates
        assert rows[name]["blocked"] is False and rows[name]["monthlyGross"] > 0, name
    assert body["totals"]["count"] == 5 and body["totals"]["blockedCount"] == 4


def test_an_expatriates_net_is_gross_minus_non_statutory_deductions_only(db, ae):
    """No income tax and no employee pension for an expatriate; the end-of-service accrual is an employer cost."""
    _body, rows = _rows(db, ae)
    for name in ("Ahmed Hassan", "Joseph Mathew", "Priya Nair", "Rahul Sharma", "Sara Ibrahim"):
        row = rows[name]
        assert row["monthlyTax"] == 0 and row["monthlyContributions"] == 0, name
        assert row["monthlyNet"] == row["monthlyGross"], name


def test_the_other_blocks_name_the_missing_data_precisely(db, ae):
    """With the repo's own pack: the Emirati nationals have no pension contribution salary on record (an employee fact,
    required by the employee form when a scheme applies) and the pack carries no GCC home-country row for SA (a pack value
    only a Super Admin may enter). Neither is invented; each is the employee's named block, not a run failure."""
    _body, rows = _rows(db, ae)
    for name in ("Fatima Al Hashimi", "Omar Al Mansoori"):
        assert rows[name]["blockedReasonCode"] == "AE_EMPLOYEE_FACT_MISSING_PENSION_CONTRIBUTION_SALARY", name
        assert "pension contribution salary" in rows[name]["blockedReasonMessage"]
    assert rows["Khalid Al Dosari"]["blockedReasonCode"] == "AE_GCC_RATES_NOT_CONFIGURED_SA"
    assert "ae_gcc_sa" in rows["Khalid Al Dosari"]["blockedReasonMessage"]


def test_a_uae_nationals_pension_comes_from_pack_values_once_the_employee_fact_is_recorded(db, ae):
    """Fatima (ADPF in service) and Omar (GPSSA Law 57) calculate when their pension contribution salary is on record; the
    amounts are the pack's rates applied to it (the seeded pack, nothing hardcoded here). The two schemes differ."""
    for name, salary in (("Fatima Al Hashimi", "20000"), ("Omar Al Mansoori", "18000")):
        facts = dict(ae.emps[name].compliance_fields)
        facts["pension_contribution_salary"] = salary
        ae.emps[name].compliance_fields = facts
    db.commit()
    _body, rows = _rows(db, ae)
    for name in ("Fatima Al Hashimi", "Omar Al Mansoori"):
        assert rows[name]["blocked"] is False, (name, rows[name].get("blockedReasonMessage"))
        assert rows[name]["monthlyEmployeePension"] > 0, name                 # employee pension deducted, from pack rates
        assert rows[name]["monthlyNet"] == pytest.approx(rows[name]["monthlyGross"] - rows[name]["monthlyEmployeePension"], abs=0.01)
    assert rows["Fatima Al Hashimi"]["monthlyEmployeePension"] != rows["Omar Al Mansoori"]["monthlyEmployeePension"]


def test_hamad_calculates_when_his_total_wage_reaches_the_minimum(db, ae):
    """QA note: give him a test salary at or above the pack's minimum (AED 6,000) - the rule is unchanged."""
    hamad = ae.emps["Hamad Al Shamsi"]
    hamad.ctc, hamad.basic, hamad.hra = Decimal(6000 * 12), Decimal(6000 * 6), Decimal(6000 * 3)
    facts = dict(hamad.compliance_fields)
    facts["pension_contribution_salary"] = "6000"
    hamad.compliance_fields = facts
    db.commit()
    _body, rows = _rows(db, ae)
    assert rows["Hamad Al Shamsi"]["blocked"] is False, rows["Hamad Al Shamsi"].get("blockedReasonMessage")
    assert rows["Hamad Al Shamsi"]["monthlyEmployeePension"] > 0


def test_a_gcc_national_calculates_once_the_pack_carries_the_home_country_row(db, ae):
    """SYNTHETIC test row (not statutory data) standing in for what a Super Admin enters under Contribution Rates."""
    from app.modules.payroll.models import ContributionRate

    db.add(ContributionRate(jurisdiction_pack_id=ae.pack.id, jurisdiction_country="AE", organization_id=None,
                            component_key="ae_gcc_sa", label="synthetic GCC SA", employee_share="x", employer_share="x", total="x",
                            employee_rate_pct=Decimal("0.0975"), employer_rate_pct=Decimal("0.1175"),
                            effective_from=date(2026, 1, 1), sort_order=999))
    khalid = ae.emps["Khalid Al Dosari"]
    facts = dict(khalid.compliance_fields)
    facts["pension_contribution_salary"] = "15000"
    khalid.compliance_fields = facts
    db.commit()
    _body, rows = _rows(db, ae)
    assert rows["Khalid Al Dosari"]["blocked"] is False, rows["Khalid Al Dosari"].get("blockedReasonMessage")
    assert rows["Khalid Al Dosari"]["monthlyEmployeePension"] > 0


def test_no_emirate_is_needed_for_any_of_the_nine(db, ae):
    """work_state (emirate) is NULL for all nine in production: only DIFC / ADGM block on it; ADPF needs no emirate."""
    _body, rows = _rows(db, ae)
    assert all("OUT_OF_SCOPE" not in (r.get("blockedReasonCode") or "") for r in rows.values())
