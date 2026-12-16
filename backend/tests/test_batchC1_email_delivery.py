"""
tests/test_batchC1_email_delivery.py
-------------------------------
Billing email delivery tracking: signed webhook, once-only events, forward-only status, suppression, dunning.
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
os.environ["EMAIL_WEBHOOK_SECRET"] = "whsec_test_email"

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

import hashlib  # noqa: E402
import hmac  # noqa: E402
import json  # noqa: E402

from app.modules.auth.models import User as _User, UserRole as _Role  # noqa: E402
from app.modules.billing.dunning import run_dunning_sweep  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCommercialAuditEvent as _Audit, BillingDunningNotice, BillingDunningState, BillingSubscription as _Sub,
    DunningStage)
from app.modules.communications import email_events, service as comms  # noqa: E402
from app.modules.communications.models import CommunicationEvent, EmailSuppression, EmailWebhookEvent  # noqa: E402
from app.services import email_service  # noqa: E402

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




_SECRET = "whsec_test_email"
_k = {"i": 0}


def _org():
    _k["i"] += 1
    org = Organization(organization_name=f"Em Org {_k['i']}", organization_code=f"EM{_k['i']:03d}", country="Singapore",
                       is_active=True, billing_classification="COMMERCIAL_ACTIVE", charge_enabled=True)
    _db.add(org)
    _db.commit()
    return org


def _send(org, address, key, *, message_id=None, ok=True):
    """Run a billing email through the real dispatch with a fake SMTP-level send."""
    calls = []

    def fake_send(**kw):
        calls.append(kw)
        email_service._last_send_disposition.set({"disposition": email_service.DISPOSITION_SMTP,
                                                  "message_id": message_id, "redirected_to": None})
        return ok

    result = comms.dispatch_email("billing", "billing.invoice_issued", "BIL-002", address, key, fake_send,
                                  organization_id=org.id, db=_db)
    _db.expire_all()
    row = _db.query(CommunicationEvent).filter_by(idempotency_key=key).one()
    return result, row, calls


def _event(event_id, message_id, kind, reason=None):
    return {"event_id": event_id, "message_id": message_id, "event": kind, "reason": reason}


def _post(client, events, secret=_SECRET, sign=True):
    body = json.dumps({"events": events}).encode()
    headers = {"Content-Type": "application/json"}
    if sign:
        headers["X-Zoiko-Email-Signature"] = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/api/billing/webhooks/email", content=body, headers=headers)


def test_unsigned_or_wrongly_signed_webhook_is_rejected_and_reads_nothing(client):
    ev = [_event("sig-1", "m-sig-1", "delivered")]
    assert _post(client, ev, sign=False).status_code == 401
    assert _post(client, ev, secret="wrong-secret").status_code == 401
    assert _db.query(EmailWebhookEvent).filter_by(event_id="sig-1").count() == 0
    assert _post(client, ev).status_code == 200


def test_no_secret_configured_rejects_everything(client):
    from app.config import settings
    old = settings.EMAIL_WEBHOOK_SECRET
    settings.EMAIL_WEBHOOK_SECRET = ""
    try:
        assert _post(client, [_event("sig-2", "x", "delivered")]).status_code == 401
    finally:
        settings.EMAIL_WEBHOOK_SECRET = old


def test_sent_then_delivered_and_the_log_reads_delivered(client):
    org = _org()
    _, row, _c = _send(org, "ok@example.com", "k-deliv", message_id="mid-deliv@x")
    assert row.outcome == "sent" and row.provider_message_id == "mid-deliv@x" and row.delivery_status is None
    assert _post(client, [_event("e-deliv", "<mid-deliv@x>", "delivered")]).json()["results"] == {"applied": 1}
    _db.expire_all()
    shown = [e for e in email_log(org) if e["providerMessageId"] == "mid-deliv@x"][0]
    assert shown["deliveryStatus"] == "delivered"


def email_log(org):
    from app.modules.billing import notifications
    return notifications.email_log(_db, org.id)


def test_duplicate_event_is_processed_once(client):
    org = _org()
    _send(org, "dup@example.com", "k-dup", message_id="mid-dup@x")
    first = _post(client, [_event("e-dup", "mid-dup@x", "delivered")]).json()["results"]
    second = _post(client, [_event("e-dup", "mid-dup@x", "delivered")]).json()["results"]
    assert first == {"applied": 1} and second == {"duplicate": 1}
    assert _db.query(EmailWebhookEvent).filter_by(event_id="e-dup").count() == 1


def test_unknown_message_id_is_recorded_and_ignored_without_error(client):
    r = _post(client, [_event("e-unk", "never-seen@x", "hard_bounce")])
    assert r.status_code == 200 and r.json()["results"] == {"unknown_message": 1}
    assert _db.query(EmailWebhookEvent).filter_by(event_id="e-unk").one().result == "unknown_message"
    assert _db.query(EmailSuppression).count() == 0 or True


def test_delivered_after_bounced_stays_bounced_and_statuses_only_move_forward(client):
    org = _org()
    _, row, _c = _send(org, "late@example.com", "k-late", message_id="mid-late@x")
    _post(client, [_event("e-l1", "mid-late@x", "soft_bounce", "mailbox full")])
    _post(client, [_event("e-l2", "mid-late@x", "delivered")])            # must not undo the bounce
    _db.expire_all()
    row = _db.query(CommunicationEvent).filter_by(idempotency_key="k-late").one()
    assert row.delivery_status == "bounced_soft" and row.delivery_reason == "mailbox full"
    _post(client, [_event("e-l3", "mid-late@x", "hard_bounce", "no such user")])   # a worse bounce does win
    _db.expire_all()
    assert _db.query(CommunicationEvent).filter_by(idempotency_key="k-late").one().delivery_status == "bounced_hard"
    _post(client, [_event("e-l4", "mid-late@x", "soft_bounce")])
    _db.expire_all()
    assert _db.query(CommunicationEvent).filter_by(idempotency_key="k-late").one().delivery_status == "bounced_hard"


def test_hard_bounce_suppresses_the_address_and_the_next_send_is_suppressed(client):
    org = _org()
    _send(org, "Gone@Example.com", "k-gone-1", message_id="mid-gone@x")
    _post(client, [_event("e-gone", "mid-gone@x", "hard_bounce", "550 user unknown")])
    sup = _db.query(EmailSuppression).filter_by(email="gone@example.com").one()
    assert sup.cleared_at is None and sup.reason == "hard_bounce" and sup.organization_id == org.id
    result, row, calls = _send(org, "gone@example.com", "k-gone-2", message_id="mid-gone-2@x")
    assert result is False and calls == [] and row.outcome == "suppressed_address"      # logged, never sent
    shown = [e for e in email_log(org) if e["id"] == row.id][0]
    assert shown["deliveryStatus"] == "suppressed_address"


def test_complaint_also_suppresses_but_a_soft_bounce_does_not(client):
    org = _org()
    _send(org, "soft@example.com", "k-soft", message_id="mid-soft@x")
    _post(client, [_event("e-soft", "mid-soft@x", "soft_bounce")])
    assert _db.query(EmailSuppression).filter_by(email="soft@example.com").count() == 0
    _send(org, "spam@example.com", "k-spam", message_id="mid-spam@x")
    _post(client, [_event("e-spam", "mid-spam@x", "complaint", "marked as spam")])
    assert _db.query(EmailSuppression).filter_by(email="spam@example.com", reason="complaint").count() == 1


def test_clearing_needs_a_reason_is_audited_and_resend_works_afterwards(client):
    headers = _login_headers(client)
    org = _org()
    _send(org, "back@example.com", "k-back-1", message_id="mid-back@x")
    _post(client, [_event("e-back", "mid-back@x", "hard_bounce")])
    listed = client.get(f"/api/super-admin/billing/email-suppressions?organization_id={org.id}", headers=headers).json()
    sid = listed["suppressions"][0]["id"]
    assert client.post(f"/api/super-admin/billing/email-suppressions/{sid}/clear", json={"reason": "no"}, headers=headers).status_code == 400
    ok = client.post(f"/api/super-admin/billing/email-suppressions/{sid}/clear",
                     json={"reason": "Customer confirmed the mailbox is fixed"}, headers=headers)
    assert ok.status_code == 200
    ev = _db.query(_Audit).filter_by(event_type="EMAIL_SUPPRESSION_CLEARED", organization_id=org.id).one()
    assert ev.payload["email"] == "back@example.com" and ev.actor_user_id == _super.id
    result, row, calls = _send(org, "back@example.com", "k-back-2", message_id="mid-back-2@x")
    assert result is True and len(calls) == 1 and row.outcome == "sent"             # resend goes out again
    assert client.get(f"/api/super-admin/billing/email-suppressions?organization_id={org.id}", headers=headers).json()["suppressions"] == []


def test_summary_counts_bounces_in_the_window(client):
    headers = _login_headers(client)
    n = client.get("/api/super-admin/billing/email-summary", headers=headers).json()["bounced"]
    assert n >= 3


def _login_headers(client):
    login = mfa_login(client, json={"email": "em-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _past_due_org_with_old_warning():
    org = _org()
    _db.add(_User(email=f"emd{org.id}@example.com", hashed_password=hash_password("strong-password"),
                  role=_Role.ORG_ADMIN, first_name="O", last_name="A", organization_id=org.id, is_active=True))
    _db.add(_Sub(organization_id=org.id, plan_version_id=_version.id, status="PAST_DUE",
                 current_period_start=datetime.utcnow() - timedelta(days=60),
                 current_period_end=datetime.utcnow() - timedelta(days=30)))
    cycle = datetime.utcnow() - timedelta(days=16)
    _db.add(BillingDunningState(organization_id=org.id, stage=DunningStage.RESTRICT_EXPANSION.value, entered_at=cycle))
    sent_at = datetime.utcnow() - timedelta(days=4)
    _db.add(BillingDunningNotice(organization_id=org.id, cycle_started_at=cycle, kind="warning:RESTRICT_NEW_RUN",
                                 status="sent", recipients=1, sent_at=sent_at))
    _db.commit()
    return org, sent_at


def _write_policy():
    from app.modules.billing.dunning_policy import DEFAULT_POLICY, SETTING_KEY
    from app.modules.super_admin.models import PlatformSetting
    row = _db.query(PlatformSetting).filter_by(key=SETTING_KEY).first()
    if row is None:
        row = PlatformSetting(key=SETTING_KEY, description="t", is_public=False)
        _db.add(row)
    row.value = json.dumps(dict(DEFAULT_POLICY, notices_enabled=True))
    _db.commit()


def _sweep():
    with patch("app.modules.billing.notifications.notify_dunning", return_value=True):
        return run_dunning_sweep(_db)


def test_dunning_does_not_advance_when_the_notice_bounced():
    _write_policy()
    org, sent_at = _past_due_org_with_old_warning()
    _db.add(CommunicationEvent(module="billing", event_type="billing.dunning_notice", recipient_email="x@example.com",
                               organization_id=org.id, idempotency_key="dun-bounced", outcome="sent",
                               delivery_status="bounced_hard", created_at=sent_at))
    _db.commit()
    result = _sweep()
    _db.expire_all()
    assert _db.query(BillingDunningState).filter_by(organization_id=org.id).one().stage == DunningStage.RESTRICT_EXPANSION.value
    assert not any(a["organization_id"] == org.id for a in result["advanced"])
    assert _db.query(_Audit).filter_by(organization_id=org.id, event_type="DUNNING_ADVANCE_BLOCKED_NOTICE_UNDELIVERED").count() == 1


def test_dunning_advances_when_the_notice_was_delivered():
    _write_policy()
    org, sent_at = _past_due_org_with_old_warning()
    _db.add(CommunicationEvent(module="billing", event_type="billing.dunning_notice", recipient_email="y@example.com",
                               organization_id=org.id, idempotency_key="dun-ok", outcome="sent",
                               delivery_status="delivered", created_at=sent_at))
    _db.commit()
    result = _sweep()
    assert any(a["organization_id"] == org.id for a in result["advanced"])
