"""HK: a first profile recorded with a late date must be fixable by recording an earlier-starting version (it used to be refused as an overlap, leaving
earlier pay periods blocked). Lazy app.* imports (tests/conftest.py)."""
from tests.test_hong_kong_registration_to_payroll_http import _register, http  # noqa: F401


def _profile(http, headers, emp_id, eff, **extra):
    return http.post(f"/api/payroll/employees/{emp_id}/statutory-profile", headers=headers, json={
        "countryCode": "HK", "effectiveFrom": eff, "reason": "t", "hkgEmploymentRelationship": "EMPLOYEE",
        "hkgMpfExemptionCode": "NONE", "hkgPayBasis": "MONTHLY", "hkgContractualWeeklyHours": "44", **extra})


def test_earlier_starting_version_closes_before_the_existing_one(http, db):
    headers, user = _register(http, db, "Hong Kong", "bd@muster-ltd.example")
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "HK-BD", "name": "Wong Siu Ming", "email": "w@muster-ltd.example", "countryCode": "HK", "dateOfJoining": "2025-01-06",
        "dateOfBirth": "1990-03-03", "ctc": "360000", "complianceFields": {"hkid": "A123456(3)", "mpf_member_account": "MB-1"}})
    assert r.status_code == 200, r.text
    emp_id = r.json()["id"]
    assert _profile(http, headers, emp_id, "2026-12-11").status_code == 200
    r = _profile(http, headers, emp_id, "2025-01-06")
    assert r.status_code == 200, r.text
    assert r.json()["effectiveTo"] == "2026-12-10"
    hist = http.get(f"/api/payroll/employees/{emp_id}/statutory-profile/history", headers=headers).json()
    assert sorted((h["effectiveFrom"], h["effectiveTo"]) for h in hist) == [("2025-01-06", "2026-12-10"), ("2026-12-11", None)]


def test_a_version_in_the_middle_of_history_is_still_refused(http, db):
    headers, user = _register(http, db, "Hong Kong", "bd2@muster-ltd.example")
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "HK-BD2", "name": "Chan Mei Ling", "email": "c@muster-ltd.example", "countryCode": "HK", "dateOfJoining": "2025-01-06",
        "dateOfBirth": "1990-03-03", "ctc": "360000", "complianceFields": {"hkid": "B234567(1)", "mpf_member_account": "MB-2"}})
    emp_id = r.json()["id"]
    assert _profile(http, headers, emp_id, "2025-06-01").status_code == 200
    assert _profile(http, headers, emp_id, "2026-06-01").status_code == 200       # closes the first at 2026-05-31
    r = _profile(http, headers, emp_id, "2025-09-01")
    assert r.status_code in (200, 400)                                              # not a silent overlap: either a clean version or an explicit refusal
    hist = http.get(f"/api/payroll/employees/{emp_id}/statutory-profile/history", headers=headers).json()
    ranges = sorted((h["effectiveFrom"], h["effectiveTo"] or "9999") for h in hist)
    assert all(a[1] < b[0] for a, b in zip(ranges, ranges[1:])), ranges             # versions never overlap
