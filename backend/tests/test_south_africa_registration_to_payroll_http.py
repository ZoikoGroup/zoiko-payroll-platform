"""South Africa, end to end over HTTP with REAL authentication. Synthetic data only. Lazy app.* imports."""
import io
import time
from decimal import Decimal as D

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
    app.dependency_overrides[database.get_db] = lambda: db
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.pop(database.get_db, None)


def _register(http, db, country, email):
    from app.modules.auth.models import User
    from app.modules.auth.service import issue_access_token

    r = http.post("/api/auth/register-trial", json={"organization": "Muster Pty", "name": "Thabo Nkosi", "email": email,
                                                    "password": "a-strong-password-1", "country": country})
    assert r.status_code == 200, r.text
    user = db.query(User).filter(User.email == email).one()
    return {"Authorization": "Bearer " + issue_access_token(user, mfa_at=int(time.time()))}, user


def test_south_africa_from_registration_to_one_payroll_run(http, db):
    from app.modules.organizations.models import Organization
    from app.modules.payroll import south_africa_service as svc
    from app.modules.payroll.models import PayslipItem
    from tests.test_south_africa_service import _registration

    headers, user = _register(http, db, "South Africa", "thabo@muster-pty.example")
    org = db.query(Organization).filter(Organization.id == user.organization_id).one()
    assert org.country == "South Africa"
    pack = svc.seed_south_africa_pack(db)
    pack.status = "Active"
    db.commit()
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "ZA-001", "name": "Naledi Dlamini", "email": "naledi@muster-pty.example", "countryCode": "ZA",
        "dateOfJoining": "2025-01-06", "dateOfBirth": "1990-03-03", "ctc": "600000", "basic": "600000",
        "complianceFields": {"national_id": "8001015009087", "tax_number": "1234567890"}})
    assert r.status_code == 200, r.text
    emp_id = r.json()["id"]
    params = {"country": "ZA", "period_start": PERIOD[0], "period_end": PERIOD[1]}
    r = http.get("/api/payroll/readiness", headers=headers, params=params)
    ready = [(f["key"]) for f in r.json()["employees"] + r.json()["org"]]
    assert ready == ["za.employee.statutory_profile", "za.org.employer_registration"]
    assert all(f["severity"] == "warning" for f in r.json()["employees"] + r.json()["org"])
    preview = {"employeeIds": [emp_id], "country": "ZA", "periodStart": PERIOD[0], "periodEnd": PERIOD[1], "payDate": PERIOD[2]}
    # Skip-and-continue (2026-12-14): with no profile and no registration the payslip calculates on the stated defaults.
    first = http.post("/api/payroll/runs/preview", headers=headers, json=preview).json()["employees"][0]
    assert not first["blocked"] and first["calculationStatus"] == "CALCULATED" and first["monthlyTax"] == 11075.58
    r = http.post(f"/api/payroll/employees/{emp_id}/statutory-profile", headers=headers, json={
        "countryCode": "ZA", "effectiveFrom": "2025-01-06", "reason": "t", "zaEmploymentType": "STANDARD",
        "zaTaxResidency": "RESIDENT", "zaIsDirector": False, "zaMedicalSchemeMember": False, "zaMedicalDependants": 0,
        "zaTravelBusinessUse80": False, "zaUifExcluded": False, "zaEtiEligible": False, "zaSezEmployee": False})
    assert r.status_code == 200, r.text
    row = _registration(db, org)
    svc.approve_za_employer_registration(db, row.id, approver_id=2, organization_id=org.id)
    db.commit()
    r = http.get("/api/payroll/readiness", headers=headers, params=params).json()
    assert r["employees"] == [] and r["org"] == []
    r = http.post("/api/payroll/runs/preview", headers=headers, json=preview)
    e = r.json()["employees"][0]
    assert e["calculationStatus"] == "CALCULATED" and e["monthlyTax"] > 0 and e["monthlyEsi"] == 177.12   # 1% UIF, capped at the ceiling
    r = http.post("/api/payroll/runs", headers=headers, json={k: v for k, v in preview.items() if k != "country"})
    assert r.status_code == 200, r.text
    run = r.json()
    assert (D(run["gross"]), D(run["taxes"]), D(run["deductions"]), D(run["net"])) == (
        D("50000"), D("11075.58"), D("11252.70"), D("38747.30"))
    item = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run["id"]).one()
    import re

    import pypdf

    from app.modules.payroll import service
    pdf = service.generate_payslip_pdf_bytes(db, item.id, item.organization_id)
    text = "\n".join(pg.extract_text() for pg in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    # South African money style since Bug 20 (11 075,58): space between thousands, comma for the cents.
    lines = {k: D(v.replace(" ", "").replace(",", ".")) for k, v in re.findall(r"^(PAYE|UIF \(Employee\))\n([\d ]+,\d\d)$", text, re.M)}
    assert lines == {"PAYE": D("11075.58"), "UIF (Employee)": D("177.12")}, text
    assert sum(lines.values()) == D(run["deductions"])
    assert "R 50 000,00" in text and "SARS Tax Number" in text   # Bug 20: South African money style, as on the screen
    for foreign in ("Employee State Insurance", "ESI", "TDS", "Provident Fund", "Professional Tax", "Lohnsteuer", "National Insurance"):
        assert foreign not in text, foreign
