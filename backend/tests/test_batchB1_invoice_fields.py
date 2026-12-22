"""
tests/test_batchB1_invoice_fields.py
----------------------------------
Batch A item 4: credit notes are validated against what is left to credit and
written atomically (note + ZP-CN number + document + invoice update, or nothing).
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

_TMP = tempfile.mkdtemp(prefix="b1_test_")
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

_super = User(email="b1-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="B1", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_CN_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-CN", component_type="PROFESSIONAL", currency="USD",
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
    login = mfa_login(client, json={"email": "b1-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}



from sqlalchemy.exc import IntegrityError  # noqa: E402
import json as _json  # noqa: E402
from datetime import date  # noqa: E402

from app.modules.billing.dunning import run_dunning_sweep  # noqa: E402
from app.modules.billing.dunning_policy import DEFAULT_POLICY, SETTING_KEY  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingDunningNotice, BillingDunningState, BillingInvoice, DunningStage)
from app.modules.billing.enterprise_order_form import mark_invoice_paid  # noqa: E402
from app.modules.super_admin.models import PlatformSetting  # noqa: E402

_k = {"i": 0}


def _org(status="OPEN", *, total="100.00", due=None, stripe=False, number=None):
    _k["i"] += 1
    org = Organization(organization_name=f"B1 Org {_k['i']}", organization_code=f"B1{_k['i']:03d}",
                       country="Singapore", is_active=True, billing_classification="COMMERCIAL_ACTIVE",
                       charge_enabled=True)
    _db.add(org)
    _db.flush()
    inv = BillingInvoice(organization_id=org.id, stripe_invoice_id=f"in_B1_{_k['i']}" if stripe else None,
                         status=status, total=Decimal(total), tax_amount=Decimal("0"), subtotal=Decimal(total),
                         currency="USD", issued_at=datetime.utcnow(), due_date=due, number=number)
    _db.add(inv)
    _db.commit()
    return org, inv


# ── Issued invoices cannot be edited ─────────────────────────────────────

def test_issued_invoice_amounts_number_and_dates_are_frozen():
    org, inv = _org(due=date(2026, 12, 31), number="ZP-INV-2026-900001")
    for field, value in (("total", Decimal("1.00")), ("tax_amount", Decimal("9.00")), ("subtotal", Decimal("1.00")),
                         ("currency", "EUR"), ("number", "ZP-INV-2026-900002"), ("due_date", date(2027, 1, 1)),
                         ("issued_at", datetime(2020, 1, 1)), ("organization_id", org.id + 999)):
        setattr(inv, field, value)
        with pytest.raises(ValueError, match="credit note"):
            _db.commit()
        _db.rollback()
        _db.refresh(inv)


def test_status_paid_at_and_credit_totals_can_still_move():
    org, inv = _org()
    inv.status, inv.paid_at = "PAID", datetime.utcnow()
    inv.amount_credited = Decimal("10.00")
    _db.commit()
    assert _db.query(BillingInvoice).get(inv.id).paid_at is not None


def test_an_empty_number_can_be_filled_in_once_and_then_it_is_frozen():
    org, inv = _org()
    inv.number = "ZP-INV-2026-900010"                       # empty -> set (right after issuing): allowed
    _db.commit()
    inv.number = "ZP-INV-2026-900011"
    with pytest.raises(ValueError):
        _db.commit()
    _db.rollback()


def test_invoice_numbers_are_unique():
    _org(number="ZP-INV-2026-900020")
    with pytest.raises(IntegrityError):
        _org(number="ZP-INV-2026-900020")
    _db.rollback()


def test_marking_a_manual_invoice_paid_records_the_paid_date():
    org, inv = _org()
    today = date.today()
    out, _receipt = mark_invoice_paid(_db, org.id, inv.id, actor_user_id=_super.id, paid_on=today, method="other",
                                      reason="Confirmed by the customer", send_email=False)
    assert out.status == "PAID" and out.paid_at == datetime(today.year, today.month, today.day)


def test_invoice_lists_return_number_due_and_paid_dates(client, headers):
    org, inv = _org(due=date(2026, 12, 20), number="ZP-INV-2026-900030")
    rows = client.get(f"/api/super-admin/billing/organizations/{org.id}/invoices", headers=headers).json()["invoices"]
    assert rows[0]["number"] == "ZP-INV-2026-900030" and rows[0]["due_date"] == "2026-12-20"
    assert "paid_at" in rows[0] and rows[0]["subtotal"] is not None


# ── Dunning clock = invoice due date ─────────────────────────────────────

def _policy(**over):
    row = _db.query(PlatformSetting).filter_by(key=SETTING_KEY).first() or PlatformSetting(
        key=SETTING_KEY, description="t", is_public=False)
    _db.add(row)
    row.value = _json.dumps(dict(DEFAULT_POLICY, notices_enabled=True, **over))
    _db.commit()


def _sweep():
    calls = []

    def fake(db, org_id, **kw):
        calls.append((org_id, kw["subject"], kw["consequence"]))
        return True

    with patch("app.modules.billing.notifications.notify_dunning", side_effect=fake):
        run_dunning_sweep(_db)
    return calls


def test_minus_three_day_reminder_goes_out_before_the_invoice_is_due_once():
    _policy()
    org, inv = _org(due=date.today() + timedelta(days=2), number="ZP-INV-2026-900040")
    far, _ = _org(due=date.today() + timedelta(days=10))
    calls = _sweep()
    mine = [c for c in calls if c[0] == org.id]
    assert len(mine) == 1 and mine[0][1] == "Payment due soon" and "ZP-INV-2026-900040" in mine[0][2]
    assert not [c for c in calls if c[0] == far.id]                     # 10 days out: too early
    assert not [c for c in _sweep() if c[0] == org.id]                  # never twice


def test_no_pre_due_reminder_while_notices_are_off_or_for_paid_invoices():
    _db.query(PlatformSetting).filter_by(key=SETTING_KEY).delete()
    _db.commit()
    org, _ = _org(due=date.today() + timedelta(days=1))
    assert not _sweep()
    _policy()
    paid, _ = _org("PAID", due=date.today() + timedelta(days=1))
    assert not [c for c in _sweep() if c[0] == paid.id]


def test_reminder_whose_moment_passed_before_notices_were_switched_on_is_not_sent_late():
    _policy(notices_enabled_at=datetime.utcnow().isoformat())           # switched on just now
    org, _ = _org(due=date.today() + timedelta(days=1))                 # its -3 moment was 2 days ago
    assert not [c for c in _sweep() if c[0] == org.id]
    n = _db.query(BillingDunningNotice).filter_by(organization_id=org.id).one()
    assert n.status == "superseded"


def test_past_due_org_clock_runs_from_the_invoice_due_date_not_the_first_failed_payment():
    _policy()
    org, inv = _org("PAST_DUE", due=date.today() - timedelta(days=5))
    from app.modules.billing.models import BillingSubscription
    _db.add(BillingSubscription(organization_id=org.id, plan_version_id=_version.id, status="PAST_DUE",
                                current_period_start=datetime.utcnow() - timedelta(days=30),
                                current_period_end=datetime.utcnow()))
    _db.add(BillingDunningState(organization_id=org.id, stage=DunningStage.RETRY.value,
                                entered_at=datetime.utcnow() - timedelta(hours=2)))   # failed payment only 2h ago
    _db.commit()
    calls = _sweep()
    # 5 days past DUE: the expansion warning (day 3) is already owed, which a 2-hour-old failure clock would not give.
    assert any(c[0] == org.id and c[1] == "Action needed: payment overdue" for c in calls)
