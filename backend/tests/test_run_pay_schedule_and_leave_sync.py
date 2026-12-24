"""tests/test_run_pay_schedule_and_leave_sync.py
------------------------------------------------
2026-12-03 fixes.

Pay schedule: the run wizard's Pay Schedule (Weekly / Bi-Weekly /
Semi-Monthly) used to be dropped at run creation, so every run paid CTC / 12.
It is now stored on the run, checked against the period length, refused for
countries whose calculator is monthly-only (India, Canada, ...), and a
non-monthly run pays CTC / periods-per-year with the frequency passed to the
calculator.

Leave <-> attendance:
  * leave days are working days (policy weekly offs and holidays skipped),
  * rejecting an approved leave no longer turns its days into "absent"
    (which payroll deducted as unpaid),
  * changing an attendance day from leave to present removes the
    auto-created leave request,
  * approval is refused beyond the remaining balance, and paid leave is
    refused for a policy category that is not paid-leave eligible,
  * the run Leave Summary no longer reports comp-off as unpaid.

Imports are lazy — see conftest.
"""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

# Mon 2026-09-07 .. Mon 2026-09-14.
MON = date(2026, 9, 7)
WED = date(2026, 9, 9)
SUN = date(2026, 9, 13)
NEXT_MON = date(2026, 9, 14)


@pytest.fixture()
def stub_codes(monkeypatch):
    """Business-code generation takes a Postgres advisory lock SQLite lacks."""
    import app.core.code_generation as code_generation

    counter = {"n": 0}

    def _fake_code(db, organization_id, prefix, table, code_column, date_format=None, seq_width=3):
        counter["n"] += 1
        return f"TEST{prefix}{counter['n']:05d}"

    monkeypatch.setattr(code_generation, "generate_business_code", _fake_code)


@pytest.fixture()
def stub_generation(monkeypatch, stub_codes):
    from app.modules.payroll import service

    monkeypatch.setattr(service, "generate_payslips_for_run",
                        lambda db, run, organization_id=None, employee_ids=None: run)
    # Calculation is not under test here: the create-time "selected employee is blocked" check (which previews each employee)
    # must not turn these schedule tests into pack-content tests.
    monkeypatch.setattr(service, "_refuse_if_selected_employees_blocked", lambda *a, **k: None)


def _employee(db, org, code, country="AU", ctc=Decimal("520000"), **kwargs):
    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code=country,
                          ctc=ctc, compliance_fields={}, **kwargs)
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


# ── schedule helpers ─────────────────────────────────────────────────────

def test_schedule_labels_normalise_to_engine_keys():
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.service import _normalize_run_schedule

    assert _normalize_run_schedule(None) == "Monthly"
    assert _normalize_run_schedule("Monthly") == "Monthly"
    assert _normalize_run_schedule("Weekly") == "Weekly"
    assert _normalize_run_schedule("Bi-Weekly") == "Fortnightly"
    assert _normalize_run_schedule("Semi-Monthly") == "SemiMonthly"
    with pytest.raises(BadRequestException):
        _normalize_run_schedule("Daily")


def test_weekly_period_must_be_seven_days():
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.service import _validate_run_schedule_period

    _validate_run_schedule_period("Weekly", date(2026, 3, 1), date(2026, 3, 7))
    with pytest.raises(BadRequestException, match="07-03-2026"):
        # The screenshot's 01-03 .. 08-03 is 8 days.
        _validate_run_schedule_period("Weekly", date(2026, 3, 1), date(2026, 3, 8))
    _validate_run_schedule_period("Fortnightly", date(2026, 3, 1), date(2026, 3, 14))
    _validate_run_schedule_period("SemiMonthly", date(2026, 2, 16), date(2026, 2, 28))
    with pytest.raises(BadRequestException):
        _validate_run_schedule_period("SemiMonthly", date(2026, 2, 10), date(2026, 2, 24))


@pytest.mark.parametrize("start,end", [
    (date(2026, 3, 1), date(2026, 3, 31)),      # 31 days
    (date(2026, 4, 1), date(2026, 4, 30)),      # 30 days
    (date(2026, 2, 1), date(2026, 2, 28)),      # February
    (date(2028, 2, 1), date(2028, 2, 29)),      # February, leap year
])
def test_monthly_period_is_one_whole_calendar_month(start, end):
    from app.modules.payroll.service import _validate_run_schedule_period

    _validate_run_schedule_period("Monthly", start, end)


