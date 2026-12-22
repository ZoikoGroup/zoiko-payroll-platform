"""
tests/test_plan_limits.py
-------------------------
Plan-limit enforcement for pay schedules, payroll runs and API access, the per-key Off / Warn / Enforce switch,
usage counting across month boundaries in the org timezone, and the Stripe-dashboard refund reconciliation.

Hermetic like test_entitlement_enforcement.py: env first, throwaway SQLite, own copy of the app modules.
"""

import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="plan_limits_test_")
os.environ["PAYROLL_DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'test.sqlite3')}"
os.environ["ENVIRONMENT"] = "development"
os.environ["ASSIST_MODEL_PROVIDER"] = ""
os.environ["ASSIST_MODEL_BASE_URL"] = ""
os.environ["ASSIST_MODEL_API_KEY"] = ""
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_FROM_EMAIL"] = ""
os.environ["ASSIST_SUPPORT_EMAIL"] = ""
os.environ["ASSIST_SWEEP_ENABLED"] = "false"
os.environ["TRIAL_SWEEP_ENABLED"] = "false"
os.environ["BILLING_ENFORCEMENT_MODE"] = "warn"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_saved_app_modules = {m: mod for m, mod in sys.modules.items() if m == "app" or m.startswith("app.")}
for _m in list(_saved_app_modules):
    del sys.modules[_m]

from datetime import date, datetime, timedelta, timezone  # noqa: E402
from decimal import Decimal  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.database import Base, SessionLocal, engine, initialize_database  # noqa: E402
from app.modules.auth.models import User, UserRole  # noqa: E402
from app.modules.billing import plan_catalog, plan_limits  # noqa: E402
from app.modules.billing import entitlements  # noqa: E402
from app.modules.billing.feature_keys import API_ACCESS, MAX_SCHEDULES, PAYROLL_RUNS  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingAuthority, BillingCommercialAuditEvent, BillingInvoice, BillingSubscription, EnterpriseOrderForm,
    SubscriptionStatus,
)
from app.modules.organizations.models import Organization  # noqa: E402
from app.modules.payroll.models import PayrollRun, PayrollStatus  # noqa: E402
from tests._mfa_login import mfa_login  # noqa: E402

Base.metadata.create_all(bind=engine)
initialize_database()
_db = SessionLocal()

