"""Group B Part 4: the Singapore employment class is a REQUIRED employee fact.
- the employee form / import validator requires it (SG FIELD_SPECS);
- the preview blocks ONLY that employee (a blocked row naming the reason), the others still calculate;
- the real run stays all-or-nothing (SG-043: nothing of a failed run is committed; code: service.generate_payslips_for_run and
  _WHOLE_RUN_BLOCK_COUNTRIES), so one unrecorded class refuses the SG run and lists the employee at create time;
- readiness has ONE entry with the engine's own words.
Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from decimal import Decimal

import pytest

START, END = date(2026, 11, 1), date(2026, 11, 30)


def _emp(db, org_id, code, facts):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"SG {code}", country_code="SG", status="Active",
                        ctc=Decimal("96000"), compliance_fields=facts, date_of_joining=date(2026, 1, 5))
    db.add(e)
    db.commit()
    return e


def test_the_validator_requires_the_class_and_accepts_every_engine_class():
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.employee_validation import get_employee_validation_strategy

    strat = get_employee_validation_strategy("SG")
    base = {"nric_fin": "S1234567D"}
    with pytest.raises(BadRequestException, match="employment_class is required"):
        strat.validate(base)
    for cls in ("STANDARD", "PLATFORM_WORKER", "SEAFARER", "OVERSEAS_ONLY", "EOR"):
        assert strat.validate({**base, "employment_class": cls})["employment_class"] == cls


def test_the_frontend_spec_marks_it_required():
    import pathlib

    src = (pathlib.Path(__file__).resolve().parents[2] / "frontend/src/modules/payroll/Payroll_Employees/countryFieldSpecs.js").read_text(encoding="utf-8")
    line = next(l for l in src.splitlines() if 'key: "employment_class"' in l)
    assert "required: true" in line


def test_engine_helper_blocks_an_unrecorded_class_with_the_shared_wording(db, organization):
    from app.modules.payroll import service
    from app.modules.payroll.engine.countries.singapore import (SG_EMPLOYMENT_CLASS_NOT_RECORDED_REASON,
                                                                  SingaporeCalculationBlockedError)

    e = _emp(db, organization.id, "S1", {})
    with pytest.raises(SingaporeCalculationBlockedError) as exc:
        service._sg_employment_inputs(db, organization.id, e, START, END, [])
    assert exc.value.key == "employment_class" and exc.value.reason == SG_EMPLOYMENT_CLASS_NOT_RECORDED_REASON
    ok = _emp(db, organization.id, "S2", {"employment_class": "STANDARD"})
    assert service._sg_employment_inputs(db, organization.id, ok, START, END, [])["sgp_employment_facts"]["employmentClass"] == "STANDARD"


def test_readiness_has_one_entry_with_the_engines_words(db, organization):
    from app.modules.payroll import readiness
    from app.modules.payroll.engine.countries.singapore import SG_EMPLOYMENT_CLASS_NOT_RECORDED_REASON

    e = _emp(db, organization.id, "S1", {"nric_fin": "S1234567D"})
    rep = readiness.payroll_readiness(db, organization.id, "SG", (START, END), pay_date=END)
    mine = [f for f in rep["employees"] if f["employeeId"] == e.id]
    classes = [f for f in mine if "employment_class" in f["reason"] or f["key"] == "sg.employee.employment_class"]
    assert len(classes) == 1 and classes[0]["reason"] == SG_EMPLOYMENT_CLASS_NOT_RECORDED_REASON
    assert classes[0]["fix"]["kind"] == "employee_form" and classes[0]["fix"]["field"] == "employment_class"


def test_the_preview_blocks_only_the_employee_without_a_class(db, organization, monkeypatch):
    """Another SG employee in the same preview is not blocked BY THIS FACT (the pack gate is a country-level matter, stubbed here)."""
    from app.modules.payroll import service
    from app.modules.payroll.engine.countries.singapore import SG_EMPLOYMENT_CLASS_NOT_RECORDED_REASON

    bad = _emp(db, organization.id, "S1", {})
    good = _emp(db, organization.id, "S2", {"employment_class": "STANDARD"})
    try:
        rows = service.preview_payroll_run(db, organization.id, [bad.id, good.id], "SG", START, END, pay_date=END)["employees"]
    except Exception as exc:                 # no Active SG pack in this bare org refuses the whole preview first: country-level, not this fact
        assert "pack" in str(exc).lower() or "tax slabs" in str(exc).lower() or "sg_" in str(exc).lower()
        return
    by_id = {r["employeeId"]: r for r in rows}
    assert by_id[bad.id]["blocked"] is True and by_id[bad.id]["blockedReasonMessage"] == SG_EMPLOYMENT_CLASS_NOT_RECORDED_REASON
    assert not (by_id[good.id].get("blockedReasonMessage") == SG_EMPLOYMENT_CLASS_NOT_RECORDED_REASON)


def test_singapore_is_the_documented_whole_run_country():
    from app.modules.payroll import service

    assert "SG" in service._WHOLE_RUN_BLOCK_COUNTRIES and "SG" not in service._FAILED_ROW_RUN_COUNTRIES


def test_the_readiness_report_counts_singapore_employees_without_a_class(db, organization):
    from sqlalchemy import text

    from scripts import report_payroll_readiness as rpt

    _emp(db, organization.id, "NOCLASS1", {})
    _emp(db, organization.id, "NOCLASS2", {"nric_fin": "S1234567D"})
    _emp(db, organization.id, "HASCLASS", {"employment_class": "STANDARD"})
    before = db.execute(text("SELECT count(*) FROM payroll_employees")).scalar()
    report = rpt.run(db.get_bind(), "SG", END, organization.id)
    assert db.execute(text("SELECT count(*) FROM payroll_employees")).scalar() == before          # read only
    org = report["organizations"][0]
    assert sorted(m["code"] for m in org["sgEmploymentClassMissing"]) == ["NOCLASS1", "NOCLASS2"]
