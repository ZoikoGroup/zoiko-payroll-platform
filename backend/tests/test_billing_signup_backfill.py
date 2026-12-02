"""
tests/test_billing_signup_backfill.py
---------------------------------------
scripts/billing_signup_backfill.py (billing overhaul P3.6): records the
sign-up intent of organizations created before it was stored.

  - one fixture organization per classification rule
  - dry run changes nothing
  - apply fills ONLY NULL signup_* / scheduled_plan_version_id columns, never
    status / plan_version_id / periods, and is idempotent
  - revert restores exactly and skips a value edited after the run
  - --apply refuses without the matching --confirm-host

Hermetic SQLite; nothing here touches any other database.
"""

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="signup_backfill_test_")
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

import pytest  # noqa: E402
from sqlalchemy.engine import make_url as _make_url  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.database import Base, SessionLocal, engine, initialize_database  # noqa: E402
from app.modules.auth.models import User, UserRole  # noqa: E402
from app.modules.billing import plan_catalog  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCommercialAuditEvent,
    BillingSubscription,
    EnterpriseOrderForm,
)
from app.modules.organizations.models import Organization  # noqa: E402
from scripts import billing_signup_backfill as bf  # noqa: E402

assert _make_url(engine.url).get_backend_name() == "sqlite", engine.url

Base.metadata.create_all(bind=engine)
initialize_database()
_db = SessionLocal()

