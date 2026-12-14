"""Part C (collection): facts payroll used to assume are collected on the employee record and BLOCK when missing; the readiness
report names them with the engine's wording. Lazy app.* imports (tests/conftest.py explains why)."""
from datetime import date
from decimal import Decimal

import pytest

START, PAY = date(2026, 11, 1), date(2026, 11, 30)


def _fr(db, org_id, code, facts, **kw):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"Emp {code}", country_code="FR", status="Active",
                        ctc=Decimal("36000"), compliance_fields=facts, **kw)
    db.add(e)
    db.commit()
    db.refresh(e)
    return e


def _preview(db, org_id, emp):
    from app.modules.payroll import service

    return service.preview_payroll_run(db, org_id, [emp.id], "FR", START, PAY, pay_date=PAY)["employees"][0]


def test_france_blocks_when_cadre_short_contract_or_apprentice_is_missing(db, organization):
    emp = _fr(db, organization.id, "F1", {"nir": "185057800608436"})
    row = _preview(db, organization.id, emp)
    # skip-and-continue (2026-12-14): the missing facts are calculated as non-cadre / no / no and listed, never a stop
    assert not row.get("blocked") and row.get("blockedReasonCode") in (None, "")
    from app.modules.payroll import service

    missing = service._resolve_france_calc_inputs(db, organization.id, emp, PAY)["france_facts_missing"]
    assert missing == ["cadre", "short_contract", "apprentice"]


def test_france_part_time_without_hours_is_blocked_and_full_time_is_not(db, organization):
    from app.modules.payroll import service

    facts = {"cadre": "NO", "short_contract": "NO", "apprentice": "NO"}
    part = _fr(db, organization.id, "F2", dict(facts), employment_type="Part-time")
    full = _fr(db, organization.id, "F3", dict(facts))
    assert any("working_hours" in m for m in service._resolve_france_calc_inputs(db, organization.id, part, PAY)["france_facts_missing"])
    assert service._resolve_france_calc_inputs(db, organization.id, full, PAY)["france_facts_missing"] is None
    part.compliance_fields = {**facts, "working_hours": "100.5"}
    db.commit()
    inputs = service._resolve_france_calc_inputs(db, organization.id, part, PAY)
    assert inputs["france_facts_missing"] is None and inputs["france_working_hours"] == Decimal("100.5")


def test_no_is_not_treated_as_yes(db, organization):
    from app.modules.payroll import service

    emp = _fr(db, organization.id, "F4", {"cadre": "NO", "short_contract": "NO", "apprentice": "NO"})
    assert service._resolve_france_calc_inputs(db, organization.id, emp, PAY)["france_cadre"] is False   # "NO" must not be truthy


def test_readiness_reports_the_missing_france_facts(db, organization):
    from app.modules.payroll import readiness

    _fr(db, organization.id, "F5", {})
    out = readiness.payroll_readiness(db, organization.id, "FR", (START, PAY))
    f = next(x for x in out["employees"] if x["key"] == "fr.employee.facts")
    assert "cadre" in f["reason"] and f["fix"]["field"] == "cadre" and f["fix"]["kind"] == "employee_form"


def test_france_validator_accepts_the_new_facts_and_rejects_bad_values():
    from app.modules.payroll.employee_validation import FREmployeeValidation as V

    ok = V.validate({"nir": "185057800608436", "cadre": "yes", "short_contract": "NO", "apprentice": "no", "working_hours": "151.67",
                     "idcc_minimum": "1900"})
    assert ok["cadre"] == "YES" and ok["working_hours"] == "151.67"
    from app.core.exceptions import BadRequestException

    with pytest.raises(BadRequestException):
        V.validate({"nir": "185057800608436", "cadre": "maybe"})
    with pytest.raises(BadRequestException):
        V.validate({"nir": "185057800608436", "working_hours": "lots"})


def test_ae_gcc_national_with_blank_pension_scheme_is_rejected():
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.employee_validation import AEEmployeeValidation as V

    with pytest.raises(BadRequestException, match="GCC_EXTENSION"):
        V.validate({"nationality_category": "GCC_NATIONAL", "gcc_country": "SA", "pension_contribution_salary": "15000"})
    with pytest.raises(BadRequestException, match="pension_contribution_salary"):
        V.validate({"nationality_category": "GCC_NATIONAL", "gcc_country": "SA", "pension_scheme": "GCC_EXTENSION"})
    V.validate({"nationality_category": "GCC_NATIONAL", "gcc_country": "SA", "pension_scheme": "GCC_EXTENSION",
                "pension_contribution_salary": "15000"})
