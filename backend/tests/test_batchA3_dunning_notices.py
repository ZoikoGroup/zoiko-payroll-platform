"""
tests/test_batchA3_dunning_notices.py
-------------------------------
Batch A item 3: editable audited dunning policy; the sweep never restricts an
org without a SENT warning on record (and the notice period elapsed).
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

_TMP = tempfile.mkdtemp(prefix="dn_test_")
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

_super = User(email="dn-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Dn", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_DN_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-DN", component_type="PROFESSIONAL", currency="USD",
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
    login = mfa_login(client, json={"email": "dn-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}



from app.modules.auth.models import User as _User, UserRole as _Role  # noqa: E402
from app.modules.billing.dunning_policy import DEFAULT_POLICY, get_policy, save_policy, validate_policy  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCommercialAuditEvent as _Audit, BillingDunningNotice, BillingDunningState, BillingSubscription as _Sub,
    DunningStage)
from app.modules.billing.dunning import run_dunning_sweep  # noqa: E402
from app.core.exceptions import BadRequestException  # noqa: E402

_k = {"i": 0}


def _write_policy(**over):
    """Write the stored policy directly (bypasses save_policy so enabled_at stays
    unset = notices have been on since before this release)."""
    import json as _json
    from app.modules.super_admin.models import PlatformSetting
    from app.modules.billing.dunning_policy import SETTING_KEY
    pol = dict(DEFAULT_POLICY, notices_enabled=True, **over)
    row = _db.query(PlatformSetting).filter_by(key=SETTING_KEY).first()
    if row is None:
        row = PlatformSetting(key=SETTING_KEY, description="t", is_public=False)
        _db.add(row)
    row.value = _json.dumps(pol)
    _db.commit()


@pytest.fixture(autouse=True)
def _notices_on(request):
    """The shipped default is OFF; the behaviour tests below exercise ON."""
    from app.modules.super_admin.models import PlatformSetting
    from app.modules.billing.dunning_policy import SETTING_KEY
    if request.node.name in ("test_defaults_match_the_agreed_schedule",
                             "test_policy_update_is_audited_with_before_after_and_needs_a_reason") \
            or request.node.name.startswith("test_switch_"):
        _db.query(PlatformSetting).filter_by(key=SETTING_KEY).delete()
        _db.commit()
        yield
        return
    _write_policy()
    yield
    _db.query(PlatformSetting).filter_by(key=SETTING_KEY).delete()
    _db.commit()


def _past_due_org(days_past_due, stage=DunningStage.RETRY.value):
    _k["i"] += 1
    org = Organization(organization_name=f"Dn Org {_k['i']}", organization_code=f"DN{_k['i']:03d}",
                       country="Singapore", is_active=True, billing_classification="COMMERCIAL_ACTIVE",
                       charge_enabled=True)
    _db.add(org)
    _db.flush()
    _db.add(_User(email=f"dn{_k['i']}@example.com", hashed_password=hash_password("strong-password"),
                  role=_Role.ORG_ADMIN, first_name="O", last_name="A", organization_id=org.id, is_active=True))
    _db.add(_Sub(organization_id=org.id, plan_version_id=_version.id, status="PAST_DUE",
                 current_period_start=datetime.utcnow() - timedelta(days=60),
                 current_period_end=datetime.utcnow() - timedelta(days=30)))
    cycle = datetime.utcnow() - timedelta(days=days_past_due)
    _db.add(BillingDunningState(organization_id=org.id, stage=stage, entered_at=cycle))
    _db.commit()
    return org, cycle


def _stage(org):
    _db.expire_all()
    return _db.query(BillingDunningState).filter_by(organization_id=org.id).one().stage


def _notices(org):
    _db.expire_all()
    return {n.kind: n for n in _db.query(BillingDunningNotice).filter_by(organization_id=org.id).all()}


def _sweep(notify_result):
    """Run the sweep with the email layer stubbed; returns the notice calls."""
    calls = []

    def fake(db, org_id, **kw):
        calls.append((org_id, kw["notice_key"].split(":", 3)[-2] if False else kw["subject"]))
        return notify_result

    with patch("app.modules.billing.notifications.notify_dunning", side_effect=fake):
        result = run_dunning_sweep(_db)
    return result, calls


def test_defaults_match_the_agreed_schedule():
    assert DEFAULT_POLICY == {
        "reminder_offsets_days": [-3, 0, 3, 7],
        "restrict_expansion_day": 7, "restrict_expansion_warning_day": 3,
        "restrict_new_runs_day": 14, "restrict_new_runs_warning_day": 11,
        "read_only_day": 30, "read_only_warning_day": 27,
        "notices_enabled": False, "notices_enabled_at": None,        # OFF until a Super Admin switches it on
    }
    assert get_policy(_db) == DEFAULT_POLICY


@pytest.mark.parametrize("patch_", [
    {"restrict_new_runs_day": 5},                         # not after expansion (7)
    {"read_only_warning_day": 30},                        # warning not before restriction
    {"reminder_offsets_days": []},
    {"reminder_offsets_days": [1.5]},
    {"bogus": 1},
    {"read_only_day": 0},
])
def test_policy_validation_rejects_bad_input(patch_):
    with pytest.raises(BadRequestException):
        validate_policy(patch_)


def test_policy_update_is_audited_with_before_after_and_needs_a_reason(client, headers):
    new = dict(DEFAULT_POLICY, read_only_day=40, read_only_warning_day=36)
    r = client.put("/api/super-admin/billing/dunning-policy", headers=headers, json={"policy": new, "reason": "x"})
    assert r.status_code == 400
    r = client.put("/api/super-admin/billing/dunning-policy", headers=headers,
                   json={"policy": new, "reason": "Finance agreed 40 days"})
    assert r.status_code == 200, r.text
    assert r.json()["policy"]["read_only_day"] == 40
    _db.expire_all()
    ev = _db.query(_Audit).filter_by(event_type="DUNNING_POLICY_UPDATED").one()
    assert ev.payload["before"]["read_only_day"] == 30 and ev.payload["after"]["read_only_day"] == 40
    assert ev.payload["reason"] == "Finance agreed 40 days" and ev.actor_user_id == _super.id
    save_policy(_db, DEFAULT_POLICY, actor_user_id=_super.id, reason="restore defaults for tests")


def test_policy_endpoints_require_super_admin(client):
    assert client.get("/api/super-admin/billing/dunning-policy").status_code in (401, 403)
    assert client.put("/api/super-admin/billing/dunning-policy", json={}).status_code in (401, 403, 422)


def test_no_sent_notice_means_no_restriction():
    org, _ = _past_due_org(16, DunningStage.RESTRICT_EXPANSION.value)
    result, _calls = _sweep(False)                       # email fails: nothing "sent"
    assert _stage(org) == DunningStage.RESTRICT_EXPANSION.value
    assert not any(a["organization_id"] == org.id for a in result["advanced"])
    _db.expire_all()
    blocked = _db.query(_Audit).filter_by(organization_id=org.id, event_type="DUNNING_ADVANCE_BLOCKED_NO_NOTICE").count()
    assert blocked == 1
    assert _notices(org)["warning:RESTRICT_NEW_RUN"].status == "failed"


def test_queued_only_email_is_not_proof_of_notice():
    org, _ = _past_due_org(16, DunningStage.RESTRICT_EXPANSION.value)
    _sweep(None)
    assert _stage(org) == DunningStage.RESTRICT_EXPANSION.value
    assert _notices(org)["warning:RESTRICT_NEW_RUN"].status == "queued"


def test_warning_sent_now_but_notice_period_not_elapsed_does_not_restrict():
    org, _ = _past_due_org(16, DunningStage.RESTRICT_EXPANSION.value)
    result, calls = _sweep(True)                         # warning goes out THIS sweep
    assert _notices(org)["warning:RESTRICT_NEW_RUN"].status == "sent"
    assert _stage(org) == DunningStage.RESTRICT_EXPANSION.value   # needs 3 days' notice first
    assert not any(a["organization_id"] == org.id for a in result["advanced"])


def test_restriction_applies_once_warning_is_old_enough_and_confirms_by_email():
    org, cycle = _past_due_org(16, DunningStage.RESTRICT_EXPANSION.value)
    _db.add(BillingDunningNotice(organization_id=org.id, cycle_started_at=cycle,
                                 kind="warning:RESTRICT_NEW_RUN", status="sent", recipients=1,
                                 sent_at=datetime.utcnow() - timedelta(days=4)))
    _db.commit()
    result, calls = _sweep(True)
    assert _stage(org) == DunningStage.RESTRICT_NEW_RUN.value
    assert any(a["organization_id"] == org.id for a in result["advanced"])
    assert "restricted:RESTRICT_NEW_RUN" in _notices(org)
    assert any(subj == "Restriction applied" for oid, subj in calls if oid == org.id)


def test_late_warning_is_still_sent_when_the_sweep_was_down():
    org, _ = _past_due_org(40, DunningStage.RESTRICT_NEW_RUN.value)   # well past read-only day, no warning yet
    _sweep(True)
    assert _notices(org)["warning:READ_ONLY"].status == "sent"
    assert _stage(org) == DunningStage.RESTRICT_NEW_RUN.value          # still not read-only today


def test_reminders_are_superseded_by_warnings_and_not_repeated():
    org, _ = _past_due_org(3.2, DunningStage.RETRY.value)   # day 3: expansion warning + reminder:3 same sweep
    _sweep(True)
    n = _notices(org)
    assert n["warning:RESTRICT_EXPANSION"].status == "sent"
    assert n["reminder:3"].status == "superseded" and n["reminder:0"].status == "superseded"
    _, calls = _sweep(True)                                  # second sweep sends nothing new
    assert not [c for c in calls if c[0] == org.id]


def test_day_zero_sends_a_single_reminder():
    org, _ = _past_due_org(0.1, DunningStage.RETRY.value)
    _, calls = _sweep(True)
    assert [c[1] for c in calls if c[0] == org.id] == ["Payment reminder"]
    assert _notices(org)["reminder:0"].status == "sent"


def test_policy_change_moves_the_schedule():
    org, _ = _past_due_org(16, DunningStage.RETRY.value)
    _write_policy(restrict_expansion_day=20, restrict_new_runs_day=25,
                  restrict_expansion_warning_day=15, restrict_new_runs_warning_day=22,
                  read_only_day=40, read_only_warning_day=35)
    _sweep(True)
    assert _stage(org) == DunningStage.RETRY.value        # day 16 < new expansion day 20


def test_notice_unique_per_cycle_and_kind():
    from sqlalchemy.exc import IntegrityError
    org, cycle = _past_due_org(1)
    _db.add(BillingDunningNotice(organization_id=org.id, cycle_started_at=cycle, kind="reminder:0", status="sent"))
    _db.commit()
    _db.add(BillingDunningNotice(organization_id=org.id, cycle_started_at=cycle, kind="reminder:0", status="sent"))
    with pytest.raises(IntegrityError):
        _db.commit()
    _db.rollback()


# ── Deploy safety: master switch (default OFF) ───────────────────────────

def _pol_off():
    from app.modules.super_admin.models import PlatformSetting
    from app.modules.billing.dunning_policy import SETTING_KEY
    _db.query(PlatformSetting).filter_by(key=SETTING_KEY).delete()
    _db.commit()


def test_switch_off_by_default_no_email_no_stage_move_and_logs_pause(caplog):
    org, _ = _past_due_org(40, DunningStage.RESTRICT_EXPANSION.value)     # long overdue, mid-dunning
    import logging
    with caplog.at_level(logging.WARNING):
        result, calls = _sweep(True)
    assert not [c for c in calls if c[0] == org.id], "no dunning email while OFF"
    assert _stage(org) == DunningStage.RESTRICT_EXPANSION.value            # neither advanced nor lifted
    assert not _notices(org)
    assert org.id in result["scanned"] and result["advanced"] == [] and result["paused"] is True
    assert "DUNNING_PAUSED_NOTICES_DISABLED" in caplog.text
    _db.expire_all()
    assert _db.query(_Audit).filter_by(event_type="DUNNING_PAUSED_NOTICES_DISABLED").count() == 1
    _sweep(True)                                                            # audited once a day, not every sweep
    _db.expire_all()
    assert _db.query(_Audit).filter_by(event_type="DUNNING_PAUSED_NOTICES_DISABLED").count() == 1


def test_switch_toggle_is_audited_and_enabled_at_is_server_managed():
    p = save_policy(_db, dict(DEFAULT_POLICY, notices_enabled=True, notices_enabled_at="2001-01-01T00:00:00"),
                    actor_user_id=_super.id, reason="finance approved wording")
    assert p["notices_enabled"] is True
    assert p["notices_enabled_at"] and not p["notices_enabled_at"].startswith("2001")   # client value ignored
    _db.expire_all()
    assert _db.query(_Audit).filter_by(event_type="DUNNING_NOTICES_ENABLED").count() == 1
    again = save_policy(_db, dict(p, read_only_day=40, read_only_warning_day=36),
                        actor_user_id=_super.id, reason="tweak while on")
    assert again["notices_enabled_at"] == p["notices_enabled_at"]            # unchanged while staying ON
    off = save_policy(_db, dict(again, notices_enabled=False), actor_user_id=_super.id, reason="pause again")
    assert off["notices_enabled"] is False and off["notices_enabled_at"] is None
    _db.expire_all()
    assert _db.query(_Audit).filter_by(event_type="DUNNING_NOTICES_DISABLED").count() == 1
    _pol_off()


def test_switch_must_be_a_boolean():
    with pytest.raises(BadRequestException):
        validate_policy({"notices_enabled": "yes"})


def test_switch_already_in_dunning_orgs_keep_stage_get_no_catchup_and_clock_starts_at_switch_on():
    old_cycle_org, old_cycle = _past_due_org(20, DunningStage.RESTRICT_EXPANSION.value)   # mid-dunning at deploy
    save_policy(_db, dict(DEFAULT_POLICY, notices_enabled=True), actor_user_id=_super.id,
                reason="finance approved wording")                                        # switch ON now
    new_org, _ = _past_due_org(0.5, DunningStage.RETRY.value)                              # cycle starts after switch-ON
    result, calls = _sweep(True)
    # Legacy org: stage kept (not lifted, not tightened), no catch-up reminder/warning/restriction mail.
    assert _stage(old_cycle_org) == DunningStage.RESTRICT_EXPANSION.value
    assert not [c for c in calls if c[0] == old_cycle_org.id]
    assert not _notices(old_cycle_org)
    assert not any(a["organization_id"] == old_cycle_org.id for a in result["advanced"])
    # Its clock restarted at switch-ON: 11 days later it gets the next-stage warning, not before.
    import json as _json
    from app.modules.super_admin.models import PlatformSetting
    from app.modules.billing.dunning_policy import SETTING_KEY
    row = _db.query(PlatformSetting).filter_by(key=SETTING_KEY).one()
    stored = _json.loads(row.value)
    stored["notices_enabled_at"] = (datetime.utcnow() - timedelta(days=11, hours=1)).isoformat()
    row.value = _json.dumps(stored)
    _db.commit()
    _, calls = _sweep(True)
    assert "Action needed: payment overdue" in [c[1] for c in calls if c[0] == old_cycle_org.id]
    assert _stage(old_cycle_org) == DunningStage.RESTRICT_EXPANSION.value                 # still not advanced: notice period
    # A cycle that began after switch-ON follows the normal clock (day-0 reminder).
    assert _notices(new_org).get("reminder:0") is not None
    _pol_off()


def test_switch_all_notice_wording_lives_in_one_draft_marked_file():
    from app.modules.billing import dunning_notice_copy as c
    assert c.DRAFT is False and "finance" not in (c.DRAFT_MARKER + c.EMAIL_FOOTER_DRAFT).lower()
    import inspect
    from app.modules.billing import dunning
    src = inspect.getsource(dunning)
    for phrase in ("Payment reminder", "Action needed", "Restriction applied", "Please pay or update"):
        assert phrase not in src, f"wording '{phrase}' must live only in dunning_notice_copy.py"
    from app.services import email_service
    assert "EMAIL_FOOTER_DRAFT" in inspect.getsource(email_service.send_dunning_notice_email)


# ── G3: the Super Admin previews, edits and CONFIRMS the wording; emails use only the confirmed version ───────────────
_W = "/api/super-admin/billing/dunning-wording"


def test_g3_wording_preview_edit_confirm_and_enable_gate(client, headers):
    from app.modules.super_admin.models import PlatformSetting
    from app.modules.billing import dunning_notice_copy as c
    from app.modules.billing.dunning_policy import SETTING_KEY
    _db.query(PlatformSetting).filter(PlatformSetting.key.in_([c.SETTING_KEY, SETTING_KEY])).delete(synchronize_session=False)
    _db.commit()
    st = client.get(_W, headers=headers).json()
    assert st["confirmed"] is False and len(st["preview"]) == 4
    assert all("finance" not in (p["subject"] + p["consequence"]).lower() for p in st["preview"])
    # switching notices ON is refused until the wording is confirmed
    on = dict(DEFAULT_POLICY, notices_enabled=True)
    r = client.put("/api/super-admin/billing/dunning-policy", headers=headers, json={"policy": on, "reason": "go live now"})
    assert r.status_code == 400 and "wording" in r.text.lower()
    # an edit needs a reason, must keep placeholders, and cannot invent new ones
    bad = {"WARNING": {"consequence": "Pay up."}}
    assert client.put(_W, headers=headers, json={"wording": bad, "reason": "tone"}).status_code == 400
    assert client.put(_W, headers=headers, json={"wording": {"WARNING": {"consequence": "By {date}, {loss}. {surprise}"}}, "reason": "tone"}).status_code == 400
    assert client.put(_W, headers=headers, json={"wording": {"REMINDER": {"subject": "Friendly nudge"}}, "reason": "x"}).status_code == 400
    ok = {"REMINDER": {"subject": "Friendly nudge"}}
    r = client.put(_W, headers=headers, json={"wording": ok, "reason": "softer tone"})
    assert r.status_code == 200 and r.json()["draft"]["REMINDER"]["subject"] == "Friendly nudge"
    # a draft changes nothing customers receive
    _db.expire_all()
    assert c.live(_db)["REMINDER"]["subject"] == "Payment reminder" and r.json()["unconfirmed_changes"] is True
    # confirm (needs a reason) makes it live
    assert client.post(_W + "/confirm", headers=headers, json={"reason": "no"}).status_code == 400
    assert client.post(_W + "/confirm", headers=headers, json={"reason": "reviewed all four emails"}).status_code == 200
    _db.expire_all()
    assert c.live(_db)["REMINDER"]["subject"] == "Friendly nudge" and c.is_confirmed(_db)
    r = client.put("/api/super-admin/billing/dunning-policy", headers=headers, json={"policy": on, "reason": "go live now"})
    assert r.status_code == 200
    pol = client.get("/api/super-admin/billing/dunning-policy", headers=headers).json()
    assert pol["wording_confirmed"] is True and isinstance(pol["overdue_org_count"], int)
    assert pol["set_by"]["by"] and pol["set_by"]["at"]                                   # G1: "Set by <Super Admin> on <date>"
    assert _db.query(_Audit).filter_by(event_type="DUNNING_WORDING_EDITED").count() >= 1
    assert _db.query(_Audit).filter_by(event_type="DUNNING_WORDING_CONFIRMED").count() >= 1
    _db.query(PlatformSetting).filter(PlatformSetting.key.in_([c.SETTING_KEY])).delete(synchronize_session=False)
    _db.commit()
