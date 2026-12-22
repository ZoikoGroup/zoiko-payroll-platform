"""
tests/test_batchA7_entitlement_matrix.py
----------------------------------
Batch A item 7: super-admin matrix of ALL plans and versions with honest cells
(0 = no, NULL = yes/Unlimited, number = cap, 'na' only for order-form Enterprise).
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

_TMP = tempfile.mkdtemp(prefix="em_test_")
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

_super = User(email="em-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Em", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_EM_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-EM", component_type="PROFESSIONAL", currency="USD",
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
    login = mfa_login(client, json={"email": "em-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}



from app.modules.billing import plan_catalog as _pc  # noqa: E402
from app.modules.billing.entitlement_matrix import cell_for  # noqa: E402
from app.modules.billing.models import BillingEntitlementFlag  # noqa: E402


def _flags(version_id, **flags):
    for key, value in flags.items():
        _db.add(BillingEntitlementFlag(plan_version_id=version_id, feature_key=key, limit_value=value))
    _db.commit()


def _version(plan, *, publish=False, retire=False, **flags):
    v = _pc.create_plan_version(_db, plan.id, {}, {}, actor_user_id=_super.id)
    _flags(v.id, **flags)
    if publish or retire:
        _pc.approve_plan_version(_db, v.id, actor_user_id=_super.id)
        _pc.publish_plan_version(_db, v.id, published_by_user_id=_super.id)
    if retire:
        _pc.retire_plan_version(_db, v.id, actor_user_id=_super.id)
    return v


def _matrix(client, headers):
    r = client.get("/api/super-admin/billing/entitlement-matrix", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _col(m, code, version):
    return next(c for c in m["columns"] if c["plan_code"] == code and c["version"] == version)


def test_cell_semantics():
    assert cell_for("boolean", True, 0)["state"] == "no"            # limit 0 = cross, never "0"
    assert cell_for("boolean", True, None)["state"] == "yes"
    assert cell_for("boolean", False, None)["state"] == "no"        # no row = not entitled
    assert cell_for("limit", True, None)["state"] == "unlimited"
    assert cell_for("limit", True, 10) == {"state": "limit", "value": 10}
    assert cell_for("limit", True, 0)["state"] == "no"
    assert cell_for("limit", False, None)["state"] == "no"


def test_lists_every_status_and_renders_core_booleans_as_crosses(client, headers):
    core = _pc.create_plan(_db, "CORE", "Core", actor_user_id=_super.id)
    pro = _db.query(__import__("app.modules.billing.models", fromlist=["BillingPlan"]).BillingPlan).filter_by(code="PROFESSIONAL").one()
    _version(core, publish=True, multi_entity=0, multi_currency=0, assist=0, max_entities=1, payroll_runs=None)
    _version(pro, publish=True, multi_entity=None, max_entities=3, max_billable_worker_months=None)
    _version(pro, multi_entity=None)                                       # draft
    _version(core, retire=True, max_entities=1)                            # retired (v2 of CORE)
    m = _matrix(client, headers)
    statuses = {c["status"] for c in m["columns"] if c["kind"] == "plan"}
    assert {"PUBLISHED", "DRAFT", "RETIRED"} <= statuses
    core_v1 = _col(m, "CORE", 1)
    assert core_v1["cells"]["multi_entity"]["state"] == "no" and core_v1["cells"]["assist"]["state"] == "no"
    assert core_v1["cells"]["max_entities"] == {"state": "limit", "value": 1}
    assert core_v1["cells"]["payroll_runs"]["state"] == "unlimited"   # payroll_runs is now a per-month count: NULL = Unlimited
    pro_v1 = _col(m, "PROFESSIONAL", 2)   # v1 is the harness version (no flags)
    assert pro_v1["cells"]["max_billable_worker_months"]["state"] == "unlimited"
    assert pro_v1["cells"]["multi_entity"]["state"] == "yes"
    assert _col(m, "CORE", 1)["is_current"] is True and _col(m, "CORE", 2)["is_current"] is False


def test_no_cell_is_na_for_a_normal_plan_and_every_registry_key_is_listed(client, headers):
    m = _matrix(client, headers)
    for c in m["columns"]:
        if c["kind"] == "plan":
            assert all(cell["state"] != "na" for cell in c["cells"].values())
            assert set(c["cells"]) == {k["key"] for k in m["keys"]}
    flagged = {k["key"]: k for k in m["keys"]}
    assert flagged["max_schedules"]["enforced"] is True and flagged["api_access"]["enforced"] is True
    assert flagged["multi_entity"]["enforced"] is True


def test_enterprise_without_versions_is_an_order_form_column_with_na_cells(client, headers):
    m = _matrix(client, headers)
    ent = [c for c in m["columns"] if c["plan_code"] == "ENTERPRISE"]
    assert len(ent) == 1 and ent[0]["kind"] == "order_form" and "order form" in ent[0]["note"]
    assert all(cell["state"] == "na" for cell in ent[0]["cells"].values())


def test_enterprise_with_a_version_is_a_normal_column_with_the_note(client, headers):
    ent = _pc.create_plan(_db, "ENTERPRISE", "Enterprise", actor_user_id=_super.id)
    _version(ent, publish=True, multi_entity=None)
    m = _matrix(client, headers)
    cols = [c for c in m["columns"] if c["plan_code"] == "ENTERPRISE"]
    assert len(cols) == 1 and cols[0]["kind"] == "plan" and cols[0]["note"]


def test_unregistered_keys_still_appear(client, headers):
    pro = _db.query(__import__("app.modules.billing.models", fromlist=["BillingPlan"]).BillingPlan).filter_by(code="PROFESSIONAL").one()
    _version(pro, publish=True, some_future_flag=None)
    m = _matrix(client, headers)
    assert any(k["key"] == "some_future_flag" for k in m["keys"])


def test_plans_are_ordered_core_first(client, headers):
    codes = [c["plan_code"] for c in _matrix(client, headers)["columns"]]
    assert codes.index("CORE") < codes.index("PROFESSIONAL")


def test_matrix_requires_super_admin(client):
    assert client.get("/api/super-admin/billing/entitlement-matrix").status_code in (401, 403)
