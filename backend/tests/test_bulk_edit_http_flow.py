"""End-to-end over HTTP for the bulk-edit save path the readiness cards use: POST /api/payroll/employees/bulk-update with a date of birth, then
GET /api/payroll/readiness. Real app routers and real services; only authentication is replaced by a fixed org-admin principal.
(Production cannot be driven from a test: this proves the deployed code path, not the deployed instance.) Lazy app.* imports."""
from datetime import date

import pytest

START, END = date(2026, 4, 1), date(2026, 4, 30)


@pytest.fixture()
def http(db, organization, monkeypatch):
    import app.database as database
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from app.core import dependencies as deps
    from app.main import app

    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False))
    organization.workspace_type = "EVALUATION"          # require_active_subscription needs no Subscription row for an evaluation workspace
    db.commit()

    class Admin:
        id, email, role, organization_id = 1, "admin@example.test", "org_admin", organization.id

    admin = Admin()
    overrides = {database.get_db: lambda: db, deps.get_current_user: lambda: admin, deps.get_current_payroll_operator: lambda: admin,
                 deps.get_current_org_scoped_principal: lambda: admin, deps.get_organization_id: lambda: organization.id}
    app.dependency_overrides.update(overrides)
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        for key in overrides:
            app.dependency_overrides.pop(key, None)


def _emp(db, org, country, code, facts=None):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code=country, status="Active",
                        date_of_joining=date(2020, 1, 1), compliance_fields=dict(facts or {}))
    db.add(e)
    db.commit()
    return e


def _cards(http, country, emp_id):
    r = http.get("/api/payroll/readiness", params={"country": country, "period_start": START.isoformat(), "period_end": END.isoformat()})
    assert r.status_code == 200, r.text
    return {f["key"] for f in r.json()["employees"] if f.get("employeeId") == emp_id}


@pytest.mark.parametrize("country,key,facts", [
    ("HK", "hk.employee.date_of_birth", {}),
    ("ZA", "za.employee.date_of_birth", {"national_id": "9001015009087"}),
])
def test_bulk_edit_date_of_birth_over_http_clears_the_block_and_leaves_the_other_employee_blocked(http, db, organization, country, key, facts):
    a = _emp(db, organization, country, f"{country}A", facts)
    b = _emp(db, organization, country, f"{country}B", facts and {"passport_number": "A1234567"})
    assert key in _cards(http, country, a.id) and key in _cards(http, country, b.id)
    r = http.post("/api/payroll/employees/bulk-update", json={"employees": [{"id": a.id, "name": a.name, "dateOfBirth": "1990-01-31"}]})
    assert r.status_code == 200, r.text
    assert r.json()["updated"] == 1
    db.expire_all()
    assert a.date_of_birth == date(1990, 1, 31)
    assert key not in _cards(http, country, a.id)                 # the block cleared
    assert key in _cards(http, country, b.id)                     # fail-closed: nobody else was guessed a date


def test_bulk_edit_over_http_refuses_an_ambiguous_date_and_saves_nothing(http, db, organization):
    a = _emp(db, organization, "HK", "HKC")
    r = http.post("/api/payroll/employees/bulk-update", json={"employees": [{"id": a.id, "name": a.name, "dateOfBirth": "09/03/1988"}]})
    assert r.status_code == 200 and r.json()["updated"] == 0, r.text
    db.expire_all()
    assert a.date_of_birth is None and "hk.employee.date_of_birth" in _cards(http, "HK", a.id)
