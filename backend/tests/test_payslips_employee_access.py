"""
tests/test_payslips_employee_access.py
--------------------------------------
Payslips module, phase 5: employee secure links, access events,
acknowledgements and requests.

  * only the SHA-256 of a link token is stored; every payslip email carries a
    fresh personal link;
  * a link shows ONLY its own employee's PUBLISHED payslips — never another
    employee's, an unpublished or a failed one; unknown links are 404,
    expired / revoked ones 410;
  * views, downloads and acknowledgements are recorded (acknowledging is
    idempotent); requests are validated, scoped and capped;
  * administrators list / send / revoke links, resolve requests (a reason is
    required to reject) and see acknowledgements — all organisation-scoped;
  * the dashboard counts viewed / acknowledged payslips;
  * migration 7d2b9e4c1a60 is additive and idempotent both ways.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.organizations.models import Organization
from app.modules.payroll import payslip_access as access
from app.modules.payroll import service
from app.modules.payroll.models import (
    PayrollEmployee, PayrollRun, PayslipAccessEvent, PayslipAccessLink, PayslipItem, PayslipRequest,
)

D = Decimal


def _org(db, code):
    org = Organization(organization_name=f"Org {code}", organization_code=code, country="IN")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _emp(db, org, code, email="e@example.com"):
    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code="IN",
                          ctc=D("600000"), email=email)
    db.add(emp)
    db.flush()
    return emp


def _run(db, org, code, status, pay_date):
    run = PayrollRun(organization_id=org.id, run_code=code, period_label=pay_date.strftime("%B %Y"), pay_date=pay_date,
                     period_start=pay_date.replace(day=1), period_end=pay_date, status=status)
    db.add(run)
    db.flush()
    return run


def _slip(db, org, run, emp, status="Pending"):
    item = PayslipItem(organization_id=org.id, payroll_run_id=run.id, employee_id=emp.id, employee_name=emp.name,
                       payslip_number=f"PS-{run.run_code}-{emp.employee_code}", country_code="IN",
                       gross_pay=D("80000"), basic_salary=D("80000"), total_deductions=D("7000"), net_pay=D("73000"), status=status)
    db.add(item)
    db.flush()
    return item


@pytest.fixture()
def world(db, monkeypatch):
    """Org A: employee E1 with a Paid (published) June payslip, an Approved
    (unpublished) July one and a Failed Closed May one; employee E2 with a
    published June payslip. Org B exists separately."""
    monkeypatch.setattr(service, "generate_payslip_pdf_bytes", lambda db, pid, org_id=None: b"%PDF-" + str(pid).encode())
    org = _org(db, "PEA1")
    e1, e2 = _emp(db, org, "E1"), _emp(db, org, "E2", email="e2@example.com")
    june = _run(db, org, "JUN", "Paid", date(2026, 6, 30))
    july = _run(db, org, "JUL", "Approved", date(2026, 7, 31))
    may = _run(db, org, "MAY", "Closed", date(2026, 5, 31))
    s = {"june": _slip(db, org, june, e1), "july": _slip(db, org, july, e1), "may_failed": _slip(db, org, may, e1, "Failed"),
         "e2_june": _slip(db, org, june, e2)}
    db.commit()
    other = _org(db, "PEA2")
    return {"org": org, "e1": e1, "e2": e2, "slips": s, "other": other}


def _link(db, w, emp_key="e1"):
    link, raw = access.issue_link(db, w["org"].id, w[emp_key].id, "manual")
    db.commit()
    return link, raw


# ── links ────────────────────────────────────────────────────────────────────

def test_only_the_token_hash_is_stored(db, world):
    link, raw = _link(db, world)
    assert len(raw) >= 40 and link.token_hash == access.token_hash(raw) and raw not in link.token_hash
    assert db.query(PayslipAccessLink).filter(PayslipAccessLink.token_hash == raw).count() == 0
    assert access.access_url(raw).endswith(f"/payslips/view/{raw}")
    assert access.link_status(link) == "active"


def test_overview_shows_only_own_published_payslips(db, world):
    _link_row, raw = _link(db, world)
    out = access.public_overview(db, raw, {"ip": "10.0.0.1", "ua": "Test"})
    assert out["employee"] == "Emp E1" and out["organization"] == "Org PEA1"
    assert [p["id"] for p in out["payslips"]] == [world["slips"]["june"].id]        # no July (unpublished), no failed May, no E2
    assert out["payslips"][0]["currency"] == "INR" and out["payslips"][0]["acknowledgedAt"] is None
    opened = db.query(PayslipAccessEvent).filter(PayslipAccessEvent.action == "opened").one()
    assert opened.ip_hash and opened.ip_hash != "10.0.0.1" and len(opened.ip_hash) == 64


@pytest.mark.parametrize("bad", ["", "x" * 200, "not-a-real-token"])
def test_unknown_links_are_404(db, world, bad):
    with pytest.raises(NotFoundException):
        access.public_overview(db, bad)


def test_expired_and_revoked_links_are_410(db, world):
    link, raw = _link(db, world)
    link.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    with pytest.raises(HTTPException) as exc:
        access.public_overview(db, raw)
    assert exc.value.status_code == 410 and "expired" in exc.value.detail

    link2, raw2 = _link(db, world)
    access.revoke_link(db, world["org"].id, link2.id, None)
    with pytest.raises(HTTPException) as exc:
        access.public_payslip_pdf(db, raw2, world["slips"]["june"].id, "viewed")
    assert exc.value.status_code == 410 and "revoked" in exc.value.detail


def test_pdf_only_for_own_published_payslips_and_recorded(db, world):
    _l, raw = _link(db, world)
    pdf, name = access.public_payslip_pdf(db, raw, world["slips"]["june"].id, "downloaded")
    assert pdf.startswith(b"%PDF-") and name == "PS-JUN-E1.pdf"
    for key in ("july", "may_failed", "e2_june"):                      # unpublished, failed, someone else's
        with pytest.raises(NotFoundException):
            access.public_payslip_pdf(db, raw, world["slips"][key].id, "viewed")
    actions = [e.action for e in db.query(PayslipAccessEvent).order_by(PayslipAccessEvent.id)]
    assert actions == ["downloaded"]
    with pytest.raises(BadRequestException):
        access.public_payslip_pdf(db, raw, world["slips"]["june"].id, "printed")


def test_acknowledge_is_idempotent(db, world):
    _l, raw = _link(db, world)
    first = access.public_acknowledge(db, raw, world["slips"]["june"].id)
    second = access.public_acknowledge(db, raw, world["slips"]["june"].id)
    assert first == second and first["acknowledgedAt"]
    assert db.query(PayslipAccessEvent).filter(PayslipAccessEvent.action == "acknowledged").count() == 1
    with pytest.raises(NotFoundException):
        access.public_acknowledge(db, raw, world["slips"]["e2_june"].id)
    out = access.public_overview(db, raw)
    assert out["payslips"][0]["acknowledgedAt"] == first["acknowledgedAt"]


# ── requests ─────────────────────────────────────────────────────────────────

def test_requests_are_validated_scoped_and_capped(db, world):
    _l, raw = _link(db, world)
    with pytest.raises(BadRequestException):
        access.public_raise_request(db, raw, "pay-rise", None, None)
    with pytest.raises(BadRequestException):
        access.public_raise_request(db, raw, "correction", None, "HRA wrong")      # needs the payslip
    with pytest.raises(BadRequestException):
        access.public_raise_request(db, raw, "missing", None, "x" * 1001)
    with pytest.raises(NotFoundException):
        access.public_raise_request(db, raw, "duplicate", world["slips"]["e2_june"].id, None)
    out = access.public_raise_request(db, raw, "correction", world["slips"]["june"].id, "  HRA is wrong  ")
    assert out["status"] == "open" and out["message"] == "HRA is wrong" and out["typeLabel"] == "Correction of a payslip"
    for _ in range(access.MAX_OPEN_REQUESTS_PER_EMPLOYEE - 1):
        access.public_raise_request(db, raw, "annual_statement", None, None)
    with pytest.raises(HTTPException) as exc:
        access.public_raise_request(db, raw, "missing", None, None)
    assert exc.value.status_code == 429
    assert len(access.public_overview(db, raw)["requests"]) == access.MAX_OPEN_REQUESTS_PER_EMPLOYEE


def test_admin_resolves_requests(db, world):
    _l, raw = _link(db, world)
    req = access.public_raise_request(db, raw, "missing", None, "April payslip missing")
    org = world["org"].id
    with pytest.raises(BadRequestException):
        access.resolve_request(db, org, req["id"], "rejected", "no", None)             # reason required
    with pytest.raises(BadRequestException):
        access.resolve_request(db, org, req["id"], "deleted", None, None)
    with pytest.raises(NotFoundException):
        access.resolve_request(db, world["other"].id, req["id"], "approved", None, None)
    approved = access.resolve_request(db, org, req["id"], "approved", "We will send it this week", None)
    assert approved["status"] == "approved" and approved["resolvedAt"]
    with pytest.raises(HTTPException):
        access.resolve_request(db, org, req["id"], "approved", None, None)
    done = access.resolve_request(db, org, req["id"], "resolved", None, None)
    assert done["status"] == "resolved" and done["resolutionNote"] == "We will send it this week"
    with pytest.raises(HTTPException) as exc:
        access.resolve_request(db, org, req["id"], "rejected", "Too late now", None)
    assert exc.value.status_code == 409
    page = access.list_requests(db, org)
    assert page["total"] == 1 and page["open"] == 0 and page["items"][0]["employee"] == "Emp E1"
    assert access.list_requests(db, world["other"].id)["total"] == 0
    assert access.list_requests(db, org, status="open")["total"] == 0
    with pytest.raises(BadRequestException):
        access.list_requests(db, org, status="pending")


# ── notifications: admin bell + emails to the employee ───────────────────────

@pytest.fixture()
def mailbox(monkeypatch):
    """Captures every employee-update email by kind, recipient and arguments."""
    from app.services import email_service

    sent = []
    for name in ("send_payslip_request_received_email", "send_payslip_request_update_email",
                 "send_payslip_cancelled_email", "send_payslip_ready_email"):
        monkeypatch.setattr(email_service, name,
                            (lambda n: lambda email, *a, **k: sent.append((n, email, a, k)) or True)(name))
    return sent


def _org_admin(db, org, email="admin@pea.example"):
    from app.modules.auth.models import User, UserRole

    user = User(email=email, hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id,
                first_name="Org", last_name="Admin", is_active=True, is_verified=True)
    db.add(user)
    db.commit()
    return user


def test_new_request_rings_the_admin_bell_and_emails_the_employee(db, world, mailbox):
    from app.modules.billing.models import InAppNotification

    admin = _org_admin(db, world["org"])
    _l, raw = _link(db, world)
    out = access.public_raise_request(db, raw, "duplicate", world["slips"]["june"].id, "<b>lost it</b>")
    assert out["status"] == "open" and out["emailed"] is True
    bells = db.query(InAppNotification).filter(InAppNotification.user_id == admin.id).all()
    assert len(bells) == 1 and bells[0].kind == "payslip_request"
    assert bells[0].title == "Emp E1 asked for: Duplicate copy of a payslip"
    assert bells[0].link == "/payroll/payslips?tab=distribution&sub=requests" and "June 2026" in bells[0].body
    received = [m for m in mailbox if m[0] == "send_payslip_request_received_email"]
    assert len(received) == 1 and received[0][1] == "e@example.com"
    assert received[0][2][1] == "Duplicate copy of a payslip"
    assert received[0][3]["pay_period"] == "June 2026" and "access_url" not in received[0][3]  # already on the page: no new link
    # The bell is once per request: raising the same request again is a new request, a repeat bell is not.
    access._notify_admins_of_request(db, db.get(access.PayslipRequest, out["id"]), "Emp E1", "June 2026")
    db.commit()
    assert db.query(InAppNotification).filter(InAppNotification.user_id == admin.id).count() == 1


def test_request_answers_email_the_employee_with_the_note(db, world, mailbox):
    _l, raw = _link(db, world)
    req = access.public_raise_request(db, raw, "missing", None, "April payslip missing")
    org = world["org"].id
    approved = access.resolve_request(db, org, req["id"], "approved", "We will send it this week", None)
    assert approved["emailed"] is True and approved["recipient"] == "e@example.com"
    rejected_req = access.public_raise_request(db, raw, "annual_statement", None, None)
    access.resolve_request(db, org, rejected_req["id"], "rejected", "Not available yet", None)
    updates = [m for m in mailbox if m[0] == "send_payslip_request_update_email"]
    assert [(u[2][2], u[3]["note"]) for u in updates] == [("approved", "We will send it this week"),
                                                          ("rejected", "Not available yet")]
    # The same event key is sent once only.
    before = len(mailbox)
    for _ in range(2):
        access.email_employee_update(db, org, world["e1"].id, "payslip_request_update",
                                     f"payslip-request:{req['id']}:approved", "send_payslip_request_update_email",
                                     ("Missing payslip", "approved"), {"note": ""})
    assert len(mailbox) - before <= 1


def test_request_emails_follow_the_setting_and_need_an_email(db, world, mailbox):
    from app.modules.payroll import payslip_settings

    payslip_settings.update_settings(db, world["org"].id, {"emailRequestUpdates": False}, None)
    _l, raw = _link(db, world)
    out = access.public_raise_request(db, raw, "missing", None, None)
    assert out["emailed"] is False
    answered = access.resolve_request(db, world["org"].id, out["id"], "approved", None, None)
    assert answered["emailed"] is False and answered["emailNote"] == "turned_off"
    assert not [m for m in mailbox if m[0].startswith("send_payslip_request")]
    assert payslip_settings.get_settings(db, world["org"].id)["emailRequestUpdates"] is False

    payslip_settings.update_settings(db, world["org"].id, {"emailRequestUpdates": True}, None)
    world["e1"].email = None
    db.commit()
    other = access.public_raise_request(db, raw, "missing", None, None)
    answered = access.resolve_request(db, world["org"].id, other["id"], "resolved", None, None)
    assert other["status"] == "open" and answered["emailNote"] == "no_email" and answered["status"] == "resolved"


def test_email_switch_off_stops_every_payroll_email(db, world, mailbox):
    """Policy -> Integrations -> Email is the main switch: off stops automatic,
    request, link, copy and manual payslip emails; on sends again."""
    from app.modules.payroll import payslip_settings
    from app.modules.payroll.mail.service import is_notification_enabled
    from app.modules.payroll.policy import service as policy_service

    org, june = world["org"].id, world["slips"]["june"].id
    _l, raw = _link(db, world)
    assert policy_service.email_channel_enabled(db, org) is True        # no policy yet: shipped default ON
    policy = policy_service.get_active_policy(db, org)
    policy_service.set_integration_enabled(db, policy.id, "notifications", "email", False, org)

    assert policy_service.email_channel_enabled(db, org) is False
    assert not is_notification_enabled(db, org, "payslip_ready") and not is_notification_enabled(db, org, "run_approved")
    assert payslip_settings.get_settings(db, org)["emailChannelOn"] is False
    req = access.public_raise_request(db, raw, "duplicate", june, None)
    assert req["emailed"] is False
    answered = access.resolve_request(db, org, req["id"], "approved", None, None)
    assert answered["emailed"] is False and answered["emailNote"] == "email_off"
    for send in (lambda: service.send_payslip_email(db, org, june, None),
                 lambda: service.bulk_send_check(db, org, [june]),
                 lambda: access.send_new_link(db, org, world["e1"].id, None),
                 lambda: access.send_requested_copy(db, org, req["id"], None)):
        with pytest.raises(HTTPException) as exc:
            send()
        assert exc.value.status_code == 409 and "Email is turned off" in exc.value.detail
    assert mailbox == []
    assert access.list_requests(db, org)["items"][0]["status"] == "approved"   # the refused copy changed nothing

    policy_service.set_integration_enabled(db, policy.id, "notifications", "email", True, org)
    access.send_requested_copy(db, org, req["id"], None)
    assert [m[1] for m in mailbox if m[0] == "send_payslip_ready_email"] == ["e@example.com"]


def test_email_switch_reset_migration_turns_email_on_once():
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "c7e3a9f1d5b8_email_integration_switch_reset.py"
    spec = importlib.util.spec_from_file_location("email_integration_switch_reset", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "b2f8d4a6c1e9"

    engine = sa.create_engine("sqlite://")
    with engine.connect() as connection:
        connection.begin()
        module.op = Operations(MigrationContext.configure(connection))
        module.upgrade()                                   # no table yet: nothing to do
        connection.execute(sa.text("CREATE TABLE payroll_policy_integrations (id INTEGER PRIMARY KEY, policy_id INTEGER, "
                                   "category VARCHAR(30), provider_key VARCHAR(50), enabled BOOLEAN)"))
        connection.execute(sa.text("INSERT INTO payroll_policy_integrations (policy_id, category, provider_key, enabled) VALUES "
                                   "(1, 'notifications', 'email', 0), (2, 'notifications', 'email', 1), "
                                   "(1, 'notifications', 'sms', 0), (1, 'attendance', 'biometric', 0)"))
        module.upgrade()
        module.upgrade()
        rows = connection.execute(sa.text("SELECT policy_id, category, provider_key, enabled FROM payroll_policy_integrations "
                                          "ORDER BY id")).all()
        assert [tuple(r) for r in rows] == [(1, "notifications", "email", 1), (2, "notifications", "email", 1),
                                            (1, "notifications", "sms", 0), (1, "attendance", "biometric", 0)]
        module.downgrade()


def test_send_copy_emails_the_payslip_and_resolves_the_request(db, world, mailbox):
    from app.modules.payroll import payslip_revisions

    _l, raw = _link(db, world)
    org = world["org"].id
    dup = access.public_raise_request(db, raw, "duplicate", world["slips"]["june"].id, None)
    out = access.send_requested_copy(db, org, dup["id"], None)
    assert out["status"] == "resolved" and out["recipient"] == "e@example.com"
    assert out["resolutionNote"].startswith("A copy was emailed to you on")
    assert [m[1] for m in mailbox if m[0] == "send_payslip_ready_email"] == ["e@example.com"]
    with pytest.raises(HTTPException) as exc:
        access.send_requested_copy(db, org, dup["id"], None)
    assert exc.value.status_code == 409
    other = access.public_raise_request(db, raw, "missing", None, None)
    with pytest.raises(BadRequestException):
        access.send_requested_copy(db, org, other["id"], None)                    # only duplicate-copy requests
    with pytest.raises(NotFoundException):
        access.send_requested_copy(db, world["other"].id, dup["id"], None)
    again = access.public_raise_request(db, raw, "duplicate", world["slips"]["june"].id, None)
    payslip_revisions.cancel_payslip(db, org, world["slips"]["june"].id, "Issued with the wrong bank details", None)
    with pytest.raises(HTTPException) as exc:
        access.send_requested_copy(db, org, again["id"], None)                    # a cancelled payslip is never sent
    assert exc.value.status_code == 409


def test_cancelling_a_payslip_emails_the_employee_without_a_link(db, world, mailbox):
    from app.modules.payroll import payslip_revisions

    out = payslip_revisions.cancel_payslip(db, world["org"].id, world["slips"]["june"].id,
                                           "Issued with the wrong bank details", None)
    assert out["emailed"] is True and out["recipient"] == "e@example.com"
    cancelled = [m for m in mailbox if m[0] == "send_payslip_cancelled_email"]
    assert len(cancelled) == 1 and cancelled[0][1] == "e@example.com"
    assert cancelled[0][2] == ("Emp E1", "PS-JUN-E1", "June 2026", "Issued with the wrong bank details")
    assert "access_url" not in cancelled[0][3]


def test_employee_update_emails_escape_typed_text(monkeypatch):
    from app.services import email_service

    seen = {}
    monkeypatch.setattr(email_service, "_payroll_send", lambda email, tpl, ctx, **k: seen.update(ctx) or True)
    email_service.send_payslip_request_update_email("e@example.com", "<i>Emp</i>", "Missing payslip", "rejected",
                                                    note="<script>x</script>")
    assert "<script>" not in seen["details_panel"] and "&lt;script&gt;" in seen["details_panel"]
    assert seen["employee_name"] == "&lt;i&gt;Emp&lt;/i&gt;" and seen["status_label"] == "Rejected"


# ── admin links + acknowledgements ───────────────────────────────────────────

def test_admin_links_list_revoke_and_send(db, world, monkeypatch):
    from app.services import email_service

    sent = []
    monkeypatch.setattr(email_service, "send_payslip_access_link_email",
                        lambda email, name, url, expires, **k: sent.append((email, url)) or True)
    org = world["org"].id
    out = access.send_new_link(db, org, world["e1"].id, None)
    assert "url" not in out and "token" not in str(out).lower()            # the admin never sees the link
    assert sent and sent[0][0] == "e@example.com" and "/payslips/view/" in sent[0][1]
    raw = sent[0][1].rsplit("/", 1)[1]
    assert access.public_overview(db, raw)["employee"] == "Emp E1"

    with pytest.raises(HTTPException):                                      # E2 has no email now
        world["e2"].email = None
        db.commit()
        access.send_new_link(db, org, world["e2"].id, None)
    with pytest.raises(NotFoundException):
        access.send_new_link(db, world["other"].id, world["e1"].id, None)

    _link(db, world)
    assert access.list_links(db, org)["total"] == 2
    assert access.revoke_employee_links(db, org, world["e1"].id, None)["revoked"] == 2
    assert access.list_links(db, org, status="revoked")["total"] == 2
    assert access.list_links(db, org, status="active")["total"] == 0
    assert access.list_links(db, world["other"].id)["total"] == 0
    with pytest.raises(HTTPException):
        access.public_overview(db, raw)


def test_send_new_link_needs_a_published_payslip(db, world, monkeypatch):
    from app.services import email_service

    monkeypatch.setattr(email_service, "send_payslip_access_link_email", lambda *a, **k: True)
    org = world["org"]
    newcomer = _emp(db, org, "E9", email="new@example.com")
    db.commit()
    with pytest.raises(HTTPException) as exc:
        access.send_new_link(db, org.id, newcomer.id, None)
    assert exc.value.status_code == 409


def test_acknowledgements_and_dashboard_counts(db, world):
    _l, raw = _link(db, world)
    _l2, raw2 = _link(db, world, "e2")
    access.public_payslip_pdf(db, raw, world["slips"]["june"].id, "viewed")
    access.public_acknowledge(db, raw, world["slips"]["june"].id)
    org = world["org"].id
    page = access.list_acknowledgements(db, org)
    states = {row["payslipId"]: row["state"] for row in page["items"]}
    assert states == {world["slips"]["june"].id: "acknowledged", world["slips"]["e2_june"].id: "not_viewed"}
    assert access.list_acknowledgements(db, org, state="not_viewed")["total"] == 1
    access.public_payslip_pdf(db, raw2, world["slips"]["e2_june"].id, "downloaded")
    viewed_only = access.list_acknowledgements(db, org, state="viewed")["items"]
    assert [r["payslipId"] for r in viewed_only] == [world["slips"]["e2_june"].id] and viewed_only[0]["lastDownloadAt"]
    with pytest.raises(BadRequestException):
        access.list_acknowledgements(db, org, state="paid")
    assert access.list_acknowledgements(db, world["other"].id)["total"] == 0
    summary = service.payslip_summary(db, org)
    assert summary["viewed"] == 2 and summary["acknowledged"] == 1


# ── emails carry a personal link ─────────────────────────────────────────────

def test_payslip_email_carries_a_fresh_personal_link(db, world, monkeypatch):
    from app.services import email_service

    captured = []
    monkeypatch.setattr(email_service, "send_payslip_ready_email",
                        lambda email, name, period, **k: captured.append(k) or True)
    service.send_payslip_email(db, world["org"].id, world["slips"]["june"].id, None)
    url = captured[0]["access_url"]
    raw = url.rsplit("/", 1)[1]
    link = db.query(PayslipAccessLink).one()
    assert link.token_hash == access.token_hash(raw) and link.source == "email"
    assert captured[0]["access_expires"]
    assert access.public_overview(db, raw)["employee"] == "Emp E1"


def test_automatic_email_mints_one_link_per_payslip(db, world, monkeypatch):
    from app.modules.payroll.mail import service as mail_service
    from app.services import email_service

    captured = []
    monkeypatch.setattr(mail_service, "is_notification_enabled", lambda *a, **k: True)
    monkeypatch.setattr(email_service, "send_payslip_ready_email",
                        lambda email, name, period, **k: captured.append(k) or True)
    june = db.get(PayrollRun, world["slips"]["june"].payroll_run_id)
    service._notify_payslips_ready(db, june, world["org"].id)
    service._notify_payslips_ready(db, june, world["org"].id)              # repeat pass: no new links
    assert len(captured) == 2 and all(k.get("access_url") for k in captured)
    assert db.query(PayslipAccessLink).count() == 2                         # E1 + E2, once each


# ── migration ────────────────────────────────────────────────────────────────

def test_migration_creates_and_drops_the_tables_idempotently():
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "7d2b9e4c1a60_payslip_employee_access.py"
    spec = importlib.util.spec_from_file_location("payslip_employee_access_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "3c8e1a5f7b20"

    engine = sa.create_engine("sqlite://")
    with engine.connect() as connection:
        connection.begin()
        for table in ("organizations", "payroll_employees", "payslip_items", "users"):
            connection.execute(sa.text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
        module.op = Operations(MigrationContext.configure(connection))
        module.upgrade()
        module.upgrade()
        names = set(sa.inspect(connection).get_table_names())
        assert {"payslip_access_links", "payslip_access_events", "payslip_requests"} <= names
        cols = {c["name"] for c in sa.inspect(connection).get_columns("payslip_access_links")}
        assert {"token_hash", "expires_at", "revoked_at", "last_used_at", "source"} <= cols and "token" not in cols
        module.downgrade()
        module.downgrade()
        assert not ({"payslip_access_links", "payslip_access_events", "payslip_requests"}
                    & set(sa.inspect(connection).get_table_names()))


def test_real_pdf_is_generated_inside_the_employee_scope(db):
    """No stub: the PDF renderer runs inside the link's one-employee tenant
    scope and still finds everything it needs."""
    org = _org(db, "PEAPDF")
    emp = _emp(db, org, "P1")
    run = _run(db, org, "PDF", "Paid", date(2026, 6, 30))
    item = _slip(db, org, run, emp)
    db.commit()
    _link_row, raw = access.issue_link(db, org.id, emp.id, "email")
    db.commit()
    pdf, name = access.public_payslip_pdf(db, raw, item.id, "viewed")
    assert pdf[:5] == b"%PDF-" and len(pdf) > 1000 and name == "PS-PDF-P1.pdf"


# ── Option A (2026-12-31): a refused payslip ─────────────────────────────────────────────────────────────────────────
def test_employee_link_to_a_refused_payslip_gets_a_plain_message(db):
    """The employee never sees the admin's steps or any figure: just that the payslip isn't available yet."""
    org = _org(db, "PEAREF")
    emp = _emp(db, org, "R1")
    run = _run(db, org, "REF", "Paid", date(2026, 11, 30))
    item = _slip(db, org, run, emp)
    item.basic_salary = D("0")                   # gross 80,000 but no Basic / HRA / Special Allowance stored
    db.commit()
    _link_row, raw = access.issue_link(db, org.id, emp.id, "email")
    db.commit()
    with pytest.raises(BadRequestException) as exc:
        access.public_payslip_pdf(db, raw, item.id, "viewed")
    assert exc.value.message == ("Your payslip for November 2026 isn't available to download yet. "
                                 "Please contact your payroll team.")
    assert db.query(PayslipAccessEvent).filter(PayslipAccessEvent.action == "viewed").count() == 0


def test_email_of_a_refused_payslip_goes_without_the_attachment_and_logs_why(db, world, monkeypatch, caplog):
    import logging

    from app.services import email_service

    def refuse(db_, pid, org_id=None):
        raise service.PayslipTotalsMismatch("Basic, HRA and Special Allowance are not set for Emp E1.", "not set")

    monkeypatch.setattr(service, "generate_payslip_pdf_bytes", refuse)
    captured = []
    monkeypatch.setattr(email_service, "send_payslip_ready_email",
                        lambda email, name, period, **k: captured.append(k) or True)
    with caplog.at_level(logging.WARNING):
        service.send_payslip_email(db, world["org"].id, world["slips"]["june"].id, None)
    assert captured and captured[0]["pdf_bytes"] is None and captured[0]["pdf_filename"] is None
    assert any("PS-JUN-E1 not attached: its lines do not add up to its totals" in r.getMessage() for r in caplog.records)
    assert not any("80,000" in r.getMessage() or "80000" in r.getMessage() for r in caplog.records)   # no amounts in logs
