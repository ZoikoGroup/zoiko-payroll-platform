"""Real payroll run, every country: one blocked employee blocks only themselves; nobody is dropped silently.
- a SELECTED employee who cannot be calculated refuses the run and is listed with the reason;
- unticked / inactive / late-joining employees are recorded on the run (payroll_runs.excluded_employees);
- the batch generator makes a FAILED row for a blocked employee of ANY country and carries on with the rest (like France).
Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from decimal import Decimal

import pytest

START, END, PAY = date(2026, 11, 1), date(2026, 11, 30), date(2026, 11, 30)


def _emp(db, org_id, code, country, **kw):
    from app.modules.payroll.models import PayrollEmployee

    kw.setdefault("status", "Active")
    e = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"Emp {code}", country_code=country, ctc=Decimal("600000"),
                        compliance_fields={}, **kw)
    db.add(e)
    db.commit()
    return e


def _create(**kw):
    from app.modules.payroll.schemas import PayrollRunCreate

    base = dict(periodStart=START, periodEnd=END, payDate=PAY, periodLabel="Nov 2026")
    base.update(kw)
    return PayrollRunCreate(**base)


@pytest.fixture(autouse=True)
def _no_attendance_gate(db, organization):
    from app.modules.payroll import service

    raw = db.connection().connection.dbapi_connection
    if hasattr(raw, "create_function"):                       # SQLite: the business-code generator's Postgres advisory lock
        raw.create_function("pg_advisory_xact_lock", 1, lambda key: 1)
    orig = service.enforce_attendance_readiness
    service.enforce_attendance_readiness = lambda *a, **k: None
    yield
    service.enforce_attendance_readiness = orig


def test_selected_blocked_employee_refuses_the_run_and_is_listed(db, organization):
    from fastapi import HTTPException

    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun

    ok = _emp(db, organization.id, "OK1", "IN")
    blocked = _emp(db, organization.id, "AE1", "AE")                       # bare org: no Active AE pack, no facts
    with pytest.raises(HTTPException) as exc:
        service.create_payroll_run(db, None, _create(employeeIds=[ok.id, blocked.id]), organization.id)
    assert exc.value.status_code == 400
    assert blocked.name in exc.value.detail and "untick" in exc.value.detail.lower()
    assert db.query(PayrollRun).count() == 0                                  # no orphan Draft run


def test_unticking_the_blocked_employee_creates_the_run_and_records_the_exclusion(db, organization):
    from app.modules.payroll import service

    ok = _emp(db, organization.id, "OK1", "IN")
    blocked = _emp(db, organization.id, "AE1", "AE")
    late = _emp(db, organization.id, "LATE", "IN", date_of_joining=date(2026, 12, 15))      # after the period: left out
    gone = _emp(db, organization.id, "GONE", "IN", status="Inactive")
    run = service.create_payroll_run(db, None, _create(employeeIds=[ok.id, late.id, gone.id]), organization.id)
    by_id = {x["employeeId"]: x for x in run.excluded_employees}
    assert by_id[blocked.id]["kind"] == "UNTICKED"
    assert by_id[late.id]["kind"] == "JOINS_AFTER_PERIOD_END" and "2026-12-15" in by_id[late.id]["reason"]
    assert by_id[gone.id]["kind"] == "INACTIVE"
    assert ok.id not in by_id


def test_generator_makes_a_failed_row_for_a_blocked_employee_of_any_country_and_carries_on(db, organization):
    """Bypass the create-time gate (the data can change between the preview and the calculation): the batch itself must not abort."""
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun, PayslipItem

    ok = _emp(db, organization.id, "OK1", "IN")
    blocked = _emp(db, organization.id, "AE1", "AE")
    run = PayrollRun(organization_id=organization.id, period_label="Nov 2026", period_start=START, period_end=END, pay_date=PAY,
                     status="Draft")
    db.add(run)
    db.commit()
    service.generate_payslips_for_run(db, run, organization.id, employee_ids=[ok.id, blocked.id])
    items = {i.employee_id: i for i in db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id)}
    assert str(items[blocked.id].status).upper().endswith("FAILED") and items[blocked.id].notes
    assert not str(items[ok.id].status).upper().endswith("FAILED")


@pytest.mark.parametrize("country", ["DE", "MX"])
def test_germany_mexico_refuse_a_run_with_a_blocked_employee_like_every_other_country(db, organization, country):
    """DE and MX used to create the run WITH a FAILED row for the blocked employee. They now refuse with a 400 listing the
    employee, exactly like France and the rest, and no run is created."""
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun

    assert not service._FAILED_ROW_RUN_COUNTRIES
    emp = _emp(db, organization.id, f"{country}1", country)
    if country == "DE":
        # A missing German profile no longer blocks (standard default profile); an unknown classification still does.
        from app.modules.payroll.schemas import EmployeeStatutoryProfileCreate

        profile = service.create_employee_statutory_profile_version(
            db, emp.id, organization.id,
            EmployeeStatutoryProfileCreate(effective_from=date(2026, 1, 1), de_tax_class="I", de_child_count=0, de_childless=True,
                                           de_health_insurance_status="PUBLIC", de_employment_classification="REGULAR"),
            actor_id=None,
        )
        profile.de_employment_classification = "FOO"
        db.commit()
    with pytest.raises(Exception) as exc:
        service.create_payroll_run(db, None, _create(employeeIds=[emp.id]), organization.id)
    assert getattr(exc.value, "status_code", None) == 400
    assert f"{country}1" in str(exc.value) or emp.name in str(exc.value)
    assert db.query(PayrollRun).filter(PayrollRun.organization_id == organization.id).count() == 0
