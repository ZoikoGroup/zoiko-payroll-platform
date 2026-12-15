"""
tests/test_batchA6_custom_plan_codes.py
---------------------------------
Batch A item 6: free-text plan codes (^[A-Z0-9_]{2,30}$), unique, immutable once
published; the four legacy codes and the configured trial codes keep working.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

_TMP = tempfile.mkdtemp(prefix="pc_test_")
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

_super = User(email="pc-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Pc", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_PC_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-PC", component_type="PROFESSIONAL", currency="USD",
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
    login = mfa_login(client, json={"email": "pc-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}



from app.modules.billing.models import BillingPlan, BillingPlanVersion  # noqa: E402
from app.modules.billing import plan_catalog as _pc  # noqa: E402


def _create(client, headers, code, name="X plan"):
    return client.post("/api/super-admin/billing/plans", headers=headers, json={"code": code, "name": name})


@pytest.mark.parametrize("code", ["PARTNER_GOLD", "AB", "TIER2025", "A_" + "B" * 28, "ENTERPRISE_PLUS", "LEGACY_9"])
def test_valid_custom_codes_are_accepted(client, headers, code):
    r = _create(client, headers, code)
    assert r.status_code in (200, 201), r.text
    assert r.json()["code"] == code


@pytest.mark.parametrize("code", ["a", "A", "partner", "Partner_Gold", "PARTNER-GOLD", "PARTNER GOLD", "X" * 31,
                                  "PARTNER:BWM", "", "PLAN!", "ÅB"])
def test_invalid_codes_are_rejected_with_a_plain_message(client, headers, code):
    r = _create(client, headers, code)
    assert r.status_code == 422, r.text
    assert "capital letters" in r.text


def test_codes_are_unique(client, headers):
    assert _create(client, headers, "UNIQ_ONE").status_code in (200, 201)
    r = _create(client, headers, "UNIQ_ONE")
    assert r.status_code in (400, 409), r.text
    _db.expire_all()
    assert _db.query(BillingPlan).filter_by(code="UNIQ_ONE").count() == 1


def test_the_four_legacy_codes_still_validate():
    for code in ("CORE", "PROFESSIONAL", "BUSINESS", "ENTERPRISE"):
        assert _pc.validate_plan_code(code) == code


def test_service_validates_too_for_scripts_that_bypass_the_api():
    with pytest.raises(Exception):
        _pc.create_plan(_db, "bad code", "x", actor_user_id=_super.id)


def test_code_is_editable_while_no_version_is_published_but_frozen_after():
    plan = _pc.create_plan(_db, "FREEZE_ME", "Freeze", actor_user_id=_super.id)
    plan.code = "FREEZE_ME_2"
    _db.commit()                                      # no published version yet: allowed
    v = _pc.create_plan_version(_db, plan.id, {}, {}, actor_user_id=_super.id)
    _pc.approve_plan_version(_db, v.id, actor_user_id=_super.id)
    _pc.publish_plan_version(_db, v.id, published_by_user_id=_super.id)
    plan.code = "FREEZE_ME_3"
    with pytest.raises(ValueError, match="cannot be changed"):
        _db.commit()
    _db.rollback()
    _db.expire_all()
    assert _db.query(BillingPlan).filter_by(id=plan.id).one().code == "FREEZE_ME_2"
    _pc.retire_plan_version(_db, v.id, actor_user_id=_super.id)                          # retired is frozen too
    plan = _db.query(BillingPlan).filter_by(id=plan.id).one()
    plan.code = "FREEZE_ME_4"
    with pytest.raises(ValueError):
        _db.commit()
    _db.rollback()


def test_renaming_the_plan_is_not_blocked_by_the_freeze():
    plan = _db.query(BillingPlan).filter_by(code="FREEZE_ME_2").one()
    plan.name = "Renamed"
    _db.commit()


def test_trial_codes_come_from_settings_and_default_to_the_historical_plans():
    from app.config import settings
    from app.modules.billing import plan_resolver
    assert settings.TRIAL_EFFECTIVE_PLAN_CODE == "CORE" and settings.TRIAL_TARGET_PLAN_CODE == "PROFESSIONAL"
    assert plan_resolver.TRIAL_EFFECTIVE_PLAN_CODE == settings.TRIAL_EFFECTIVE_PLAN_CODE


def test_a_custom_plan_does_not_disturb_the_published_lookup_of_legacy_plans():
    assert _pc.get_published_plan_version(_db, "PROFESSIONAL") is not None
