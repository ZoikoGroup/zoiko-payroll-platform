"""Attendance overwrite protection: a save that would replace existing days is checked first (conflict summary), can fill only the empty days, is
audited per overwritten day, and is REFUSED when any changed day sits in an Approved / Authorized / Paid run. Lazy app.* imports (conftest)."""
from datetime import date

import pytest

pytestmark = pytest.mark.attendance_gate

D1, D2, D3 = date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7)


def _employee(db, org, code, active=True):
    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code="IN", compliance_fields={},
                          status="Active" if active else "Inactive")
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _save(db, org, rows, **kw):
    from app.modules.payroll.schemas import BulkAttendanceRequest
    from app.modules.payroll.service import bulk_save_attendance

    return bulk_save_attendance(db, BulkAttendanceRequest(records=rows, **kw), org.id, actor_id=1)


def _row(emp, d, status="present", hours="8"):
    return {"employeeId": emp.id, "date": d.isoformat(), "status": status, "hours": hours}


def _run(db, org, emps, status, start=date(2026, 1, 1), end=date(2026, 1, 31), code="R-1"):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(organization_id=org.id, run_code=code, period_label="Jan 2026", period_start=start, period_end=end, pay_date=end, status=status)
    db.add(run)
    db.flush()
    for e in emps:
        db.add(PayslipItem(payroll_run_id=run.id, employee_id=e.id, organization_id=org.id, employee_name=e.name,
                           ))
    db.commit()
    return run


def test_no_conflict_saves_normally(db, organization):
    from app.modules.payroll.service import check_attendance_conflicts

    a = _employee(db, organization, "A1")
    c = check_attendance_conflicts(db, organization.id, [a.id], D1, D3)
    assert c["hasConflicts"] is False and c["blocked"] is False and c["employees"] == []
    res = _save(db, organization, [_row(a, D1), _row(a, D2)])
    assert res["saved"] == 2 and res["overwritten"] == 0 and res["skippedExisting"] == 0


def test_conflict_summary_lists_days_per_employee(db, organization):
    from app.modules.payroll.service import check_attendance_conflicts

    a, b = _employee(db, organization, "A1"), _employee(db, organization, "B1")
    _save(db, organization, [_row(a, D1), _row(a, D2), _row(b, D3)])
    c = check_attendance_conflicts(db, organization.id, [a.id, b.id], D1, D3)
    assert c["hasConflicts"] and c["totalEmployeesWithRecords"] == 2 and c["totalExistingDays"] == 3
    assert {r["employeeCode"]: r["existingDays"] for r in c["employees"]} == {"A1": 2, "B1": 1}
    narrowed = check_attendance_conflicts(db, organization.id, [a.id, b.id], D1, D3, dates=[D1])
    assert narrowed["totalExistingDays"] == 1                                    # only the days that will be written count


def test_fill_empty_keeps_existing_days_untouched(db, organization):
    from app.modules.payroll.models import PayrollAttendanceRecord

    a = _employee(db, organization, "A1")
    _save(db, organization, [_row(a, D1, "absent", None)])
    res = _save(db, organization, [_row(a, D1, "present"), _row(a, D2, "present")], mode="fill_empty")
    assert res["saved"] == 1 and res["skippedExisting"] == 1 and res["overwritten"] == 0
    kept = db.query(PayrollAttendanceRecord).filter_by(employee_id=a.id, date=D1).one()
    assert kept.status == "absent"                                                # the existing day was not replaced


def test_overwrite_replaces_only_the_days_sent_and_writes_one_audit_row_each(db, organization):
    from app.modules.payroll.models import PayrollAttendanceRecord, TaxConfigurationAudit

    a = _employee(db, organization, "A1")
    _save(db, organization, [_row(a, D1, "absent", None), _row(a, D2, "present"), _row(a, D3, "present")])
    res = _save(db, organization, [_row(a, D1, "present"), _row(a, D2, "present")], reason="HR correction")   # D2 identical -> not an overwrite
    assert res["overwritten"] == 1
    assert db.query(PayrollAttendanceRecord).filter_by(employee_id=a.id, date=D3).one().status == "present"      # untouched
    audits = db.query(TaxConfigurationAudit).filter_by(entity_type="attendance_record", action="update").all()
    assert len(audits) == 1
    assert audits[0].old_value["status"] == "absent" and audits[0].new_value["status"] == "present" and audits[0].reason == "HR correction"
    assert audits[0].actor_id == 1