_super = User(email="pl-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="S", last_name="A", organization_id=None, is_active=True)
_db.add(_super)
_db.flush()


def _publish(code, flags):
    plan = plan_catalog.create_plan(_db, code, code.title(), actor_user_id=_super.id)
    version = plan_catalog.create_plan_version(_db, plan_id=plan.id, feature_set={}, scale_limits={}, actor_user_id=_super.id)
    for key, value in flags.items():
        plan_catalog.add_entitlement_flag(_db, version.id, key, value, actor_user_id=_super.id)
    plan_catalog.approve_plan_version(_db, version.id, actor_user_id=_super.id)
    return plan_catalog.publish_plan_version(_db, version.id, published_by_user_id=_super.id)


_capped = _publish("CAPPED", {PAYROLL_RUNS: 2, MAX_SCHEDULES: 1, API_ACCESS: 0})
_open = _publish("OPEN", {PAYROLL_RUNS: None, MAX_SCHEDULES: None, API_ACCESS: None})
_n = {"i": 0}


def _org(version=None, *, tz="UTC", status=SubscriptionStatus.ACTIVE.value, contract_limits=None):
    _n["i"] += 1
    code = f"PL{_n['i']:03d}"
    org = Organization(organization_name=f"Limits {code}", organization_code=code, workspace_type="PRODUCTION",
                       country="India", timezone=tz)
    _db.add(org)
    _db.flush()
    admin = User(email=f"{code.lower()}@example.com", hashed_password=hash_password("strong-password"),
                 role=UserRole.ORG_ADMIN, first_name="Org", last_name="Admin", organization_id=org.id, is_active=True)
    _db.add(admin)
    if contract_limits is not None:
        _db.add(BillingSubscription(organization_id=org.id, plan_version_id=None,
                                    billing_authority=BillingAuthority.ENTERPRISE_ORDER_FORM.value, status="ACTIVE",
                                    current_period_start=datetime.utcnow() - timedelta(days=5),
                                    current_period_end=datetime.utcnow() + timedelta(days=25)))
        _db.add(EnterpriseOrderForm(organization_id=org.id, contract_reference="C-1", negotiated_scale_limits=contract_limits,
                                    negotiated_price_terms={}, term_start=date.today()))
    elif version is not None:
        _db.add(BillingSubscription(organization_id=org.id, plan_version_id=version.id,
                                    billing_authority=BillingAuthority.STANDALONE.value, status=status,
                                    current_period_start=datetime.utcnow() - timedelta(days=5),
                                    current_period_end=datetime.utcnow() + timedelta(days=25)))
    _db.commit()
    return org, admin


def _run(org, label, *, when=None, schedule=None, start=None):
    start = start or date(2020, 1, 1)
    r = PayrollRun(organization_id=org.id, period_label=label, period_start=start, period_end=start + timedelta(days=27),
                   pay_date=start + timedelta(days=28), status=PayrollStatus.DRAFT.value, pay_schedule=schedule)
    _db.add(r)
    _db.flush()
    if when is not None:
        r.created_at = when
    _db.commit()
    return r


def _events(org, kind):
    _db.expire_all()
    return (_db.query(BillingCommercialAuditEvent).filter(BillingCommercialAuditEvent.organization_id == org.id,
                                                          BillingCommercialAuditEvent.event_type == kind).all())


_fresh_app_modules = {m: mod for m, mod in sys.modules.items() if m == "app" or m.startswith("app.")}
for _m in list(sys.modules):
    if _m == "app" or _m.startswith("app."):
        del sys.modules[_m]
sys.modules.update(_saved_app_modules)
del _saved_app_modules


@pytest.fixture(scope="module", autouse=True)
def _own_app_modules():
    """Requests lazily import app.* modules; they must resolve to THIS file's copies while its tests run."""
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


@pytest.fixture(autouse=True)
def _sqlite_code_generation(monkeypatch):
    """generate_business_code takes a Postgres advisory lock; SQLite has none."""
    import app.core.code_generation as cg
    counter = {"n": 0}

    def _code(db, org_id, prefix, model, column, fmt):
        counter["n"] += 1
        return f"{prefix}-T{org_id}-{counter['n']:04d}"
    monkeypatch.setattr(cg, "generate_business_code", _code)


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.fixture(autouse=True)
def _modes():
    """Every test starts from the shipped defaults."""
    from app.modules.super_admin.models import PlatformSetting
    _db.query(PlatformSetting).filter(PlatformSetting.key.like("billing.limit_mode.%")).delete(synchronize_session=False)
    _db.commit()
    yield


def _headers(client, email):
    r = mfa_login(client, json={"email": email, "password": "strong-password"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _set(key, mode):
    plan_limits.set_plan_limit_mode(_db, key, mode, "test setup", _super.id)


# ── defaults ────────────────────────────────────────────────────────────

def test_new_keys_default_to_warn_and_countries_are_locked():
    assert plan_limits.plan_limit_mode(_db, PAYROLL_RUNS) == "warn"
    assert plan_limits.plan_limit_mode(_db, MAX_SCHEDULES) == "warn"
    assert plan_limits.plan_limit_mode(_db, API_ACCESS) == "warn"
    assert plan_limits.plan_limit_mode(_db, "max_jurisdictions") == "enforce"
    with pytest.raises(Exception):
        plan_limits.set_plan_limit_mode(_db, "max_jurisdictions", "off", "nope nope", _super.id)


def test_a_mode_change_needs_a_reason_and_is_audited():
    with pytest.raises(Exception):
        plan_limits.set_plan_limit_mode(_db, PAYROLL_RUNS, "enforce", "  ", _super.id)
    plan_limits.set_plan_limit_mode(_db, PAYROLL_RUNS, "enforce", "going live with limits", _super.id)
    rows = (_db.query(BillingCommercialAuditEvent)
            .filter(BillingCommercialAuditEvent.event_type == "PLAN_LIMIT_MODE_CHANGED").all())
    assert rows[-1].payload["to"] == "enforce" and rows[-1].payload["from"] == "warn"
    assert rows[-1].payload["reason"] == "going live with limits" and rows[-1].actor_user_id == _super.id


# ── payroll runs per month: Off / Warn / Enforce ───────────────────────────

def test_runs_enforce_blocks_the_new_run_with_a_clear_409():
    org, admin = _org(_capped)
    _run(org, "R1", start=date(2020, 1, 1))
    _run(org, "R2", start=date(2020, 2, 1))
    _set(PAYROLL_RUNS, "enforce")
    with pytest.raises(plan_limits.PlanLimitReached) as e:
        plan_limits.check_new_plan_limit(_db, org.id, PAYROLL_RUNS, user_id=admin.id)
    assert e.value.status_code == 409 and "allows 2 payroll runs per month" in e.value.message
    assert e.value.trace["limit"] == 2 and e.value.trace["usage"] == 2
    blocked = _events(org, "ENTITLEMENT_BLOCKED")
    assert blocked and blocked[0].payload["feature_key"] == PAYROLL_RUNS and blocked[0].actor_user_id == admin.id
    assert blocked[0].payload["limit"] == 2 and blocked[0].payload["usage"] == 2


def test_runs_warn_allows_but_records_and_the_org_sees_it_as_over():
    org, admin = _org(_capped)
    for i in range(3):
        _run(org, f"W{i}", start=date(2020, 1 + i, 1))
    out = plan_limits.check_new_plan_limit(_db, org.id, PAYROLL_RUNS, user_id=admin.id)
    assert out == {"mode": "warn", "exceeded": True}
    ev = _events(org, "ENTITLEMENT_LIMIT_EXCEEDED")
    assert ev and ev[0].payload["limit"] == 2 and ev[0].payload["usage"] == 3
    status = {r["key"]: r for r in plan_limits.plan_limit_status(_db, org.id)}
    assert status[PAYROLL_RUNS]["over_limit"] is True and status[PAYROLL_RUNS]["usage"] == 3


def test_runs_off_never_blocks_or_records():
    org, admin = _org(_capped)
    for i in range(3):
        _run(org, f"O{i}", start=date(2020, 1 + i, 1))
    _set(PAYROLL_RUNS, "off")
    assert plan_limits.check_new_plan_limit(_db, org.id, PAYROLL_RUNS, user_id=admin.id)["exceeded"] is False
    assert not _events(org, "ENTITLEMENT_LIMIT_EXCEEDED") and not _events(org, "ENTITLEMENT_BLOCKED")


def test_unlimited_never_blocks_even_in_enforce():
    org, admin = _org(_open)
    for i in range(6):
        _run(org, f"U{i}", start=date(2020, 1 + i, 1))
    _set(PAYROLL_RUNS, "enforce")
    _set(MAX_SCHEDULES, "enforce")
    assert plan_limits.check_new_plan_limit(_db, org.id, PAYROLL_RUNS)["exceeded"] is False
    assert plan_limits.check_new_plan_limit(_db, org.id, MAX_SCHEDULES)["exceeded"] is False


def test_override_raises_the_limit():
    org, admin = _org(_capped)
    _run(org, "V1", start=date(2020, 1, 1))
    _run(org, "V2", start=date(2020, 2, 1))
    _set(PAYROLL_RUNS, "enforce")
    with pytest.raises(plan_limits.PlanLimitReached):
        plan_limits.check_new_plan_limit(_db, org.id, PAYROLL_RUNS)
    entitlements.create_entitlement_override(_db, org.id, PAYROLL_RUNS, 5, _super.id, "temporary raise",
                                             datetime.utcnow() + timedelta(days=7))
    assert plan_limits.check_new_plan_limit(_db, org.id, PAYROLL_RUNS)["exceeded"] is False


def test_contract_terms_are_respected_and_the_message_says_contact_us():
    org, admin = _org(contract_limits={PAYROLL_RUNS: 1})
    _run(org, "C1", start=date(2020, 1, 1))
    _set(PAYROLL_RUNS, "enforce")
    with pytest.raises(plan_limits.PlanLimitReached) as e:
        plan_limits.check_new_plan_limit(_db, org.id, PAYROLL_RUNS)
    assert "Contact us to change your contract" in e.value.message and e.value.trace["contract"] is True
    # a count the contract never mentions is not capped
    _set(MAX_SCHEDULES, "enforce")
    assert plan_limits.check_new_plan_limit(_db, org.id, MAX_SCHEDULES)["exceeded"] is False


def test_trial_entitlements_are_the_ones_applied():
    """A trial runs on Core's entitlements; its scheduled (chosen) plan's larger limit does not apply yet."""
    org, admin = _org(_capped, status=SubscriptionStatus.TRIALING.value)
    sub = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).one()
    sub.scheduled_plan_version_id = _open.id
    _db.commit()
    _run(org, "T1", start=date(2020, 1, 1))
    _run(org, "T2", start=date(2020, 2, 1))
    _set(PAYROLL_RUNS, "enforce")
    with pytest.raises(plan_limits.PlanLimitReached):
        plan_limits.check_new_plan_limit(_db, org.id, PAYROLL_RUNS)


def test_corrections_do_not_count_and_old_months_do_not_count():
    org, admin = _org(_capped)
    _run(org, "Regular", start=date(2020, 1, 1))
    _run(org, "Correction — Regular", start=date(2020, 1, 1))
    _run(org, "BE Correction 2020-01-31", start=date(2020, 1, 1))
    _run(org, "Last year", start=date(2020, 3, 1), when=datetime.now(timezone.utc) - timedelta(days=400))
    assert plan_limits.count_plan_limit_runs_this_month(_db, org.id) == 1


def test_month_boundary_uses_the_org_timezone():
    """A run created 19:00 UTC on 30 Nov is already 1 Dec in Kolkata (+5:30) but still 30 Nov in New York."""
    now = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
    created = datetime(2026, 11, 30, 19, 0, tzinfo=timezone.utc)
    kolkata, _ = _org(_capped, tz="Asia/Kolkata")
    newyork, _ = _org(_capped, tz="America/New_York")
    utc_org, _ = _org(_capped, tz="UTC")
    for o in (kolkata, newyork, utc_org):
        _run(o, "Boundary", when=created)
    assert plan_limits.count_plan_limit_runs_this_month(_db, kolkata.id, now) == 1
    assert plan_limits.count_plan_limit_runs_this_month(_db, newyork.id, now) == 0
    assert plan_limits.count_plan_limit_runs_this_month(_db, utc_org.id, now) == 0
    # and the last instant of the month in Kolkata is still December
    edge = datetime(2026, 12, 31, 18, 29, tzinfo=timezone.utc)      # 23:59 IST on 31 Dec
    _run(kolkata, "Edge", when=edge)
    assert plan_limits.count_plan_limit_runs_this_month(_db, kolkata.id, now) == 2
    nxt = datetime(2026, 12, 31, 18, 31, tzinfo=timezone.utc)       # 00:01 IST on 1 Jan
    _run(kolkata, "Next month", when=nxt)
    assert plan_limits.count_plan_limit_runs_this_month(_db, kolkata.id, now) == 2


# ── pay schedules ───────────────────────────────────────────────────────

def test_a_second_pay_schedule_is_refused_over_the_cap_but_the_same_schedule_is_fine():
    org, admin = _org(_capped)
    _run(org, "M1", schedule=None, start=date.today() - timedelta(days=60))        # NULL = Monthly
    _set(MAX_SCHEDULES, "enforce")
    assert plan_limits.plan_limit_schedules_in_use(_db, org.id) == {"Monthly"}
    with pytest.raises(plan_limits.PlanLimitReached) as e:
        plan_limits.check_new_plan_limit(_db, org.id, MAX_SCHEDULES, context={"pay_schedule": "Weekly"})
    assert e.value.status_code == 409 and e.value.message.startswith("Your plan allows 1 pay schedules")


# ── the HTTP create-run path ────────────────────────────────────────────

def _post_run(client, headers, month):
    import calendar
    last = calendar.monthrange(2020, month)[1]
    return client.post("/api/payroll/runs", headers=headers, json={
        "periodStart": f"2020-{month:02d}-01", "periodEnd": f"2020-{month:02d}-{last}", "payDate": f"2020-{month:02d}-{last}",
        "auto_generate_payslips": False})


def test_create_run_route_enforces_and_never_touches_existing_runs(client):
    org, admin = _org(_capped)
    h = _headers(client, admin.email)
    _set(PAYROLL_RUNS, "enforce")
    first, second = _post_run(client, h, 1), _post_run(client, h, 2)
    assert first.status_code == 200 and second.status_code == 200, (first.text, second.text)
    third = _post_run(client, h, 3)
    assert third.status_code == 409 and "allows 2 payroll runs per month" in third.json()["message"]
    assert third.json()["trace"]["feature_key"] == PAYROLL_RUNS
    # Extending the existing run of a period it already covers is not a new run.
    again = _post_run(client, h, 1)
    assert again.status_code == 400 and "already exists" in again.text
    # In-progress work is untouched: the existing run can still be read and listed while over the limit.
    assert client.get("/api/payroll/runs", headers=h).status_code == 200
    run_id = first.json()["id"]
    assert client.get(f"/api/payroll/runs/{run_id}", headers=h).status_code == 200
    # the org sees where it stands
    sub = client.get("/api/billing/my-subscription", headers=h).json()["commercial_state"]["plan_limits"]
    runs = next(r for r in sub if r["key"] == PAYROLL_RUNS)
    assert runs["limit"] == 2 and runs["usage"] == 2 and runs["over_limit"] is False


def test_in_progress_run_can_still_be_advanced_when_the_org_is_over_the_limit(client):
    org, admin = _org(_capped)
    h = _headers(client, admin.email)
    r1 = _run(org, "Existing", start=date(2020, 1, 1))
    _run(org, "Two", start=date(2020, 2, 1))
    _run(org, "Three", start=date(2020, 3, 1))
    _set(PAYROLL_RUNS, "enforce")
    # nothing in the advance / approve path consults the limit
    import inspect
    from app.modules.payroll import service
    src = inspect.getsource(service)
    assert src.count("plan_limits.check_new_plan_limit") == 2                     # run + schedule, only inside create_payroll_run
    body = inspect.getsource(service.create_payroll_run)
    assert "plan_limits.check_new_plan_limit" in body
    for name in ("advance_run_status", "approve_run", "mark_run_paid"):
        fn = getattr(service, name, None)
        if fn is not None:
            assert "plan_limits" not in inspect.getsource(fn)
    assert client.get(f"/api/payroll/runs/{r1.id}", headers=h).status_code == 200


# ── API access ──────────────────────────────────────────────────────────

def test_api_access_off_blocks_creating_a_client_and_api_key_requests_but_not_the_session(client):
    from app.modules.security import machine_clients as mc
    org, admin = _org(_capped)
    h = _headers(client, admin.email)
    # created while the switch was off (as an org that had it before it was turned off would have)
    _set(API_ACCESS, "off")
    out = mc.create_client(_db, admin, name="legacy", scopes=["employees:read"], expires_in_days=30)
    credential = out["credential"]
    _set(API_ACCESS, "enforce")

    blocked = client.get("/api/payroll/employees", headers={"Authorization": f"Bearer {credential}"})
    assert blocked.status_code == 403, blocked.text
    assert "API access isn't included in your plan" in blocked.text
    assert _events(org, "ENTITLEMENT_BLOCKED")[0].payload["feature_key"] == API_ACCESS
    # the same organization signing in normally is unaffected
    assert client.get("/api/payroll/employees", headers=h).status_code == 200
    # and a new client cannot be created
    with pytest.raises(Exception) as e:
        mc.create_client(_db, admin, name="new", scopes=["employees:read"], expires_in_days=30)
    assert "API access isn't included" in str(getattr(e.value, "detail", e.value))


def test_api_access_warn_lets_the_key_through_and_logs_once_a_day(client):
    from app.modules.security import machine_clients as mc
    org, admin = _org(_capped)
    out = mc.create_client(_db, admin, name="warned", scopes=["employees:read"], expires_in_days=30)   # warn: allowed
    auth = {"Authorization": f"Bearer {out['credential']}"}
    for _ in range(3):
        assert client.get("/api/payroll/employees", headers=auth).status_code == 200
    rows = [e for e in _events(org, "ENTITLEMENT_LIMIT_EXCEEDED") if e.payload["feature_key"] == API_ACCESS]
    assert 1 <= len(rows) <= 2                                           # creation + one for the day, not one per request


def test_api_access_on_plan_is_never_blocked_in_enforce(client):
    from app.modules.security import machine_clients as mc
    org, admin = _org(_open)
    _set(API_ACCESS, "enforce")
    out = mc.create_client(_db, admin, name="fine", scopes=["employees:read"], expires_in_days=30)
    assert client.get("/api/payroll/employees", headers={"Authorization": f"Bearer {out['credential']}"}).status_code == 200


# ── Super Admin routes ──────────────────────────────────────────────────

def test_super_admin_can_list_switch_and_see_who_is_over(client):
    org, admin = _org(_capped)
    for i in range(3):
        _run(org, f"S{i}", start=date(2020, 1 + i, 1))
    sa = _headers(client, "pl-super@example.com")
    r0 = client.get("/api/super-admin/billing/plan-limits", headers=sa)
    assert r0.status_code == 200, r0.text
    listing = r0.json()["items"]
    runs = next(i for i in listing if i["key"] == PAYROLL_RUNS)
    assert runs["mode"] == "warn" and runs["over_limit_orgs"] >= 1
    over = client.get(f"/api/super-admin/billing/plan-limits/{PAYROLL_RUNS}/over-limit", headers=sa).json()["organizations"]
    assert any(o["organization_id"] == org.id and o["usage"] == 3 and o["limit"] == 2 for o in over)
    assert client.put(f"/api/super-admin/billing/plan-limits/{PAYROLL_RUNS}", headers=sa,
                      json={"mode": "enforce", "reason": ""}).status_code == 400
    ok = client.put(f"/api/super-admin/billing/plan-limits/{PAYROLL_RUNS}", headers=sa,
                    json={"mode": "enforce", "reason": "limits go live for everyone"})
    assert ok.status_code == 200 and ok.json()["mode"] == "enforce"
    drawer = client.get(f"/api/super-admin/billing/organizations/{org.id}/plan-limits", headers=sa).json()["items"]
    assert next(i for i in drawer if i["key"] == PAYROLL_RUNS)["over_limit"] is True
    any_over = client.get("/api/super-admin/billing/plan-limits-over-limit/organizations", headers=sa).json()
    assert str(org.id) in {str(k) for k in any_over["organizations"]}
    # an org admin cannot touch it
    assert client.put(f"/api/super-admin/billing/plan-limits/{PAYROLL_RUNS}", headers=_headers(client, admin.email),
                      json={"mode": "off", "reason": "sneaky change"}).status_code == 403


# ── Stripe-dashboard refunds ────────────────────────────────────────────

def _invoice(org, total="100.00", status="PAID", stripe_id="in_x"):
    sub = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).first()
    inv = BillingInvoice(organization_id=org.id, subscription_id=sub.id, status=status, total=Decimal(total),
                         tax_amount=Decimal("0"), currency="USD", stripe_invoice_id=stripe_id, issued_at=datetime.utcnow())
    _db.add(inv)
    _db.commit()
    return inv


def test_a_replayed_charge_refunded_is_counted_once():
    from app.modules.billing import router as billing_router
    org, _admin = _org(_capped)
    inv = _invoice(org, stripe_id="in_refund_once")
    charge = {"id": "ch_1", "invoice": "in_refund_once", "amount_refunded": 4000}
    assert billing_router._apply_charge_refund(_db, charge, "evt_1") is True
    _db.commit()
    assert billing_router._apply_charge_refund(_db, charge, "evt_1") is False          # the same event again
    assert billing_router._apply_charge_refund(_db, charge, "evt_2") is False          # a redelivery under a new id
    _db.refresh(inv)
    assert inv.amount_refunded == Decimal("40.00") and inv.status == "PARTIALLY_REFUNDED"
    assert len(_events(org, "REFUND_RECONCILED")) == 1
    # a later, bigger cumulative figure moves it up (a second dashboard refund) to fully refunded
    full = {"id": "ch_1", "invoice": "in_refund_once", "amount_refunded": 10000}
    assert billing_router._apply_charge_refund(_db, full, "evt_3") is True
    _db.commit()
    _db.refresh(inv)
    assert inv.amount_refunded == Decimal("100.00") and inv.status == "REFUNDED"
    assert len(_events(org, "REFUND_RECONCILED")) == 2


def test_a_refund_already_recorded_by_the_admin_action_is_not_added_again():
    from app.modules.billing import router as billing_router
    org, _admin = _org(_capped)
    inv = _invoice(org, stripe_id="in_admin_refund")
    inv.amount_refunded = Decimal("25.00")
    inv.status = "PARTIALLY_REFUNDED"
    _db.commit()
    assert billing_router._apply_charge_refund(_db, {"id": "ch_2", "invoice": "in_admin_refund", "amount_refunded": 2500}, "evt_a") is False
    _db.refresh(inv)
    assert inv.amount_refunded == Decimal("25.00") and not _events(org, "REFUND_RECONCILED")


def test_a_refund_never_passes_what_is_left_after_credit_notes():
    from app.modules.billing import router as billing_router
    org, _admin = _org(_capped)
    inv = _invoice(org, stripe_id="in_credited")
    inv.amount_credited = Decimal("30.00")
    _db.commit()
    assert billing_router._apply_charge_refund(_db, {"id": "ch_3", "invoice": "in_credited", "amount_refunded": 10000}, "evt_c") is True
    _db.commit()
    _db.refresh(inv)
    assert inv.amount_refunded == Decimal("70.00")                      # capped: credits + refunds <= total
    assert _events(org, "REFUND_RECONCILED")[0].payload["capped"] is True


def test_the_charge_refunded_webhook_sends_no_email():
    import inspect
    from app.modules.billing import router as billing_router
    src = inspect.getsource(billing_router._apply_charge_refund)
    assert "notify" not in src and "send_" not in src and "queue_email" not in src
