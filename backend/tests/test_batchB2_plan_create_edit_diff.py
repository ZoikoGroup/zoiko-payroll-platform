"""
tests/test_batchB2_plan_create_edit_diff.py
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

_TMP = tempfile.mkdtemp(prefix="b2_test_")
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

_super = User(email="b2-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Mc", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_B2_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-B2", component_type="PROFESSIONAL", currency="USD",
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
    login = mfa_login(client, json={"email": "b2-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}



from sqlalchemy.exc import IntegrityError  # noqa: E402
from app.modules.auth.models import User as _User, UserRole as _Role  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCommercialAuditEvent as _Audit, BillingPlan, BillingPlanVersion, BillingPriceCatalogItem)
from app.modules.billing import plan_catalog as _pc  # noqa: E402

_second = _User(email="b2-second@example.com", hashed_password=hash_password("strong-password"),
                role=_Role.SUPER_ADMIN, first_name="Second", last_name="Admin", is_active=True)
_db.add(_second)
_db.commit()
_SECOND_ID = _second.id
_PLAN_ID = _db.query(BillingPlan).filter_by(code="PROFESSIONAL").one().id


@pytest.fixture(scope="module")
def headers2(client):
    login = mfa_login(client, json={"email": "b2-second@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}

_BASE = "/api/super-admin/billing"


def _create(client, headers, code="STARTER_X", **over):
    body = {"code": code, "name": "Starter X", "monthly_price": "19.00", "currency": "USD",
            "flags": {"max_entities": 2, "max_jurisdictions": 1, "multi_entity": None, "api_access": 0}, **over}
    return client.post(f"{_BASE}/plans/with-draft", json=body, headers=headers)


def test_create_plan_form_makes_plan_draft_version_limits_and_draft_price(client, headers):
    r = _create(client, headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["plan"]["code"] == "STARTER_X" and out["version"]["status"] == "DRAFT"
    assert out["price"]["status"] == "DRAFT" and out["price"]["unit_amount"] == "19.00"
    m = client.get(f"{_BASE}/entitlement-matrix", headers=headers).json()
    col = next(c for c in m["columns"] if c["plan_code"] == "STARTER_X")
    assert col["cells"]["max_entities"] == {"state": "limit", "value": 2}
    assert col["cells"]["multi_entity"]["state"] == "yes" and col["cells"]["api_access"]["state"] == "no"
    assert col["pending_prices"][0]["amount"] == "19.00"           # a price waiting for a second admin
    assert col["created_by_user_id"] == _super.id and col["monthly_price_usd"] is None   # nothing live yet


def test_create_plan_rejects_bad_code_duplicate_unknown_feature_and_bad_limit(client, headers):
    assert _create(client, headers, code="bad code").status_code == 400
    assert _create(client, headers, code="STARTER_X").status_code in (400, 409)        # duplicate (after test above)
    assert _create(client, headers, code="STARTER_Y", flags={"nonsense": 1}).status_code == 400
    assert _create(client, headers, code="STARTER_Z", flags={"max_entities": -3}).status_code == 400


def test_second_admin_approves_and_publishes_version_and_price_not_the_author(client, headers, headers2):
    out = _create(client, headers, code="STARTER_P").json()
    vid, pid = out["version"]["id"], out["price"]["id"]
    assert client.put(f"{_BASE}/plan-versions/{vid}/status", json={"status": "APPROVED"}, headers=headers).status_code == 400
    assert client.put(f"{_BASE}/plan-versions/{vid}/status", json={"status": "APPROVED"}, headers=headers2).status_code == 200
    assert client.put(f"{_BASE}/plan-versions/{vid}/status", json={"status": "PUBLISHED"}, headers=headers).status_code == 400
    assert client.put(f"{_BASE}/plan-versions/{vid}/status", json={"status": "PUBLISHED"}, headers=headers2).status_code == 200
    assert client.put(f"{_BASE}/price-catalog/items/{pid}/status", json={"status": "APPROVED"}, headers=headers).status_code == 400
    assert client.put(f"{_BASE}/price-catalog/items/{pid}/status", json={"status": "APPROVED"}, headers=headers2).status_code == 200
    assert client.put(f"{_BASE}/price-catalog/items/{pid}/status", json={"status": "PUBLISHED"}, headers=headers2).status_code == 200
    col = next(c for c in client.get(f"{_BASE}/entitlement-matrix", headers=headers).json()["columns"]
               if c["plan_code"] == "STARTER_P")
    assert col["status"] == "PUBLISHED" and col["monthly_price_usd"] == "19.00"


def test_edit_makes_a_new_draft_copy_and_what_changed_lists_only_the_differences(client, headers, headers2):
    out = _create(client, headers, code="STARTER_E").json()
    v1 = out["version"]["id"]
    client.put(f"{_BASE}/plan-versions/{v1}/status", json={"status": "APPROVED"}, headers=headers2)
    client.put(f"{_BASE}/plan-versions/{v1}/status", json={"status": "PUBLISHED"}, headers=headers2)
    r = client.post(f"{_BASE}/plan-versions/{v1}/clone", json={"changes": {"max_entities": 5, "assist": None}}, headers=headers)
    assert r.status_code == 200, r.text
    v2 = r.json()
    assert v2["version"] == 2 and v2["status"] == "DRAFT"
    assert _db.query(BillingPlanVersion).get(v1).status == "PUBLISHED"        # the live version is untouched
    diff = client.get(f"{_BASE}/plan-versions/{v2['id']}/changes", headers=headers).json()
    assert diff["compared_with"] == 1
    got = {c["key"]: (c["from"], c["to"]) for c in diff["changes"]}
    assert got == {"max_entities": (2, 5), "assist": ("absent", None)}         # nothing else changed
    assert all(c["label"] for c in diff["changes"])


def test_create_plan_is_all_or_nothing_a_failing_price_leaves_no_plan_or_version(client, headers):
    from app.modules.billing.models import BillingPlan as _P, BillingPlanVersion as _V
    r = _create(client, headers, code="ATOMIC_X", monthly_price="-5")
    assert r.status_code == 400, r.text
    s = SessionLocal()
    try:
        assert s.query(_P).filter_by(code="ATOMIC_X").count() == 0
        assert s.query(BillingPriceCatalogItem).filter_by(component_type="ATOMIC_X").count() == 0
    finally:
        s.close()
    assert _create(client, headers, code="ATOMIC_X").status_code == 200        # the code is still free
