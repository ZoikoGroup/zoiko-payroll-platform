import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="plan_resolver_bulk_")
os.environ["PAYROLL_DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'test.sqlite3')}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_FROM_EMAIL"] = ""
os.environ["ASSIST_SWEEP_ENABLED"] = "false"
os.environ["TRIAL_SWEEP_ENABLED"] = "false"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_saved_app_modules = {m: mod for m, mod in sys.modules.items() if m == "app" or m.startswith("app.")}
for _m in list(_saved_app_modules):
    del sys.modules[_m]

import pytest
from sqlalchemy import event
from sqlalchemy.engine import make_url as _make_url

from app.database import Base, SessionLocal, engine, initialize_database
from app.core.security import hash_password
from app.modules.auth.models import User, UserRole
from app.modules.billing import plan_catalog, plan_resolver
from app.modules.billing.feature_keys import MAX_ENTITIES, MAX_JURISDICTIONS, PAYROLL_RUNS
from app.modules.billing.models import BillingPriceCatalogItem, BillingSubscription, CatalogItemStatus, SubscriptionStatus
from app.modules.organizations.models import Organization

assert _make_url(engine.url).get_backend_name() == "sqlite", engine.url
Base.metadata.create_all(bind=engine)
initialize_database()
_db = SessionLocal()

_super = User(email="bulk-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="S", last_name="A", is_active=True)
_db.add(_super)
_db.flush()


def _publish(code, price, countries):
    plan = plan_catalog.create_plan(db=_db, code=code, name=code.title(), actor_user_id=_super.id)
    version = plan_catalog.create_plan_version(db=_db, plan_id=plan.id, feature_set={}, scale_limits={}, actor_user_id=_super.id)
    for key, value in ((PAYROLL_RUNS, None), (MAX_ENTITIES, 10), (MAX_JURISDICTIONS, countries)):
        plan_catalog.add_entitlement_flag(_db, version.id, key, value, actor_user_id=_super.id)
    plan_catalog.approve_plan_version(_db, version.id, actor_user_id=_super.id)
    plan_catalog.publish_plan_version(_db, version.id, published_by_user_id=_super.id)
    _db.add(BillingPriceCatalogItem(catalog_version="2026-BULK", component_type=code, currency="USD", unit_amount=Decimal(price), status=CatalogItemStatus.PUBLISHED.value))
    _db.commit()
    return version

_core = _publish("CORE", "20.00", 1)
_pro = _publish("PROFESSIONAL", "50.00", 3)

for i in range(1, 7):
    org = Organization(organization_name=f"Bulk Org {i}", organization_code=f"BULK{i:02d}", country="SG", is_active=True)
    _db.add(org)
    _db.flush()
    _db.add(BillingSubscription(
        organization_id=org.id,
        plan_version_id=_core.id if i % 2 else _pro.id,
        status=SubscriptionStatus.ACTIVE.value if i % 2 else SubscriptionStatus.TRIALING.value,
        current_period_start=datetime.utcnow() - timedelta(days=1),
        current_period_end=datetime.utcnow() + timedelta(days=29),
    ))
_db.commit()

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


def test_resolve_commercial_states_bulk_matches_single():
    ids = [o.id for o in _db.query(Organization).order_by(Organization.id.asc()).all()]
    bulk = plan_resolver.resolve_commercial_states(_db, ids, include_entitlements=False)
    for org_id in ids:
        single = plan_resolver.resolve_commercial_state(_db, org_id)
        single.pop("entitlements", None)
        assert bulk[org_id]["status"] == single["status"]
        assert bulk[org_id]["effective_plan"]["code"] == single["effective_plan"]["code"]
        assert bulk[org_id]["signup_path"] == single["signup_path"]


def test_resolve_commercial_states_query_count_bounded():
    ids = [o.id for o in _db.query(Organization).order_by(Organization.id.asc()).all()]
    stmts = []
    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        stmts.append(statement)
    event.listen(engine, "before_cursor_execute", before_cursor_execute)
    try:
        plan_resolver.resolve_commercial_states(_db, ids, include_entitlements=False)
    finally:
        event.remove(engine, "before_cursor_execute", before_cursor_execute)
    # fixed batch queries; allow small headroom for sqlite pragma/session internals
    assert len(stmts) <= 20
