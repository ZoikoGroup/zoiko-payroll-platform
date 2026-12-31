"""Ireland, 2026-12-04: payroll reads the Irish employee details that the form / import / profile collect.

Every Irish employee used to show "Not calculated" (IE_PRSI_CLASS_MISSING): payroll looked for the PRSI class,
weekly hours, PPSN and emergency week on the employee record, which has no such columns, while the employee form
stores them in compliance_fields and the statutory profile in its ie_* columns. The MyFutureFund status had no way
in at all. Synthetic identifiers only.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.payroll import service
from app.modules.payroll.employee_validation import IEEmployeeValidation
from app.modules.payroll.models import IrelandMyFutureFundStatus, PayrollEmployee
from app.modules.payroll.schemas import (
    EmployeeStatutoryProfileCreate, EmployeeStatutoryProfileResponse, IrelandMyFutureFundStatusCreate,
)

PAY_DATE = date(2026, 11, 30)
FULL_FACTS = {"ppsn": "1234567T", "prsi_class": "A1", "usc_status": "Standard", "contracted_weekly_hours": "39",
              "emergency_week": "1", "myfuturefund_status": "ENROLLED"}


def _employee(db, org, code="IE-1", facts=None, country="IE", ctc="60000"):
    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code=country,
                          ctc=Decimal(ctc), date_of_joining=date(2025, 1, 6), date_of_birth=date(1990, 5, 1),
                          compliance_fields=dict(facts or {}))
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


# ── payroll reads the details ───────────────────────────────────────────────

def test_details_on_the_employee_form_reach_payroll(db, organization):
    emp = _employee(db, organization, facts=FULL_FACTS)

    inputs = service._resolve_ie_calc_inputs(db, organization.id, emp, PAY_DATE)

    facts = inputs["ireland_employee"]
    assert facts["prsi_class"] == "A1" and facts["contracted_weekly_hours"] == "39"
    assert facts["ppsn_supplied"] is True and facts["emergency_week"] == "1"
    assert inputs["ireland_myfuturefund"]["status"] == "ENROLLED"


def test_an_employee_with_nothing_declared_still_reads_as_missing(db, organization):
    inputs = service._resolve_ie_calc_inputs(db, organization.id, _employee(db, organization), PAY_DATE)

    assert inputs["ireland_employee"]["prsi_class"] is None              # mandatory: still blocks in the engine
    assert inputs["ireland_myfuturefund"]["status"] == "NOT_ENROLLED"    # lawful fallback, shown as a warning
    assert inputs["ireland_myfuturefund"]["derived"] is True


def test_a_statutory_profile_version_wins_over_the_form(db, organization):
    emp = _employee(db, organization, facts=FULL_FACTS)
    service.create_employee_statutory_profile_version(db, emp.id, organization.id, EmployeeStatutoryProfileCreate(
        countryCode="IE", effectiveFrom=date(2026, 1, 1), iePrsiClass="ax", ieContractedWeeklyHours=Decimal("20"),
        ieEmergencyWeek=3), None)

    facts = service._resolve_ie_calc_inputs(db, organization.id, emp, PAY_DATE)["ireland_employee"]

    assert facts["prsi_class"] == "AX" and facts["contracted_weekly_hours"] == Decimal("20.00")
    assert facts["emergency_week"] == 3
    assert facts["ppsn"] == "1234567T"                      # not on the profile: the form value still counts


def test_a_recorded_myfuturefund_status_wins_over_the_form(db, organization):
    emp = _employee(db, organization, facts=FULL_FACTS)
    service.record_ie_myfuturefund_status(db, organization.id, emp.id, IrelandMyFutureFundStatusCreate(
        status="not_enrolled", statusReason="NAERSA notification", effectiveFrom=date(2026, 1, 1)))

    assert service._resolve_ie_calc_inputs(db, organization.id, emp, PAY_DATE)["ireland_myfuturefund"]["status"] == "NOT_ENROLLED"


def test_an_irish_employee_with_complete_details_is_calculated_in_the_preview(db, organization):
    """The real fault: with the details on the form, the preview now calculates instead of blocking."""
    emp = _employee(db, organization, facts=FULL_FACTS)

    result = service.preview_payroll_run(db, organization.id, [emp.id], "IE", date(2026, 11, 1), PAY_DATE,
                                         pay_date=PAY_DATE)

    row = result["employees"][0]
    assert not row.get("blocked"), row.get("blockedReasonMessage")
    assert Decimal(str(row["monthlyGross"])) == Decimal("5000.00")
    assert Decimal("0") < Decimal(str(row["monthlyTax"])) and Decimal(str(row["monthlyNet"])) < Decimal("5000")


def test_without_a_prsi_class_the_preview_still_names_the_reason(db, organization):
    facts = {k: v for k, v in FULL_FACTS.items() if k != "prsi_class"}
    emp = _employee(db, organization, facts=facts)

    row = service.preview_payroll_run(db, organization.id, [emp.id], "IE", date(2026, 11, 1), PAY_DATE,
                                      pay_date=PAY_DATE)["employees"][0]

    assert row.get("blocked")
    assert row["blockedReasonCode"] == "IE_PRSI_CLASS_MISSING"


# ── statutory profile: Irish fields validated, PPSN never echoed ─────────────

def test_profile_accepts_and_normalises_irish_fields_and_hides_the_ppsn(db, organization):
    emp = _employee(db, organization)
    row = service.create_employee_statutory_profile_version(db, emp.id, organization.id, EmployeeStatutoryProfileCreate(
        countryCode="IE", effectiveFrom=date(2026, 1, 1), iePpsn="1234567 t", iePrsiClass="a1", ieUscStatus="standard",
        ieContractedWeeklyHours=Decimal("39"), ieSectorWageOrder="none"), None)

    assert (row.ie_ppsn, row.ie_prsi_class, row.ie_usc_status, row.ie_sector_wage_order) == ("1234567T", "A1", "STANDARD", "NONE")
    dumped = EmployeeStatutoryProfileResponse.model_validate(row).model_dump(by_alias=True)
    assert dumped["iePpsnOnFile"] is True and "1234567T" not in str(dumped)


@pytest.mark.parametrize("field,value,message", [
    ("iePrsiClass", "S1", "ie_prsi_class"),
    ("ieUscStatus", "HALF", "ie_usc_status"),
    ("iePpsn", "12345", "ie_ppsn"),
    ("ieContractedWeeklyHours", Decimal("0"), "ie_contracted_weekly_hours"),
    ("ieEmergencyWeek", 54, "ie_emergency_week"),
    ("ieSectorWageOrder", "OTHER", "ie_sector_wage_order"),
])
def test_profile_refuses_invalid_irish_values(db, organization, field, value, message):
    emp = _employee(db, organization)
    with pytest.raises(BadRequestException) as exc:
        service.create_employee_statutory_profile_version(db, emp.id, organization.id, EmployeeStatutoryProfileCreate(
            countryCode="IE", effectiveFrom=date(2026, 1, 1), **{field: value}), None)
    assert message in str(exc.value.detail)


# ── MyFutureFund status API ─────────────────────────────────────────────────

def test_a_new_myfuturefund_status_closes_the_previous_one(db, organization):
    emp = _employee(db, organization)
    first = service.record_ie_myfuturefund_status(db, organization.id, emp.id, IrelandMyFutureFundStatusCreate(
        status="ENROLLED", statusReason="NAERSA notification", effectiveFrom=date(2026, 1, 1)))
    service.record_ie_myfuturefund_status(db, organization.id, emp.id, IrelandMyFutureFundStatusCreate(
        status="SUSPENDED", statusReason="NAERSA suspension", effectiveFrom=date(2026, 7, 1)))

    db.refresh(first)
    assert first.effective_to == date(2026, 6, 30)
    assert [r.status for r in service.list_ie_myfuturefund_statuses(db, organization.id, emp.id)] == ["SUSPENDED", "ENROLLED"]
    assert service._load_ie_myfuturefund_status(db, emp.id, date(2026, 3, 1))["status"] == "ENROLLED"
    assert service._load_ie_myfuturefund_status(db, emp.id, date(2026, 8, 1))["status"] == "SUSPENDED"


@pytest.mark.parametrize("payload,country,message", [
    ({"status": "MAYBE"}, "IE", "status must be one of"),
    ({"status": "EXEMPT"}, "IE", "exemption reference"),
    ({"status": "ENROLLED"}, "UK", "Ireland employees only"),
])
def test_myfuturefund_status_refusals(db, organization, payload, country, message):
    emp = _employee(db, organization, country=country)
    with pytest.raises(BadRequestException) as exc:
        service.record_ie_myfuturefund_status(db, organization.id, emp.id, IrelandMyFutureFundStatusCreate(
            statusReason="NAERSA notification", effectiveFrom=date(2026, 1, 1), **payload))
    assert message in str(exc.value.detail)
    assert db.query(IrelandMyFutureFundStatus).count() == 0


def test_a_status_cannot_start_on_or_before_the_current_one(db, organization):
    emp = _employee(db, organization)
    service.record_ie_myfuturefund_status(db, organization.id, emp.id, IrelandMyFutureFundStatusCreate(
        status="ENROLLED", statusReason="NAERSA notification", effectiveFrom=date(2026, 3, 1)))
    with pytest.raises(BadRequestException):
        service.record_ie_myfuturefund_status(db, organization.id, emp.id, IrelandMyFutureFundStatusCreate(
            status="NOT_ENROLLED", statusReason="correction", effectiveFrom=date(2026, 3, 1)))


# ── form / import fields ────────────────────────────────────────────────────

def test_employee_form_accepts_the_two_new_irish_fields():
    specs = IEEmployeeValidation.FIELD_SPECS
    assert specs["emergency_week"]["pattern"].match("1") and specs["emergency_week"]["pattern"].match("53")
    assert not specs["emergency_week"]["pattern"].match("54") and not specs["emergency_week"]["pattern"].match("0")
    assert "ENROLLED" in specs["myfuturefund_status"]["choices"]


def test_frontend_irish_form_matches_the_backend_fields():
    import re
    from pathlib import Path

    js = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "modules" / "payroll" / "Payroll_Employees"
          / "countryFieldSpecs.js").read_text(encoding="utf-8")
    block = js.split("  IE: [", 1)[1].split("  ],", 1)[0]
    keys = set(re.findall(r'key: "([a-z_]+)"', block))
    assert {"prsi_class", "contracted_weekly_hours", "emergency_week", "myfuturefund_status"} <= keys
    assert keys - {"iban", "bic"} <= set(IEEmployeeValidation.FIELD_SPECS)
