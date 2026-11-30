"""
tests/test_payslips_distribution.py
-----------------------------------
Payslips module, phase 4: distribution & email history.

  * only PUBLISHED payslips (run Paid / Closed) of an employee with an email
    can be sent; anything else is refused before any email is queued;
  * every attempt is a PayslipDistribution with its own idempotency key, and
    its status comes from the central email log (communication_events);
  * a manual send never collides with the automatic one; the automatic send
    on Paid is recorded with its existing key;
  * only a failed delivery can be retried, and only once (retry the newest);
  * history is filterable and organisation-scoped; the dashboard counts
    payslips emailed / failed;
  * migration 3c8e1a5f7b20 is additive and idempotent both ways.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.communications.models import CommunicationEvent
from app.modules.organizations.models import Organization
from app.modules.payroll import service
from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipDistribution, PayslipItem

D = Decimal


def _org(db, code):
    org = Organization(organization_name=f"Org {code}", organization_code=code, country="IN")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _world(db, code, run_status="Paid", email="emp@example.com"):
    org = _org(db, code)
    emp = PayrollEmployee(organization_id=org.id, employee_code="E1", name="Asha Rao", country_code="IN",
                          ctc=D("960000"), email=email)
    db.add(emp)
    db.flush()
    run = PayrollRun(organization_id=org.id, run_code=f"R-{code}", period_label="June 2026", pay_date=date(2026, 6, 30),
                     period_start=date(2026, 6, 1), period_end=date(2026, 6, 30), status=run_status)
    db.add(run)
    db.flush()
    item = PayslipItem(organization_id=org.id, payroll_run_id=run.id, employee_id=emp.id, employee_name=emp.name,
                       payslip_number=f"PS-{code}-1", country_code="IN", basic_salary=D("50000"), gross_pay=D("80000"),
                       total_deductions=D("7000"), net_pay=D("73000"), status="Pending")
    db.add(item)
    db.commit()
    return org, emp, run, item


@pytest.fixture()
def mail(monkeypatch):
    """Capture sends instead of talking to SMTP; `mail.ok = False` makes the
    provider report a failure."""
    from app.services import email_service

    class Box:
        ok = True
        sent = []

    box = Box()
    box.sent = []
    box.links = []

    def fake_send(email, name, period, organization_id=None, db=None, pdf_bytes=None, pdf_filename=None, **link):
        box.sent.append({"email": email, "name": name, "period": period, "pdf": pdf_bytes, "file": pdf_filename})
        box.links.append(link)
        return box.ok

    monkeypatch.setattr(email_service, "send_payslip_ready_email", fake_send)
    monkeypatch.setattr(service, "generate_payslip_pdf_bytes", lambda db, pid, org_id=None: b"%PDF-1.4 test")
    return box


def _outcome(db, dist_id):
    dist = db.get(PayslipDistribution, dist_id)
    return db.query(CommunicationEvent.outcome).filter(CommunicationEvent.idempotency_key == dist.idempotency_key).scalar()


# ── sending ──────────────────────────────────────────────────────────────────

def test_send_published_payslip_records_attempt_and_attaches_pdf(db, mail):
    org, _emp, _run, item = _world(db, "PD1")
    out = service.send_payslip_email(db, org.id, item.id, None)
    assert out["recipient"] == "emp@example.com" and out["trigger"] == "manual"
    assert mail.sent == [{"email": "emp@example.com", "name": "Asha Rao", "period": "June 2026",
                          "pdf": b"%PDF-1.4 test", "file": "PS-PD1-1.pdf"}]
    assert _outcome(db, out["distributionId"]) == "sent"


@pytest.mark.parametrize("run_status", ["Draft", "Review", "Approved", "Authorized"])
def test_unpublished_payslip_is_never_sent(db, mail, run_status):
    org, _emp, _run, item = _world(db, f"PU{run_status[:3]}", run_status=run_status)
    with pytest.raises(HTTPException) as exc:
        service.send_payslip_email(db, org.id, item.id, None)
    assert exc.value.status_code == 409
    assert mail.sent == [] and db.query(PayslipDistribution).count() == 0


def test_closed_run_counts_as_published(db, mail):
    org, _emp, _run, item = _world(db, "PDC", run_status="Closed")
    service.send_payslip_email(db, org.id, item.id, None)
    assert len(mail.sent) == 1


def test_no_email_failed_payslip_and_other_org_are_refused(db, mail):
    org, _emp, _run, item = _world(db, "PN1", email=None)
    with pytest.raises(HTTPException) as exc:
        service.send_payslip_email(db, org.id, item.id, None)
    assert exc.value.status_code == 409

    org2, _e2, _r2, item2 = _world(db, "PN2")
    item2.status = "Failed"
    db.commit()
    with pytest.raises(HTTPException):
        service.send_payslip_email(db, org2.id, item2.id, None)

    with pytest.raises(NotFoundException):
        service.send_payslip_email(db, org.id, item2.id, None)       # someone else's payslip
    assert mail.sent == []


def test_resend_is_a_new_attempt_not_a_duplicate(db, mail):
    org, _emp, _run, item = _world(db, "PR1")
    a = service.send_payslip_email(db, org.id, item.id, None)
    b = service.send_payslip_email(db, org.id, item.id, None)
    assert a["distributionId"] != b["distributionId"]
    assert len(mail.sent) == 2
    assert _outcome(db, a["distributionId"]) == _outcome(db, b["distributionId"]) == "sent"


def test_automatic_send_is_recorded_with_its_existing_key(db, mail, monkeypatch):
    from app.modules.communications.service import idempotency_key
    from app.modules.payroll.mail import service as mail_service

    monkeypatch.setattr(mail_service, "is_notification_enabled", lambda *a, **k: True)
    org, _emp, run, item = _world(db, "PA1")
    service._notify_payslips_ready(db, run, org.id)
    service._notify_payslips_ready(db, run, org.id)                  # second pass: deduplicated
    rows = db.query(PayslipDistribution).filter(PayslipDistribution.payslip_id == item.id).all()
    assert len(rows) == 1 and rows[0].trigger == "auto"
    assert rows[0].idempotency_key == idempotency_key(org.id, "payroll.payslip_ready", "emp@example.com", None,
                                                      f"payslip:{item.id}")
    assert len(mail.sent) == 1
    # A manual send afterwards is still allowed (fresh key).
    service.send_payslip_email(db, org.id, item.id, None)
    assert len(mail.sent) == 2


# ── retry ────────────────────────────────────────────────────────────────────

def test_only_failed_delivery_can_be_retried_once(db, mail):
    org, _emp, _run, item = _world(db, "PT1")
    mail.ok = False
    failed = service.send_payslip_email(db, org.id, item.id, None)
    assert _outcome(db, failed["distributionId"]) == "failed"

    mail.ok = True
    retried = service.retry_payslip_distribution(db, org.id, failed["distributionId"], None)
    assert retried["trigger"] == "retry"
    row = db.get(PayslipDistribution, retried["distributionId"])
    assert row.retry_of_id == failed["distributionId"]
    assert _outcome(db, retried["distributionId"]) == "sent"

    with pytest.raises(HTTPException) as exc:                         # already retried
        service.retry_payslip_distribution(db, org.id, failed["distributionId"], None)
    assert exc.value.status_code == 409
    with pytest.raises(HTTPException) as exc:                         # it was sent
        service.retry_payslip_distribution(db, org.id, retried["distributionId"], None)
    assert exc.value.status_code == 409

    other = _org(db, "PT2")
    with pytest.raises(NotFoundException):
        service.retry_payslip_distribution(db, other.id, failed["distributionId"], None)


# ── bulk check ───────────────────────────────────────────────────────────────

def test_bulk_check_splits_sendable_and_skipped(db, mail):
    org, emp, _run, item = _world(db, "PB1")
    draft = PayrollRun(organization_id=org.id, run_code="R-PB1-D", period_label="July 2026", pay_date=date(2026, 7, 31),
                       period_start=date(2026, 7, 1), period_end=date(2026, 7, 31), status="Draft")
    db.add(draft)
    db.flush()
    unpublished = PayslipItem(organization_id=org.id, payroll_run_id=draft.id, employee_id=emp.id,
                              employee_name=emp.name, country_code="IN", gross_pay=D("1"), net_pay=D("1"),
                              status="Pending")
    db.add(unpublished)
    db.commit()
    out = service.bulk_send_check(db, org.id, [item.id, unpublished.id, item.id, 999999])
    assert out["sendable"] == [item.id]
    assert {s["payslipId"] for s in out["skipped"]} == {unpublished.id, 999999}
    with pytest.raises(BadRequestException):
        service.bulk_send_check(db, org.id, [])
    with pytest.raises(BadRequestException):
        service.bulk_send_check(db, org.id, list(range(1, service.PAYSLIP_BULK_SEND_MAX + 2)))
    assert mail.sent == []                                            # checking never sends


# ── history + dashboard ──────────────────────────────────────────────────────

def test_history_filters_and_is_org_scoped(db, mail):
    org, _emp, _run, item = _world(db, "PH1")
    mail.ok = False
    service.send_payslip_email(db, org.id, item.id, None)
    mail.ok = True
    service.send_payslip_email(db, org.id, item.id, None)

    page = service.list_payslip_distributions(db, org.id)
    assert page["total"] == 2
    newest, oldest = page["items"]
    assert newest["status"] == "sent" and newest["sentAt"] and not newest["canRetry"]
    assert oldest["status"] == "failed" and oldest["canRetry"] and oldest["failureReason"]
    assert newest["employee"] == "Asha Rao" and newest["period"] == "June 2026"

    assert service.list_payslip_distributions(db, org.id, status="failed")["total"] == 1
    assert service.list_payslip_distributions(db, org.id, search="asha")["total"] == 2
    assert service.list_payslip_distributions(db, org.id, trigger="retry")["total"] == 0
    with pytest.raises(BadRequestException):
        service.list_payslip_distributions(db, org.id, status="delivered")
    with pytest.raises(BadRequestException):
        service.list_payslip_distributions(db, org.id, trigger="cron")

    other = _org(db, "PH2")
    assert service.list_payslip_distributions(db, other.id)["total"] == 0


def test_summary_counts_emailed_and_failed_payslips(db, mail):
    org, _emp, run, item = _world(db, "PS1")
    emp = PayrollEmployee(organization_id=org.id, employee_code="E2", name="Ravi K", country_code="IN",
                          ctc=D("600000"), email="ravi@example.com")
    db.add(emp)
    db.flush()
    second = PayslipItem(organization_id=org.id, payroll_run_id=run.id, employee_id=emp.id, employee_name=emp.name,
                         country_code="IN", gross_pay=D("1"), net_pay=D("1"), status="Pending")
    db.add(second)
    db.commit()
    assert service.payslip_summary(db, org.id)["distributed"] == 0
    service.send_payslip_email(db, org.id, item.id, None)
    mail.ok = False
    service.send_payslip_email(db, org.id, second.id, None)
    summary = service.payslip_summary(db, org.id)
    assert summary["distributed"] == 1 and summary["deliveryFailed"] == 1
    assert summary["viewed"] == 0 and summary["acknowledged"] == 0    # employee links: phase 5


# ── migration ────────────────────────────────────────────────────────────────

def test_migration_creates_and_drops_the_table_idempotently():
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "3c8e1a5f7b20_payslip_distributions.py"
    spec = importlib.util.spec_from_file_location("payslip_distributions_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "f6a9c4a63f0d"

    engine = sa.create_engine("sqlite://")
    with engine.connect() as connection:
        connection.begin()
        for table in ("organizations", "payslip_items", "users"):
            connection.execute(sa.text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
        module.op = Operations(MigrationContext.configure(connection))
        module.upgrade()
        module.upgrade()
        cols = {c["name"] for c in sa.inspect(connection).get_columns("payslip_distributions")}
        assert {"organization_id", "payslip_id", "channel", "recipient_email", "idempotency_key", "trigger",
                "retry_of_id", "actor_id", "created_at"} <= cols
        module.downgrade()
        module.downgrade()
        assert "payslip_distributions" not in sa.inspect(connection).get_table_names()
