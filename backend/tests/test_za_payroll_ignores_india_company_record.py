"""A South Africa organization whose company-compliance record wrongly says India (and whose active pack points at India's pack) must still
calculate payroll with SOUTH AFRICA's rules: the engine takes the country from the employee and resolves the pack for THAT country.
The reference figures are the ones test_south_africa_registration_to_payroll_http.py gets for the clean organization."""
from decimal import Decimal as D

from tests.test_south_africa_registration_to_payroll_http import PERIOD, _register, http  # noqa: F401


def _poison_company_record(db, org_id, model, active_pack_id=None):
    """Sign-up now creates the organisation's Company Compliance record (one per organisation), so the
    poisoned state is written onto that record instead of adding a second one."""
    row = db.query(model).filter(model.organization_id == org_id).first()
    if row is None:
        row = model(organization_id=org_id)
        db.add(row)
    row.jurisdiction_country = "India"
    if active_pack_id is not None:
        row.active_pack_id = active_pack_id


def test_poisoned_india_company_record_does_not_change_south_africa_payroll(http, db):
    from app.modules.organizations.models import Organization
    from app.modules.payroll import south_africa_service as svc
    from app.modules.payroll.models import CompanyComplianceDetails, JurisdictionPack
    from tests.test_south_africa_service import _registration

    headers, user = _register(http, db, "South Africa", "poison@muster-pty.example")
    org = db.query(Organization).filter(Organization.id == user.organization_id).one()
    pack = svc.seed_south_africa_pack(db)
    pack.status = "Active"
    india = JurisdictionPack(pack_id="IN-TEST-2026", jurisdiction_country="IN", pack_type="tax", version="1.0", status="Active",
                             effective_from=pack.effective_from, tax_year="2026", currency="INR")
    db.add(india)
    db.commit()
    # the poisoned state: no registration country, company record = India with India's pack as the org's active pack
    org.country = None
    _poison_company_record(db, org.id, CompanyComplianceDetails, active_pack_id=india.id)
    db.commit()
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "ZA-001", "name": "Naledi Dlamini", "email": "naledi@muster-pty.example", "countryCode": "ZA",
        "dateOfJoining": "2025-01-06", "dateOfBirth": "1990-03-03", "ctc": "600000", "basic": "600000",
        "complianceFields": {"national_id": "8001015009087", "tax_number": "1234567890"}})
    assert r.status_code == 200, r.text
    emp_id = r.json()["id"]
    r = http.post(f"/api/payroll/employees/{emp_id}/statutory-profile", headers=headers, json={
        "countryCode": "ZA", "effectiveFrom": "2025-01-06", "reason": "t", "zaEmploymentType": "STANDARD", "zaTaxResidency": "RESIDENT",
        "zaIsDirector": False, "zaMedicalSchemeMember": False, "zaMedicalDependants": 0, "zaTravelBusinessUse80": False,
        "zaUifExcluded": False, "zaEtiEligible": False, "zaSezEmployee": False})
    assert r.status_code == 200, r.text
    row = _registration(db, org)
    svc.approve_za_employer_registration(db, row.id, approver_id=2, organization_id=org.id)
    db.commit()
    preview = {"employeeIds": [emp_id], "country": "ZA", "periodStart": PERIOD[0], "periodEnd": PERIOD[1], "payDate": PERIOD[2]}
    r = http.post("/api/payroll/runs", headers=headers, json={k: v for k, v in preview.items() if k != "country"})
    print("RUN", r.status_code, r.text[:300])
    assert r.status_code == 200, r.text
    run = r.json()
    assert (D(run["gross"]), D(run["taxes"]), D(run["deductions"]), D(run["net"])) == (
        D("50000"), D("11075.58"), D("11252.70"), D("38747.30"))          # South Africa's PAYE + UIF, not India's


def test_employee_without_own_country_blocks_instead_of_borrowing_the_company_record(http, db):
    """Org country NULL, company record India, employee country blank: previously HTTP 200 with India's numbers.
    Now the calculation blocks with a clear reason and no run is created."""
    from app.modules.organizations.models import Organization
    from app.modules.payroll import south_africa_service as svc
    from app.modules.payroll.models import CompanyComplianceDetails, PayrollEmployee

    headers, user = _register(http, db, "South Africa", "poison2@muster-pty.example")
    org = db.query(Organization).filter(Organization.id == user.organization_id).one()
    pack = svc.seed_south_africa_pack(db)
    pack.status = "Active"
    org.country = None
    _poison_company_record(db, org.id, CompanyComplianceDetails)
    db.commit()
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "ZA-002", "name": "Naledi Dlamini", "email": "n2@muster-pty.example", "countryCode": "ZA",
        "dateOfJoining": "2025-01-06", "dateOfBirth": "1990-03-03", "ctc": "600000", "basic": "600000",
        "complianceFields": {"national_id": "8001015009087", "tax_number": "1234567890"}})
    emp_id = r.json()["id"]
    emp = db.query(PayrollEmployee).filter(PayrollEmployee.id == emp_id).one()
    emp.country_code = None
    db.commit()
    body = {"employeeIds": [emp_id], "periodStart": PERIOD[0], "periodEnd": PERIOD[1], "payDate": PERIOD[2]}
    r = http.post("/api/payroll/runs/preview", headers=headers, json={**body})
    assert r.status_code == 200, r.text
    row = r.json()["employees"][0]
    assert row["blocked"] is True
    assert row["blockedReasonCode"] == "EMPLOYEE_COUNTRY_MISSING"
    assert "no country assigned" in row["blockedReasonMessage"]
    r = http.post("/api/payroll/runs", headers=headers, json=body)
    assert r.status_code == 400, r.text
    assert "no country assigned" in r.text
    assert "India" not in r.text and "PF" not in r.text
