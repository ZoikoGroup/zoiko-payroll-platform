"""Compliance > Contribution Rates / Tax Configuration pages: an organization of country X must see country X's own components and
slabs, never another country's (India's was seen on a South-Africa-only organization), whatever was seeded first.

The pages call GET /payroll/compliance/contribution-rates?country=<code> and /tax-slabs?country=<code>. Lazy app.* imports."""
import time
from datetime import date

import pytest

COUNTRIES = [("South Africa", "ZA"), ("Japan", "JP"), ("United Arab Emirates", "AE"), ("France", "FR"), ("Hong Kong", "HK"),
             ("Germany", "DE")]


@pytest.fixture()
def http(db, published_professional_plan, monkeypatch):
    import app.database as database
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from app.core.rate_limiter import limiter
    from app.main import app

    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False))
    db.connection().connection.dbapi_connection.create_function("pg_advisory_xact_lock", 1, lambda key: 1)
    monkeypatch.setattr(limiter, "enabled", False)
    app.dependency_overrides[database.get_db] = lambda: db
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.pop(database.get_db, None)


def _seed_india_first(db):
    """India is the sample jurisdiction: an ACTIVE canonical pack with its own PF / ESI rows and a slab, seeded BEFORE anything else."""
    from decimal import Decimal

    from app.modules.payroll.models import ContributionRate, JurisdictionPack, TaxSlab

    pack = JurisdictionPack(pack_id="IN-TEST-2026", jurisdiction_country="IN", pack_type="tax", version="1.0", status="Active",
                            effective_from=date(2020, 1, 1), tax_year="2026", currency="INR")
    db.add(pack)
    db.commit()
    db.add(ContributionRate(organization_id=None, jurisdiction_country="IN", jurisdiction_pack_id=pack.id, component_key="epf_employee",
                            label="Provident Fund (India)", employee_share="12%", employer_share="12%", total="24%",
                            employee_rate_pct=Decimal("12"), employer_rate_pct=Decimal("12"), sort_order=1))
    db.add(TaxSlab(organization_id=None, jurisdiction_country="IN", jurisdiction_pack_id=pack.id, min_amount=Decimal("0"),
                   max_amount=Decimal("300000"), rate_pct=Decimal("5"), rate_label="5% (India)", tax_formula="", rule_type="MARGINAL_RATE",
                   sort_order=1))
    db.commit()


def _seed_country(db, code):
    if code == "ZA":
        from app.modules.payroll import south_africa_service as svc

        packs = [svc.seed_south_africa_pack(db)]
    elif code == "JP":
        from app.modules.payroll import japan_service

        packs = [japan_service.seed_japan_pack(db)]
    elif code == "AE":
        from scripts.seed_uae_canonical_pack import seed_uae_pack

        packs = [seed_uae_pack(db)]
    elif code == "HK":
        from scripts.seed_hong_kong_canonical_pack import seed_hong_kong_all

        packs = list(seed_hong_kong_all(db))
    elif code == "FR":
        from app.modules.payroll import service
        from app.modules.payroll.models import JurisdictionPack

        pack = JurisdictionPack(pack_id="FR-PAYROLL-2026", jurisdiction_country="FR", pack_type="tax", version="1.0", status="Active",
                                effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31), tax_year="2026", currency="EUR")
        db.add(pack)
        db.commit()
        db.refresh(pack)
        service.seed_france_pack_rows(db, pack)
        packs = [pack]
    else:
        packs = []                                   # Germany: statutory registries, no contribution-rate pack
    for p in packs:
        p.status = "Active"
    db.commit()


def _register(http, db, country, email):
    from app.modules.auth.models import User
    from app.modules.auth.service import issue_access_token

    r = http.post("/api/auth/register-trial", json={"organization": "Tester Org", "name": "Test Admin", "email": email,
                                                    "password": "a-strong-password-1", "country": country})
    assert r.status_code == 200, r.text
    user = db.query(User).filter(User.email == email).one()
    return {"Authorization": "Bearer " + issue_access_token(user, mfa_at=int(time.time()))}, user


def _countries_of(db, model, ids):
    return {r.jurisdiction_country for r in db.query(model).filter(model.id.in_(ids)).all()} if ids else set()


@pytest.mark.parametrize("name,code", COUNTRIES)
@pytest.mark.parametrize("india_first", [True, False])
def test_each_country_sees_only_its_own_rates_and_slabs(http, db, name, code, india_first):
    from app.modules.payroll.models import ContributionRate, TaxSlab

    if india_first:
        _seed_india_first(db)
    _seed_country(db, code)
    headers, _user = _register(http, db, name, f"admin-{code.lower()}-{int(india_first)}@tester-org.example")
    rates = http.get("/api/payroll/compliance/contribution-rates", headers=headers, params={"country": code})
    slabs = http.get("/api/payroll/compliance/tax-slabs", headers=headers, params={"country": code})
    assert rates.status_code == 200 and slabs.status_code == 200, (rates.text, slabs.text)
    r_ids, s_ids = [x["id"] for x in rates.json()], [x["id"] for x in slabs.json()]
    print(f"\n{code} india_first={india_first}: {len(r_ids)} rates, {len(s_ids)} slabs; "
          f"rate countries={_countries_of(db, ContributionRate, r_ids)} slab countries={_countries_of(db, TaxSlab, s_ids)}")
    assert _countries_of(db, ContributionRate, r_ids) <= {code}
    assert _countries_of(db, TaxSlab, s_ids) <= {code}
    assert not any("India" in x["label"] for x in rates.json())


def test_endpoint_without_a_country_is_refused_not_answered_with_india(http, db):
    _seed_india_first(db)
    headers, _user = _register(http, db, "South Africa", "nocountry@tester-org.example")
    for path in ("contribution-rates", "tax-slabs", "tax-slabs/state"):
        r = http.get(f"/api/payroll/compliance/{path}", headers=headers)
        assert r.status_code == 422, (path, r.status_code, r.text[:120])
