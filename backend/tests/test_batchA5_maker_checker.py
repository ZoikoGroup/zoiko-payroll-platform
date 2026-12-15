"""
tests/test_batchA5_maker_checker.py
-----------------------------
Batch A item 5: approver != author for plan versions and price changes, enforced
by the HTTP routes and backed by DB check constraints.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

_TMP = tempfile.mkdtemp(prefix="mc_test_")
os.environ["PAYROLL_DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'test.sqlite3')}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_FROM_EMAIL"] = ""
os.environ["ASSIST_SWEEP_ENABLED"] = "false"
os.environ["TRIAL_SWEEP_ENABLED"] = "false"
os.environ["STRIPE_SECRET_KEY"] = "sk_test_FAKE"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_saved_app_modules = {m: mod for m, mod in sys.modules.items() if m == "app" or m.startswith("app.")}
for _m in list(_saved_app_modules):
    del sys.modules[_m]

import pytest  # noqa: E402
import stripe  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.engine import make_url as _make_url  # noqa: E402

from app.main import app  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.database import Base, SessionLocal, engine, initialize_database  # noqa: E402
from app.modules.auth.models import User, UserRole  # noqa: E402
from app.modules.billing import plan_catalog  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCommercialAuditEvent,
    BillingPriceCatalogItem,
    BillingSubscription,
    CatalogItemStatus,
    SubscriptionStatus,
)
from app.modules.organizations.models import Organization  # noqa: E402
from tests._mfa_login import mfa_login  # noqa: E402

assert _make_url(engine.url).get_backend_name() == "sqlite", engine.url

Base.metadata.create_all(bind=engine)
initialize_database()
_db = SessionLocal()

_super = User(email="mc-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Mc", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_MC_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-MC", component_type="PROFESSIONAL", currency="USD",
                                unit_amount=Decimal("50.00"), status=CatalogItemStatus.PUBLISHED.value))
_db.commit()
_n = {"i": 0}



# ── Module isolation (same pattern as test_billing_sync_stripe.py) ───────────
_fresh_app_modules = {m: mod for m, mod in sys.modules.items() if m == "app" or m.startswith("app.")}
for _m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
    del sys.modules[_m]
sys.modules.update(_saved_app_modules)
del _saved_app_modules


@pytest.fixture(scope="module", autouse=True)
def _own_app_modules():
    outside = {m: sys.modules[m] for m in list(sys.modules) if m == "app" or m.startswith("app.")}
    for m in outside:
        del sys.modules[m]
    sys.modules.update(_fresh_app_modules)
    try:
        yield
    finally:
        for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
            del sys.modules[m]
        sys.modules.update(outside)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def headers(client):
    login = mfa_login(client, json={"email": "mc-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}



from sqlalchemy.exc import IntegrityError  # noqa: E402
from app.modules.auth.models import User as _User, UserRole as _Role  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCommercialAuditEvent as _Audit, BillingPlan, BillingPlanVersion, BillingPriceCatalogItem)
from app.modules.billing import plan_catalog as _pc  # noqa: E402

_second = _User(email="mc-second@example.com", hashed_password=hash_password("strong-password"),
                role=_Role.SUPER_ADMIN, first_name="Second", last_name="Admin", is_active=True)
_db.add(_second)
_db.commit()
_SECOND_ID = _second.id
_PLAN_ID = _db.query(BillingPlan).filter_by(code="PROFESSIONAL").one().id


@pytest.fixture(scope="module")
def headers2(client):
    login = mfa_login(client, json={"email": "mc-second@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _draft(client, headers):
    r = client.post(f"/api/super-admin/billing/plans/{_PLAN_ID}/versions", headers=headers,
                    json={"feature_set": {}, "scale_limits": {}})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _status(client, headers, vid, status):
    return client.put(f"/api/super-admin/billing/plan-versions/{vid}/status", headers=headers, json={"status": status})


def test_author_is_recorded_on_create(client, headers):
    vid = _draft(client, headers)
    _db.expire_all()
    assert _db.query(BillingPlanVersion).filter_by(id=vid).one().created_by_user_id == _super.id


def test_author_cannot_approve_their_own_version(client, headers):
    vid = _draft(client, headers)
    r = _status(client, headers, vid, "APPROVED")
    assert r.status_code == 400 and "authored" in r.text
    _db.expire_all()
    assert _db.query(BillingPlanVersion).filter_by(id=vid).one().status == "DRAFT"


def test_other_admin_approves_then_author_cannot_publish_but_approver_can(client, headers, headers2):
    vid = _draft(client, headers)
    assert _status(client, headers2, vid, "APPROVED").status_code == 200
    r = _status(client, headers, vid, "PUBLISHED")                    # author tries to publish
    assert r.status_code == 400 and "authored" in r.text
    assert _status(client, headers2, vid, "PUBLISHED").status_code == 200
    _db.expire_all()
    v = _db.query(BillingPlanVersion).filter_by(id=vid).one()
    assert (v.created_by_user_id, v.approved_by_user_id, v.published_by_user_id) == (_super.id, _SECOND_ID, _SECOND_ID)
    assert v.status == "PUBLISHED" and v.approved_at is not None
    ev = _db.query(_Audit).filter_by(event_type="PLAN_VERSION_PUBLISHED").order_by(_Audit.id.desc()).first()
    assert ev.payload["author_user_id"] == _super.id and ev.payload["approved_by_user_id"] == _SECOND_ID
    assert ev.payload["maker_checker"] is True


def test_legacy_version_without_author_fails_closed_on_the_api(client, headers2):
    v = BillingPlanVersion(plan_id=_PLAN_ID, version=999, status="DRAFT", created_by_user_id=None)
    _db.add(v)
    _db.commit()
    r = _status(client, headers2, v.id, "APPROVED")
    assert r.status_code == 400 and "no recorded author" in r.text


def test_internal_service_path_still_works_for_seed_scripts():
    """Seeds/system callers use the service directly (maker_checker defaults off) and leave approver NULL."""
    v = _pc.create_plan_version(_db, _PLAN_ID, {}, {}, actor_user_id=_super.id)
    _pc.approve_plan_version(_db, v.id, actor_user_id=_super.id)
    _db.refresh(v)
    assert v.status == "APPROVED" and v.approved_by_user_id is None


def test_db_check_blocks_same_person_even_if_the_app_is_bypassed():
    v = BillingPlanVersion(plan_id=_PLAN_ID, version=1001, status="DRAFT", created_by_user_id=_super.id,
                           approved_by_user_id=_super.id)
    _db.add(v)
    with pytest.raises(IntegrityError):
        _db.commit()
    _db.rollback()
    v = BillingPlanVersion(plan_id=_PLAN_ID, version=1002, status="DRAFT", created_by_user_id=_super.id,
                           published_by_user_id=_super.id)
    _db.add(v)
    with pytest.raises(IntegrityError):
        _db.commit()
    _db.rollback()


# ── price changes ────────────────────────────────────────────────────────

def _propose(client, headers, **kw):
    body = {"component_type": "PROFESSIONAL", "currency": "USD", "unit_amount": "60.00",
            "reason": "annual price review", **kw}
    return client.post("/api/super-admin/billing/price-catalog/items", headers=headers, json=body)


def _seed_published(component="PROFESSIONAL", amount="50.00"):
    item = BillingPriceCatalogItem(catalog_version="seed", component_type=component, currency="USD",
                                   unit_amount=Decimal(amount), status="PUBLISHED")
    _db.add(item)
    _db.commit()
    return item.id


def test_price_change_needs_a_second_person_and_retires_the_old_price(client, headers, headers2):
    old_id = _seed_published("PRICEA", "50.00")
    r = _propose(client, headers, component_type="PRICEA", unit_amount="65.00", replaces_item_id=old_id)
    assert r.status_code == 200, r.text
    new_id = r.json()["id"]
    # nothing changes while it is a draft
    assert _pc.resolve_plan_monthly_price_cents(_db, "PRICEA") == 5000
    assert client.put(f"/api/super-admin/billing/price-catalog/items/{new_id}/status", headers=headers,
                      json={"status": "APPROVED"}).status_code == 400            # proposer cannot approve
    assert client.put(f"/api/super-admin/billing/price-catalog/items/{new_id}/status", headers=headers2,
                      json={"status": "APPROVED"}).status_code == 200
    assert client.put(f"/api/super-admin/billing/price-catalog/items/{new_id}/status", headers=headers,
                      json={"status": "PUBLISHED"}).status_code == 400            # nor publish
    assert client.put(f"/api/super-admin/billing/price-catalog/items/{new_id}/status", headers=headers2,
                      json={"status": "PUBLISHED"}).status_code == 200
    _db.expire_all()
    assert _pc.resolve_plan_monthly_price_cents(_db, "PRICEA") == 6500          # not 11500: old row retired
    assert _db.query(BillingPriceCatalogItem).filter_by(id=old_id).one().status == "RETIRED"
    ev = _db.query(_Audit).filter_by(event_type="PRICE_ITEM_PROPOSED").order_by(_Audit.id.desc()).first()
    assert ev.payload["previous_amount"] == "50.00" and ev.payload["unit_amount"] == "65.00"


def test_price_proposal_validation(client, headers):
    pub = _seed_published("PRICEB", "10.00")
    assert _propose(client, headers, component_type="PRICEB").status_code == 400             # would double up
    assert _propose(client, headers, component_type="PRICEC", unit_amount="0").status_code == 400
    assert _propose(client, headers, component_type="PRICEC", unit_amount="1.005").status_code == 400
    assert _propose(client, headers, component_type="PRICEC", reason="x").status_code == 400
    assert _propose(client, headers, component_type="bad code!").status_code == 400
    assert _propose(client, headers, component_type="PRICEC", currency="USD1").status_code == 400
    assert _propose(client, headers, component_type="PRICEC", replaces_item_id=pub).status_code == 400   # other component


def test_db_check_on_price_items():
    item = BillingPriceCatalogItem(catalog_version="x", component_type="Z", currency="USD", unit_amount=Decimal("1"),
                                   status="DRAFT", created_by_user_id=_super.id, approved_by_user_id=_super.id)
    _db.add(item)
    with pytest.raises(IntegrityError):
        _db.commit()
    _db.rollback()


def test_price_endpoints_require_super_admin(client):
    assert client.get("/api/super-admin/billing/price-catalog").status_code in (401, 403)
    assert client.post("/api/super-admin/billing/price-catalog/items", json={}).status_code in (401, 403, 422)
