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
