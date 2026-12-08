"""Country filter on the Attendance reads and holiday writes (2026-12-07).

The Attendance page's country dropdown narrows Records / Summary / exports
through an optional `country` parameter. An employee's country is their own
country_code, else the organization's country (the same rule the roster and
the payroll run's attendance check use), and UK/GB are the same country.
"""
from datetime import date, timedelta

import pytest

from app.modules.payroll import service
from app.modules.payroll.models import (
    EmployeeStatus,
    PayrollAttendanceRecord,
    PayrollEmployee,
    PayrollHoliday,
)

PAST = date.today() - timedelta(days=10)


@pytest.fixture()
def org_country(monkeypatch):
    """The org's own country is IN (employees with no country_code are IN)."""
    monkeypatch.setattr(service, "_resolve_org_country", lambda db, organization_id=None, **k: "IN")


@pytest.fixture()
def staff(db, organization, org_country):
    def emp(name, code, country, status=EmployeeStatus.ACTIVE.value):
        row = PayrollEmployee(organization_id=organization.id, name=name, employee_code=code,
                              country_code=country, status=status, compliance_fields={})
        db.add(row)
        db.flush()
        return row.id

    ids = {
        "in_own": emp("Asha", "E1", "IN"),
        "in_default": emp("Bala", "E2", None),        # no country -> the org's (IN)
        "uk": emp("Clare", "E3", "UK"),
        "inactive_uk": emp("Dev", "E4", "UK", EmployeeStatus.INACTIVE.value),
    }
    for emp_id in ids.values():
        db.add(PayrollAttendanceRecord(organization_id=organization.id, employee_id=emp_id,
                                       date=PAST, status="present"))
    db.commit()
    return ids


def _ids(rows):
    return {r["employeeId"] for r in rows}


def test_no_country_means_every_employee(db, organization, staff):
    res = service.get_attendance_summary_by_employee(db, organization.id)
    assert res["total"] == 4
    assert res["totals"]["totalDays"] == 4


def test_summary_counts_only_the_selected_country(db, organization, staff):
    res = service.get_attendance_summary_by_employee(db, organization.id, country="IN")
    assert _ids(res["items"]) == {staff["in_own"], staff["in_default"]}
    assert res["total"] == 2
    assert res["totals"]["present"] == 2


def test_uk_and_gb_are_the_same_country(db, organization, staff):
    uk = service.get_attendance_summary_by_employee(db, organization.id, country="UK")
    gb = service.get_attendance_summary_by_employee(db, organization.id, country="gb")
    assert _ids(uk["items"]) == _ids(gb["items"]) == {staff["uk"], staff["inactive_uk"]}


def test_country_with_no_employees_is_empty_not_everyone(db, organization, staff):
    res = service.get_attendance_summary_by_employee(db, organization.id, country="NZ")
    assert res["total"] == 0 and res["items"] == []
    assert service.get_attendance_records(db, organization.id, country="NZ") == []
    assert service.get_attendance_records_page(db, organization.id, country="NZ")["total"] == 0


def test_country_combines_with_search(db, organization, staff):
    res = service.get_attendance_summary_by_employee(db, organization.id, country="IN", search="Asha")
    assert _ids(res["items"]) == {staff["in_own"]}


def test_record_list_and_page_follow_the_country(db, organization, staff):
    rows = service.get_attendance_records(db, organization.id, country="UK")
    assert {r["employee_id"] for r in rows} == {staff["uk"], staff["inactive_uk"]}
    page = service.get_attendance_records_page(db, organization.id, country="IN")
    assert page["total"] == 2
    assert page["firstDate"] == PAST and page["lastDate"] == PAST


def test_country_filter_stays_inside_the_organization(db, organization, staff, org_country):
    from app.modules.organizations.models import Organization

    other = Organization(organization_name="Other", organization_code="OTHER")
    db.add(other)
    db.flush()
    stranger = PayrollEmployee(organization_id=other.id, name="Eve", employee_code="X1",
                               country_code="IN", status=EmployeeStatus.ACTIVE.value, compliance_fields={})
    db.add(stranger)
    db.flush()
    db.add(PayrollAttendanceRecord(organization_id=other.id, employee_id=stranger.id, date=PAST, status="present"))
    db.commit()
    res = service.get_attendance_summary_by_employee(db, organization.id, country="IN")
    assert stranger.id not in _ids(res["items"])


def test_roster_reports_each_employees_status(db, organization, staff):
    roster = {r["id"]: r for r in service.get_employee_roster(db, organization.id)}
    assert roster[staff["inactive_uk"]]["status"] == EmployeeStatus.INACTIVE.value
    assert roster[staff["in_default"]]["country_code"] == "IN"


# ── holidays ────────────────────────────────────────────────────────────

@pytest.fixture()
def payroll_countries(monkeypatch):
    import app.modules.billing.jurisdiction_entitlement as ent

    monkeypatch.setattr(ent, "org_payroll_countries", lambda db, organization_id: ["IN", "GB"])


def test_holidays_can_be_added_for_a_second_payroll_country(db, organization, payroll_countries):
    from app.modules.payroll.schemas import HolidayCreate

    rows = service.bulk_upsert_holidays(
        db, organization.id, [HolidayCreate(date=date(2026, 12, 26), name="Boxing Day")], country="GB")
    assert [r.country for r in rows] == ["UK"]
    assert rows[0].category == "Company"


def test_holidays_for_a_country_without_payroll_are_refused(db, organization, payroll_countries):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.schemas import HolidayCreate

    with pytest.raises(BadRequestException):
        service.bulk_upsert_holidays(db, organization.id, [HolidayCreate(date=date(2026, 12, 26), name="X")],
                                     country="NZ")
    assert db.query(PayrollHoliday).count() == 0


def test_holiday_list_matches_uk_and_gb(db, organization, monkeypatch):
    monkeypatch.setattr(service, "ensure_holidays_seeded", lambda *a, **k: None)
    db.add(PayrollHoliday(organization_id=organization.id, date=date(2026, 12, 26), name="Boxing Day", country="UK"))
    db.commit()
    assert [h.name for h in service.list_holidays(db, organization.id, year=2026, country="GB")] == ["Boxing Day"]


def test_several_countries_at_once(db, organization, staff):
    res = service.get_attendance_summary_by_employee(db, organization.id, country="NZ, UK")
    assert _ids(res["items"]) == {staff["uk"], staff["inactive_uk"]}
