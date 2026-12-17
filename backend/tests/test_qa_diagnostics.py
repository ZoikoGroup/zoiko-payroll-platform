"""
tests/test_qa_diagnostics.py
-------------------------------
Super Admin read-only diagnostics for the QA 2026-12-15 follow-ups.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

_TMP = tempfile.mkdtemp(prefix="qd_test_")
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

import json  # noqa: E402
from datetime import date  # noqa: E402

from app.modules.auth.models import User as _User, UserRole as _Role  # noqa: E402
from app.modules.billing import qa_diagnostics as qd  # noqa: E402
from app.modules.billing.models import OrganizationJurisdiction  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCommercialAuditEvent as _Audit, BillingSubscription as _Sub, InAppNotification)
from app.modules.communications.models import CommunicationEvent  # noqa: E402
from app.services import email_service  # noqa: E402

Base.metadata.create_all(bind=engine)
initialize_database()
_db = SessionLocal()

_super = User(email="qd-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Qd", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_QD_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-QD", component_type="PROFESSIONAL", currency="USD",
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



_k = {"i": 0}


def _org(country="Singapore", primary="SG"):
    _k["i"] += 1
    org = Organization(organization_name=f"Qd Org {_k['i']}", organization_code=f"QD{_k['i']:03d}", country=country,
                       is_active=True, billing_classification="COMMERCIAL_ACTIVE", charge_enabled=True)
    _db.add(org)
    _db.flush()
    if primary:
        _db.add(OrganizationJurisdiction(organization_id=org.id, country_code=primary, is_primary=True, status="ACTIVE"))
    _db.commit()
    return org


def _item(**kw):
    base = dict(id=1060, organization_id=1, payroll_run_id=7, country_code="IN", status="GENERATED", gross_pay=30000,
                total_deductions=3000, net_pay=27000, unpaid_leave_days=1, pf=1800, esi=0, professional_tax=200, tds=0,
                social_security=0, medicare=0, ni_employee=0, employee_pension=0, study_loan_deduction=0,
                postgrad_loan_deduction=0, church_tax=0, cpp2=0, state_disability_insurance=0, state_program_deductions=0,
                attendance_deduction=1000, employee_lwf=0)
    base.update(kw)
    return SimpleNamespace(**base)


def test_payslip_1060_shape_is_fully_explained_by_lop():
    r = qd.payslip_breakdown(_item())
    assert r["hiddenBeforeFix"] == 1000.0 and r["explainedByLopAndLwf"] == 1000.0 and r["stillUnexplained"] == 0.0
    assert r["fullyExplainedNow"] is True and r["componentsAddedByFix"] == {"attendance_deduction": 1000.0}
    assert "employee_name" not in r and "employeeName" not in r                  # amounts and ids only


def test_a_payslip_of_another_organization_is_not_found():
    import pytest as _pytest
    from app.core.exceptions import NotFoundException

    with _pytest.raises(NotFoundException):
        qd.payslip_by_id(_db, 1060, organization_id=424242)
    assert qd.payslips_with_lop_or_lwf(_db, organization_id=424242)["totalAffected"] == 0


def test_a_gap_that_lop_and_lwf_do_not_explain_is_reported_not_hidden():
    r = qd.payslip_breakdown(_item(attendance_deduction=0, employee_lwf=20))
    assert r["hiddenBeforeFix"] == 1000.0 and r["stillUnexplained"] == 980.0 and r["fullyExplainedNow"] is False


def test_diagnostics_are_super_admin_only_and_read_only(client):
    _db.rollback(); _db.close()
    login = mfa_login(client, json={"email": "qd-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    h = {"Authorization": f"Bearer {login.json()['access_token']}"}
    base = "/api/super-admin/billing/diagnostics"
    assert client.get(f"{base}/country-mismatch", headers=h).status_code == 200
    # payslips are worker data: no payslip diagnostic is reachable by Super Admin at all
    assert client.get(f"{base}/payslip/1060", headers=h).status_code in (403, 404)
    assert client.get(f"{base}/payslips-with-lop-lwf", headers=h).status_code in (403, 404)
    assert client.get(f"{base}/plan-changes-before-fix", headers=h).status_code == 200
    assert client.get(f"{base}/plan-changes-before-fix?cutover=nonsense", headers=h).status_code == 400
    assert client.get(f"{base}/country-mismatch").status_code in (401, 403)          # no token


def test_country_mismatch_lists_only_orgs_whose_country_and_entitled_country_disagree(client):
    ok = _org("Singapore", "SG")
    bad = _org("France", "SG")                                                   # registered France, set up for Singapore
    none = _org("India", None)                                                   # no jurisdiction set-up: not listed
    r = qd.country_mismatch_orgs(_db)
    ids = {o["organizationId"] for o in r["organizations"]}
    assert bad.id in ids and ok.id not in ids and none.id not in ids
    row = next(o for o in r["organizations"] if o["organizationId"] == bad.id)
    assert row["primaryEntitledCountry"] == "SG" and row["registeredCountryCode"] == "FR"


def test_plan_changes_before_the_fix_flags_orgs_with_no_paid_invoice_since():
    from datetime import datetime, timedelta

    org = _org("Singapore", "SG")
    _db.add(_Audit(organization_id=org.id, event_type="SELF_SERVICE_PLAN_CHANGED", created_at=datetime(2026, 12, 10, 9, 0),
                   payload={"from_plan_version_id": None, "to_plan_version_id": None, "scheduled_only": False,
                            "stripe_subscription_id": "sub_QD1"}))
    _db.add(_Audit(organization_id=org.id, event_type="SELF_SERVICE_PLAN_CHANGED", created_at=datetime(2026, 12, 11, 9, 0),
                   payload={"scheduled_only": True, "stripe_subscription_id": "sub_QD2"}))          # trial: nothing applied
    _db.add(_Audit(organization_id=org.id, event_type="SELF_SERVICE_PLAN_CHANGED", created_at=datetime(2026, 12, 20, 9, 0),
                   payload={"scheduled_only": False, "stripe_subscription_id": "sub_QD3"}))         # after the fix
    _db.commit()
    r = qd.plan_changes_before_fix(_db)
    mine = [c for c in r["changes"] if c["organizationId"] == org.id]
    assert [c["stripeSubscriptionId"] for c in mine] == ["sub_QD1"] and mine[0]["needsReview"] is True
