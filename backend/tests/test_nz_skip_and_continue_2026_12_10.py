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
