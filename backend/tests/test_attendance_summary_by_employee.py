"""Per-employee attendance aggregates (Phase 1.4 server-side summary).

The Summary tab used to download every attendance row in range and count days
per employee in the browser. get_attendance_summary_by_employee does that work
in the database. These tests pin the numbers against the exact semantics the
client-side version had, because a silent change in present/leave/unpaid
counts would be a payroll-facing discrepancy that looks perfectly plausible.
"""
from datetime import date, timedelta

import pytest

from app.modules.payroll import service
from app.modules.payroll.models import (
    EmployeeStatus,
    PayrollAttendanceRecord,
    PayrollEmployee,
)

ORG = 1
TODAY = date.today()
PAST = TODAY - timedelta(days=10)


@pytest.fixture()
def staff(db, organization):
    ann = PayrollEmployee(
        organization_id=ORG, name="Ann", employee_code="E001",
        department="Eng", designation="Dev",
        status=EmployeeStatus.ACTIVE.value,
    )
    bob = PayrollEmployee(
        organization_id=ORG, name="Bob", employee_code="E002",
        department="Ops", designation="Lead",
        status=EmployeeStatus.ACTIVE.value,
    )
    db.add_all([ann, bob])
    db.flush()
    return {"ann": ann.id, "bob": bob.id}


def add(db, emp_id, day, status="present", leave_type=None, hours=None,
        check_in=None, check_out=None, org_id=None):
    db.add(PayrollAttendanceRecord(
        organization_id=ORG if org_id is None else org_id,
        employee_id=emp_id, date=day, status=status,
        leave_type=leave_type, hours=hours, check_in=check_in, check_out=check_out,
    ))


def by_id(result):
    return {row["employeeId"]: row for row in result["items"]}


# ── counting ────────────────────────────────────────────────────────────

def test_counts_status_buckets_and_total_days(db, staff):
    add(db, staff["ann"], PAST, "present", hours="8")
    add(db, staff["ann"], PAST - timedelta(days=1), "absent")
    add(db, staff["ann"], PAST - timedelta(days=2), "leave", leave_type="unpaid")
    db.commit()

    row = next(r for r in service.get_attendance_summary_by_employee(db, ORG)["items"]
               if r["employeeId"] == staff["ann"])

    assert row["totalDays"] == 3      # every recorded day, whatever the status
    assert row["present"] == 1
    assert row["absent"] == 1
    assert row["leave"] == 1
    assert row["unpaidLeaves"] == 1
    assert row["paidLeaves"] == 0


def test_paid_leave_is_separated_from_unpaid(db, staff):
    add(db, staff["ann"], PAST, "leave", leave_type="paid")
    add(db, staff["ann"], PAST - timedelta(days=1), "leave", leave_type="unpaid")
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["leave"] == 2
    assert row["paidLeaves"] == 1
    assert row["unpaidLeaves"] == 1


@pytest.mark.parametrize("leave_type", [None, "unpaid"])
def test_missing_or_unpaid_leave_type_counts_as_unpaid(db, staff, leave_type):
    """Mirrors _count_unpaid_leave_days in service.py: "unpaid" or missing /
    legacy null is unpaid; "paid" is not."""
    add(db, staff["ann"], PAST, "leave", leave_type=leave_type)
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["unpaidLeaves"] == 1
    assert row["paidLeaves"] == 0


@pytest.mark.parametrize("leave_type", ["sick", "casual"])
def test_sick_and_casual_count_as_leave_only(db, staff, leave_type):
    """Sick/casual must NOT inflate unpaid or paid leave counts."""
    add(db, staff["ann"], PAST, "leave", leave_type=leave_type)
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["leave"] == 1
    assert row["unpaidLeaves"] == 0
    assert row["paidLeaves"] == 0


def test_leave_type_on_a_present_row_is_not_counted_as_leave(db, staff):
    """A stray leave_type on a non-leave status must not produce leave days."""
    add(db, staff["ann"], PAST, "present", leave_type="unpaid")
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["leave"] == 0
    assert row["unpaidLeaves"] == 0
    assert row["present"] == 1


# ── hours ───────────────────────────────────────────────────────────────

def test_hours_sum_across_rows_and_employees(db, staff):
    add(db, staff["ann"], PAST, hours="8")
    add(db, staff["ann"], PAST - timedelta(days=1), hours="8.5")
    add(db, staff["bob"], PAST, hours="7.5")
    db.commit()

    rows = by_id(service.get_attendance_summary_by_employee(db, ORG))

    assert rows[staff["ann"]]["totalHours"] == 16.5
    assert rows[staff["bob"]]["totalHours"] == 7.5


def test_repeated_distinct_hours_are_weighted_by_occurrence(db, staff):
    """The sum is computed over DISTINCT hour strings, so the same value on
    three different days must still count three times."""
    for i in range(3):
        add(db, staff["ann"], PAST - timedelta(days=i), hours="8")
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["totalHours"] == 24.0


def test_missing_hours_count_as_zero(db, staff):
    add(db, staff["ann"], PAST, hours=None)
    add(db, staff["ann"], PAST - timedelta(days=1), hours=None)
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["totalHours"] == 0.0


@pytest.mark.parametrize("junk", ["", "  ", "N/A", "-", "abc"])
def test_unparseable_hours_are_zero_not_nan(db, staff, junk):
    """hours is a free-text column. The old client did Number(hours || 0),
    which turns "N/A" into NaN and poisons the running total for the employee.
    Non-numeric junk must be treated as 0 here."""
    add(db, staff["ann"], PAST, hours="8")
    add(db, staff["ann"], PAST - timedelta(days=1), hours=junk)
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["totalHours"] == 8.0


