"""Hong Kong, end to end over HTTP with REAL authentication: register, create employee, readiness, preview, run, payslip PDF.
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


def test_hong_kong_from_registration_to_one_payroll_run(http, db):
    from app.modules.organizations.models import Organization
    from app.modules.payroll.models import PayslipItem
    from scripts.seed_hong_kong_canonical_pack import seed_hong_kong_all

    headers, user = _register(http, db, "Hong Kong", "chan@muster-ltd.example")
    org = db.query(Organization).filter(Organization.id == user.organization_id).one()
    assert org.country == "Hong Kong"
    packs = seed_hong_kong_all(db)
    for p in packs:
        p.status = "Active"
    db.commit()
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "HK-001", "name": "Wong Siu Ming", "email": "wong@muster-ltd.example", "countryCode": "HK",
        "dateOfJoining": "2025-01-06", "dateOfBirth": "1990-03-03", "ctc": "360000", "basic": "360000",
        "complianceFields": {"hkid": "A123456(3)", "mpf_member_account": "MB-1"}})
    assert r.status_code == 200, r.text
    emp_id = r.json()["id"]
    params = {"country": "HK", "period_start": PERIOD[0], "period_end": PERIOD[1]}
    ready = http.get("/api/payroll/readiness", headers=headers, params=params).json()
    assert [f["key"] for f in ready["employees"]] == ["hk.employee.statutory_profile"]
    preview = {"employeeIds": [emp_id], "country": "HK", "periodStart": PERIOD[0], "periodEnd": PERIOD[1], "payDate": PERIOD[2]}
    e = http.post("/api/payroll/runs/preview", headers=headers, json=preview).json()["employees"][0]
    # Skip-and-continue (2026-12-14): no profile yet -> calculated on the default profile (MPF covered, no exemption).
    assert not e.get("blocked") and e["calculationStatus"] == "CALCULATED"
    assert [f["severity"] for f in ready["employees"]] == ["warning"]
    r = http.post(f"/api/payroll/employees/{emp_id}/statutory-profile", headers=headers, json={
        "countryCode": "HK", "effectiveFrom": "2025-01-06", "reason": "t", "hkgEmploymentRelationship": "EMPLOYEE",
        "hkgMpfExemptionCode": "NONE", "hkgPayBasis": "MONTHLY"})
    assert r.status_code == 200, r.text
    # payroll itself calculates, but readiness (by design) still asks for the contractual hours: continuity is never assumed
    assert [f["key"] for f in http.get("/api/payroll/readiness", headers=headers, params=params).json()["employees"]] == [
        "hk.employee.continuous_contract"]
    r = http.post(f"/api/payroll/employees/{emp_id}/statutory-profile", headers=headers, json={
        "countryCode": "HK", "effectiveFrom": "2025-01-07", "reason": "hours", "hkgEmploymentRelationship": "EMPLOYEE",
        "hkgMpfExemptionCode": "NONE", "hkgPayBasis": "MONTHLY", "hkgContractualWeeklyHours": "44"})
    assert r.status_code == 200, r.text
    assert http.get("/api/payroll/readiness", headers=headers, params=params).json()["employees"] == []
    e = http.post("/api/payroll/runs/preview", headers=headers, json=preview).json()["employees"][0]
    assert e["calculationStatus"] == "CALCULATED" and e["monthlyTax"] == 0.0 and e["monthlyEmployeePension"] == 1500.0
    r = http.post("/api/payroll/runs", headers=headers, json={k: v for k, v in preview.items() if k != "country"})
    assert r.status_code == 200, r.text
    run = r.json()
    assert (D(run["gross"]), D(run["deductions"]), D(run["net"])) == (D("30000"), D("1500"), D("28500"))
    item = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run["id"]).one()
    import pypdf

    from app.modules.payroll import service
    pdf = service.generate_payslip_pdf_bytes(db, item.id, item.organization_id)
    text = "\n".join(pg.extract_text() for pg in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    assert "MPF Mandatory Contribution (Employee)\n1,500.00" in text and "HK$" in text
    # Hong Kong has no salaries-tax withholding and none of the other countries' deduction labels
    for foreign in ("Income Tax", "TDS", "PAYE", "Provident Fund", "ESI", "Social Security", "National Insurance", "Lohnsteuer"):
        assert foreign not in text, foreign
    # basic == CTC must not push the balancing "Other Allowances" line negative: the default housing allowance is capped
    from app.modules.payroll.models import PayrollEmployee

    assert db.query(PayrollEmployee).filter(PayrollEmployee.id == emp_id).one().hra == 0
    import re

    assert not re.search(r"^-[\d,]+\.\d\d$", text, re.M)


@pytest.fixture()
def real_business_codes():
    """The real generate_business_code, captured before the `http` fixture stubs it (request this fixture first)."""
    import app.core.code_generation as code_generation

    return code_generation.generate_business_code


def test_a_run_after_a_deleted_run_gets_new_numbers_not_used_ones(real_business_codes, http, db, monkeypatch):
    """Bug 22 (2026-12-16): Hong Kong "Approve & Continue" answered 500 ("Something went wrong on the server"). Payslip numbers
    were "count this month + 1": Jul run 1-3, Aug run 4-6, delete Jul -> count 3 -> the Sep run's first number was 4 (Aug's) and
    the insert failed on the unique payslip number. The next number is now the highest used + 1. Real generator (no stub)."""
    import app.core.code_generation as code_generation
    from app.modules.payroll.models import PayrollRun, PayslipItem
    from scripts.seed_hong_kong_canonical_pack import seed_hong_kong_all

    monkeypatch.setattr(code_generation, "generate_business_code", real_business_codes)
    headers, _user = _register(http, db, "Hong Kong", "numbers@muster-ltd.example")
    for p in seed_hong_kong_all(db):
        p.status = "Active"
    db.commit()
    ids = []
    for i, (hkid, ctc) in enumerate([("A123456(3)", "300000"), ("B111111(1)", "520000"), ("C222222(A)", "180000")]):
        r = http.post("/api/payroll/employees", headers=headers, json={
            "employee_code": f"HK-N{i}", "name": f"Emp {i}", "email": f"n{i}@muster-ltd.example", "countryCode": "HK",
            "dateOfJoining": "2025-01-06", "dateOfBirth": "1990-03-03", "ctc": ctc,
            "complianceFields": {"hkid": hkid, "mpf_member_account": f"MB-N{i}"}})
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])

    def run(start, end, pay):
        r = http.post("/api/payroll/runs", headers=headers, json={"employeeIds": ids, "periodStart": start, "periodEnd": end,
                                                                   "payDate": pay, "attendanceOverrideReason": "no attendance in test"})
        assert r.status_code == 200, r.text
        return r.json()["id"]

    jul = run("2026-07-01", "2026-07-31", "2026-08-01")
    aug = run("2026-08-01", "2026-08-31", "2026-09-01")
    assert http.delete(f"/api/payroll/runs/{jul}", headers=headers).status_code == 200
    sep = run("2026-09-01", "2026-09-30", "2026-10-01")                  # was 500

    def tails(run_id):
        return sorted(int(n[-5:]) for (n,) in db.query(PayslipItem.payslip_number).filter(PayslipItem.payroll_run_id == run_id))

    assert tails(aug) == [4, 5, 6] and tails(sep) == [7, 8, 9]          # numbers are never reused
    codes = [c for (c,) in db.query(PayrollRun.run_code).filter(PayrollRun.id.in_([aug, sep])).order_by(PayrollRun.id)]
    assert len(set(codes)) == 2 and int(codes[1][-3:]) == int(codes[0][-3:]) + 1   # run codes too
