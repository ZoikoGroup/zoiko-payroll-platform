"""
tests/test_batchA4_credit_note_atomic.py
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

_TMP = tempfile.mkdtemp(prefix="cn_test_")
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

_super = User(email="cn-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Cn", last_name="Admin", is_active=True)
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
    login = mfa_login(client, json={"email": "cn-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}



from sqlalchemy.exc import IntegrityError  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCommercialAuditEvent as _Audit, BillingCreditNote, BillingDocument, BillingDocumentSequence, BillingInvoice)

_n = {"i": 0}


def _invoice(total="100.00", status="OPEN"):
    _n["i"] += 1
    org = Organization(organization_name=f"Cn Org {_n['i']}", organization_code=f"CN{_n['i']:03d}",
                       country="Singapore", is_active=True, billing_classification="COMMERCIAL_ACTIVE",
                       charge_enabled=True)
    _db.add(org)
    _db.flush()
    inv = BillingInvoice(organization_id=org.id, stripe_invoice_id=f"in_CN_{_n['i']}", status=status,
                         total=Decimal(total), tax_amount=Decimal("0"), currency="USD", issued_at=datetime.utcnow())
    _db.add(inv)
    _db.commit()
    return org, inv


def _post(client, headers, org, inv, cents, **extra):
    body = {"stripe_invoice_id": inv.stripe_invoice_id, "amount_cents": cents, "reason": "service credit", **extra}
    return client.post(f"/api/super-admin/billing/organizations/{org.id}/credit-note", json=body, headers=headers)


def _stripe_ok(n=[0]):
    def fake(**kw):
        n[0] += 1
        return type("C", (), {"id": f"cn_atomic_{n[0]}"})()
    return patch.object(stripe.CreditNote, "create", side_effect=fake)


def _last_number():
    _db.expire_all()
    seq = _db.query(BillingDocumentSequence).filter_by(kind="credit_note").first()
    return seq.last_number if seq else 0


def test_happy_path_writes_note_number_document_and_invoice_together(client, headers):
    org, inv = _invoice()
    before = _last_number()
    with _stripe_ok():
        r = _post(client, headers, org, inv, 4000)
    assert r.status_code == 200, r.text
    _db.expire_all()
    note = _db.query(BillingCreditNote).filter_by(invoice_id=inv.id).one()
    assert note.stripe_credit_note_id and note.amount == Decimal("40.00")
    doc = _db.query(BillingDocument).filter_by(credit_note_id=note.id).one()
    assert doc.number.startswith("ZP-CN-") and doc.status == "issued" and doc.pdf_bytes
    assert _last_number() == before + 1
    inv2 = _db.query(BillingInvoice).filter_by(id=inv.id).one()
    assert inv2.amount_credited == Decimal("40.00") and inv2.status == "OPEN"   # partial: stays open
    ev = _db.query(_Audit).filter_by(organization_id=org.id, event_type="CREDIT_NOTE_ISSUED").one()
    assert ev.payload["document_number"] == doc.number


def test_amount_above_remaining_is_refused_before_stripe(client, headers):
    org, inv = _invoice("50.00")
    with patch.object(stripe.CreditNote, "create") as create:
        r = _post(client, headers, org, inv, 5001)
    assert r.status_code == 400 and "left to credit" in r.text
    create.assert_not_called()
    _db.expire_all()
    assert _db.query(BillingCreditNote).filter_by(invoice_id=inv.id).count() == 0


def test_cumulative_credits_cannot_exceed_the_invoice(client, headers):
    org, inv = _invoice("100.00")
    with _stripe_ok():
        assert _post(client, headers, org, inv, 6000).status_code == 200
        r = _post(client, headers, org, inv, 4001)
        assert r.status_code == 400
        assert _post(client, headers, org, inv, 4000).status_code == 200
    _db.expire_all()
    inv2 = _db.query(BillingInvoice).filter_by(id=inv.id).one()
    assert inv2.amount_credited == Decimal("100.00") and inv2.status == "CREDITED"   # fully credited, was unpaid
    with patch.object(stripe.CreditNote, "create") as create:
        assert _post(client, headers, org, inv, 100).status_code == 400
    create.assert_not_called()


def test_refunds_reduce_what_can_be_credited(client, headers):
    org, inv = _invoice("100.00", status="PAID")
    _db.add(_Audit(organization_id=org.id, event_type="REFUND_ISSUED",
                   payload={"stripe_invoice_id": inv.stripe_invoice_id, "amount_cents": 7000}))
    _db.commit()
    with _stripe_ok():
        assert _post(client, headers, org, inv, 3001).status_code == 400
        assert _post(client, headers, org, inv, 3000).status_code == 200
    _db.expire_all()
    assert _db.query(BillingInvoice).filter_by(id=inv.id).one().status == "PAID"   # paid invoices stay PAID


def test_document_failure_rolls_everything_back_and_burns_no_number(client, headers):
    org, inv = _invoice()
    before = _last_number()
    with _stripe_ok(), patch("app.modules.billing.documents.render_pdf", side_effect=RuntimeError("pdf boom")):
        r = _post(client, headers, org, inv, 1000)
    assert r.status_code == 400 and "Submit the same request again" in r.text
    _db.expire_all()
    assert _db.query(BillingCreditNote).filter_by(invoice_id=inv.id).count() == 0      # no orphan note
    assert _last_number() == before                                                      # no gap
    assert _db.query(BillingInvoice).filter_by(id=inv.id).one().amount_credited == Decimal("0")
    assert _db.query(_Audit).filter_by(organization_id=org.id, event_type="CREDIT_NOTE_ISSUED").count() == 0


def test_retry_after_local_failure_reuses_the_same_stripe_key_and_completes(client, headers):
    org, inv = _invoice()
    keys = []

    def fake(**kw):
        keys.append(kw["idempotency_key"])
        return type("C", (), {"id": "cn_same"})()

    with patch.object(stripe.CreditNote, "create", side_effect=fake):
        with patch("app.modules.billing.documents.render_pdf", side_effect=RuntimeError("boom")):
            assert _post(client, headers, org, inv, 1000, request_id="dialog-xyz-1").status_code == 400
        assert _post(client, headers, org, inv, 1000, request_id="dialog-xyz-1").status_code == 200
    assert len(keys) == 2 and keys[0] == keys[1]
    _db.expire_all()
    assert _db.query(BillingCreditNote).filter_by(invoice_id=inv.id).count() == 1


def test_stripe_failure_leaves_nothing_behind(client, headers):
    org, inv = _invoice()
    before = _last_number()
    with patch.object(stripe.CreditNote, "create", side_effect=stripe.error.InvalidRequestError("nope", "x")):
        r = _post(client, headers, org, inv, 1000)
    assert r.status_code == 400
    _db.expire_all()
    assert _db.query(BillingCreditNote).filter_by(invoice_id=inv.id).count() == 0 and _last_number() == before


def test_db_check_constraint_blocks_over_crediting():
    org, inv = _invoice("10.00")
    inv.amount_credited = Decimal("10.01")
    with pytest.raises(IntegrityError):
        _db.commit()
    _db.rollback()


def test_stripe_credit_note_id_is_unique():
    org, inv = _invoice()
    for _ in range(2):
        _db.add(BillingCreditNote(invoice_id=inv.id, reason="x", amount=Decimal("1"), approved_by_user_id=_super.id,
                                  stripe_credit_note_id="cn_dupe"))
    with pytest.raises(IntegrityError):
        _db.commit()
    _db.rollback()