_super = User(email="backfill-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="B", last_name="F", is_active=True)
_db.add(_super)
_db.flush()


def _publish(code):
    plan = plan_catalog.create_plan(db=_db, code=code, name=code.title(), actor_user_id=_super.id)
    version = plan_catalog.create_plan_version(db=_db, plan_id=plan.id, feature_set={}, scale_limits={},
                                               actor_user_id=_super.id)
    plan_catalog.approve_plan_version(_db, version.id, actor_user_id=_super.id)
    plan_catalog.publish_plan_version(_db, version.id, published_by_user_id=_super.id)
    _db.refresh(version)
    return version


_core, _pro, _business = _publish("CORE"), _publish("PROFESSIONAL"), _publish("BUSINESS")
T0 = datetime(2026, 10, 1, 9, 0, 0)


def _org(code, *, status=None, version=None, stripe=None, events=(), order_form=False, name=None):
    org = Organization(organization_name=name or f"{code} Ltd", organization_code=code, country="India",
                       is_active=True, created_at=T0 - timedelta(days=5))
    _db.add(org)
    _db.flush()
    sub = None
    if status:
        sub = BillingSubscription(organization_id=org.id, plan_version_id=(version or _pro).id, status=status,
                                  billing_authority="ENTERPRISE_ORDER_FORM" if order_form else "STANDALONE",
                                  stripe_subscription_id=stripe, current_period_start=T0,
                                  current_period_end=T0 + timedelta(days=30))
        _db.add(sub)
    if order_form:
        _db.add(EnterpriseOrderForm(organization_id=org.id, contract_reference=f"OF-{code}",
                                    negotiated_scale_limits={}, negotiated_price_terms={},
                                    term_start=T0.date()))
    for i, (event_type, payload) in enumerate(events):
        _db.add(BillingCommercialAuditEvent(organization_id=org.id, event_type=event_type, payload=payload,
                                            created_at=T0 + timedelta(hours=i)))
    _db.commit()
    return org, sub


# One organization per classification rule.
ORGS = {
    "enterprise": _org("BFENT", status="ACTIVE", order_form=True,
                       events=[(bf.EVENT_ORDER_FORM, {})]),
    "paid_but_trialing": _org("BFPAIDTRIAL", status="TRIALING", version=_business, stripe="sub_bf_1",
                              events=[(bf.EVENT_CHECKOUT, {})]),
    "trial_then_card": _org("BFTRIALCARD", status="TRIALING", version=_pro, stripe="sub_bf_2",
                            events=[(bf.EVENT_TRIAL, {"intended_plan_code": "PROFESSIONAL"}), (bf.EVENT_CHECKOUT, {})]),
    "free_trial": _org("BFTRIAL", status="TRIALING", version=_pro,
                       events=[(bf.EVENT_TRIAL, {"intended_plan_code": "BUSINESS"})]),
    "stripe_paying": _org("BFPAYING", status="ACTIVE", version=_business, stripe="sub_bf_3",
                          events=[(bf.EVENT_CHECKOUT, {})]),
    "paying_after_trial": _org("BFPAYTRIAL", status="PAST_DUE", version=_pro, stripe="sub_bf_4",
                               events=[(bf.EVENT_TRIAL, {}), (bf.EVENT_CHECKOUT, {})]),
    "converted": _org("BFCONVERTED", status="ACTIVE", version=_pro,
                      events=[(bf.EVENT_TRIAL, {}), (bf.EVENT_CONVERTED, {})]),
    "no_subscription": _org("BFNONE"),
    "manual_active": _org("BFMANUAL", status="ACTIVE", version=_pro),
    "duplicate": _org("BFDUP", name="Paying Ltd"),
}
_org("BFDUP2", name="paying ltd ")


# ── Module isolation (same pattern as test_checkout_flow.py) ─────────────────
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


def _snapshot():
    _db.expire_all()
    orgs = {o.id: tuple(getattr(o, c) for c in bf.ORG_COLUMNS) for o in _db.query(Organization)}
    subs = {s.id: (s.status, s.plan_version_id, s.scheduled_plan_version_id, s.current_period_end,
                   s.stripe_subscription_id) for s in _db.query(BillingSubscription)}
    return orgs, subs


def _by_code(plan, code):
    return next(o for o in plan["organizations"] if o["organization_code"] == code)


def test_classification_per_rule():
    plan = bf.build_plan(bf.collect(_db))
    expect = {
        "BFENT": ("enterprise_order_form", "enterprise_order_form"),
        "BFPAIDTRIAL": ("paid_immediately", "paid_but_trialing"),
        "BFTRIALCARD": ("trial", "trial_then_card"),
        "BFTRIAL": ("trial", "free_trial_no_card"),
        "BFPAYING": ("paid_immediately", "stripe_paying"),
        "BFPAYTRIAL": ("trial", "stripe_paying_after_trial"),
        "BFCONVERTED": ("trial", "trial_converted_by_super_admin"),
        "BFNONE": (None, "unclassified"),
        "BFMANUAL": (None, "unclassified"),
    }
    for code, (path, rule) in expect.items():
        row = _by_code(plan, code)
        assert (row["inferred_signup_path"], row["rule"]) == (path, rule), code
    assert _by_code(plan, "BFPAIDTRIAL")["paid_but_trialing"] is True
    assert sum(o["paid_but_trialing"] for o in plan["organizations"]) == 1


def test_dry_run_changes_nothing(tmp_path):
    before = _snapshot()
    assert bf.main(["--out", str(tmp_path)]) == 0
    assert _snapshot() == before
    assert list(tmp_path.glob("report-*.json")) and list(tmp_path.glob("summary-*.csv"))
    assert not list(tmp_path.glob("run-*.json"))
    facts = json.loads(next(tmp_path.glob("report-*.json")).read_text())["facts"]
    assert facts["core_published"] is True
    assert {d["organization_code"] for d in facts["duplicate_names"]} == {"BFDUP", "BFDUP2"}


def test_apply_requires_matching_host(tmp_path):
    before = _snapshot()
    with pytest.raises(SystemExit):
        bf.main(["--apply", "--out", str(tmp_path)])
    with pytest.raises(SystemExit):
        bf.main(["--apply", "--confirm-host", "34.88.166.225", "--out", str(tmp_path)])
    assert _snapshot() == before


def test_apply_fills_only_nulls_is_idempotent_and_reverts(tmp_path):
    org_before, sub_before = _snapshot()
    # An org whose path was already recorded must keep it.
    _db.query(Organization).filter(Organization.organization_code == "BFPAYING").update(
        {"signup_path": "trial"})
    _db.commit()

    plan = bf.build_plan(bf.collect(_db))
    run = bf.apply_plan(_db, plan, tmp_path / "run.json", database="test")
    assert run["status"] == "applied" and run["applied"] > 0
    assert json.loads((tmp_path / "run.json").read_text())["status"] == "applied"

    _db.expire_all()
    org = lambda code: _db.query(Organization).filter(Organization.organization_code == code).one()  # noqa: E731
    sub = lambda code: _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org(code).id).one()  # noqa: E731

    assert org("BFPAIDTRIAL").signup_path == "paid_immediately" and org("BFPAIDTRIAL").signup_plan_code == "BUSINESS"
    assert org("BFPAIDTRIAL").signup_currency == "USD" and org("BFPAIDTRIAL").signup_billing_cycle == "MONTHLY"
    assert sub("BFPAIDTRIAL").scheduled_plan_version_id == _business.id
    assert org("BFTRIAL").signup_plan_code == "BUSINESS" and sub("BFTRIAL").scheduled_plan_version_id == _business.id
    assert org("BFENT").signup_path == "enterprise_order_form" and org("BFENT").signup_currency is None
    assert org("BFPAYING").signup_path == "trial"           # existing value never overwritten
    assert org("BFNONE").signup_path is None and org("BFMANUAL").signup_path is None
    assert org("BFTRIAL").signup_at == T0                     # earliest sign-up event

    # Status, effective plan, periods and Stripe ids are never touched.
    _, sub_after = _snapshot()
    for sid, (status, plan_version, _sched, period_end, stripe_id) in sub_before.items():
        a = sub_after[sid]
        assert (a[0], a[1], a[3], a[4]) == (status, plan_version, period_end, stripe_id)

    # Idempotent: a second plan has nothing left to fill.
    assert bf.build_plan(bf.collect(_db))["changes"] == []

    # Someone edits one value after the run: revert must leave it alone.
    edited = org("BFTRIALCARD")
    edited.signup_plan_code = "CORE"
    _db.commit()

    result = bf.revert_run(_db, json.loads((tmp_path / "run.json").read_text()))
    assert len(result["skipped"]) == 1 and result["skipped"][0]["column"] == "signup_plan_code"
    org_now, sub_now = _snapshot()
    assert org("BFTRIALCARD").signup_plan_code == "CORE"
    for oid, values in org_before.items():
        if oid in (org("BFTRIALCARD").id, org("BFPAYING").id):
            continue
        assert org_now[oid] == values, oid
    assert {sid: s[2] for sid, s in sub_now.items()} == {sid: s[2] for sid, s in sub_before.items()}
