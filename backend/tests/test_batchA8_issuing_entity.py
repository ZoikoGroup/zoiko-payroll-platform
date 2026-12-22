"""
tests/test_batchA8_issuing_entity.py
------------------------------
Batch A: one configurable issuing entity read by Zoiko-issued documents; an empty
entity prints a visible warning; tax stays 0 and is labelled 'not configured'.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

_TMP = tempfile.mkdtemp(prefix="ie_test_")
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

_super = User(email="ie-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Ie", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_IE_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-IE", component_type="PROFESSIONAL", currency="USD",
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
    login = mfa_login(client, json={"email": "ie-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}



import io  # noqa: E402
from pypdf import PdfReader  # noqa: E402
from app.core.exceptions import BadRequestException  # noqa: E402
from app.modules.billing import documents, issuing_entity  # noqa: E402
from app.modules.billing.models import BillingCommercialAuditEvent as _Audit  # noqa: E402

ENTITY = {"legal_name": "Zoiko Test Pte Ltd", "address_lines": ["1 Example Road", "Singapore 000000"],
          "tax_id": "REG-12345", "countries": ["Singapore", "India"], "currencies": ["usd", "SGD"]}


_seq = {"i": 0}


def _org():
    _seq["i"] += 1
    org = Organization(organization_name="Doc Org", organization_code=f"IE{_seq['i']:03d}", country="Singapore", is_active=True,
                       billing_classification="COMMERCIAL_ACTIVE", charge_enabled=True)
    _db.add(org)
    _db.commit()
    return org


def _issue_invoice(org):
    doc = documents.issue_document(_db, organization_id=org.id, kind="invoice", currency="USD",
                                   lines=[{"description": "Plan", "quantity": 1, "amount": Decimal("100.00")}])
    return PdfReader(io.BytesIO(doc.pdf_bytes)).pages[0].extract_text()


def test_unconfigured_documents_warn_and_keep_the_generic_seller():
    assert issuing_entity.get_entity(_db) is None
    text = _issue_invoice(_org())
    assert "Issuing entity not configured" in text and "Zoiko Payroll" in text


def test_tax_is_labelled_not_configured_and_no_rate_is_invented():
    text = _issue_invoice(_org())
    assert "Tax (not configured)" in text and "0.00" in text


def test_configured_entity_is_printed_and_warning_disappears(client, headers):
    r = client.put("/api/super-admin/billing/issuing-entity", headers=headers,
                   json={"entity": ENTITY, "reason": "Registered billing entity"})
    assert r.status_code == 200, r.text
    assert r.json()["entity"]["currencies"] == ["SGD", "USD"]
    g = client.get("/api/super-admin/billing/issuing-entity", headers=headers).json()
    assert g["configured"] is True and g["warning"] is None
    text = _issue_invoice(_org())
    assert "Zoiko Test Pte Ltd" in text and "1 Example Road" in text and "Tax ID: REG-12345" in text
    assert "Issuing entity not configured" not in text


def test_the_change_is_audited_with_before_after_and_reason(client, headers):
    _db.expire_all()
    ev = _db.query(_Audit).filter_by(event_type="ISSUING_ENTITY_UPDATED").order_by(_Audit.id.desc()).first()
    assert ev.payload["before"] is None and ev.payload["after"]["legal_name"] == "Zoiko Test Pte Ltd"
    assert ev.payload["reason"] == "Registered billing entity" and ev.actor_user_id == _super.id


def test_documents_already_issued_are_not_rewritten_by_a_later_change(client, headers):
    org = _org()
    doc = documents.issue_document(_db, organization_id=org.id, kind="invoice", currency="USD",
                                   lines=[{"description": "Plan", "quantity": 1, "amount": Decimal("1.00")}])
    sha = doc.pdf_sha256
    client.put("/api/super-admin/billing/issuing-entity", headers=headers,
               json={"entity": dict(ENTITY, legal_name="Renamed Ltd"), "reason": "Company renamed"})
    _db.expire_all()
    again = _db.query(documents.BillingDocument).filter_by(id=doc.id).one()
    assert again.pdf_sha256 == sha
    assert "Zoiko Test Pte Ltd" in PdfReader(io.BytesIO(again.pdf_bytes)).pages[0].extract_text()


def test_markup_in_the_name_cannot_break_the_pdf(client, headers):
    r = client.put("/api/super-admin/billing/issuing-entity", headers=headers,
                   json={"entity": dict(ENTITY, legal_name="A & B <Holdings>"), "reason": "special characters"})
    assert r.status_code == 200
    assert "A & B <Holdings>" in _issue_invoice(_org())


@pytest.mark.parametrize("bad", [
    {"legal_name": "", "address_lines": ["x"]},
    {"legal_name": "Ok Ltd", "address_lines": []},
    {"legal_name": "Ok Ltd", "address_lines": ["x"], "currencies": ["US"]},
    {"legal_name": "Ok Ltd", "address_lines": ["x"], "tax_id": "9" * 61},
    {"legal_name": "Ok Ltd", "address_lines": ["x"], "unknown": 1},
])
def test_validation(bad):
    with pytest.raises(BadRequestException):
        issuing_entity.validate_entity(bad)


def test_reason_is_required_and_endpoints_need_super_admin(client, headers):
    assert client.put("/api/super-admin/billing/issuing-entity", headers=headers,
                      json={"entity": ENTITY, "reason": "x"}).status_code == 400
    assert client.get("/api/super-admin/billing/issuing-entity").status_code in (401, 403)


# ── G2: several entities, picked by customer country / currency, one default ───────────────────────────────────────────
def _two_entities():
    return [dict(ENTITY, legal_name="Zoiko India Pvt Ltd", countries=["India"], currencies=["INR"], is_default=False,
                 bank_details=["Bank: Example Bank", "IBAN: IN00 0000 0000"]),
            dict(ENTITY, legal_name="Zoiko Global Ltd", countries=[], currencies=["USD", "EUR"], is_default=True)]


def test_g2_entities_are_picked_by_country_then_currency_then_default(client, headers):
    r = client.put("/api/super-admin/billing/issuing-entities", headers=headers, json={"entities": _two_entities(), "reason": "Added India entity"})
    assert r.status_code == 200, r.text
    ents = r.json()["entities"]
    assert len(ents) == 2 and sum(e["is_default"] for e in ents) == 1 and all(isinstance(e["id"], int) for e in ents)
    pick = lambda c, cur: (issuing_entity.get_entity(_db, c, cur) or {}).get("legal_name")
    assert pick("India", "USD") == "Zoiko India Pvt Ltd"          # country wins
    assert pick("india", None) == "Zoiko India Pvt Ltd"           # case-insensitive
    assert pick("Brazil", "INR") == "Zoiko India Pvt Ltd"         # then currency
    assert pick("Brazil", "EUR") == "Zoiko Global Ltd"
    assert pick("Brazil", "JPY") == "Zoiko Global Ltd"            # then the default
    assert pick(None, None) == "Zoiko Global Ltd"
    g = client.get("/api/super-admin/billing/issuing-entities", headers=headers).json()
    assert g["configured"] is True and g["warning"] is None and g["set_by"]["by"]


def test_g2_a_new_invoice_uses_the_matching_entity_and_prints_bank_details_old_ones_unchanged(client, headers):
    org = _org()
    old = documents.issue_document(_db, organization_id=org.id, kind="invoice", currency="USD",
                                   lines=[{"description": "Plan", "quantity": 1, "amount": Decimal("1.00")}])
    sha = old.pdf_sha256
    org.country = "India"
    _db.commit()
    inv = documents.issue_document(_db, organization_id=org.id, kind="invoice", currency="INR",
                                   lines=[{"description": "Plan", "quantity": 1, "amount": Decimal("100.00")}])
    text = PdfReader(io.BytesIO(inv.pdf_bytes)).pages[0].extract_text()
    assert "Zoiko India Pvt Ltd" in text and "Pay by bank transfer" in text and "IBAN: IN00" in text
    credit = documents.issue_document(_db, organization_id=org.id, kind="credit_note", currency="INR",
                                      lines=[{"description": "Credit", "quantity": 1, "amount": Decimal("10.00")}])
    assert "Pay by bank transfer" not in PdfReader(io.BytesIO(credit.pdf_bytes)).pages[0].extract_text()
    _db.expire_all()
    assert _db.query(documents.BillingDocument).filter_by(id=old.id).one().pdf_sha256 == sha     # issued documents never change


def test_g2_validation_one_default_unique_names_reason(client, headers):
    two_defaults = [dict(e, is_default=True) for e in _two_entities()]
    assert client.put("/api/super-admin/billing/issuing-entities", headers=headers, json={"entities": two_defaults, "reason": "two defaults"}).status_code == 400
    none_default = [dict(e, is_default=False) for e in _two_entities()]
    assert client.put("/api/super-admin/billing/issuing-entities", headers=headers, json={"entities": none_default, "reason": "no default"}).status_code == 400
    dup = [dict(e, legal_name="Same Ltd") for e in _two_entities()]
    assert client.put("/api/super-admin/billing/issuing-entities", headers=headers, json={"entities": dup, "reason": "same names"}).status_code == 400
    assert client.put("/api/super-admin/billing/issuing-entities", headers=headers, json={"entities": _two_entities(), "reason": "x"}).status_code == 400
    assert client.put("/api/super-admin/billing/issuing-entities", headers=headers, json={"entities": [], "reason": "remove all of them"}).status_code == 400