# ── modal check-in / check-out ──────────────────────────────────────────

def test_avg_check_in_is_the_most_frequent_time_not_the_mean(db, staff):
    for i, ci in enumerate(["09:00", "09:00", "10:30"]):
        add(db, staff["ann"], PAST - timedelta(days=i), check_in=ci, check_out="18:00")
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["avgCheckIn"] == "09:00"
    assert row["avgCheckOut"] == "18:00"


def test_blank_check_times_are_ignored(db, staff):
    add(db, staff["ann"], PAST, check_in="", check_out="")
    add(db, staff["ann"], PAST - timedelta(days=1), check_in=None, check_out=None)
    add(db, staff["ann"], PAST - timedelta(days=2), check_in="09:15", check_out="17:45")
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["avgCheckIn"] == "09:15"
    assert row["avgCheckOut"] == "17:45"


def test_check_times_are_tracked_per_employee(db, staff):
    for i in range(3):
        add(db, staff["ann"], PAST - timedelta(days=i), check_in="08:00", check_out="16:00")
    for i in range(3):
        add(db, staff["bob"], PAST - timedelta(days=i), check_in="10:00", check_out="19:00")
    db.commit()

    rows = by_id(service.get_attendance_summary_by_employee(db, ORG))

    assert rows[staff["ann"]]["avgCheckIn"] == "08:00"
    assert rows[staff["bob"]]["avgCheckIn"] == "10:00"


# ── avgBreak ────────────────────────────────────────────────────────────

def test_avg_break_is_zero_because_the_column_does_not_exist(db, staff):
    """Documented gap: payroll_attendance_records has no break_minutes column.
    The previous client read a field that never existed and rendered 0. That is
    preserved rather than invented."""
    add(db, staff["ann"], PAST, check_in="09:00", check_out="18:00")
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["avgBreak"] == 0


# ── future dates, ranges, tenant isolation ──────────────────────────────

def test_future_dated_rows_are_excluded(db, staff):
    """Scheduled attendance must not count toward completed stats."""
    add(db, staff["ann"], PAST, status="present", hours="8")
    add(db, staff["ann"], TODAY + timedelta(days=3), status="present", hours="8")
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["totalDays"] == 1
    assert row["totalHours"] == 8.0


def test_todays_rows_are_included(db, staff):
    add(db, staff["ann"], TODAY, status="present", hours="8")
    db.commit()

    row = by_id(service.get_attendance_summary_by_employee(db, ORG))[staff["ann"]]

    assert row["totalDays"] == 1


def test_date_range_narrows_the_aggregate(db, staff):
    for i in range(10):
        add(db, staff["ann"], PAST - timedelta(days=i), hours="8")
    db.commit()

    recent = service.get_attendance_summary_by_employee(
        db, ORG, start_date=PAST - timedelta(days=2), end_date=PAST,
    )
    row = by_id(recent)[staff["ann"]]

    assert row["totalDays"] == 3
    assert row["totalHours"] == 24.0


def test_employees_with_no_rows_in_range_are_absent(db, staff):
    add(db, staff["ann"], PAST)
    db.commit()

    result = service.get_attendance_summary_by_employee(db, ORG)
    assert staff["bob"] not in by_id(result)


def test_other_organizations_are_excluded(db, staff):
    add(db, staff["ann"], PAST)
    outsider = PayrollEmployee(
        organization_id=2, name="Other Tenant", employee_code="X1",
        status=EmployeeStatus.ACTIVE.value,
    )
    db.add(outsider)
    db.flush()
    add(db, outsider.id, PAST, org_id=2)
    db.commit()

    result = service.get_attendance_summary_by_employee(db, ORG)

    assert result["total"] == 1
    assert "Other Tenant" not in {r["name"] for r in result["items"]}


def test_attendance_for_a_deleted_employee_is_kept_but_not_attributed(db, staff):
    """An attendance row whose employee no longer exists is still this org's
    data, so its day must still be counted -- dropping it would silently
    shrink the org's totals. But it must not be folded into a real employee;
    it gets a placeholder name, matching the old client behaviour of falling
    back to a placeholder when a record has no employee name."""
    add(db, staff["ann"], PAST)
    db.add(PayrollAttendanceRecord(
        organization_id=ORG, employee_id=9999, date=PAST, status="present",
    ))
    db.commit()

    result = service.get_attendance_summary_by_employee(db, ORG)
    rows = {r["employeeId"]: r for r in result["items"]}

    assert 9999 in rows
    assert rows[9999]["totalDays"] == 1
    assert rows[9999]["name"] == "Employee 9999"
    # Ann's own totals are unaffected by someone else's orphan row.
    assert rows[staff["ann"]]["totalDays"] == 1


# ── paging ──────────────────────────────────────────────────────────────

def test_paging_over_employees(db, organization):
    for i in range(7):
        emp = PayrollEmployee(
            organization_id=ORG, name=f"Emp{i:02d}", employee_code=f"E{i:02d}",
            status=EmployeeStatus.ACTIVE.value,
        )
        db.add(emp)
        db.flush()
        add(db, emp.id, PAST)
    db.commit()

    seen = []
    offset = 0
    while True:
        page = service.get_attendance_summary_by_employee(db, ORG, limit=3, offset=offset)
        seen.extend(r["employeeId"] for r in page["items"])
        if not page["hasMore"]:
            break
        offset += 3

    assert len(seen) == 7
    assert len(set(seen)) == 7


