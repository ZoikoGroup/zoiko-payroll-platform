"""Germany and France, the whole journey over HTTP with REAL authentication: register -> bulk import with the template's
columns -> readiness -> preview -> run -> every lifecycle step to Closed -> payslip list / PDF / bank file / run totals.
Synthetic data only. Lazy app.* imports."""
import io
import time
from datetime import date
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

    monkeypatch.setattr(limiter, "enabled", False)
    app.dependency_overrides[database.get_db] = lambda: db
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.pop(database.get_db, None)


def _register(http, db, country, email):
    from app.modules.auth.models import User
    from app.modules.auth.service import issue_access_token

    r = http.post("/api/auth/register-trial", json={"organization": "Muster Ltd", "name": "Admin One", "email": email,
                                                    "password": "a-strong-password-1", "country": country})
    assert r.status_code == 200, r.text
    user = db.query(User).filter(User.email == email).one()
    return {"Authorization": "Bearer " + issue_access_token(user, mfa_at=int(time.time()))}, user


def _bulk(http, headers, rows):
    r = http.post("/api/payroll/employees/bulk", headers=headers, json={"employees": rows})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] == len(rows) and not body["failed"], body
    return [e["id"] for e in body["employees"]]


def _readiness(http, headers, country):
    r = http.get("/api/payroll/readiness", headers=headers, params={"country": country, "period_start": PERIOD[0], "period_end": PERIOD[1]})
    assert r.status_code == 200, r.text
    return r.json()


def _run_to_closed_and_check(http, db, headers, run, expected_items):
    from app.modules.payroll import service

    seen = [run["status"]]
    for _ in range(8):
        r = http.put(f"/api/payroll/runs/{run['id']}/approve", headers=headers)
        if r.status_code == 409:
            break
        assert r.status_code == 200, r.text
        seen.append(r.json()["status"])
    assert seen == ["Draft", "Review", "Approved", "Authorized", "Paid", "Closed"], seen
    items = http.get(f"/api/payroll/runs/{run['id']}/items", headers=headers)
    assert items.status_code == 200 and len(items.json()) == expected_items, items.text
    for it in items.json():
        pdf = http.get(f"/api/payroll/payslips/{it['id']}/download", headers=headers)
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF", (pdf.status_code, pdf.text[:400])
    hist = http.get(f"/api/payroll/runs/{run['id']}/status-history", headers=headers)
    assert hist.status_code == 200
    summary = http.get(f"/api/payroll/runs/{run['id']}/bank-transfer-summary", headers=headers)
    assert summary.status_code in (200, 400, 409), summary.text      # a trial org without bank details may be refused with a reason
    assert "Traceback" not in summary.text
    z = http.post("/api/payroll/payslips/zip", headers=headers, json={"payslipIds": [it["id"] for it in items.json()]})
    assert z.status_code == 200 and z.content[:2] == b"PK", z.status_code


