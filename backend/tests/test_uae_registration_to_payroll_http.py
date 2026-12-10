"""UAE, end to end over HTTP with REAL authentication: register, create employee, readiness, preview, run, payslip PDF.
Synthetic data only. Lazy app.* imports."""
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

    r = http.post("/api/auth/register-trial", json={"organization": "Muster Ltd", "name": "Chan Tai Man", "email": email,
                                                    "password": "a-strong-password-1", "country": country})
    assert r.status_code == 200, r.text
    user = db.query(User).filter(User.email == email).one()
    return {"Authorization": "Bearer " + issue_access_token(user, mfa_at=int(time.time()))}, user



def test_uae_from_registration_to_one_payroll_run(http, db):
    from app.modules.payroll.models import PayslipItem
    from scripts.seed_uae_canonical_pack import seed_uae_pack
    from app.modules.organizations.models import Organization

    headers, user = _register(http, db, "United Arab Emirates", "omar@muster-llc.example")
    org = db.query(Organization).filter(Organization.id == user.organization_id).one()
    assert org.country == "United Arab Emirates"
    pack = seed_uae_pack(db)
    pack.status = "Active"
    db.commit()
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "AE-001", "name": "Priya Nair", "email": "priya@muster-llc.example", "countryCode": "AE",
        "dateOfJoining": "2022-07-18", "dateOfBirth": "1985-01-01", "ctc": "144000", "basic": "72000",
        "complianceFields": {"nationality_category": "EXPATRIATE", "pension_scheme": "NONE", "eos_regime": "TRADITIONAL"}})
    assert r.status_code == 200, r.text
    emp_id = r.json()["id"]
    r2 = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "AE-002", "name": "Omar Almansoori", "email": "omar2@muster-llc.example", "countryCode": "AE",
        "dateOfJoining": "2023-03-12", "dateOfBirth": "1985-01-01", "ctc": "216000", "basic": "108000",
        "complianceFields": {"nationality_category": "UAE_NATIONAL", "pension_scheme": "GPSSA_LAW_57_2023", "pension_contribution_salary": "18000"}})
    assert r2.status_code == 200, r2.text
    emp2 = r2.json()["id"]
    params = {"country": "AE", "period_start": PERIOD[0], "period_end": PERIOD[1]}
    r = http.get("/api/payroll/readiness", headers=headers, params=params).json()
    assert r["employees"] == [] and r["org"] == [] and r["pack"] == []
    preview = {"employeeIds": [emp_id, emp2], "country": "AE", "periodStart": PERIOD[0], "periodEnd": PERIOD[1], "payDate": PERIOD[2]}
    rows = http.post("/api/payroll/runs/preview", headers=headers, json=preview).json()["employees"]
    assert [x["calculationStatus"] for x in rows] == ["CALCULATED", "CALCULATED"]
    r = http.post("/api/payroll/runs", headers=headers, json={k: v for k, v in preview.items() if k != "country"})
    assert r.status_code == 200, r.text
    run = r.json()
    # no income tax anywhere; only the UAE national pays a pension share (11% of 18,000)
    assert (D(run["gross"]), D(run["taxes"]), D(run["deductions"]), D(run["net"])) == (D("30000"), D("0"), D("1980"), D("28020"))
    import pypdf

    from app.modules.payroll import service
    texts = {}
    for item in db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run["id"]).all():
        pdf = service.generate_payslip_pdf_bytes(db, item.id, item.organization_id)
        texts[item.employee_name] = "\n".join(pg.extract_text() for pg in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    expat, national = texts["Priya Nair"], texts["Omar Almansoori"]
    assert "No deductions" in expat and "AED 12,000.00" in expat
    assert "Pension - employee share" in national and "AED 1,980.00" in national and "11.00%" in national
    for text in (expat, national):
        for foreign in ("Income Tax", "TDS", "PAYE", "Provident Fund", "ESI", "Social Security", "National Insurance"):
            assert foreign not in text, foreign
