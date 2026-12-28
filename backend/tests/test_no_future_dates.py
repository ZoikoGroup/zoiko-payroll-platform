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
    _rule(db, organization, t - timedelta(days=32), t - timedelta(days=2))           # ended: allowed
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


# ── The period must be over in the organization's own timezone ───────────

def _clock(monkeypatch, *utc):
    monkeypatch.setattr("app.modules.payroll.pay_period_rules._utc_now", lambda: datetime(*utc, tzinfo=timezone.utc))


def _allowed(db, org, start, end):
    from app.core.exceptions import BadRequestException

    try:
        _rule(db, org, start, end)
    except BadRequestException:
        return False
    return True


NOV, DEC = (date(2026, 11, 1), date(2026, 11, 30)), (date(2026, 12, 1), date(2026, 12, 31))


def test_current_month_is_refused_and_the_last_completed_month_allowed(db, organization, monkeypatch):
    _clock(monkeypatch, 2026, 12, 15, 12)
    assert _allowed(db, organization, *NOV)
    assert not _allowed(db, organization, *DEC)
    _clock(monkeypatch, 2026, 12, 31, 12)                                            # the last day itself is still refused
    assert not _allowed(db, organization, *DEC)
    _clock(monkeypatch, 2027, 1, 1, 0)                                               # the day after: allowed
    assert _allowed(db, organization, *DEC)


@pytest.mark.parametrize("zone,allowed", [("Asia/Tokyo", True), (None, False), ("America/Los_Angeles", False), ("Not/AZone", False)])
def test_today_is_the_organizations_own_day(db, organization, monkeypatch, zone, allowed):
    organization.timezone = zone
    db.commit()
    _clock(monkeypatch, 2026, 12, 31, 20)                                            # already 1 January in Tokyo
    assert _allowed(db, organization, *DEC) is allowed


def _http(db, org):
    from tests._mx_employer_helpers import http, principal

    return http(db, principal(org.id, None))


def _body(emp, start, end):
    return {"employeeIds": [emp.id], "country": "FR", "periodStart": start, "periodEnd": end, "payDate": "2026-12-31"}


@pytest.mark.parametrize("start,end,message", [
    ("2026-12-01", "2026-11-30", "cannot be before the start date"),
    ("2026-12-02", "2026-12-01", "cannot be before the start date"),
    ("2026-10-01", "2026-11-30", "not one calendar month"),
    ("2026-12-01", "2026-12-31", "has not ended yet"),
    ("2027-01-01", "2027-01-31", "hasn't started"),
    (None, None, "pay period"),
])
def test_api_refuses_a_bad_period_and_saves_nothing(db, organization, monkeypatch, start, end, message):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun, PayslipItem

    _clock(monkeypatch, 2026, 12, 15, 12)
    monkeypatch.setattr(service, "enforce_attendance_readiness", lambda *a, **k: None)
    emp = _emp(db, organization)
    with _http(db, organization) as client:
        preview = client.post("/api/payroll/runs/preview", json=_body(emp, start, end))
        created = client.post("/api/payroll/runs", json=_body(emp, start, end)) if start else None
    assert preview.status_code == 400 and message in preview.text, preview.text
    if created is not None:
        assert created.status_code == 400 and message in created.text, created.text
    assert db.query(PayrollRun).count() == 0 and db.query(PayslipItem).count() == 0


def _draft(db, org, start, end, **fields):
    from app.modules.payroll.models import PayrollRun

    run = PayrollRun(organization_id=org.id, period_label="R", period_start=start, period_end=end, pay_date=end, status="Draft", **fields)
    db.add(run)
    db.commit()
    return run


def test_an_unfinished_or_reversed_run_cannot_be_generated_or_approved(db, organization, monkeypatch):
    _clock(monkeypatch, 2026, 12, 15, 12)
    open_run, reversed_run = _draft(db, organization, *DEC), _draft(db, organization, date(2026, 11, 30), date(2026, 11, 1))
    with _http(db, organization) as client:
        for run, message in ((open_run, "has not ended yet"), (reversed_run, "cannot be before the start date")):
            for call in (client.put(f"/api/payroll/runs/{run.id}/approve"), client.post(f"/api/payroll/runs/{run.id}/generate-payslips", json={})):
                assert call.status_code == 400 and message in call.text, call.text
            db.refresh(run)
            assert run.status == "Draft"
        moved = client.put(f"/api/payroll/runs/{_draft(db, organization, *NOV).id}", json={"period_end": "2026-10-31"})
    assert moved.status_code == 400 and "cannot be before the start date" in moved.text, moved.text


def test_off_cycle_runs_are_not_held_until_the_period_ends(db, organization, monkeypatch):
    from app.modules.payroll.service import enforce_existing_run_period

    _clock(monkeypatch, 2026, 12, 15, 12)
    enforce_existing_run_period(db, _draft(db, organization, *DEC, mx_run_type="AGUINALDO"), organization.id)


def test_attendance_check_refuses_a_reversed_period(db, organization):
    """It used to answer "complete for 0 of 0 employee(s)"."""
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.service import check_attendance_readiness

    with pytest.raises(BadRequestException, match="cannot be before the start date"):
        check_attendance_readiness(db, organization.id, date(2026, 12, 2), date(2026, 12, 1))


# ── Bug 17 (2026-12-28): the pay date must be in [period start, period end + 31 days] ──

@pytest.mark.parametrize("pay_date,message", [
    (date(2026, 6, 1), "is before the pay period"),           # a September run paid on 1 June (QA payslip-1931)
    (date(2026, 11, 1), "more than 31 days after"),
])
def test_a_pay_date_outside_the_period_is_refused(pay_date, message):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.service import enforce_pay_date_in_period

    with pytest.raises(BadRequestException) as err:
        enforce_pay_date_in_period(date(2026, 9, 1), date(2026, 9, 30), pay_date)
    assert message in str(err.value.detail) and "01-09-2026 to 31-10-2026" in str(err.value.detail)


def test_a_pay_date_inside_the_window_and_off_cycle_runs_are_allowed():
    from app.modules.payroll.service import enforce_pay_date_in_period

    for ok in (date(2026, 9, 1), date(2026, 9, 30), date(2026, 10, 31)):
        enforce_pay_date_in_period(date(2026, 9, 1), date(2026, 9, 30), ok)
    enforce_pay_date_in_period(date(2026, 9, 1), date(2026, 9, 30), date(2026, 6, 1), off_cycle=True)
    enforce_pay_date_in_period(date(2026, 9, 1), date(2026, 9, 30), None)


def test_api_refuses_a_bad_pay_date_on_preview_create_edit_and_generate(db, organization, monkeypatch):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun

    _clock(monkeypatch, 2026, 12, 15, 12)
    monkeypatch.setattr(service, "enforce_attendance_readiness", lambda *a, **k: None)
    emp = _emp(db, organization)
    body = {**_body(emp, "2026-11-01", "2026-11-30"), "payDate": "2026-06-01"}
    with _http(db, organization) as client:
        preview = client.post("/api/payroll/runs/preview", json=body)
        created = client.post("/api/payroll/runs", json=body)
        assert db.query(PayrollRun).count() == 0
        run = _draft(db, organization, *NOV)
        edited = client.put(f"/api/payroll/runs/{run.id}", json={"pay_date": "2026-06-01"})
        run.pay_date = date(2026, 6, 1)                        # a run saved before the rule existed
        db.commit()
        generated = client.post(f"/api/payroll/runs/{run.id}/generate-payslips", json={})
    for response in (preview, created, edited, generated):
        assert response.status_code == 400 and "before the pay period" in response.text, response.text