def test_total_reports_employee_count_not_row_count(db, organization):
    for i in range(3):
        emp = PayrollEmployee(
            organization_id=ORG, name=f"Emp{i}", employee_code=f"E{i}",
            status=EmployeeStatus.ACTIVE.value,
        )
        db.add(emp)
        db.flush()
        for d in range(5):
            add(db, emp.id, PAST - timedelta(days=d))
    db.commit()

    page = service.get_attendance_summary_by_employee(db, ORG, limit=1)

    assert page["total"] == 3
    assert len(page["items"]) == 1
    assert page["hasMore"] is True


def test_empty_org_returns_an_empty_page_not_an_error(db, organization):
    page = service.get_attendance_summary_by_employee(db, ORG)

    assert page["items"] == []
    assert page["total"] == 0
    assert page["hasMore"] is False


def test_page_totals_stay_full_when_a_page_is_loaded(db, staff):
    add(db, staff["ann"], PAST)
    add(db, staff["bob"], PAST)
    db.commit()

    page = service.get_attendance_summary_by_employee(db, ORG, limit=1, offset=1)

    assert len(page["items"]) == 1
    assert page["total"] == 2
    assert page["hasMore"] is False


# ── org-wide totals ─────────────────────────────────────────────────────

def test_totals_cover_every_employee_not_just_the_page(db, organization):
    """The stat cards sum every employee while the table is paged. Summing the
    page would under-report as soon as a second page exists."""
    for i in range(4):
        emp = PayrollEmployee(
            organization_id=ORG, name=f"Emp{i}", employee_code=f"E{i}",
            status=EmployeeStatus.ACTIVE.value,
        )
        db.add(emp)
        db.flush()
        add(db, emp.id, PAST, "present", hours="8")
        add(db, emp.id, PAST - timedelta(days=1), "leave", leave_type="unpaid")
    db.commit()

    page = service.get_attendance_summary_by_employee(db, ORG, limit=1)

    assert len(page["items"]) == 1
    assert page["total"] == 4
    assert page["hasMore"] is True
    assert page["totals"]["totalDays"] == 8       # 4 employees x 2 days
    assert page["totals"]["present"] == 4
    assert page["totals"]["leave"] == 4
    assert page["totals"]["unpaidLeaves"] == 4


def test_totals_match_the_sum_of_every_page(db, organization):
    for i in range(5):
        emp = PayrollEmployee(
            organization_id=ORG, name=f"Emp{i}", employee_code=f"E{i}",
            status=EmployeeStatus.ACTIVE.value,
        )
        db.add(emp)
        db.flush()
        add(db, emp.id, PAST, "present", hours="8")
    db.commit()

    first = service.get_attendance_summary_by_employee(db, ORG, limit=2, offset=0)
    rows = list(first["items"])
    while first["hasMore"]:
        first = service.get_attendance_summary_by_employee(
            db, ORG, limit=2, offset=first["offset"] + first["limit"],
        )
        rows.extend(first["items"])

    for field in ("totalDays", "present", "absent", "leave",
                  "unpaidLeaves", "paidLeaves"):
        assert sum(r[field] for r in rows) == first["totals"][field], field


def test_totals_are_zero_when_there_is_no_data(db, organization):
    page = service.get_attendance_summary_by_employee(db, ORG)

    assert page["totals"] == {
        "totalDays": 0, "present": 0, "absent": 0, "leave": 0,
        "unpaidLeaves": 0, "paidLeaves": 0,
    }


# ── server-side search ──────────────────────────────────────────────────

def test_search_matches_employee_name(db, staff):
    add(db, staff["ann"], PAST)
    add(db, staff["bob"], PAST)
    db.commit()

    result = service.get_attendance_summary_by_employee(db, ORG, search="ann")

    assert result["total"] == 1
    assert result["items"][0]["employeeId"] == staff["ann"]


def test_search_matches_department(db, staff):
    add(db, staff["ann"], PAST)
    add(db, staff["bob"], PAST)
    db.commit()

    result = service.get_attendance_summary_by_employee(db, ORG, search="Ops")

    assert result["total"] == 1
    assert result["items"][0]["employeeId"] == staff["bob"]


def test_search_is_case_insensitive(db, staff):
    add(db, staff["ann"], PAST)
    db.commit()

    assert service.get_attendance_summary_by_employee(db, ORG, search="ANN")["total"] == 1
    assert service.get_attendance_summary_by_employee(db, ORG, search="aNn")["total"] == 1


def test_search_with_no_match_is_empty_with_zero_totals(db, staff):
    add(db, staff["ann"], PAST)
    db.commit()

    result = service.get_attendance_summary_by_employee(db, ORG, search="nobody-here")

    assert result["items"] == []
    assert result["total"] == 0
    assert result["hasMore"] is False
    assert result["totals"]["totalDays"] == 0


def test_search_respects_the_date_range(db, staff):
    add(db, staff["ann"], PAST)
    add(db, staff["ann"], PAST - timedelta(days=200))
    db.commit()

    result = service.get_attendance_summary_by_employee(
        db, ORG, search="Ann", start_date=PAST - timedelta(days=5), end_date=PAST,
    )

    assert result["items"][0]["totalDays"] == 1


def test_search_does_not_match_another_tenant(db, staff):
    outsider = PayrollEmployee(
        organization_id=2, name="Ann", employee_code="X1",
        status=EmployeeStatus.ACTIVE.value,
    )
    db.add(outsider)
    db.flush()
    add(db, outsider.id, PAST, org_id=2)
    add(db, staff["bob"], PAST)
    db.commit()

    result = service.get_attendance_summary_by_employee(db, ORG, search="Ann")

    assert result["total"] == 0


# ── parity with the previous client-side implementation ─────────────────