@pytest.mark.parametrize("schedule,start,end,message", [
    ("Monthly", date(2026, 12, 2), date(2026, 12, 1), "cannot be before the start date"),
    ("Weekly", date(2026, 3, 7), date(2026, 3, 1), "cannot be before the start date"),
    ("Monthly", date(2026, 11, 1), date(2026, 12, 31), "not one calendar month"),       # two different periods
    ("Monthly", date(2026, 10, 26), date(2026, 11, 25), "not one calendar month"),      # crosses two months
    ("Monthly", date(2026, 3, 1), date(2026, 3, 8), "not one calendar month"),
    ("Monthly", date(2028, 2, 1), date(2028, 2, 28), "not one calendar month"),         # leap year: ends on the 29th
    ("Monthly", date(2026, 3, 1), None, "Give both"),
    ("Monthly", None, date(2026, 3, 31), "Give both"),
])
def test_period_that_is_not_one_pay_period_is_refused(schedule, start, end, message):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.service import _validate_run_schedule_period

    with pytest.raises(BadRequestException, match=message):
        _validate_run_schedule_period(schedule, start, end)


def test_weekly_and_biweekly_periods_may_cross_two_months():
    from app.modules.payroll.service import _validate_run_schedule_period

    _validate_run_schedule_period("Weekly", date(2026, 11, 28), date(2026, 12, 4))
    _validate_run_schedule_period("Fortnightly", date(2026, 11, 28), date(2026, 12, 11))


def test_mexican_quincena_is_one_period_only_when_everyone_is_mexican():
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.service import _validate_run_schedule_period

    _validate_run_schedule_period("Monthly", date(2026, 6, 1), date(2026, 6, 15), {"MX"})
    for start, end, countries in ((date(2026, 6, 1), date(2026, 6, 15), {"MX", "US"}), (date(2026, 6, 1), date(2026, 6, 14), {"MX"})):
        with pytest.raises(BadRequestException):
            _validate_run_schedule_period("Monthly", start, end, countries)


def test_monthly_only_countries_are_refused_for_weekly():
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.service import _check_run_schedule_countries

    _check_run_schedule_countries("Weekly", {"AU", "UK", "US"})
    _check_run_schedule_countries("Monthly", {"IN", "IT"})
    with pytest.raises(BadRequestException, match="IN, IT"):
        _check_run_schedule_countries("Weekly", {"AU", "IN", "IT"})
    with pytest.raises(BadRequestException, match="CA"):
        _check_run_schedule_countries("Weekly", {"CA"})
    with pytest.raises(BadRequestException, match="AU"):
        _check_run_schedule_countries("SemiMonthly", {"AU"})


def test_flat_allowances_scale_to_the_period():
    from app.modules.payroll.service import _scale_allowance_components_to_period

    comps = [{"key": "t", "label": "T", "flat_amount": Decimal("1300"), "pct": None},
             {"key": "m", "label": "M", "flat_amount": None, "pct": Decimal("5")}]
    assert _scale_allowance_components_to_period(comps, None) is comps
    weekly = _scale_allowance_components_to_period(comps, "Weekly")
    assert weekly[0]["flat_amount"] == Decimal("300")     # 1300 x 12 / 52
    assert weekly[1]["pct"] == Decimal("5")


# ── preview: what the wizard's Calculate step shows ──────────────────────

class _Captured(HTTPException):
    """Stops the preview at the context build. An HTTPException because the
    preview turns any other exception into that employee's blocked row (QA
    BUG-10) and re-raises only intentional HTTP refusals."""

    def __init__(self):
        super().__init__(status_code=499, detail="captured")


def _capture_context(monkeypatch):
    from app.modules.payroll.engine import resolver

    seen = {}

    def _fake(employee, **kwargs):
        seen.update(kwargs)
        raise _Captured()

    monkeypatch.setattr(resolver, "build_context_from_employee", _fake)
    return seen