def test_default_audit_reason_is_bulk_overwrite(db, organization):
    from app.modules.payroll.models import TaxConfigurationAudit

    a = _employee(db, organization, "A1")
    _save(db, organization, [_row(a, D1, "absent", None)])
    _save(db, organization, [_row(a, D1, "present")])
    assert db.query(TaxConfigurationAudit).filter_by(entity_type="attendance_record").one().reason == "bulk overwrite"


@pytest.mark.parametrize("status", ["Approved", "Authorized", "Paid"])
def test_approved_authorized_paid_run_blocks_changes_and_writes_nothing(db, organization, status):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import PayrollAttendanceRecord
    from app.modules.payroll.service import check_attendance_conflicts

    a = _employee(db, organization, "A1")
    _save(db, organization, [_row(a, D1, "absent", None)])
    _run(db, organization, [a], status)
    c = check_attendance_conflicts(db, organization.id, [a.id], D1, D3)
    assert c["blocked"] is True and "Jan 2026 payroll" in c["blockedMessage"] and status in c["blockedMessage"]
    with pytest.raises(BadRequestException) as exc:
        _save(db, organization, [_row(a, D1, "present"), _row(a, D2, "present")])
    assert "reopen or correct the run first" in str(exc.value.detail if hasattr(exc.value, "detail") else exc.value)
    assert db.query(PayrollAttendanceRecord).filter_by(employee_id=a.id).count() == 1   # NOTHING was written, not even the new day
    assert db.query(PayrollAttendanceRecord).filter_by(employee_id=a.id, date=D1).one().status == "absent"


def test_unchanged_resave_inside_a_locked_run_is_allowed(db, organization):
    a = _employee(db, organization, "A1")
    _save(db, organization, [_row(a, D1)])
    _run(db, organization, [a], "Approved")
    assert _save(db, organization, [_row(a, D1)])["saved"] == 1                          # same values: nothing changes, so nothing is refused


def test_run_that_does_not_contain_the_employee_does_not_block(db, organization):
    a, b = _employee(db, organization, "A1"), _employee(db, organization, "B1")
    _run(db, organization, [b], "Approved")
    assert _save(db, organization, [_row(a, D1)])["saved"] == 1


def test_draft_and_review_runs_allow_the_save_and_ask_for_a_recalculation(db, organization):
    a = _employee(db, organization, "A1")
    _save(db, organization, [_row(a, D1, "absent", None)])
    _run(db, organization, [a], "Review", code="R-2")
    res = _save(db, organization, [_row(a, D1, "present")])
    assert res["overwritten"] == 1
    assert [r["runCode"] for r in res["recalculateRuns"]] == ["R-2"]


def test_inactive_employees_are_still_skipped(db, organization):
    i = _employee(db, organization, "I1", active=False)
    res = _save(db, organization, [_row(i, D1)])
    assert res["saved"] == 0 and res["skipped"] == 1


def test_overtime_override_is_saved_kept_and_cleared(db, organization):
    from app.modules.payroll.models import PayrollAttendanceRecord

    a = _employee(db, organization, "OT1")
    saved = lambda: db.query(PayrollAttendanceRecord).filter_by(employee_id=a.id, date=D1).one().overtime_minutes
    _save(db, organization, [_row(a, D1, hours="10")])
    assert saved() is None, "an old client that never sends it leaves overtime automatic"
    res = _save(db, organization, [{**_row(a, D1, hours="10"), "overtimeMinutes": 60}])
    assert saved() == 60 and res["overwritten"] == 1 and res["records"][0]["overtime_minutes"] == 60
    _save(db, organization, [_row(a, D1, hours="11")])
    assert saved() == 60, "not sent = kept"
    _save(db, organization, [{**_row(a, D1, hours="11"), "overtimeMinutes": None}])
    assert saved() is None


