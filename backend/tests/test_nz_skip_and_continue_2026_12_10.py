"""New Zealand skip-and-continue (owner decisions 2026-12-10, like SA / NL / IE).

* No tax profile in force: the employee is calculated on the tax facts recorded on the employee record, else as an
  ordinary resident on the main tax code M (IRD number PENDING). Kept in the snapshot (fallback=True), no warning.
* No employer profile: the calculation never reads it, so it neither blocks the calculation nor the approval; marking
  the run PAID (IRD remittances / payday filing) asks for it. Synthetic data only."""
from datetime import date
from decimal import Decimal as D

from app.modules.payroll import new_zealand_service as nzs
from app.modules.payroll.engine.countries import new_zealand as engine
from tests._nz_engine_helpers import ctx
from tests._nz_p6_fixtures import _request_codes, make_employee, signed  # noqa: F401


def test_no_tax_profile_falls_back_to_the_main_code_m(db, organization, signed):
    emp = make_employee(db, organization)
    inputs = nzs.resolve_nz_calc_inputs(db, organization.id, emp, date(2026, 5, 29))
    profile = inputs["nz_tax_profile"]
    assert (profile["tax_code"], profile["ird_number_state"], profile["residency_status"]) == ("M", "PENDING", "RESIDENT")
    assert profile["fallback"] is True and "main tax code M" in profile["fallback_reason"]
    assert inputs["nz_employer_profile"] is None


def test_a_tax_code_recorded_on_the_employee_record_wins(db, organization, signed):
    emp = make_employee(db, organization, code="NZ-2")
    emp.compliance_fields = {"nz_tax_code": "ME", "nz_tax_code_source": "IR330_DECLARATION", "nz_ird_number_state": "VALID"}
    db.commit()
    profile = nzs.resolve_nz_calc_inputs(db, organization.id, emp, date(2026, 5, 29))["nz_tax_profile"]
    assert (profile["tax_code"], profile["ird_number_state"]) == ("ME", "VALID")
    assert "from the employee record" in profile["fallback_reason"]


def test_the_engine_calculates_paye_on_the_fallback_without_an_employer_profile():
    fallback = nzs.nz_fallback_tax_profile(type("E", (), {"id": 1, "compliance_fields": {}})(), date(2026, 4, 8))
    result = engine.calculate(ctx(nz_tax_profile=fallback, nz_employer_profile=None))["nz_result"]
    assert result["taxCode"] == "M"
    with_profile = engine.calculate(ctx())["nz_result"]                 # the helper's recorded M profile
    assert result["obligations"] == with_profile["obligations"]            # same PAYE / ACC as a recorded M code


def test_a_generated_run_calculates_like_the_preview_without_a_tax_profile(db, organization, signed, monkeypatch):
    """Bug 15 (2026-12-16): run generation loaded the NZ inputs but never passed them to the engine, so every generated NZ
    payslip failed NZ_TAX_PROFILE_MISSING while the preview calculated (PAYE 1,203.79 / net 4,629.54 on 70,000 a year).
    Drives the same path as "Approve & Continue" (preview, then create_payroll_run). Synthetic data only."""
    from decimal import Decimal

    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollEmployee, PayslipItem
    from app.modules.payroll.schemas import PayrollRunCreate

    raw = db.connection().connection.dbapi_connection
    if hasattr(raw, "create_function"):                       # SQLite: the business-code generator's Postgres advisory lock
        raw.create_function("pg_advisory_xact_lock", 1, lambda key: 1)
    rate_map, slabs = signed
    monkeypatch.setattr(service, "_resolve_effective_rate_inputs", lambda *a, **k: (rate_map, slabs, None, None))
    monkeypatch.setattr(service, "_assert_jurisdiction_ready", lambda *a, **k: None)
    monkeypatch.setattr(service, "enforce_attendance_readiness", lambda *a, **k: None)
    organization.country = "NZ"
    emp = PayrollEmployee(organization_id=organization.id, employee_code="NZ-RUN", name="Synthetic NZ", country_code="NZ",
                          ctc=Decimal("70000"), status="Active", compliance_fields={}, pay_frequency="Monthly",
                          date_of_birth=date(1990, 1, 1))
    db.add(emp)
    db.commit()
    start, end, pay = date(2026, 9, 1), date(2026, 9, 30), date(2026, 10, 1)

    row = service.preview_payroll_run(db, organization.id, [emp.id], "NZ", period_start=start, period_end=end,
                                      pay_date=pay)["employees"][0]
    assert not row.get("blocked") and row["monthlyTax"] > 0
    run = service.create_payroll_run(db, None, PayrollRunCreate(periodStart=start, periodEnd=end, payDate=pay,
                                     periodLabel="Sep 1-30, 2026", employeeIds=[emp.id]), organization.id)
    item = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id).one()
    assert not str(item.status).upper().endswith("FAILED"), item.notes
    assert float(item.tds) == row["monthlyTax"] and float(item.net_pay) == row["monthlyNet"]
    assert item.nz_calculation_snapshot["frozenContext"]["records"]["nz_tax_profile"]["fallback"] is True