def test_weekly_preview_pays_ctc_over_52_with_weekly_frequency(db, organization, monkeypatch):
    from app.modules.payroll.service import preview_payroll_run

    emp = _employee(db, organization, "AU1", ctc=Decimal("520000"))
    seen = _capture_context(monkeypatch)
    with pytest.raises(_Captured):
        preview_payroll_run(db, organization.id, [emp.id], "AU", date(2026, 3, 2), date(2026, 3, 8),
                            schedule="Weekly")
    assert seen["gross"] == Decimal("10000.00")            # 520000 / 52
    assert seen["pay_frequency_override"] == "Weekly"
    assert seen["payroll_days"] == 7
    assert seen["calendar_days"] == 7


def test_monthly_preview_is_unchanged(db, organization, monkeypatch):
    from app.modules.payroll.service import preview_payroll_run

    emp = _employee(db, organization, "AU1", ctc=Decimal("520000"))
    seen = _capture_context(monkeypatch)
    with pytest.raises(_Captured):
        preview_payroll_run(db, organization.id, [emp.id], "AU", date(2026, 3, 1), date(2026, 3, 31))
    assert seen["gross"] == Decimal("43333.33")            # 520000 / 12
    assert "pay_frequency_override" not in seen
    assert "payroll_days" not in seen