def test_matches_the_old_client_side_aggregation(db, staff):
    """Replays the exact algorithm the Summary tab used, over the same rows,
    and asserts the server produces identical numbers."""
    raw = [
        # employee, date, status, leave_type, hours, check_in, check_out
        (staff["ann"], PAST,             "present", None,    "8",   "09:00", "18:00"),
        (staff["ann"], PAST - timedelta(1), "leave",  "unpaid", "8",   None,    None),
        (staff["ann"], PAST - timedelta(2), "present", None,  "8.5", "09:00", "17:30"),
        (staff["ann"], PAST - timedelta(3), "present", None,  None,   "10:00", "18:00"),
        (staff["ann"], PAST - timedelta(4), "absent",  None,   None,   None,    None),
        (staff["bob"], PAST,             "present", None,    "7.5", "08:30", "16:45"),
        (staff["bob"], PAST - timedelta(1), "leave",  "paid",  None,   None,    None),
        (staff["bob"], PAST - timedelta(2), "leave",  "sick",  None,   None,    None),
    ]
    for emp_id, day, status, leave_type, hours, ci, co in raw:
        add(db, emp_id, day, status, leave_type, hours, ci, co)
    db.commit()

    # ── the old browser-side implementation, verbatim ──
    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    def old(rows):
        acc = {}
        for r in rows:
            k = r["employee_id"]
            e = acc.setdefault(k, {
                "totalDays": 0, "present": 0, "absent": 0, "leave": 0,
                "unpaidLeaves": 0, "paidLeaves": 0, "totalHours": 0.0,
                "in": {}, "out": {},
            })
            if r["status"] == "present":
                e["present"] += 1
            elif r["status"] == "absent":
                e["absent"] += 1
            elif r["status"] == "leave":
                e["leave"] += 1
                if r["leave_type"] == "paid":
                    e["paidLeaves"] += 1
                elif r["leave_type"] in (None, "unpaid"):
                    e["unpaidLeaves"] += 1
            e["totalDays"] += 1
            e["totalHours"] += _num(r["hours"]) if r["hours"] else 0.0
            if r["check_in"]:
                e["in"][r["check_in"]] = e["in"].get(r["check_in"], 0) + 1
            if r["check_out"]:
                e["out"][r["check_out"]] = e["out"].get(r["check_out"], 0) + 1
        for e in acc.values():
            e["avgCheckIn"] = sorted(e["in"].items(), key=lambda kv: -kv[1])[0][0] if e["in"] else ""
            e["avgCheckOut"] = sorted(e["out"].items(), key=lambda kv: -kv[1])[0][0] if e["out"] else ""
            e["totalHours"] = round(e["totalHours"], 2)
            del e["in"], e["out"]
        return acc

    expected = old([
        {"employee_id": e, "status": s, "leave_type": lt, "hours": h,
         "check_in": ci, "check_out": co}
        for e, _d, s, lt, h, ci, co in raw
    ])

    actual = by_id(service.get_attendance_summary_by_employee(db, ORG))

    for emp_id, want in expected.items():
        got = actual[emp_id]
        for field in ("totalDays", "present", "absent", "leave",
                      "unpaidLeaves", "paidLeaves", "totalHours",
                      "avgCheckIn", "avgCheckOut"):
            assert got[field] == want[field], f"emp {emp_id} {field}: {got[field]!r} != {want[field]!r}"


# ── attendance_calc: the one set of day codes and totals every attendance screen uses ──

def test_day_codes_match_what_payroll_counts():
    from types import SimpleNamespace as NS
    from app.modules.payroll import attendance_calc as C
    mon, sat = date(2026, 1, 5), date(2026, 1, 10)
    cat = NS(expected_hours=8, minimum_hours=4, grace_time_minutes=10)
    rec = lambda **kw: NS(**{"status": "present", "hours": "8", "leave_type": None, "is_half_day": False, **kw})
    code = lambda r, d=mon, **kw: C.day_cell(r, d, category=cat, **kw)["code"]
    assert code(rec()) == "P" and code(rec(hours="")) == "P"
    # The half-day rule (2026-12-31): expected 8 h less 10 min grace = full day; 4 h (minimum) to under that = half day; under 4 h = absent.
    assert code(rec(hours="7.84")) == "P" and code(rec(hours="7.5")) == "HD" and code(rec(hours="4")) == "HD"
    assert code(rec(hours="3.5")) == "A" and code(rec(is_half_day=True)) == "HD" and code(rec(hours="12", is_half_day=True)) == "HD"
    # Bug 3 (2027-01-01): work on a weekly off / holiday is shown as WW / HW (holiday wins), never half or absent.
    assert code(rec(hours="2"), sat) == "WW" and code(rec(hours="2"), holiday=True) == "HW", "work on an off day is never deducted"
    assert code(rec(hours="2"), sat, holiday=True) == "HW"
    assert code(rec(status="absent")) == "A"
    assert [code(rec(status="leave", leave_type=t)) for t in ("paid", "sick", "casual", "unpaid", None)] == ["L", "L", "L", "UL", "UL"]
    assert code(None) == "" and code(None, sat) == "WO" and code(None, holiday=True) == "H"
    assert code(None, sat, holiday=True) == "H" and code(rec(), sat) == "WW", "a saved record wins over an off day (shown as off-day work)"
    assert code(None, sat, today=mon) == "" and code(None, sat, employed=False) == ""
    short = lambda h: C.day_cell(rec(hours=h), mon, category=cat)["shortMinutes"]
    assert short("7.84") == 0 and short("7.5") == 30, "within the grace time is a full day"
    assert C.day_cell(rec(hours="1"), mon, category=None)["code"] == "P"


