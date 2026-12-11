"""Germany, end to end over HTTP with REAL authentication: register an organization (Germany), create an employee with the German
facts, run a payroll, read the payslip. Real routers and services; the only stand-ins are the e-mail sender, the PostgreSQL
advisory lock, the employee/payslip code generator and the published statutory registries Zoiko itself maintains (seeded through
the service layer, as Super Admin would). Synthetic data only. Lazy app.* imports."""
from datetime import date

import pytest

PERIOD = ("2026-11-01", "2026-11-30", "2026-11-30")


@pytest.fixture()
def http(db, published_professional_plan, monkeypatch):
    import app.database as database
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from app.main import app
    from tests.test_germany_functional_payroll_final import _stub_business_code_generation

    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False))
    db.connection().connection.dbapi_connection.create_function("pg_advisory_xact_lock", 1, lambda key: 1)
    _stub_business_code_generation(monkeypatch)
    from app.core.rate_limiter import limiter

    monkeypatch.setattr(limiter, "enabled", False)       # register-trial is limited to 5/minute; several tests register
    app.dependency_overrides[database.get_db] = lambda: db           # same test database; authentication stays REAL
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.pop(database.get_db, None)


import re
import time

FACTS = {"steuer_id": "12345678901", "rv_nummer": "12345678A123", "steuerklasse": "I", "krankenkasse": "Test Kasse",
         "iban": "DE00000000000000000001"}


def _register(http, db):
    from app.modules.auth.models import User
    from app.modules.auth.service import issue_access_token

    r = http.post("/api/auth/register-trial", json={"organization": "Muster GmbH", "name": "Max Muster",
                                                    "email": "max@muster-gmbh.example", "password": "a-strong-password-1",
                                                    "country": "Germany"})
    assert r.status_code == 200, r.text
    assert r.json()["mfa_enrollment_required"] is True          # real behaviour: an org admin must enrol in MFA before a session
    user = db.query(User).filter(User.email == "max@muster-gmbh.example").one()
    # stand-in for completing MFA enrolment: the session token the app itself issues after it (mfa_at = now)
    return {"Authorization": "Bearer " + issue_access_token(user, mfa_at=int(time.time()))}, user


def test_germany_from_registration_to_one_payroll_run(http, db):
    from app.modules.organizations.models import Organization
    from app.modules.payroll.models import EmployeeStatutoryProfile, PayslipItem
    from tests.test_germany_functional_payroll_final import _publish_all_registries

    # 1. Register a German organization (real route, real authentication)
    headers, user = _register(http, db)
    org = db.query(Organization).filter(Organization.id == user.organization_id).one()
    assert org.country == "Germany" and org.workspace_type == "EVALUATION"
    _publish_all_registries(db, effective_from=date(2020, 1, 1), health_fund_id="FINAL-FUND")   # Zoiko-maintained statutory registries

    # 2. Create an employee with the German facts on the general employee form
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "DE-001", "name": "Anna Beispiel", "email": "anna@muster-gmbh.example", "countryCode": "DE",
        "dateOfJoining": "2025-01-06", "dateOfBirth": "1990-03-03", "ctc": "60000", "basic": "5000", "complianceFields": FACTS})
    assert r.status_code == 200, r.text
    emp_id = r.json()["id"]
    first = db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == emp_id).one()
    assert (first.country_code, first.de_tax_class, first.effective_from) == ("DE", "I", date(2025, 1, 6))   # created from the form's Steuerklasse

    # 3. Readiness no longer reports a missing statutory profile, but it DOES say what the engine will still block on
    def cards():
        r = http.get("/api/payroll/readiness", headers=headers, params={"country": "DE", "period_start": PERIOD[0], "period_end": PERIOD[1]})
        assert r.status_code == 200, r.text
        return {f["key"] for f in r.json()["employees"] if f["employeeId"] == emp_id}

    assert cards() == {"de.employee.health_insurance_status", "de.employee.pv_children"}

    # 4. Class alone is not enough to calculate: the engine still needs the health-insurance facts (it names the missing one)
    preview = {"employeeIds": [emp_id], "country": "DE", "periodStart": PERIOD[0], "periodEnd": PERIOD[1], "payDate": PERIOD[2]}
    e = http.post("/api/payroll/runs/preview", headers=headers, json=preview).json()["employees"][0]
    assert e["blocked"] is True
    msg = e["blockedReasonMessage"]
    assert "health insurance" in msg and "Germany statutory profile" in msg           # plain language, says where to fix it
    assert "EmployeeStatutoryProfile" not in msg and "de_health_insurance_status" not in msg

    # 5. Complete the profile (a new dated version, as the Germany profile screen does)
    r = http.post(f"/api/payroll/employees/{emp_id}/statutory-profile", headers=headers, json={
        "countryCode": "DE", "effectiveFrom": "2026-01-01", "reason": "Complete German profile", "deTaxClass": "I",
        "deChurchTaxLiable": False, "deChildCount": 0, "deChildless": True, "deSaxony": False, "deHealthInsuranceStatus": "PUBLIC",
        "deHealthFundCode": "FINAL-FUND", "dePensionInsuranceExempt": False, "deUnemploymentInsuranceExempt": False,
        "deEmploymentClassification": "REGULAR"})
    assert r.status_code == 200, r.text
    assert cards() == set()
    e = http.post("/api/payroll/runs/preview", headers=headers, json=preview).json()["employees"][0]
    assert e["blocked"] is False and e["calculationStatus"] == "CALCULATED"

    # 6. Run payroll, read the run and the payslip back
    r = http.post("/api/payroll/runs", headers=headers, json={k: v for k, v in preview.items() if k != "country"})
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["status"] == "Draft" and run["employees"] == 1
    from decimal import Decimal as D

    assert D(run["gross"]) == D("5000.00") and D(run["net"]) == D("3177.00")
    assert D(run["gross"]) - D(run["deductions"]) == D(run["net"])
    detail = http.get(f"/api/payroll/runs/{run['id']}", headers=headers)
    assert detail.status_code == 200
    item = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run["id"], PayslipItem.employee_id == emp_id).one()
    assert item.net_pay == D("3177.00") and item.payslip_number

    # 7. The payslip PDF itemises the deductions that add up to the total, and no label runs into the amount column
    import io

    import pypdf

    from app.modules.payroll import service

    pdf = service.generate_payslip_pdf_bytes(db, item.id, item.organization_id)
    text = "\n".join(pg.extract_text() for pg in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    lines = {label: D(amount.replace(".", "").replace(",", ".")) for label, amount in
             re.findall(r"^(Lohnsteuer|Pension insurance \(RV\)|Health insurance \(KV\)|Unemployment insurance \(AV\)|Long-term care insurance \(PV\))\n([\d.]+,\d\d)$", text, re.M)}
    assert set(lines) == {"Lohnsteuer", "Pension insurance (RV)", "Health insurance (KV)", "Unemployment insurance (AV)",
                          "Long-term care insurance (PV)"}, text
    assert sum(lines.values()) == D(run["deductions"])                       # the lines add up to Total Deductions
    assert "Social Insurance (Health / Unemployment / Care)" not in text      # the old combined (overflowing) line is gone
