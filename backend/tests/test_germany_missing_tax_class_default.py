"""Germany: an employee whose statutory profile records NO tax class is taxed on Class I (skip-and-continue 2026-12-14; it replaced the
2026-12-10 Class VI rule), and the run row says so. An employee with a class on file is unaffected. Same end-to-end pipeline as test_germany_functional_payroll_final."""
from datetime import date
from decimal import Decimal

from tests.test_germany_functional_payroll_final import (  # noqa: F401
    _make_employee, _make_full_profile, _publish_all_registries, _run_payroll, _stub_business_code_generation,
)


def _net(db, org, monkeypatch, code, tax_class):
    from app.modules.payroll.models import PayrollAttendanceRecord

    emp = _make_employee(db, org.id, code=code, gross=4500)
    _make_full_profile(db, emp, org.id, de_tax_class=tax_class)
    db.add(PayrollAttendanceRecord(organization_id=org.id, employee_id=emp.id, date=date(2026, 1, 15), status="present", check_in="09:00", check_out="18:00"))
    db.commit()
    return _run_payroll(db, emp, org.id, date(2026, 1, 1), date(2026, 1, 31), date(2026, 2, 1))[1]


def test_missing_tax_class_is_taxed_on_class_i_and_the_row_says_so(db, organization, monkeypatch):
    _stub_business_code_generation(monkeypatch)         # once per test: its counter restarts on every call
    _publish_all_registries(db)
    missing = _net(db, organization, monkeypatch, "DE-NOCLASS", None)
    class_i = _net(db, organization, monkeypatch, "DE-CLASS-I", "I")
    class_vi = _net(db, organization, monkeypatch, "DE-CLASS-VI", "VI")
    snap = missing.germany_calculation_snapshot or {}
    assert snap.get("taxClassUsed") == "I"                                               # Class I until the real class is recorded
    assert missing.net_pay == class_i.net_pay and missing.net_pay > class_vi.net_pay      # same net as Class I, more than Class VI
    warnings = (missing.calculation_warnings or {}).get("warnings") or []
    assert len(warnings) == 1 and "Class I" in warnings[0] and "record the tax class" in warnings[0]


def test_an_employee_with_a_tax_class_on_file_is_unaffected_and_carries_no_default_warning(db, organization, monkeypatch):
    _stub_business_code_generation(monkeypatch)
    _publish_all_registries(db)
    for cls in ("I", "III", "V", "VI"):
        item = _net(db, organization, monkeypatch, f"DE-ON-FILE-{cls}", cls)
        assert (item.germany_calculation_snapshot or {}).get("taxClassUsed") == cls
        assert not (item.calculation_warnings or {}).get("warnings")