def test_germany_import_to_closed_run(http, db):
    from tests.test_germany_functional_payroll_final import _publish_all_registries

    headers, user = _register(http, db, "Germany", "admin@journey-gmbh.example")
    _publish_all_registries(db, effective_from=date(2020, 1, 1), health_fund_id="AOK-TEST")
    cf = {"steuer_id": "12345678901", "rv_nummer": "12345678A123", "steuerklasse": "I", "krankenkasse": "AOK",
          "health_insurance_status": "PUBLIC", "children_count": "0", "health_fund_code": "AOK-TEST", "iban": "DE00000000000000000001"}
    ids = _bulk(http, headers, [
        {"name": "Anna Beispiel", "email": "anna@journey-gmbh.example", "countryCode": "DE", "ctc": "60000", "basic": "5000",
         "dateOfJoining": "2025-01-06", "dateOfBirth": "1990-03-03", "designation": "Analyst", "complianceFields": cf},
        {"name": "Ben Beispiel", "email": "ben@journey-gmbh.example", "countryCode": "DE", "ctc": "72000", "basic": "6000",
         "dateOfJoining": "2025-02-03", "dateOfBirth": "1988-07-07", "designation": "Engineer",
         "complianceFields": {**cf, "steuer_id": "12345678902", "rv_nummer": "12345678B123", "iban": "DE00000000000000000002"}}])
    ready = _readiness(http, headers, "DE")
    assert [f["key"] for f in ready["employees"]] == [], ready["employees"]
    preview = {"employeeIds": ids, "country": "DE", "periodStart": PERIOD[0], "periodEnd": PERIOD[1], "payDate": PERIOD[2]}
    rows = http.post("/api/payroll/runs/preview", headers=headers, json=preview).json()["employees"]
    assert len(rows) == 2 and all(e["calculationStatus"] == "CALCULATED" and not e["blocked"] for e in rows), [(e["employeeName"], e["calculationStatus"], e.get("blockedReasonMessage"), e.get("blockedReason")) for e in rows]
    r = http.post("/api/payroll/runs", headers=headers, json={k: v for k, v in preview.items() if k != "country"})
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["employees"] == 2 and D(run["gross"]) == D("11000.00") and D(run["gross"]) - D(run["deductions"]) == D(run["net"])
    _run_to_closed_and_check(http, db, headers, run, 2)
    # The payslip is a German one: a CTC-only employee is not given an invented HRA / "Other allowances" split, and amounts read 6.000,00.
    import pypdf

    first = http.get(f"/api/payroll/runs/{run['id']}/items", headers=headers).json()[0]
    pdf = http.get(f"/api/payroll/payslips/{first['id']}/download", headers=headers).content
    text = "\n".join(pg.extract_text() for pg in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    assert "Housing Allowance" not in text and "Other Allowances" not in text and "Basic Salary" in text, text
    assert "6.000,00" in text or "5.000,00" in text, text
    assert "6,000.00" not in text and "5,000.00" not in text


def test_france_import_to_closed_run(http, db):
    from decimal import Decimal

    from app.modules.payroll import service
    from app.modules.payroll.models import JurisdictionPack, TaxSlab
    from app.modules.payroll.schemas import FrancePASRateUpsert

    headers, user = _register(http, db, "France", "admin@journey-sarl.example")
    pack = JurisdictionPack(pack_id="FR-PAYROLL-2026", jurisdiction_country="FR", pack_type="tax", version="1.0", status="Active",
                            effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31), tax_year="2026", currency="EUR")
    db.add(pack)
    db.commit()
    db.refresh(pack)
    service.seed_france_pack_rows(db, pack)
    for lo, hi, rate in (("0", "1500", "0"), ("1500", "3000", "5"), ("3000", None, "10")):
        db.add(TaxSlab(organization_id=None, jurisdiction_country="FR", jurisdiction_pack_id=pack.id, min_amount=Decimal(lo),
                       max_amount=Decimal(hi) if hi else None, rate_pct=Decimal(rate), rate_label=f"{rate}%", tax_formula="",
                       rule_type="FR_PAS_NEUTRAL", effective_from=date(2026, 5, 1), effective_to=date(2026, 12, 31)))
    db.commit()
    cf = {"nir": "185057800608436", "cadre": "NO", "short_contract": "NO", "apprentice": "NO"}
    ids = _bulk(http, headers, [
        {"name": "Camille Dupont", "email": "camille@journey-sarl.example", "countryCode": "FR", "ctc": "48000", "basic": "48000",
         "dateOfJoining": "2024-01-08", "dateOfBirth": "1990-03-03", "designation": "Analyst", "complianceFields": cf},
        {"name": "Louis Martin", "email": "louis@journey-sarl.example", "countryCode": "FR", "ctc": "60000", "basic": "60000",
         "dateOfJoining": "2024-03-04", "dateOfBirth": "1985-05-05", "designation": "Engineer",
         "complianceFields": {**cf, "nir": "185057800608463", "cadre": "YES"}}])
    empty = http.get("/api/payroll/france/employer-profile", headers=headers)          # not set up yet: a normal state, not a 404
    assert empty.status_code == 200 and empty.json() is None, empty.text
    keys = {f["key"] for f in _readiness(http, headers, "FR")["org"]}
    assert keys == {"fr.org.establishment_rates"}, keys               # only the org's establishment rates are left to enter
    r = http.put("/api/payroll/france/establishment-rate-packs", headers=headers, json={
        "siret": "12345678901237", "communeInsee": "45234", "atMpRatePct": "1.5", "atMpSource": "Synthetic test notification",
        "vmSource": "Synthetic test notification", "vmRatePct": "0", "vmThresholdApplies": False, "fnalClass": "UNDER_50",
        "cfpClass": "UNDER_11", "effectif": 8, "effectiveFrom": "2026-01-01"})
    assert r.status_code == 200, r.text
    ready = _readiness(http, headers, "FR")
    assert ready["org"] == [] and not [f for f in ready["employees"] if f.get("severity") != "warning"], ready
    preview = {"employeeIds": ids, "country": "FR", "periodStart": PERIOD[0], "periodEnd": PERIOD[1], "payDate": PERIOD[2]}
    rows = http.post("/api/payroll/runs/preview", headers=headers, json=preview).json()["employees"]
    assert len(rows) == 2 and all(e["calculationStatus"] in ("CALCULATED", "CALCULATED_WITH_WARNINGS") and not e["blocked"] for e in rows), [(e["employeeName"], e["calculationStatus"], e.get("blockedReasonMessage"), e.get("blockedReason")) for e in rows]
    r = http.post("/api/payroll/runs", headers=headers, json={k: v for k, v in preview.items() if k != "country"})
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["employees"] == 2 and D(run["gross"]) == D("9000.00") and D(run["gross"]) - D(run["deductions"]) == D(run["net"])
    _run_to_closed_and_check(http, db, headers, run, 2)