def test_day_codes_follow_the_working_hours_given():
    """Plan C (2026-12-29): with `hours` (the Working hours switch) the day is judged against those minutes, not the category's."""
    from types import SimpleNamespace as NS
    from app.modules.payroll import attendance_calc as C
    mon = date(2026, 1, 5)
    part = NS(expected_hours=4, minimum_hours=2, grace_time_minutes=10)
    rec = lambda h: NS(status="present", hours=h, leave_type=None, is_half_day=False)
    standard = {"expectedMinutes": 480, "minimumMinutes": 240, "graceMinutes": 10}
    assert C.day_cell(rec("4"), mon, category=part)["code"] == "P"                      # the category's 4 h full day
    assert C.day_cell(rec("3"), mon, category=part)["code"] == "HD"                     # the category's 2 h minimum to 4 h
    assert C.day_cell(rec("1.5"), mon, category=part)["code"] == "A"                    # under the category's 2 h minimum
    assert C.day_cell(rec("3"), mon, category=part, hours=standard)["code"] == "A"      # under the standard day's 4 h minimum
    assert C.day_cell(rec("7"), mon, category=part, hours=standard)["code"] == "HD"
    assert C.day_cell(rec("7"), mon, category=part, hours=standard)["shortMinutes"] == 60
    assert C.day_cell(rec("7.9"), mon, category=part, hours=standard)["code"] == "P", "within the standard grace"
    assert C.day_cell(rec("7.9"), mon, category=part, hours=standard)["shortMinutes"] == 0
    assert C.category_hours(part) == {"expectedMinutes": 240, "minimumMinutes": 120, "graceMinutes": 10}


def test_row_day_and_grand_totals_reconcile():
    from app.modules.payroll import attendance_calc as C
    grid = [["P", "A", "L", ""], ["HD", "P", "UL", "WO"], ["H", "P", "P", "P"]]
    cells = [[{"code": c, "workedMinutes": 480 if c == "P" else 0} for c in row] for row in grid]
    total = lambda seq: __import__("functools").reduce(C.add_cell, seq, C.empty_totals())
    rows, cols, grand = [total(r) for r in cells], [total(c) for c in zip(*cells)], total(c for r in cells for c in r)
    for key in grand:
        assert sum(r[key] for r in rows) == sum(c[key] for c in cols) == grand[key]
    assert grand["P"] == 5 and grand["workedMinutes"] == 2400


def test_clock_times_and_working_days_per_country():
    from app.modules.payroll import attendance_calc as C
    assert C.worked_from_clock("09:00", "18:00", 60) == 480 and C.worked_from_clock("22:00", "06:00", 30) == 450
    assert C.worked_from_clock("09:00", "", 0) is None and C.clock_minutes("25:00") is None
    hol = {date(2026, 1, 26): {"IN"}, date(2026, 1, 1): {""}}
    days = lambda c: len(C.working_days(date(2026, 1, 1), date(2026, 1, 31), (5, 6), c, hol))
    assert (days("IN"), days("AU")) == (20, 21)
    assert C.category_key("Part-time") == "part_time" and C.category_key(None) == "full_time"


# ── attendance_service: preview (Bulk / Upload) and the Summary grid ──

JAN = (date(2026, 1, 5), date(2026, 1, 11))                       # Monday to Sunday


@pytest.fixture()
def leave_sync_off(monkeypatch):
    """Saving a leave day also writes a leave request, whose code generator needs Postgres (pg_advisory_xact_lock)."""
    monkeypatch.setattr(service, "_sync_attendance_to_leave", lambda *a, **k: None)


def _worker(db, org_id, code, country="IN", **kw):
    e = PayrollEmployee(organization_id=org_id, name=f"Emp {code}", employee_code=code, country_code=country, compliance_fields={},
                        status=kw.pop("status", "Active"), **kw)
    db.add(e)
    db.commit()
    return e


def _overtime_policy(db, org_id, **rule):
    from app.modules.payroll.policy.schemas import PayrollPolicyUpdate
    from app.modules.payroll.policy.service import get_active_policy, update_policy
    rule = {"enabled": True, "approvalRequired": False, "minimumOvertimeMinutes": 0, "overtimeHourlyRates": {"INR": "250"}, **rule}
    update_policy(db, get_active_policy(db, org_id).id, PayrollPolicyUpdate(overtimeRule=rule), org_id)


def _weekly_pack(monkeypatch):
    """Overtime counted per week comes only from a country pack's own weekly threshold now (the policy counts above the standard day)."""
    from app.modules.payroll import overtime_service
    monkeypatch.setattr(overtime_service, "_pack_rate_map", lambda db, country, on: {"ot_weekly_threshold_hours": "40"})


def _request(rows, **kw):
    from app.modules.payroll.schemas import BulkAttendanceRequest
    return BulkAttendanceRequest(records=[{"employeeId": e, "date": d.isoformat(), **r} for e, d, r in rows], **kw)


def _week_rows(emp_id, hours=("10", "8", "3", "9")):
    mon = JAN[0]
    rows = [(emp_id, mon + timedelta(days=i), {"status": "present", "hours": h}) for i, h in enumerate(hours)]
    return rows + [(emp_id, mon + timedelta(days=4), {"status": "leave", "leaveType": "unpaid"})]


CELL_FIELDS = ("code", "workedMinutes", "shortMinutes", "halfDay", "leaveType", "overtimeMinutes", "onHoliday", "onWeeklyOff")