def test_weekly_preview_refuses_india(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.service import preview_payroll_run

    emp = _employee(db, organization, "IN1", country="IN")
    with pytest.raises(BadRequestException, match="Weekly pay isn't supported for IN"):
        preview_payroll_run(db, organization.id, [emp.id], "IN", date(2026, 3, 2), date(2026, 3, 8),
                            schedule="Weekly")


# ── run creation ─────────────────────────────────────────────────────────

def _run_create(**kwargs):
    from app.modules.payroll.schemas import PayrollRunCreate

    payload = {"periodStart": date(2026, 3, 2), "periodEnd": date(2026, 3, 8), "payDate": date(2026, 3, 10)}
    payload.update(kwargs)
    return PayrollRunCreate(**payload)


def test_weekly_run_stores_its_schedule(db, organization, stub_generation):
    from app.modules.payroll.service import create_payroll_run

    emp = _employee(db, organization, "AU1")
    run = create_payroll_run(db, None, _run_create(schedule="Weekly", employeeIds=[emp.id]), organization.id)
    assert run.pay_schedule == "Weekly"


def test_monthly_run_stores_monthly(db, organization, stub_generation):
    from app.modules.payroll.service import create_payroll_run, _run_pay_frequency

    emp = _employee(db, organization, "IN1", country="IN")
    run = create_payroll_run(db, None, _run_create(periodStart=date(2026, 3, 1), periodEnd=date(2026, 3, 31),
                                                   employeeIds=[emp.id]), organization.id)
    assert run.pay_schedule == "Monthly"
    assert _run_pay_frequency(run) is None
    assert _run_pay_frequency(SimpleNamespace(pay_schedule=None)) is None   # pre-column runs


def test_weekly_run_with_india_employee_is_refused(db, organization, stub_generation):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import PayrollRun
    from app.modules.payroll.service import create_payroll_run

    au = _employee(db, organization, "AU1")
    ind = _employee(db, organization, "IN1", country="IN")
    with pytest.raises(BadRequestException, match="IN"):
        create_payroll_run(db, None, _run_create(schedule="Weekly", employeeIds=[au.id, ind.id]), organization.id)
    assert db.query(PayrollRun).count() == 0


def test_weekly_run_with_wrong_period_length_is_refused(db, organization, stub_generation):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.service import create_payroll_run

    emp = _employee(db, organization, "AU1")
    with pytest.raises(BadRequestException, match="7 days"):
        create_payroll_run(db, None, _run_create(schedule="Weekly", periodEnd=date(2026, 3, 9),
                                                 employeeIds=[emp.id]), organization.id)


# ── leave <-> attendance ─────────────────────────────────────────────────

def _leave(db, org, emp, leave_type, start, end):
    from app.modules.payroll.schemas import PayrollLeaveRequestCreate
    from app.modules.payroll.service import create_payroll_leave_request

    return create_payroll_leave_request(
        db, PayrollLeaveRequestCreate(employeeId=emp.id, leaveType=leave_type, startDate=start, endDate=end), org.id)


def _review(db, org, request_id, status):
    from app.modules.payroll.schemas import PayrollLeaveRequestUpdate
    from app.modules.payroll.service import review_payroll_leave_request

    return review_payroll_leave_request(db, request_id, PayrollLeaveRequestUpdate(status=status), org.id, reviewer_id=1)


def _rows(db, emp):
    from app.modules.payroll.models import PayrollAttendanceRecord

    return {r.date: r for r in db.query(PayrollAttendanceRecord).filter(
        PayrollAttendanceRecord.employee_id == emp.id).all()}


def test_leave_counts_working_days_only(db, organization, stub_codes):
    from app.modules.payroll.models import PayrollHoliday

    emp = _employee(db, organization, "IN1", country="IN", employment_type="Full-time")
    week = _leave(db, organization, emp, "unpaid", MON, NEXT_MON)
    assert week["days"] == 6                              # Sat + Sun skipped

    db.add(PayrollHoliday(organization_id=organization.id, date=WED, name="Holiday", country="IN"))
    db.commit()
    again = _leave(db, organization, emp, "sick", MON, SUN)
    assert again["days"] == 4                             # Sat, Sun and the IN holiday skipped

    # Statutory leave keeps calendar days.
    maternity = _leave(db, organization, emp, "maternity", MON, SUN)
    assert maternity["days"] == 7


def test_leave_on_weekend_only_is_refused(db, organization, stub_codes):
    from app.core.exceptions import BadRequestException

    emp = _employee(db, organization, "IN1", country="IN")
    with pytest.raises(BadRequestException, match="no working day"):
        _leave(db, organization, emp, "paid", date(2026, 9, 12), SUN)


def test_approval_writes_working_days_and_rejection_never_leaves_absent(db, organization, stub_codes):
    from app.modules.payroll.service import _count_unpaid_leave_days

    emp = _employee(db, organization, "IN1", country="IN", employment_type="Full-time")
    req = _leave(db, organization, emp, "paid", MON, SUN)
    _review(db, organization, req["id"], "approved")
    rows = _rows(db, emp)
    assert sorted(rows) == [date(2026, 9, d) for d in range(7, 12)]   # no Sat/Sun rows
    assert all(r.status == "leave" for r in rows.values())

    # A day the employee actually clocked in on stays, as present.
    rows[MON].check_in = "09:00"
    db.commit()

    _review(db, organization, req["id"], "rejected")
    rows = _rows(db, emp)
    assert list(rows) == [MON]
    assert rows[MON].status == "present" and rows[MON].leave_request_id is None
    assert _count_unpaid_leave_days(db, organization.id, emp.id, MON, SUN) == 0


def test_an_unpaid_half_day_counts_half_a_day(db, organization):
    """2026-12-24: an unpaid half day (absent or unpaid leave marked half day) cut a whole day's pay. It counts 0.5;
    paid half days count nothing, and a total of whole days keeps its int type."""
    from decimal import Decimal
    from app.modules.payroll.models import PayrollAttendanceRecord
    from app.modules.payroll.service import _count_unpaid_leave_days, _days_number, _unpaid_days_number

    emp = _employee(db, organization, "HALF1")
    tue, wed, thu, fri = (date(2026, 9, d) for d in (8, 9, 10, 11))
    rows = [PayrollAttendanceRecord(organization_id=organization.id, employee_id=emp.id, date=MON, status="absent"),
            PayrollAttendanceRecord(organization_id=organization.id, employee_id=emp.id, date=tue, status="leave",
                                    leave_type="unpaid", is_half_day=True),
            PayrollAttendanceRecord(organization_id=organization.id, employee_id=emp.id, date=wed, status="absent", is_half_day=True),
            PayrollAttendanceRecord(organization_id=organization.id, employee_id=emp.id, date=thu, status="leave",
                                    leave_type="paid", is_half_day=True),
            PayrollAttendanceRecord(organization_id=organization.id, employee_id=emp.id, date=fri, status="present", is_half_day=True)]
    db.add_all(rows)
    db.commit()
    assert _count_unpaid_leave_days(db, organization.id, emp.id, MON, SUN) == 2          # 1 + 0.5 + 0.5
    assert _count_unpaid_leave_days(db, organization.id, emp.id, MON, tue) == Decimal("1.5")
    assert _count_unpaid_leave_days(db, organization.id, emp.id, tue, tue) == Decimal("0.5")
    assert type(_unpaid_days_number(4)) is int and _unpaid_days_number(3) == Decimal("1.5")
    assert (_days_number(Decimal("2.00")), _days_number(Decimal("1.50")), _days_number(None)) == (2, 1.5, None)


def test_attendance_leave_to_present_removes_auto_created_request(db, organization, stub_codes):
    from app.modules.payroll.models import PayrollLeaveRequest
    from app.modules.payroll.schemas import BulkAttendanceRequest
    from app.modules.payroll.service import bulk_save_attendance

    emp = _employee(db, organization, "IN1", country="IN")

    def _save(status, leave_type=None):
        bulk_save_attendance(db, BulkAttendanceRequest(records=[{
            "employeeId": emp.id, "date": MON, "status": status, "leaveType": leave_type,
        }]), organization.id)

    _save("leave", "sick")
    assert db.query(PayrollLeaveRequest).filter(PayrollLeaveRequest.employee_id == emp.id).count() == 1
    _save("present")
    assert db.query(PayrollLeaveRequest).filter(PayrollLeaveRequest.employee_id == emp.id).count() == 0
    assert _rows(db, emp)[MON].leave_request_id is None


def test_approval_beyond_balance_is_refused_but_unpaid_is_unlimited(db, organization, stub_codes):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import PayrollLeaveAllocation

    emp = _employee(db, organization, "IN1", country="IN", employment_type="Full-time")
    db.add(PayrollLeaveAllocation(organization_id=organization.id, employee_id=emp.id,
                                  leave_balances={"sick": {"used": 0, "total": 3},
                                                  "unpaid": {"used": 0, "total": 1}}))
    db.commit()
    first = _leave(db, organization, emp, "sick", MON, WED)             # 3 days
    _review(db, organization, first["id"], "approved")
    second = _leave(db, organization, emp, "sick", NEXT_MON, NEXT_MON)  # 1 more
    with pytest.raises(BadRequestException, match="0 of 3"):
        _review(db, organization, second["id"], "approved")

    unpaid = _leave(db, organization, emp, "unpaid", NEXT_MON, NEXT_MON)
    assert _review(db, organization, unpaid["id"], "approved")["status"] == "approved"


def test_paid_leave_refused_for_ineligible_category(db, organization, stub_codes):
    from app.core.exceptions import BadRequestException

    intern = _employee(db, organization, "IN1", country="IN", employment_type="Intern")
    with pytest.raises(BadRequestException, match="not eligible for paid leave"):
        _leave(db, organization, intern, "paid", MON, MON)
    assert _leave(db, organization, intern, "unpaid", MON, MON)["days"] == 1

    staff = _employee(db, organization, "IN2", country="IN", employment_type="Full-time")
    assert _leave(db, organization, staff, "paid", MON, MON)["days"] == 1


def test_run_leave_summary_reports_comp_off_as_paid(db, organization, stub_codes, monkeypatch):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollAttendanceRecord

    emp = _employee(db, organization, "IN1", country="IN")
    for d, lt in ((MON, "compOff"), (WED, None), (date(2026, 9, 8), "annual")):
        db.add(PayrollAttendanceRecord(organization_id=organization.id, employee_id=emp.id, date=d,
                                       status="leave", leave_type=lt))
    db.commit()
    monkeypatch.setattr(service, "get_payroll_run_by_id",
                        lambda db, run_id, organization_id=None: SimpleNamespace(period_start=MON, period_end=SUN))
    monkeypatch.setattr(service, "get_payslips_for_run",
                        lambda db, run_id, organization_id=None: [SimpleNamespace(employee_id=emp.id)])
    summary = service.get_run_leave_summary(db, 1, organization.id)[emp.id]
    assert summary["compOffLeave"] == 1
    assert summary["unpaidLeave"] == 1
    assert summary["otherLeave"] == 1
