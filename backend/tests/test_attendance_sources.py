"""Policy -> Integrations -> Attendance: Manual Attendance and CSV Import are enforced by the API. Zoiko Time / Biometric never enable anything.
Lazy app.* imports (conftest)."""
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.attendance_gate

DAY = date.today() - timedelta(days=3)


def _emp(db, org):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org.id, employee_code="S1", name="Emp S1", country_code="FR", compliance_fields={}, status="Active")
    db.add(e)
    db.commit()
    db.refresh(e)
    return e


def _set(db, org, key, enabled):
    from app.modules.payroll.policy.models import PolicyIntegration
    from app.modules.payroll.policy.service import get_active_policy

    p = get_active_policy(db, org.id)
    row = db.query(PolicyIntegration).filter_by(policy_id=p.id, category="attendance", provider_key=key).one()
    row.enabled = enabled
    db.commit()


def _save(db, org, emp, **kw):
    from app.modules.payroll.schemas import BulkAttendanceRequest
    from app.modules.payroll.service import bulk_save_attendance

    return bulk_save_attendance(db, BulkAttendanceRequest(records=[{"employeeId": emp.id, "date": DAY.isoformat(), "status": "present", "hours": "8"}], **kw),
                                org.id, actor_id=1)


def test_default_on_changes_nothing(db, organization):
    emp = _emp(db, organization)
    assert _save(db, organization, emp)["saved"] == 1
    assert _save(db, organization, emp, source="csv_import")["saved"] == 1


def test_manual_off_refuses_manual_writes_with_a_clear_message(db, organization):
    from app.core.exceptions import ForbiddenException

    emp = _emp(db, organization)
    _set(db, organization, "manual_attendance", False)
    with pytest.raises(ForbiddenException) as err:
        _save(db, organization, emp)
    assert "Manual attendance is disabled in Payroll Policy → Integrations" in str(err.value.detail)
    assert _save(db, organization, emp, source="csv_import")["saved"] == 1  # CSV switch is independent


def test_csv_off_refuses_uploads_but_manual_still_works(db, organization):
    from app.core.exceptions import ForbiddenException

    emp = _emp(db, organization)
    _set(db, organization, "csv_import", False)
    with pytest.raises(ForbiddenException) as err:
        _save(db, organization, emp, source="csv_import")
    assert "CSV import" in str(err.value.detail) and "Payroll Policy → Integrations" in str(err.value.detail)
    assert _save(db, organization, emp)["saved"] == 1


def test_zoiko_time_and_biometric_never_enable_anything(db, organization):
    from app.core.exceptions import ForbiddenException

    emp = _emp(db, organization)
    _set(db, organization, "manual_attendance", False)
    _set(db, organization, "csv_import", False)
    _set(db, organization, "zoiko_time", True)
    _set(db, organization, "biometric", True)
    for src in ("manual", "csv_import"):
        with pytest.raises(ForbiddenException):
            _save(db, organization, emp, source=src)


def test_unknown_source_is_rejected_by_the_schema():
    from app.modules.payroll.schemas import BulkAttendanceRequest

    with pytest.raises(Exception):
        BulkAttendanceRequest(records=[], source="biometric")
