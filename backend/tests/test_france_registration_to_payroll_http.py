"""France, end to end over HTTP with REAL authentication: register, create employee, readiness, preview, run, payslip PDF.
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



def test_france_from_registration_to_one_payroll_run(http, db):
    from datetime import date
    from app.modules.payroll import service
    from app.modules.payroll.models import JurisdictionPack, PayslipItem
    from app.modules.organizations.models import Organization

    headers, user = _register(http, db, "France", "luc@muster-sarl.example")
    org = db.query(Organization).filter(Organization.id == user.organization_id).one()
    assert org.country == "France"
    pack = JurisdictionPack(pack_id="FR-PAYROLL-2026", jurisdiction_country="FR", pack_type="tax", version="1.0",
                            status="Active", effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31),
                            tax_year="2026", currency="EUR")
    db.add(pack)
    db.commit()
    db.refresh(pack)
    service.seed_france_pack_rows(db, pack)
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "FR-001", "name": "Camille Dupont", "email": "camille@muster-sarl.example", "countryCode": "FR",
        "dateOfJoining": "2024-01-08", "dateOfBirth": "1990-03-03", "ctc": "48000", "basic": "48000",
        "complianceFields": {"nir": "185057800608436", "cadre": "NO", "short_contract": "NO", "apprentice": "NO"}})
    assert r.status_code == 200, r.text
    emp_id = r.json()["id"]
    params = {"country": "FR", "period_start": PERIOD[0], "period_end": PERIOD[1]}
    ready = http.get("/api/payroll/readiness", headers=headers, params=params).json()
    assert {f["key"] for f in ready["employees"] + ready["org"] + ready["pack"]} == {
        "fr.employee.pas_rate", "fr.org.establishment_rates", "fr.pack.pas_neutral_grid"}
    from datetime import timedelta
    from decimal import Decimal
    from app.modules.payroll.models import TaxSlab
    from app.modules.payroll.schemas import FrancePASRateUpsert

    for lo, hi, rate in (("0", "1500", "0"), ("1500", "3000", "5"), ("3000", None, "10")):
        db.add(TaxSlab(organization_id=None, jurisdiction_country="FR", jurisdiction_pack_id=pack.id,
                       min_amount=Decimal(lo), max_amount=Decimal(hi) if hi else None, rate_pct=Decimal(rate),
                       rate_label=f"{rate}%", tax_formula="", rule_type="FR_PAS_NEUTRAL",
                       effective_from=date(2026, 5, 1), effective_to=date(2026, 12, 31)))
    db.commit()
    r = http.put("/api/payroll/france/establishment-rate-packs", headers=headers, json={
        "siret": "12345678901237", "communeInsee": "45234", "atMpRatePct": "1.5", "atMpSource": "Synthetic test notification", "vmSource": "Synthetic test notification", "vmRatePct": "0", "vmThresholdApplies": False,
        "fnalClass": "UNDER_50", "cfpClass": "UNDER_11", "effectif": 8, "effectiveFrom": "2026-01-01"})
    assert r.status_code == 200, r.text
    row = service.ingest_france_pas_rate(db, user.organization_id, FrancePASRateUpsert(
        employeeId=emp_id, rateType="PERSONALIZED", ratePct=Decimal("7.5"), dgfipRateId="DG-1", crmReference="CRM-1",
        receivedDate=date(2026, 10, 1), effectiveFrom=date(2026, 10, 1)), actor_id=user.id, require_approval=True)
    service.approve_france_pas_rate(db, user.organization_id, row.id, approver_id=user.id + 1)      # a different approver
    r = http.get("/api/payroll/readiness", headers=headers, params=params).json()
    assert r["employees"] == [] and r["org"] == [] and r["pack"] == []
    preview = {"employeeIds": [emp_id], "country": "FR", "periodStart": PERIOD[0], "periodEnd": PERIOD[1], "payDate": PERIOD[2]}
    e = http.post("/api/payroll/runs/preview", headers=headers, json=preview).json()["employees"][0]
    assert e["calculationStatus"] == "CALCULATED" and e["monthlyTax"] == 246.03 and e["monthlyContributions"] == 833.61
    r = http.post("/api/payroll/runs", headers=headers, json={k: v for k, v in preview.items() if k != "country"})
    assert r.status_code == 200, r.text
    run = r.json()
    assert (D(run["gross"]), D(run["taxes"]), D(run["deductions"]), D(run["net"])) == (
        D("4000"), D("246.03"), D("1079.64"), D("2920.36"))
    assert D(run["employerContribution"]) > 0            # the employer's cotisations patronales reach the run summary
    from app.modules.payroll.models import PayslipItem
    item = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run["id"]).one()
    import pypdf
    pdf = service.generate_payslip_pdf_bytes(db, item.id, item.organization_id)
    text = "\n".join(pg.extract_text() for pg in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    # French layout: salary contributions (cotisations salariales), PAS withheld; none of the other countries' labels
    assert len(pypdf.PdfReader(io.BytesIO(pdf)).pages) == 1                    # one page: statutory page 2 removed 2026-12-28
    for needed in ("PAS (income tax at source)", "246,03", "1 079,64", "NET PAY", "2 920,36"):
        assert needed in text, needed
    assert "185057800608436" not in text and "statutory details" not in text
    for foreign in ("TDS", "PAYE", "Provident Fund", "ESI", "Lohnsteuer", "National Insurance", "Income Tax"):
        assert foreign not in text, foreign


def test_france_blocked_run_is_refused_and_blocked_page_names_its_reason(http, db):
    """A blocked France employee refuses the run (like every other country except DE/MX); the blocked-row page must show
    France's own blocker, never "UNKNOWN" or Germany's compliance screen. A missing establishment no longer blocks
    (skip-and-continue 2026-12-14), so the employee is on a social regime France launch does not support."""
    from datetime import date

    from app.modules.payroll import service
    from app.modules.payroll.models import JurisdictionPack, PayslipItem

    headers, user = _register(http, db, "France", "luc2@muster-sarl.example")
    pack = JurisdictionPack(pack_id="FR-PAYROLL-2026", jurisdiction_country="FR", pack_type="tax", version="1.0", status="Active",
                            effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31), tax_year="2026", currency="EUR")
    db.add(pack)
    db.commit()
    db.refresh(pack)
    service.seed_france_pack_rows(db, pack)
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "FR-002", "name": "Jean Martin", "email": "jean@muster-sarl.example", "countryCode": "FR",
        "dateOfJoining": "2024-01-08", "dateOfBirth": "1990-03-03", "ctc": "48000", "basic": "48000",
        "complianceFields": {"nir": "185057800608436", "cadre": "NO", "short_contract": "NO", "apprentice": "NO"}})
    assert r.status_code == 200, r.text
    emp_id = r.json()["id"]
    from app.modules.payroll.models import PayrollEmployee

    emp = db.get(PayrollEmployee, emp_id)                        # not on the form: set the unsupported regime directly
    emp.compliance_fields = {**(emp.compliance_fields or {}), "social_coverage": "MSA"}
    db.commit()
    # a real run is REFUSED with the reason (no run with 0 employees), like every other country
    r = http.post("/api/payroll/runs", headers=headers, json={"employeeIds": [emp_id], "periodStart": PERIOD[0],
                                                              "periodEnd": PERIOD[1], "payDate": PERIOD[2]})
    assert r.status_code == 400 and "cannot be paid yet" in r.text and "GENERAL metropolitan social regime" in r.text, r.text
    from app.modules.payroll.models import PayrollRun

    assert db.query(PayrollRun).count() == 0
    # the blocked-row page (still produced when a run is regenerated) names France's blocker
    run = PayrollRun(organization_id=user.organization_id, period_label="Nov 2026", period_start=date(2026, 11, 1),
                     period_end=date(2026, 11, 30), pay_date=date(2026, 11, 30))
    db.add(run)
    db.commit()
    service.generate_payslips_for_run(db, run, user.organization_id, employee_ids=[emp_id])
    db.commit()
    item = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id).one()
    import pypdf

    text = "\n".join(pg.extract_text() for pg in pypdf.PdfReader(io.BytesIO(
        service.generate_payslip_pdf_bytes(db, item.id, item.organization_id))).pages)
    assert "Block code : SOCIAL_COVERAGE_UNSUPPORTED" in text and "UNKNOWN" not in text and "Germany" not in text