def test_overtime_override_is_refused_in_a_paid_run(db, organization):
    from app.core.exceptions import BadRequestException

    a = _employee(db, organization, "OT2")
    _save(db, organization, [_row(a, D1, hours="10")])
    _run(db, organization, [a], "Paid", code="R-OT")
    with pytest.raises(BadRequestException):
        _save(db, organization, [{**_row(a, D1, hours="10"), "overtimeMinutes": 0}])


def test_a_repeated_employee_and_day_is_stored_once(db, organization):
    from app.modules.payroll.models import PayrollAttendanceRecord
    emp, day = _employee(db, organization, "D1"), date(2026, 1, 5)
    for _ in range(2):                                  # a new day, then a day that already has a record
        res = _save(db, organization, [_row(emp, day, hours="8"), _row(emp, day, hours="6")])
        assert (res["saved"], res["skipped"]) == (1, 1) and "already has a row" in res["skippedDetails"][0]["reason"]
        assert [r.hours for r in db.query(PayrollAttendanceRecord).all()] == ["8"]


def test_skip_locked_saves_the_other_employees_and_leaves_the_paid_employee_untouched(db, organization):
    """Production 2026-12-31: one employee in a Paid run refused the bulk save of all 54. With skip_locked the paid employee's days are left out
    (and named in lockedSkipped); every other employee is saved. Without it the save is still refused and writes nothing."""
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import PayrollAttendanceRecord

    paid, b, c = _employee(db, organization, "P1"), _employee(db, organization, "B1"), _employee(db, organization, "C1")
    _save(db, organization, [_row(paid, D1, "absent", None)])
    _run(db, organization, [paid], "Paid", code="SO1PY202601001")
    rows = [_row(e, d) for e in (paid, b, c) for d in (D1, D2, D3)]
    with pytest.raises(BadRequestException, match="reopen or correct the run first"):
        _save(db, organization, rows)
    assert db.query(PayrollAttendanceRecord).filter(PayrollAttendanceRecord.employee_id.in_([b.id, c.id])).count() == 0

    res = _save(db, organization, rows, skip_locked=True)
    assert res["saved"] == 6 and res["lockedSkippedDays"] == 3
    assert len(res["lockedSkipped"]) == 1
    skipped = res["lockedSkipped"][0]
    assert skipped["employeeId"] == paid.id and skipped["days"] == 3 and skipped["runCode"] == "SO1PY202601001" and skipped["status"] == "Paid"
    assert skipped["message"] == ("Emp P1: 3 days not saved. Jan 2026 payroll (SO1PY202601001) is already Paid. Reopen or correct that run to "
                                  "change this attendance.")
    kept = db.query(PayrollAttendanceRecord).filter_by(employee_id=paid.id).all()
    assert [(r.date, r.status) for r in kept] == [(D1, "absent")]             # the paid employee's attendance did not change
    assert db.query(PayrollAttendanceRecord).filter(PayrollAttendanceRecord.employee_id.in_([b.id, c.id])).count() == 6


def test_skip_locked_with_only_locked_employees_saves_nothing_and_still_lists_them(db, organization):
    from app.modules.payroll.models import PayrollAttendanceRecord

    paid = _employee(db, organization, "P1")
    _run(db, organization, [paid], "Approved")
    res = _save(db, organization, [_row(paid, D1), _row(paid, D2)], skip_locked=True)
    assert res["saved"] == 0 and res["lockedSkippedDays"] == 2 and res["lockedSkipped"][0]["status"] == "Approved"
    assert db.query(PayrollAttendanceRecord).filter_by(employee_id=paid.id).count() == 0
