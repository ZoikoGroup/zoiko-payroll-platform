"""Real-browser finding (2026-12-11): a South Africa employee imported from the official template carries a CTC and no basic salary. The system
invented a 50/20/30 Basic/Housing/Special split, and the ZA engine refuses the resulting OTHER_EARNINGS component ('classified REVIEW for PAYE'), so
every template-imported ZA employee was blocked. A CTC-only ZA employee is now paid as one Basic salary. Lazy app.* imports (tests/conftest.py)."""
from decimal import Decimal as D

from tests.test_south_africa_registration_to_payroll_http import PERIOD, _register, http  # noqa: F401


def test_a_ctc_only_za_employee_runs_as_one_basic_line_and_matches_the_explicit_basic_figures(http, db):
    from app.modules.organizations.models import Organization
    from app.modules.payroll import south_africa_service as svc
    from tests.test_south_africa_service import _registration

    headers, user = _register(http, db, "South Africa", "ctconly@muster-pty.example")
    org = db.query(Organization).filter(Organization.id == user.organization_id).one()
    pack = svc.seed_south_africa_pack(db)
    pack.status = "Active"
    db.commit()
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "ZA-CTC", "name": "Naledi Dlamini", "email": "naledi@muster-pty.example", "countryCode": "ZA",
        "dateOfJoining": "2025-01-06", "dateOfBirth": "1990-03-03", "ctc": "600000",          # NO basic / hra, as the template import sends
        "complianceFields": {"national_id": "8001015009087", "tax_number": "1234567890"}})
    assert r.status_code == 200, r.text
    body = r.json()
    emp_id = body["id"]
    assert not body.get("basic") and not body.get("hra")                                          # nothing invented
    r = http.post(f"/api/payroll/employees/{emp_id}/statutory-profile", headers=headers, json={
        "countryCode": "ZA", "effectiveFrom": "2025-01-06", "reason": "t", "zaEmploymentType": "STANDARD", "zaTaxResidency": "RESIDENT",
        "zaIsDirector": False, "zaMedicalSchemeMember": False, "zaMedicalDependants": 0, "zaTravelBusinessUse80": False,
        "zaUifExcluded": False, "zaEtiEligible": False, "zaSezEmployee": False})
    assert r.status_code == 200, r.text
    row = _registration(db, org)
    svc.approve_za_employer_registration(db, row.id, approver_id=2, organization_id=org.id)
    db.commit()
    r = http.post("/api/payroll/runs", headers=headers, json={"employeeIds": [emp_id], "periodStart": PERIOD[0], "periodEnd": PERIOD[1],
                                                              "payDate": PERIOD[2]})
    assert r.status_code == 200, r.text
    run = r.json()
    assert (D(run["gross"]), D(run["taxes"]), D(run["deductions"]), D(run["net"])) == (
        D("50000"), D("11075.58"), D("11252.70"), D("38747.30"))               # identical to the explicit-basic reference run
