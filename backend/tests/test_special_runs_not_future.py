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


def test_today_follows_org_timezone_and_falls_back(db, organization):
    from zoneinfo import ZoneInfo
    from app.modules.payroll.service import _latest_local_today, _org_today

    organization.timezone = "Pacific/Kiritimati"             # UTC+14: the earliest "today"
    db.commit()
    assert _org_today(db, organization.id) == datetime.now(ZoneInfo("Pacific/Kiritimati")).date()
    organization.timezone = "Pacific/Pago_Pago"              # UTC-11: the latest "today"
    db.commit()
    assert _org_today(db, organization.id) == datetime.now(ZoneInfo("Pacific/Pago_Pago")).date()
    organization.timezone = "Not/AZone"                      # invalid -> UTC+14 ceiling
    db.commit()
    assert _org_today(db, organization.id) == _latest_local_today()
    organization.timezone = None
    db.commit()
    assert _org_today(db, organization.id) == _latest_local_today()