@pytest.mark.parametrize("basis, ot", [("daily", 180), ("weekly", 0)])
def test_bulk_upload_save_and_grid_give_the_same_day(db, organization, leave_sync_off, monkeypatch, basis, ot):
    from app.modules.payroll import attendance_service as S
    e = _worker(db, ORG, "G1")
    if basis == "weekly":
        _weekly_pack(monkeypatch)
    _overtime_policy(db, ORG)
    rows = _week_rows(e.id)
    bulk = S.preview_attendance(db, _request(rows), ORG)
    upload = S.preview_attendance(db, _request(rows, source="csv_import"), ORG)
    assert bulk == upload and bulk["canSave"] and not bulk["errors"]
    assert db.query(PayrollAttendanceRecord).count() == 0, "a preview writes nothing"
    assert [r["code"] for r in bulk["rows"]] == ["P", "P", "A", "P", "UL"]          # 3 h is under the 4 h minimum
    assert bulk["totals"]["overtimeMinutes"] == ot and bulk["totals"]["workedMinutes"] == 1800
    emp = bulk["employees"][0]
    assert (emp["workingDays"], emp["expectedMinutes"], emp["rule"]["overtime"]["state"]) == (5, 2400, "ON")

    service.bulk_save_attendance(db, _request(rows), ORG)
    grid = S.attendance_grid(db, ORG, *JAN)
    by_day = dict(zip((d["date"] for d in grid["days"]), grid["items"][0]["cells"]))
    for row in bulk["rows"]:
        assert {f: row[f] for f in CELL_FIELDS} == {f: by_day[row["date"]][f] for f in CELL_FIELDS}
    assert {r["action"] for r in S.preview_attendance(db, _request(rows), ORG)["rows"]} == {"same"}


def test_weekly_overtime_is_shown_once_and_uses_saved_days(db, organization, monkeypatch):
    from app.modules.payroll import attendance_service as S
    e = _worker(db, ORG, "W1")
    _weekly_pack(monkeypatch)
    _overtime_policy(db, ORG)
    mon = JAN[0]
    service.bulk_save_attendance(db, _request([(e.id, mon + timedelta(days=i), {"hours": "9"}) for i in range(4)]), ORG)
    res = S.preview_attendance(db, _request([(e.id, mon + timedelta(days=4), {"hours": "9"})]), ORG)
    assert res["rows"][0]["overtimeMinutes"] == 300 and res["rows"][0]["overtimeUnits"] == [
        {"unit": "week", "key": mon.isoformat(), "minutes": 300, "status": "not_required", "approvedMinutes": 0}]
    service.bulk_save_attendance(db, _request([(e.id, mon + timedelta(days=4), {"hours": "9"})]), ORG)
    grid = S.attendance_grid(db, ORG, *JAN)
    assert [c["overtimeMinutes"] for c in grid["items"][0]["cells"]] == [0, 0, 0, 0, 300, 0, 0]


def test_grid_totals_reconcile_and_do_not_depend_on_the_page(db, organization, leave_sync_off):
    from app.modules.payroll import attendance_service as S
    _overtime_policy(db, ORG, approvalRequired=True)
    emps = [_worker(db, ORG, f"T{i}") for i in range(5)]
    service.bulk_save_attendance(db, _request([r for e in emps[:4] for r in _week_rows(e.id)]), ORG)
    pages = [S.attendance_grid(db, ORG, *JAN, page=p, page_size=2) for p in (1, 2, 3)]
    items = [i for p in pages for i in p["items"]]
    assert [len(p["items"]) for p in pages] == [2, 2, 1] and [p["hasMore"] for p in pages] == [True, True, False]
    assert pages[0]["totals"] == pages[2]["totals"] and pages[0]["total"] == 5
    for key in items[0]["totals"]:
        assert sum(i["totals"][key] for i in items) == sum(d["totals"][key] for d in pages[0]["days"]) == pages[0]["totals"][key], key
    assert pages[0]["totals"]["NR"] == 5, "only the employee without records has unrecorded working days"
    assert sum(pages[0]["totals"][c] for c in S.STATUS_FILTERS if c != "OT") == 5 * 7
    assert items[0]["cells"][0]["overtimeUnits"][0]["status"] == "pending"
    from app.modules.payroll import overtime_service
    overtime_service.decide_overtime(db, ORG, None, [{"employeeId": items[0]["employeeId"], "unit": "day", "key": JAN[0].isoformat(),
                                                      "action": "approve", "overtimeMinutes": 120}])
    unit = S.attendance_grid(db, ORG, *JAN)["items"][0]["cells"][0]["overtimeUnits"][0]
    assert (unit["status"], unit["approvedMinutes"]) == ("approved", 120)


def test_grid_overtime_is_what_payroll_lists(db, organization, leave_sync_off):
    from app.modules.payroll import attendance_service as S
    from app.modules.payroll import overtime_service
    e = _worker(db, ORG, "P1")
    _overtime_policy(db, ORG)
    service.bulk_save_attendance(db, _request(_week_rows(e.id) + [(e.id, JAN[1], {"hours": "9", "overtimeMinutes": 0})]), ORG)
    listed = overtime_service.list_overtime(db, ORG, *JAN)["items"]
    assert sum(i["overtimeMinutes"] for i in listed) == S.attendance_grid(db, ORG, *JAN)["totals"]["overtimeMinutes"] == 180


