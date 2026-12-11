"""A statutory profile version effective today can be corrected the same day without an effective-date change: it is edited in place
(not refused as 'overlaps existing record #N'), earlier facts carry forward, the history stays one record, and the audit trail holds
the old values. A later effective date still creates a new version. Synthetic data; lazy app.* imports."""
import time
from datetime import date

import pytest

from tests.test_hong_kong_registration_to_payroll_http import _register, http  # noqa: F401  (fixtures)


def _employee(http, db):
    headers, _user = _register(http, db, "Hong Kong", "same-day@muster-ltd.example")
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "HK-SD1", "name": "Wong Siu Ming", "email": "wong-sd@muster-ltd.example", "countryCode": "HK",
        "dateOfJoining": "2025-01-06", "dateOfBirth": "1990-03-03", "ctc": "360000", "basic": "360000",
        "complianceFields": {"hkid": "A123456(3)", "mpf_member_account": "MB-1"}})
    assert r.status_code in (200, 201), r.text
    return headers, r.json()["id"]


def test_same_day_edit_of_the_current_version_is_applied_in_place(http, db):
    from app.modules.payroll.models import EmployeeStatutoryProfile

    headers, emp_id = _employee(http, db)
    today = date.today().isoformat()
    url = f"/api/payroll/employees/{emp_id}/statutory-profile"
    first = http.post(url, headers=headers, json={"countryCode": "HK", "effectiveFrom": today, "reason": "initial",
                                                  "hkgEmploymentRelationship": "EMPLOYEE", "hkgMpfExemptionCode": "NONE",
                                                  "hkgPayBasis": "MONTHLY"})
    assert first.status_code == 200, first.text
    second = http.post(url, headers=headers, json={"countryCode": "HK", "effectiveFrom": today, "reason": "add hours",
                                                   "hkgContractualWeeklyHours": "44"})
    assert second.status_code == 200, second.text                       # used to be 400: "overlaps existing ... record #N"
    assert second.json()["id"] == first.json()["id"]                    # the same record, edited
    rows = db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == emp_id).all()
    assert len(rows) == 1 and rows[0].effective_to is None
    history = http.get(url + "/history", headers=headers).json()
    assert len(history) == 1
    assert str(history[0]["hkgContractualWeeklyHours"]).startswith("44")        # the new fact is saved
    assert history[0]["hkgPayBasis"] == "MONTHLY" and history[0]["hkgMpfExemptionCode"] == "NONE"   # earlier facts carried forward


def test_a_later_effective_date_still_creates_a_new_version(http, db):
    headers, emp_id = _employee(http, db)
    url = f"/api/payroll/employees/{emp_id}/statutory-profile"
    base = {"countryCode": "HK", "hkgEmploymentRelationship": "EMPLOYEE", "hkgMpfExemptionCode": "NONE", "hkgPayBasis": "MONTHLY"}
    assert http.post(url, headers=headers, json={**base, "effectiveFrom": "2025-01-06"}).status_code == 200
    assert http.post(url, headers=headers, json={**base, "effectiveFrom": "2025-06-01", "hkgContractualWeeklyHours": "44"}).status_code == 200
    assert len(http.get(url + "/history", headers=headers).json()) == 2
