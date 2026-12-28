"""
tests/privacy/test_payslips_module_http.py
------------------------------------------
Payslips module (phase 2) over HTTP with real JWTs: the paged list and the
summary are read by the owning organisation's operators only; another
tenant sees none of its payslips; the employee persona and the super admin
are refused; bad filters are a 400, not a 500.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal


def _h(world, who):
    return {"Authorization": f"Bearer {world.token(who)}"}


def _payslip(world, status="Review"):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    db, org, emp = world.db, world.orgs["A"], world.employees["A1"]
    run = PayrollRun(organization_id=org.id, run_code="PSM-HTTP-1", period_label="June 2026",
                     pay_date=date(2026, 6, 30), period_start=date(2026, 6, 1), period_end=date(2026, 6, 30),
                     status=status)
    db.add(run)
    db.flush()
    item = PayslipItem(organization_id=org.id, payroll_run_id=run.id, employee_id=emp.id, employee_name=emp.name,
                       country_code="IN", basic_salary=Decimal("50000"), hra=Decimal("20000"),
                       special_allowance=Decimal("10000"), gross_pay=Decimal("80000"), tds=Decimal("5000"),
                       total_deductions=Decimal("7000"), net_pay=Decimal("73000"), status="Pending")
    db.add(item)
    db.commit()
    return item.id, run.id


def test_owner_reads_page_and_summary(client, world):
    pid, run_id = _payslip(world)
    ta = _h(world, "TA")
    r = client.get("/api/payroll/payslips/page?page=1&pageSize=10&status=Under%20Review", headers=ta)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 1 and body["items"][0]["id"] == pid
    assert body["items"][0]["runId"] == run_id and body["items"][0]["lifecycleStatus"] == "Under Review"
    r = client.get("/api/payroll/payslips/summary", headers=ta)
    assert r.status_code == 200, r.text
    assert r.json()["byStatus"]["Under Review"] == 1 and r.json()["distributed"] == 0
    # The existing list keeps working and now carries the run too.
    r = client.get("/api/payroll/payslips", headers=ta)
    assert r.status_code == 200 and r.json()[0]["runId"] == run_id


def test_other_tenant_sees_nothing_and_others_are_refused(client, world):
    _payslip(world)
    tb = _h(world, "TB")
    assert client.get("/api/payroll/payslips/page", headers=tb).json()["total"] == 0
    assert client.get("/api/payroll/payslips/summary", headers=tb).json()["total"] == 0
    for who in ("EA", "SA"):
        h = _h(world, who)
        assert client.get("/api/payroll/payslips/page", headers=h).status_code in (401, 403), who
        assert client.get("/api/payroll/payslips/summary", headers=h).status_code in (401, 403), who


def test_bad_filters_are_400(client, world):
    ta = _h(world, "TA")
    assert client.get("/api/payroll/payslips/page?status=Distributed", headers=ta).status_code == 400
    assert client.get("/api/payroll/payslips/page?sort=whatever", headers=ta).status_code == 400
    assert client.get("/api/payroll/payslips/summary?month=2026-13", headers=ta).status_code == 400
    assert client.get("/api/payroll/payslips/page?pageSize=500", headers=ta).status_code == 422


def test_return_history_and_comparison_over_http(client, world):
    pid, run_id = _payslip(world, status="Review")
    ta = _h(world, "TA")
    r = client.put(f"/api/payroll/runs/{run_id}/return", headers=ta, json={"reason": "short"})
    assert r.status_code == 400
    r = client.put(f"/api/payroll/runs/{run_id}/return", headers=ta, json={"reason": "Bonus for March is missing"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "Draft"
    r = client.get(f"/api/payroll/runs/{run_id}/status-history", headers=ta)
    assert r.status_code == 200 and r.json()[-1]["action"] == "return"
    assert r.json()[-1]["reason"] == "Bonus for March is missing"
    r = client.get(f"/api/payroll/payslips/{pid}/comparison", headers=ta)
    assert r.status_code == 200 and r.json()["previous"] is None

    tb = _h(world, "TB")
    assert client.put(f"/api/payroll/runs/{run_id}/return", headers=tb,
                      json={"reason": "Not my organisation at all"}).status_code == 404
    assert client.get(f"/api/payroll/runs/{run_id}/status-history", headers=tb).status_code == 404
    assert client.get(f"/api/payroll/payslips/{pid}/comparison", headers=tb).status_code == 404
    for who in ("EA", "SA"):
        h = _h(world, who)
        assert client.put(f"/api/payroll/runs/{run_id}/return", headers=h,
                          json={"reason": "Somebody else trying"}).status_code in (401, 403), who

# ── phase 4: distribution & email history ────────────────────────────────────

def _mail(monkeypatch):
    from app.modules.payroll import service
    from app.services import email_service

    sent = []
    monkeypatch.setattr(email_service, "send_payslip_ready_email",
                        lambda email, *a, **k: sent.append(email) or True)
    monkeypatch.setattr(service, "generate_payslip_pdf_bytes", lambda *a, **k: b"%PDF")
    return sent


def _with_email(world):
    emp = world.employees["A1"]
    emp.email = "a1@example.com"
    world.db.commit()


def test_send_history_and_retry_over_http(client, world, monkeypatch):
    sent = _mail(monkeypatch)
    _with_email(world)
    pid, _run = _payslip(world, status="Paid")
    ta = _h(world, "TA")
    r = client.post(f"/api/payroll/payslips/{pid}/send", headers=ta)
    assert r.status_code == 202, r.text
    assert sent == ["a1@example.com"]
    r = client.get("/api/payroll/payslip-distributions", headers=ta)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 1 and body["items"][0]["status"] == "sent" and body["items"][0]["payslipId"] == pid
    dist_id = body["items"][0]["id"]
    assert client.post(f"/api/payroll/payslip-distributions/{dist_id}/retry", headers=ta).status_code == 409
    assert client.get("/api/payroll/payslip-distributions?status=bogus", headers=ta).status_code == 400

    tb = _h(world, "TB")
    assert client.post(f"/api/payroll/payslips/{pid}/send", headers=tb).status_code == 404
    assert client.get("/api/payroll/payslip-distributions", headers=tb).json()["total"] == 0
    assert client.post(f"/api/payroll/payslip-distributions/{dist_id}/retry", headers=tb).status_code == 404
    for who in ("EA", "SA"):
        h = _h(world, who)
        assert client.post(f"/api/payroll/payslips/{pid}/send", headers=h).status_code in (401, 403), who
        assert client.get("/api/payroll/payslip-distributions", headers=h).status_code in (401, 403), who
        assert client.post("/api/payroll/payslips/send", headers=h, json={"payslipIds": [pid]}).status_code in (401, 403), who
    assert sent == ["a1@example.com"]


def test_unpublished_payslip_cannot_be_sent_over_http(client, world, monkeypatch):
    sent = _mail(monkeypatch)
    _with_email(world)
    pid, _run = _payslip(world, status="Approved")
    r = client.post(f"/api/payroll/payslips/{pid}/send", headers=_h(world, "TA"))
    assert r.status_code == 409 and sent == []


def test_bulk_send_queues_only_published_payslips(client, world, monkeypatch):
    from app.modules.payroll import service

    _mail(monkeypatch)
    _with_email(world)
    calls = []
    monkeypatch.setattr(service, "send_payslip_emails_in_background",
                        lambda org_id, ids, trigger, job_ctx=None: calls.append((org_id, ids, trigger, job_ctx)))
    pid, _run = _payslip(world, status="Paid")
    ta = _h(world, "TA")
    r = client.post("/api/payroll/payslips/send", headers=ta, json={"payslipIds": [pid, 987654]})
    assert r.status_code == 202, r.text
    assert r.json()["queued"] == 1 and r.json()["skipped"][0]["payslipId"] == 987654
    assert len(calls) == 1
    org_id, ids, trigger, job_ctx = calls[0]
    assert org_id == world.orgs["A"].id and ids == [pid] and trigger == "bulk"
    assert job_ctx and job_ctx["organization_id"] == org_id
    assert client.post("/api/payroll/payslips/send", headers=ta, json={"payslipIds": "1,2"}).status_code == 400
    # Another tenant's bulk send of A's payslip queues nothing.
    r = client.post("/api/payroll/payslips/send", headers=_h(world, "TB"), json={"payslipIds": [pid]})
    assert r.status_code == 202 and r.json()["queued"] == 0 and len(calls) == 1

# ── phase 5: employee secure links ───────────────────────────────────────────

def test_public_link_over_http_needs_no_login_and_is_scoped(client, world, monkeypatch):
    from app.modules.payroll import payslip_access, service

    monkeypatch.setattr(service, "generate_payslip_pdf_bytes", lambda *a, **k: b"%PDF-test")
    pid, _run = _payslip(world, status="Paid")
    link, raw = payslip_access.issue_link(world.db, world.orgs["A"].id, world.employees["A1"].id, "manual")
    world.db.commit()

    r = client.get(f"/api/payroll/public/payslips/{raw}")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    assert [p["id"] for p in r.json()["payslips"]] == [pid]
    r = client.get(f"/api/payroll/public/payslips/{raw}/payslips/{pid}/pdf?download=true")
    assert r.status_code == 200 and r.content == b"%PDF-test"
    assert r.headers["content-disposition"].startswith("attachment;") and r.headers["cache-control"] == "no-store"
    r = client.post(f"/api/payroll/public/payslips/{raw}/payslips/{pid}/acknowledge")
    assert r.status_code == 200 and r.json()["acknowledgedAt"]
    r = client.post(f"/api/payroll/public/payslips/{raw}/requests", json={"type": "annual_statement"})
    assert r.status_code == 201 and r.json()["status"] == "open"
    assert client.post(f"/api/payroll/public/payslips/{raw}/requests", json={"type": "bonus"}).status_code == 400
    assert client.post(f"/api/payroll/public/payslips/{raw}/requests",
                       json={"type": "duplicate", "payslipId": "1"}).status_code == 400

    assert client.get("/api/payroll/public/payslips/not-a-token").status_code == 404
    assert client.get(f"/api/payroll/public/payslips/{raw}/payslips/987654/pdf").status_code == 404
    payslip_access.revoke_link(world.db, world.orgs["A"].id, link.id, None)
    assert client.get(f"/api/payroll/public/payslips/{raw}").status_code == 410


def test_admin_link_request_and_acknowledgement_routes(client, world, monkeypatch):
    from app.modules.payroll import payslip_access
    from app.services import email_service

    monkeypatch.setattr(email_service, "send_payslip_access_link_email", lambda *a, **k: True)
    _with_email(world)
    pid, _run = _payslip(world, status="Paid")
    emp_id = world.employees["A1"].id
    ta, tb = _h(world, "TA"), _h(world, "TB")

    r = client.post("/api/payroll/payslip-access/links", headers=ta, json={"employeeId": emp_id})
    assert r.status_code == 201, r.text
    assert "token" not in r.text.lower() and "/payslips/view/" not in r.text
    assert client.post("/api/payroll/payslip-access/links", headers=ta, json={"employeeId": "x"}).status_code == 400
    body = client.get("/api/payroll/payslip-access/links", headers=ta).json()
    assert body["total"] == 1 and body["items"][0]["status"] == "active"
    link_id = body["items"][0]["id"]

    _l, raw = payslip_access.issue_link(world.db, world.orgs["A"].id, emp_id, "manual")
    world.db.commit()
    req = client.post(f"/api/payroll/public/payslips/{raw}/requests", json={"type": "missing"}).json()
    assert client.get("/api/payroll/payslip-requests?status=open", headers=ta).json()["total"] == 1
    assert client.put(f"/api/payroll/payslip-requests/{req['id']}", headers=ta,
                      json={"status": "rejected"}).status_code == 400
    r = client.put(f"/api/payroll/payslip-requests/{req['id']}", headers=ta,
                   json={"status": "resolved", "note": "Sent by email"})
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    acks = client.get("/api/payroll/payslip-acknowledgements", headers=ta).json()
    assert acks["total"] == 1 and acks["items"][0]["payslipId"] == pid

    # Another tenant sees nothing and cannot act.
    assert client.get("/api/payroll/payslip-access/links", headers=tb).json()["total"] == 0
    assert client.get("/api/payroll/payslip-requests", headers=tb).json()["total"] == 0
    assert client.get("/api/payroll/payslip-acknowledgements", headers=tb).json()["total"] == 0
    assert client.post(f"/api/payroll/payslip-access/links/{link_id}/revoke", headers=tb).status_code == 404
    assert client.put(f"/api/payroll/payslip-requests/{req['id']}", headers=tb,
                      json={"status": "approved"}).status_code == 404
    assert client.post("/api/payroll/payslip-access/links", headers=tb, json={"employeeId": emp_id}).status_code == 404
    for who in ("EA", "SA"):
        h = _h(world, who)
        assert client.get("/api/payroll/payslip-access/links", headers=h).status_code in (401, 403), who
        assert client.get("/api/payroll/payslip-requests", headers=h).status_code in (401, 403), who
        assert client.post(f"/api/payroll/payslip-access/employees/{emp_id}/revoke", headers=h).status_code in (401, 403), who

    r = client.post(f"/api/payroll/payslip-access/employees/{emp_id}/revoke", headers=ta)
    # 2 issued above + 1 in the "your request was answered" email (the
    # "request received" email carries no new link).
    assert r.status_code == 200 and r.json()["revoked"] == 3
    assert client.get(f"/api/payroll/public/payslips/{raw}").status_code == 410

# ── phase 6: cancel / supersede / revision history ───────────────────────────

def test_cancel_supersede_and_history_over_http(client, world):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    pid, _run = _payslip(world, status="Paid")
    db, org, emp = world.db, world.orgs["A"], world.employees["A1"]
    fix = PayrollRun(organization_id=org.id, run_code="PSM-HTTP-FIX", period_label="June 2026 correction",
                     pay_date=date(2026, 7, 5), period_start=date(2026, 6, 1), period_end=date(2026, 6, 30), status="Paid")
    db.add(fix)
    db.flush()
    new = PayslipItem(organization_id=org.id, payroll_run_id=fix.id, employee_id=emp.id, employee_name=emp.name,
                      country_code="IN", basic_salary=Decimal("50000"), hra=Decimal("22000"),
                      special_allowance=Decimal("10000"), gross_pay=Decimal("82000"),
                      total_deductions=Decimal("7000"), net_pay=Decimal("75000"), status="Pending")
    db.add(new)
    db.commit()
    ta, tb = _h(world, "TA"), _h(world, "TB")

    r = client.get(f"/api/payroll/payslips/{pid}/replacement-candidates", headers=ta)
    assert r.status_code == 200 and [c["id"] for c in r.json()] == [new.id]
    assert client.post(f"/api/payroll/payslips/{pid}/supersede", headers=ta,
                       json={"replacementPayslipId": new.id, "reason": "short"}).status_code == 400
    for who in ("EA", "SA"):
        h = _h(world, who)
        assert client.post(f"/api/payroll/payslips/{pid}/cancel", headers=h,
                           json={"reason": "Somebody else trying this"}).status_code in (401, 403), who
        assert client.get("/api/payroll/payslip-revisions", headers=h).status_code in (401, 403), who
    assert client.post(f"/api/payroll/payslips/{pid}/supersede", headers=tb,
                       json={"replacementPayslipId": new.id, "reason": "Not my organisation at all"}).status_code == 404
    r = client.post(f"/api/payroll/payslips/{pid}/supersede", headers=ta,
                    json={"replacementPayslipId": new.id, "reason": "HRA corrected in the June fix run"})
    assert r.status_code == 200, r.text
    assert r.json()["action"] == "superseded" and r.json()["diff"]["gross"] == 2000.0

    detail = client.get(f"/api/payroll/payslips/{pid}", headers=ta).json()
    assert detail["lifecycleStatus"] == "Superseded" and detail["revision"]["replacementPayslipId"] == new.id
    assert client.get(f"/api/payroll/payslips/{new.id}", headers=ta).json()["replacesPayslipId"] == pid
    page = client.get("/api/payroll/payslips/page?status=Superseded", headers=ta).json()
    assert [p["id"] for p in page["items"]] == [pid]
    hist = client.get("/api/payroll/payslip-revisions", headers=ta).json()
    assert hist["total"] == 1 and hist["items"][0]["reason"] == "HRA corrected in the June fix run"
    assert client.get("/api/payroll/payslip-revisions", headers=tb).json()["total"] == 0
    assert client.get("/api/payroll/payslip-revisions/country-corrections", headers=ta).json() == []
    assert client.post(f"/api/payroll/payslips/{pid}/cancel", headers=ta,
                       json={"reason": "Trying to cancel it twice"}).status_code == 409
    assert client.post(f"/api/payroll/payslips/{pid}/send", headers=ta).status_code == 409

# ── phase 7: reports and ZIP ─────────────────────────────────────────────────

def test_reports_and_zip_over_http(client, world, monkeypatch):
    import io
    import zipfile

    from app.modules.payroll import service

    monkeypatch.setattr(service, "generate_payslip_pdf_bytes", lambda *a, **k: b"%PDF-zip")
    pid, _run = _payslip(world, status="Paid")
    ta, tb = _h(world, "TA"), _h(world, "TB")

    catalog = client.get("/api/payroll/payslip-reports", headers=ta)
    assert catalog.status_code == 200 and {"register", "annual_statement", "revisions"} <= {c["id"] for c in catalog.json()}
    r = client.get("/api/payroll/payslip-reports/register", headers=ta)
    assert r.status_code == 200, r.text
    assert [row["payslipNumber"] for row in r.json()["rows"]] == [None] and r.json()["totals"][0]["gross"] == 80000.0
    assert client.get("/api/payroll/payslip-reports/register", headers=tb).json()["rows"] == []
    assert client.get("/api/payroll/payslip-reports/bogus", headers=ta).status_code == 400
    assert client.get("/api/payroll/payslip-reports/annual_statement", headers=ta).status_code == 400

    r = client.post("/api/payroll/payslips/zip", headers=ta, json={"payslipIds": [pid]})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert len(zf.namelist()) == 1 and zf.read(zf.namelist()[0]) == b"%PDF-zip"
    assert client.post("/api/payroll/payslips/zip", headers=tb, json={"payslipIds": [pid]}).status_code == 400
    assert client.post("/api/payroll/payslips/zip", headers=ta, json={"payslipIds": "1"}).status_code == 400
    for who in ("EA", "SA"):
        h = _h(world, who)
        assert client.get("/api/payroll/payslip-reports/register", headers=h).status_code in (401, 403), who
        assert client.post("/api/payroll/payslips/zip", headers=h, json={"payslipIds": [pid]}).status_code in (401, 403), who

# ── phase 8: settings, audit log, security overview ──────────────────────────

def test_settings_audit_and_security_over_http(client, world):
    pid, _run = _payslip(world, status="Paid")
    ta, tb = _h(world, "TA"), _h(world, "TB")

    r = client.get("/api/payroll/payslip-settings", headers=ta)
    assert r.status_code == 200 and r.json()["linkExpiryDays"] == 30
    assert client.put("/api/payroll/payslip-settings", headers=ta, json={"linkExpiryDays": 500}).status_code == 400
    r = client.put("/api/payroll/payslip-settings", headers=ta, json={"linkExpiryDays": 14})
    assert r.status_code == 200 and r.json()["linkExpiryDays"] == 14
    assert client.get("/api/payroll/payslip-settings", headers=tb).json()["linkExpiryDays"] == 30

    assert client.get(f"/api/payroll/payslips/{pid}", headers=ta).status_code == 200          # recorded as viewed
    audit = client.get("/api/payroll/payslip-audit?source=admin", headers=ta).json()["items"]
    assert {a["action"] for a in audit} >= {"viewed", "settings_changed"}
    assert next(a for a in audit if a["action"] == "viewed")["payslipId"] == pid
    assert client.get("/api/payroll/payslip-audit", headers=tb).json()["items"] == []
    assert client.get("/api/payroll/payslip-audit?source=x", headers=ta).status_code == 400

    sec = client.get("/api/payroll/payslip-settings/security", headers=ta)
    assert sec.status_code == 200 and any(r["path"] == "/payslip-settings" for r in sec.json()["routes"])

    for who in ("EA", "SA"):
        h = _h(world, who)
        assert client.get("/api/payroll/payslip-settings", headers=h).status_code in (401, 403), who
        assert client.put("/api/payroll/payslip-settings", headers=h, json={"linkExpiryDays": 5}).status_code in (401, 403), who
        assert client.get("/api/payroll/payslip-audit", headers=h).status_code in (401, 403), who
