"""
tests/test_payslips_settings_audit.py
-------------------------------------
Payslips module, phase 8: payslip settings, the audit log and the security
overview.

  * defaults equal the previous behaviour; updates are validated, recorded in
    the audit log and organisation-scoped;
  * every setting is actually enforced: link expiry, link in emails,
    acknowledgements, requests and the open-request limit;
  * the audit log merges administrator actions, run approvals and employee
    link activity, newest first, filterable and organisation-scoped;
  * an audit write never blocks the action it records;
  * the security overview is read from the live route registry;
  * migration c7e2a9d4f1b6 is additive and idempotent both ways.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.core.exceptions import BadRequestException
from app.modules.organizations.models import Organization
from app.modules.payroll import payslip_access as access, payslip_settings as ps, service
from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipAuditEvent, PayslipItem

D = Decimal


def _org(db, code):
    org = Organization(organization_name=f"Org {code}", organization_code=code, country="IN")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


@pytest.fixture()
def world(db, monkeypatch):
    monkeypatch.setattr(service, "generate_payslip_pdf_bytes", lambda *a, **k: b"%PDF")
    org = _org(db, "PSA1")
    emp = PayrollEmployee(organization_id=org.id, employee_code="E1", name="Emp E1", country_code="IN",
                          ctc=D("600000"), email="e1@example.com")
    db.add(emp)
    db.flush()
    run = PayrollRun(organization_id=org.id, run_code="JUN", period_label="June 2026", pay_date=date(2026, 6, 30),
                     period_start=date(2026, 6, 1), period_end=date(2026, 6, 30), status="Paid")
    db.add(run)
    db.flush()
    item = PayslipItem(organization_id=org.id, payroll_run_id=run.id, employee_id=emp.id, employee_name=emp.name,
                       payslip_number="PS-JUN-E1", country_code="IN", gross_pay=D("70000"),
                       total_deductions=D("5000"), net_pay=D("65000"), status="Pending")
    db.add(item)
    db.commit()
    return {"org": org, "emp": emp, "run": run, "item": item, "other": _org(db, "PSA2")}


# ── settings ────────────────────────────────────────────────────────────────

def test_defaults_match_previous_behaviour(db, world):
    out = ps.get_settings(db, world["org"].id)
    assert out["isDefault"] and out["linkExpiryDays"] == 30 and out["emailIncludeLink"]
    assert out["acknowledgementEnabled"] and out["requestsEnabled"] and out["maxOpenRequests"] == 10
    assert out["autoEmailOnPublish"] is True


def test_update_is_validated_audited_and_scoped(db, world):
    org = world["org"].id
    for bad in ({"linkExpiryDays": 0}, {"linkExpiryDays": 91}, {"linkExpiryDays": "7"}, {"emailIncludeLink": "no"},
                {"maxOpenRequests": 51}, {"autoEmailOnPublish": False}, {"somethingElse": 1}):
        with pytest.raises(BadRequestException):
            ps.update_settings(db, org, bad, None)
    out = ps.update_settings(db, org, {"linkExpiryDays": 7, "requestsEnabled": False}, None)
    assert out["linkExpiryDays"] == 7 and out["requestsEnabled"] is False and not out["isDefault"]
    assert ps.get_settings(db, world["other"].id)["linkExpiryDays"] == 30            # other organisation untouched
    events = db.query(PayslipAuditEvent).filter(PayslipAuditEvent.action == "settings_changed").all()
    assert len(events) == 1 and events[0].detail["changes"]["link_expiry_days"] == {"from": 30, "to": 7}
    ps.update_settings(db, org, {"linkExpiryDays": 7}, None)                           # no change -> no audit row
    assert db.query(PayslipAuditEvent).filter(PayslipAuditEvent.action == "settings_changed").count() == 1


def test_settings_are_enforced(db, world, monkeypatch):
    from app.services import email_service

    org, item = world["org"].id, world["item"]
    ps.update_settings(db, org, {"linkExpiryDays": 3, "acknowledgementEnabled": False, "requestsEnabled": False}, None)
    link, raw = access.issue_link(db, org, world["emp"].id, "manual")
    db.commit()
    expires = link.expires_at if link.expires_at.tzinfo else link.expires_at.replace(tzinfo=timezone.utc)
    assert timedelta(days=2, hours=23) < expires - datetime.now(timezone.utc) <= timedelta(days=3)
    overview = access.public_overview(db, raw)
    assert overview["acknowledgementEnabled"] is False and overview["requestsEnabled"] is False
    with pytest.raises(HTTPException) as exc:
        access.public_acknowledge(db, raw, item.id)
    assert exc.value.status_code == 403
    with pytest.raises(HTTPException) as exc:
        access.public_raise_request(db, raw, "missing", None, None)
    assert exc.value.status_code == 403

    ps.update_settings(db, org, {"requestsEnabled": True, "maxOpenRequests": 1}, None)
    access.public_raise_request(db, raw, "missing", None, None)
    with pytest.raises(HTTPException) as exc:
        access.public_raise_request(db, raw, "missing", None, None)
    assert exc.value.status_code == 429

    captured = []
    monkeypatch.setattr(email_service, "send_payslip_ready_email", lambda email, name, period, **k: captured.append(k) or True)
    ps.update_settings(db, org, {"emailIncludeLink": False}, None)
    service.send_payslip_email(db, org, item.id, None)
    assert "access_url" not in captured[0]


# ── audit ───────────────────────────────────────────────────────────────────

def test_audit_merges_admin_approval_and_employee_activity(db, world):
    org, item = world["org"].id, world["item"]
    ps.record(db, org, "downloaded", None, payslip_ids=[item.id])
    from app.modules.payroll.models import PayrollRunStatusEvent
    db.add(PayrollRunStatusEvent(organization_id=org, payroll_run_id=world["run"].id, from_status="Authorized",
                                 to_status="Paid", action="advance"))
    db.commit()
    _l, raw = access.issue_link(db, org, world["emp"].id, "manual")
    db.commit()
    access.public_payslip_pdf(db, raw, item.id, "viewed")

    page = ps.list_audit(db, org)
    sources = [r["source"] for r in page["items"]]
    assert set(sources) == {"admin", "approval", "employee"}
    assert [r["at"] for r in page["items"]] == sorted((r["at"] for r in page["items"]), reverse=True)
    admin = [r for r in page["items"] if r["source"] == "admin"][0]
    assert admin["action"] == "downloaded" and admin["payslipNumber"] == "PS-JUN-E1"
    assert {r["source"] for r in ps.list_audit(db, org, source="employee")["items"]} == {"employee"}
    assert ps.list_audit(db, org, source="approval")["items"][0]["label"] == "Run Authorized → Paid"
    assert all(r["payslipId"] == item.id for r in ps.list_audit(db, org, payslip_id=item.id)["items"])
    assert ps.list_audit(db, world["other"].id)["items"] == []
    with pytest.raises(BadRequestException):
        ps.list_audit(db, org, source="everything")


def test_audit_write_never_blocks(db, world, monkeypatch):
    with pytest.raises(ValueError):
        ps.record(db, world["org"].id, "not-an-action", None)
    monkeypatch.setattr(ps, "PayslipAuditEvent", lambda **k: (_ for _ in ()).throw(RuntimeError("db down")))
    ps.record(db, world["org"].id, "viewed", None, payslip_ids=[world["item"].id])        # logged, not raised


def test_security_overview_reads_the_registry(db, world):
    out = ps.security_overview(db, world["org"].id)
    paths = {(r["method"], r["path"]) for r in out["routes"]}
    assert ("POST", "/payslips/{payslip_id}/cancel") in paths and ("GET", "/public/payslips/{token}") in paths
    cancel = next(r for r in out["routes"] if r["path"] == "/payslips/{payslip_id}/cancel")
    assert cancel["principals"] == ["org_admin", "payroll_admin"]
    public = next(r for r in out["routes"] if r["path"] == "/public/payslips/{token}")
    assert public["dataClass"] == "public" and public["principals"] == []
    assert any(p["label"] == "Employee links" and "30 days" in p["value"] for p in out["policies"])


# ── migration ───────────────────────────────────────────────────────────────

def test_migration_creates_and_drops_the_tables_idempotently():
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "c7e2a9d4f1b6_payslip_settings_and_audit.py"
    spec = importlib.util.spec_from_file_location("payslip_settings_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "9a4f6c2d8b31"

    engine = sa.create_engine("sqlite://")
    with engine.connect() as connection:
        connection.begin()
        for table in ("organizations", "payslip_items", "payroll_runs", "users"):
            connection.execute(sa.text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
        module.op = Operations(MigrationContext.configure(connection))
        module.upgrade()
        module.upgrade()
        names = set(sa.inspect(connection).get_table_names())
        assert {"payslip_settings", "payslip_audit_events"} <= names
        cols = {c["name"] for c in sa.inspect(connection).get_columns("payslip_settings")}
        assert {"link_expiry_days", "email_include_link", "acknowledgement_enabled", "requests_enabled",
                "max_open_requests"} <= cols
        module.downgrade()
        module.downgrade()
        assert not ({"payslip_settings", "payslip_audit_events"} & set(sa.inspect(connection).get_table_names()))
