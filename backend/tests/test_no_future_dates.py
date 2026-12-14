"""No future attendance, no future payroll. Lazy app.* imports (conftest)."""
from datetime import date, datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.attendance_gate


def _today():
    return (datetime.now(timezone.utc) + timedelta(hours=14)).date()


def _emp(db, org):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org.id, employee_code="F1", name="Emp F1", country_code="FR", compliance_fields={}, status="Active")
    db.add(e)
    db.commit()
    db.refresh(e)
    return e


def _att(db, org, emp, d):
    from app.modules.payroll.schemas import BulkAttendanceRequest
    from app.modules.payroll.service import bulk_save_attendance

    return bulk_save_attendance(db, BulkAttendanceRequest(records=[{"employeeId": emp.id, "date": d.isoformat(), "status": "present", "hours": "8"}]), org.id, actor_id=1)


def test_future_attendance_is_refused_and_past_and_today_allowed(db, organization):
    from app.core.exceptions import BadRequestException

    emp = _emp(db, organization)
    with pytest.raises(BadRequestException) as err:
        _att(db, organization, emp, _today() + timedelta(days=1))
    assert "future dates" in str(err.value.detail)
    assert _att(db, organization, emp, _today() - timedelta(days=5))["saved"] == 1
    assert _att(db, organization, emp, date.today())["saved"] == 1


def _rule(db, org, start, end):
    from app.modules.payroll.service import enforce_run_period_not_future

    enforce_run_period_not_future(db, org.id, start, end)


def _switch(db, org, on):
    from app.modules.payroll.policy.service import get_active_policy

    p = get_active_policy(db, org.id)
    p.allow_payroll_before_period_end = on
    db.commit()


def test_run_rule_switch_off(db, organization):
    from app.core.exceptions import BadRequestException

    t = _today()
    _rule(db, organization, t - timedelta(days=60), t - timedelta(days=30))          # past period: allowed
    _rule(db, organization, t - timedelta(days=30), t)                               # ends today: allowed
    with pytest.raises(BadRequestException) as cur:                                  # current period (ends tomorrow): refused
        _rule(db, organization, t - timedelta(days=10), t + timedelta(days=1))
    assert "Allow payroll before the period ends" in str(cur.value.detail)
    with pytest.raises(BadRequestException) as fut:                                  # future period: refused
        _rule(db, organization, t + timedelta(days=1), t + timedelta(days=30))
    assert "hasn't started" in str(fut.value.detail)


def test_run_rule_switch_on_allows_current_never_future(db, organization):
    from app.core.exceptions import BadRequestException

    _switch(db, organization, True)
    t = _today()
    _rule(db, organization, t - timedelta(days=10), t + timedelta(days=20))          # current period: allowed
    with pytest.raises(BadRequestException):
        _rule(db, organization, t + timedelta(days=1), t + timedelta(days=30))       # future still refused
    _rule(db, organization, t - timedelta(days=60), t - timedelta(days=30))          # past still fine
