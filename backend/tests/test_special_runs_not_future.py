"""Special / lifecycle runs (MX Aguinaldo, PTU, Finiquito; NZ special) are refused for a period that hasn't started, and
"today" follows the organization's timezone when it has one. Lazy app.* imports (conftest)."""
import inspect
from datetime import date, datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.attendance_gate


def _ceiling():
    return (datetime.now(timezone.utc) + timedelta(hours=14)).date()


def test_has_started_guard_refuses_future_start_only(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.service import enforce_run_period_has_started

    enforce_run_period_has_started(db, organization.id, date.today() - timedelta(days=400))
    enforce_run_period_has_started(db, organization.id, date.today())
    with pytest.raises(BadRequestException) as err:
        enforce_run_period_has_started(db, organization.id, _ceiling() + timedelta(days=1))
    assert "hasn't started" in str(err.value.detail)


def test_guard_ignores_the_policy_switch(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.policy.service import get_active_policy
    from app.modules.payroll.service import enforce_run_period_has_started

    p = get_active_policy(db, organization.id)
    p.allow_payroll_before_period_end = True
    db.commit()
    with pytest.raises(BadRequestException):
        enforce_run_period_has_started(db, organization.id, _ceiling() + timedelta(days=2))


@pytest.mark.parametrize("modname,func,call", [
    ("mexico_benefits_service", "create_aguinaldo_run", "_started(db, org_id, date(year, 1, 1))"),
    ("mexico_ptu_service", None, "_started(db, org_id, date(row.fiscal_year, 1, 1))"),
    ("mexico_termination_service", None, "_started(db, org_id, row.termination_date)"),
    ("nz_lifecycle", "create_special_run", "_started(db, organization_id, start)"),
])
def test_every_special_run_creator_calls_the_guard_before_building_the_run(modname, func, call):
    import importlib

    src = inspect.getsource(importlib.import_module(f"app.modules.payroll.{modname}"))
    assert src.count(call) == 1, f"{modname}: guard missing"
    guard_at = src.index(call)
    assert "PayrollRun(" in src[guard_at:guard_at + 1500], f"{modname}: guard is not right before the run is built"


def _freeze(monkeypatch, y, mo, d, h, mi=0):
    from app.modules.payroll import service

    monkeypatch.setattr(service, "_utc_now", lambda: datetime(y, mo, d, h, mi, tzinfo=timezone.utc))


def _emp(db, org, country):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org.id, employee_code="T1", name="Emp T1", country_code=country, compliance_fields={}, status="Active")
    db.add(e)
    db.commit()
    db.refresh(e)
    return e


def _save(db, org, emp, d):
    from app.modules.payroll.schemas import BulkAttendanceRequest
    from app.modules.payroll.service import bulk_save_attendance

    return bulk_save_attendance(db, BulkAttendanceRequest(records=[{"employeeId": emp.id, "date": d.isoformat(), "status": "present", "hours": "8"}]), org.id, actor_id=1)


def test_chosen_timezone_wins_and_utc_default_counts_as_unset():
    from app.modules.payroll.org_timezone import chosen_timezone, country_timezone

    assert chosen_timezone("Asia/Tokyo") == "Asia/Tokyo"
    assert chosen_timezone("UTC") is None and chosen_timezone("utc") is None and chosen_timezone(None) is None
    assert chosen_timezone("Not/AZone") is None
    assert country_timezone("IN") == "Asia/Kolkata" and country_timezone("FR") == "Europe/Paris"
    assert country_timezone("AE") == "Asia/Dubai" and country_timezone("JP") == "Asia/Tokyo"
    assert country_timezone("HK") == "Asia/Hong_Kong" and country_timezone("ZA") == "Africa/Johannesburg"
    assert country_timezone("US") is None and country_timezone("AU", None) is None            # multi-zone, state unknown -> ceiling
    assert country_timezone("US", "California") == "America/Los_Angeles"
    assert country_timezone("AU", "Western Australia") == "Australia/Perth"
    assert country_timezone("ZZ") is None


def test_in_org_at_0030_ist_can_save_todays_attendance(db, organization, monkeypatch):
    organization.timezone = "UTC"                         # the default, not a choice
    organization.country = "India"
    db.commit()
    _freeze(monkeypatch, 2030, 6, 10, 19, 0)              # 2030-06-11 00:30 IST
    from app.modules.payroll.service import _org_today

    assert _org_today(db, organization.id) == date(2030, 6, 11)
    emp = _emp(db, organization, "IN")
    assert _save(db, organization, emp, date(2030, 6, 11))["saved"] == 1


def test_fr_and_in_orgs_still_refuse_a_future_date_the_ceiling_would_allow(db, organization, monkeypatch):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.service import _org_today

    _freeze(monkeypatch, 2030, 6, 10, 10, 0)              # UTC+14 ceiling is already 2030-06-11; Paris is 12:00 on the 10th
    organization.timezone = "UTC"
    organization.country = "France"
    db.commit()
    assert _org_today(db, organization.id) == date(2030, 6, 10)
    emp = _emp(db, organization, "FR")
    with pytest.raises(BadRequestException) as err:
        _save(db, organization, emp, date(2030, 6, 11))
    assert "future dates" in str(err.value.detail)
    assert _save(db, organization, emp, date(2030, 6, 10))["saved"] == 1
    organization.country = "India"
    db.commit()
    assert _org_today(db, organization.id) == date(2030, 6, 10)       # 15:30 IST


def test_unset_everything_falls_back_to_the_ceiling(db, organization, monkeypatch):
    from app.modules.payroll.service import _org_today

    _freeze(monkeypatch, 2030, 6, 10, 10, 0)
    organization.timezone = None
    organization.country = None
    db.commit()
    assert _org_today(db, organization.id) == date(2030, 6, 11)
    organization.country = "United States"                # multi-zone, no state -> ceiling
    db.commit()
    assert _org_today(db, organization.id) == date(2030, 6, 11)
    organization.state = "California"                     # state known -> Los Angeles (03:00 on the 10th)
    db.commit()
    assert _org_today(db, organization.id) == date(2030, 6, 10)
    organization.timezone = "Asia/Tokyo"                  # an explicit choice always wins (19:00 on the 10th)
    db.commit()
    assert _org_today(db, organization.id) == date(2030, 6, 10)