def test_grid_uses_each_countrys_own_holidays(db, organization):
    from app.modules.payroll import attendance_service as S
    from app.modules.payroll.models import PayrollHoliday
    for code in ("IN", "AU"):
        _worker(db, ORG, code, country=code)
    db.add_all([PayrollHoliday(organization_id=ORG, date=JAN[0], name="India day", country="IN"),
                PayrollHoliday(organization_id=ORG, date=JAN[0] + timedelta(days=1), name="Australia day", country="AU")])
    db.commit()
    grid = S.attendance_grid(db, ORG, *JAN)
    codes = {i["country"]: [c["code"] for c in i["cells"]][:3] for i in grid["items"]}
    assert codes == {"IN": ["H", "", ""], "AU": ["", "H", ""]}
    assert [i["workingDays"] for i in grid["items"]] == [4, 4]
    assert grid["days"][0]["holidays"] == [{"name": "India day", "country": "IN"}]
    assert [i["country"] for i in S.attendance_grid(db, ORG, *JAN, country="AU")["items"]] == ["AU"]


def test_grid_filters_people_and_never_leaves_the_organization(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import attendance_service as S
    a = _worker(db, ORG, "A1", department="Ops", employment_type="Part-time")
    gone = _worker(db, ORG, "B1", status="Inactive")
    _worker(db, ORG, "C1", status="Inactive")
    late = _worker(db, ORG, "D1", date_of_joining=JAN[0] + timedelta(days=2))
    _worker(db, ORG, "E1", date_of_joining=JAN[1] + timedelta(days=1))
    other = _worker(db, ORG + 1, "X1")
    add(db, gone.id, JAN[0], status="absent")
    add(db, other.id, JAN[0], org_id=ORG + 1)
    db.commit()
    ids = lambda **kw: [i["employeeId"] for i in S.attendance_grid(db, ORG, *JAN, **kw)["items"]]
    assert ids() == [a.id, gone.id, late.id], "active and employed in the range, or with a record in it"
    assert ids(search="a1") == ids(department="Ops") == ids(employment_type="part_time") == [a.id]
    assert ids(status="A") == [gone.id] and ids(status="nr") == [a.id, gone.id, late.id] and ids(status="OT") == []
    assert ids(employee_ids=[other.id, late.id]) == [late.id]
    cells = S.attendance_grid(db, ORG, *JAN, employee_ids=[late.id])["items"][0]
    assert [c["notRecorded"] for c in cells["cells"]] == [False, False, True, True, True, False, False] and cells["workingDays"] == 3
    res = S.preview_attendance(db, _request([(other.id, JAN[0], {"hours": "8"})]), ORG)
    assert res["errors"][0]["reason"] == "No matching employee found" and not res["canSave"]
    for bad in ({"status": "ZZ"}, {"end": JAN[0] + timedelta(days=92)}, {"end": JAN[0] - timedelta(days=1)}):
        with pytest.raises(BadRequestException):
            S.attendance_grid(db, ORG, JAN[0], bad.pop("end", JAN[1]), **bad)
    assert len(S.attendance_grid(db, ORG, JAN[0], JAN[0] + timedelta(days=91))["days"]) == 92


def test_grid_groups_present_and_leave_and_carries_what_an_edit_must_keep(db, organization, leave_sync_off):
    from app.modules.payroll import attendance_service as S
    half, away, none = _worker(db, ORG, "G1"), _worker(db, ORG, "G2"), _worker(db, ORG, "G3")
    service.bulk_save_attendance(db, _request([
        (half.id, JAN[0], {"hours": "2", "bonus": 25}), (away.id, JAN[0], {"status": "leave", "leaveType": "unpaid"}), (none.id, JAN[0], {"status": "absent"})]), ORG)
    ids = lambda status: [i["employeeId"] for i in S.attendance_grid(db, ORG, *JAN, status=status)["items"]]
    # 2 h is under the 4 h minimum: the day counts as absent (half-day rule 2026-12-31), the record is still a present one with its hours.
    assert ids("P") == ids("PRESENT") == ids("HD") == [] and sorted(ids("A")) == sorted([half.id, none.id])
    assert ids("LEAVE") == ids("UL") == [away.id] and ids("L") == []
    grid = S.attendance_grid(db, ORG, *JAN)
    one_a_page = S.attendance_grid(db, ORG, *JAN, page_size=1)["totals"]
    for key in ("workingDays", "expectedMinutes"):
        assert grid["totals"][key] == one_a_page[key] == sum(i[key] for i in grid["items"]) > 0     # every employee, whatever the page
    cells = [i["cells"][0]["record"] for i in grid["items"]]
    assert float(cells[0]["bonus"]) == 25 and "rewards" not in cells[0] and "bonus" not in cells[1]


def test_preview_counts_the_chosen_period_and_shows_approvals_and_the_base(db, organization):
    """The screen sends a long list in several requests: working days must not depend on which rows are in one request."""
    from app.modules.payroll import attendance_service as S
    from app.modules.payroll import overtime_service
    from app.modules.payroll.schemas import AttendancePreviewRequest
    e = _worker(db, ORG, "Q1")
    _overtime_policy(db, ORG, approvalRequired=True)
    rows = _request([(e.id, JAN[0], {"hours": "10"})])
    ask = lambda **kw: S.preview_attendance(db, AttendancePreviewRequest(records=rows.records, **kw), ORG)
    assert ask()["employees"][0]["workingDays"] == 1
    res = ask(periodStart=JAN[0], periodEnd=JAN[1])
    assert res["employees"][0]["workingDays"] == 5 and res["employees"][0]["expectedMinutes"] == 5 * 480
    ot = res["employees"][0]["rule"]["overtime"]
    assert (ot["rateSource"], ot["currency"], ot["hourlyRate"]) == ("organisation", "INR", "250.00") and "base" not in ot
    assert ot["thresholdLabel"] == "Standard working day" and res["employees"][0]["rule"]["minimumMinutes"] >= 0   # where overtime starts
    assert res["rows"][0]["overtimeUnits"][0]["status"] == "pending"
    overtime_service.decide_overtime(db, ORG, None, [{"employeeId": e.id, "unit": "day", "key": JAN[0].isoformat(), "action": "approve", "overtimeMinutes": 120}])
    assert (ask()["rows"][0]["overtimeUnits"][0]["status"], ask()["rows"][0]["overtimeUnits"][0]["approvedMinutes"]) == ("approved", 120)
    for bad in ({"periodStart": JAN[1], "periodEnd": JAN[0]}, {"periodStart": date(2000, 1, 1), "periodEnd": JAN[1]}):
        with pytest.raises(ValueError):
            AttendancePreviewRequest(records=rows.records, **bad)


def test_preview_explains_each_bad_row_and_saves_nothing(db, organization):
    from app.modules.payroll import attendance_service as S
    e, gone = _worker(db, ORG, "R1"), _worker(db, ORG, "R2", status="Inactive")
    mon, future = JAN[0], TODAY + timedelta(days=3)
    rows = [(e.id, mon, {"hours": "8"}), (e.id, mon, {"hours": "7"}), (gone.id, mon, {}), (e.id, mon + timedelta(days=1), {"hours": "abc"}),
            (e.id, mon + timedelta(days=2), {"hours": "25"}), (e.id, mon + timedelta(days=3), {"status": "holiday"})]
    res = S.preview_attendance(db, _request(rows), ORG)
    assert [(x["row"], x["field"]) for x in res["errors"]] == [(1, "date"), (2, "employee"), (3, "hours"), (4, "hours"), (5, "status")]
    assert [r["row"] for r in res["rows"]] == [0] and res["canSave"]
    res = S.preview_attendance(db, _request(rows[:1] + [(e.id, future, {"hours": "8"})]), ORG)
    assert res["errors"][0]["blocking"] and not res["canSave"], "the save refuses everything when one date is in the future"
    clock = S.preview_attendance(db, _request([(e.id, mon, {"checkIn": "09:00", "checkOut": "18:30", "breakMinutes": 60})]), ORG)["rows"][0]
    assert (clock["hours"], clock["hoursFromClock"], clock["workedMinutes"]) == ("8.5", True, 510)
    assert db.query(PayrollAttendanceRecord).count() == 0


def test_preview_respects_the_mode_the_source_switch_and_locked_runs(db, organization, monkeypatch):
    from app.core.exceptions import ForbiddenException
    from app.modules.payroll import attendance_service as S
    from app.modules.payroll.policy.models import PolicyIntegration
    e = _worker(db, ORG, "M1")
    row = [(e.id, JAN[0], {"hours": "8"})]
    service.bulk_save_attendance(db, _request(row), ORG)
    changed = [(e.id, JAN[0], {"hours": "6"})]
    kept = S.preview_attendance(db, _request(changed, mode="fill_empty"), ORG)["rows"][0]
    assert (kept["action"], kept["hours"]) == ("kept", "8")
    assert S.preview_attendance(db, _request(changed), ORG)["rows"][0]["action"] == "update"
    run = {"runId": 1, "runCode": "R-1", "status": "Paid", "periodStart": date(2026, 1, 1), "periodEnd": date(2026, 1, 31), "employeeIds": [e.id]}
    monkeypatch.setattr(service, "_attendance_runs_covering", lambda *a, **k: [run])
    res = S.preview_attendance(db, _request(changed), ORG)
    assert not res["canSave"] and "already Paid" in res["errors"][0]["reason"]
    assert S.preview_attendance(db, _request(row), ORG)["canSave"], "saving the same values again is allowed"
    db.query(PolicyIntegration).filter_by(category="attendance", provider_key="csv_import").one().enabled = False
    db.commit()
    with pytest.raises(ForbiddenException):
        S.preview_attendance(db, _request(row, source="csv_import"), ORG)


def test_overtime_state_is_explained_and_country_managed_is_left_alone(db, organization):
    from app.modules.payroll import attendance_service as S
    india, saudi = _worker(db, ORG, "S1"), _worker(db, ORG, "S2", country="SA")
    rows = [(i, JAN[0], {"hours": "12"}) for i in (india.id, saudi.id)]
    states = lambda: [e["rule"]["overtime"]["state"] for e in S.preview_attendance(db, _request(rows), ORG)["employees"]]
    _overtime_policy(db, ORG)
    assert states() == ["ON", "COUNTRY_MANAGED"]
    _overtime_policy(db, ORG, overtimeHourlyRates={})
    assert states()[0] == "RULE_NOT_CONFIGURED"
    _overtime_policy(db, ORG, enabled=False)
    assert states()[0] == "OFF"


def test_future_days_are_blank_and_not_counted(db, organization):
    from app.modules.payroll import attendance_service as S
    e = _worker(db, ORG, "F1")
    add(db, e.id, TODAY + timedelta(days=2))
    db.commit()
    today = service._org_today(db, ORG)
    grid = S.attendance_grid(db, ORG, today + timedelta(days=1), today + timedelta(days=5))
    assert all(d["future"] for d in grid["days"]) and grid["total"] == 1
    assert not any(v for k, v in grid["totals"].items() if k not in ("employees", "workingDays", "expectedMinutes"))


@pytest.mark.parametrize("days", [1, 31, 92])
def test_grid_pdf_is_made_for_any_length_and_name(db, organization, leave_sync_off, days):
    from app.modules.payroll import attendance_service as S
    e = _worker(db, ORG, "Z1")
    e.name = "Łukasz <b>& Żółć"
    db.commit()
    service.bulk_save_attendance(db, _request(_week_rows(e.id)), ORG)
    assert S.attendance_grid_pdf(db, ORG, JAN[0], JAN[0] + timedelta(days=days - 1)).startswith(b"%PDF")
