"""
tests/privacy/test_payslip_templates_http.py
--------------------------------------------
Payslip templates over HTTP with real JWTs (PDP, auth chain, body/multipart
parsing): the owning tenant can build, publish, assign and render; the other
tenant, the employee persona and the super admin cannot.
"""

from __future__ import annotations

import json

from datetime import date
from decimal import Decimal


def _h(world, who):
    return {"Authorization": f"Bearer {world.token(who)}"}


def _payslip(world):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    db, org, emp = world.db, world.orgs["A"], world.employees["A1"]
    run = PayrollRun(organization_id=org.id, run_code="TPL-HTTP-1", period_label="June 2026",
                     pay_date=date(2026, 6, 30), period_start=date(2026, 6, 1), period_end=date(2026, 6, 30),
                     status="Draft")
    db.add(run)
    db.flush()
    item = PayslipItem(organization_id=org.id, payroll_run_id=run.id, employee_id=emp.id, employee_name=emp.name,
                       country_code="IN", basic_salary=Decimal("50000"), hra=Decimal("20000"),
                       special_allowance=Decimal("10000"), gross_pay=Decimal("80000"), tds=Decimal("5000"),
                       pf=Decimal("1800"), professional_tax=Decimal("200"), total_deductions=Decimal("7000"),
                       net_pay=Decimal("73000"), status="Pending")
    db.add(item)
    db.commit()
    return item.id


def test_owner_builds_publishes_assigns_and_renders(client, world):
    ta = _h(world, "TA")
    r = client.get("/api/payroll/payslip-templates", headers=ta)
    assert r.status_code == 200, r.text
    assert {s["key"] for s in r.json()["starters"]} == {"CLASSIC_NAVY", "MODERN_EMERALD", "ZOIKO_SECTIONS"}

    r = client.post("/api/payroll/payslip-templates", headers=ta, json={"starter": "CLASSIC_NAVY"})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    r = client.put(f"/api/payroll/payslip-templates/{tid}", headers=ta,
                   json={"configurationJson": {"primaryColor": "#123456"}})
    assert r.status_code == 200, r.text
    assert client.post(f"/api/payroll/payslip-templates/{tid}/publish", headers=ta).status_code == 200
    r = client.post("/api/payroll/payslip-templates/assignments", headers=ta, json={"templateId": tid, "country": "ALL"})
    assert r.status_code == 200, r.text
    assert r.json()["assignments"][0]["country"] == "ALL"

    pid = _payslip(world)
    r = client.get(f"/api/payroll/payslips/{pid}/rendered", headers=ta)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "73,000.00" in body["renderedHtml"] and "#123456" in body["renderedHtml"]
    assert "EVALUATION ONLY" not in body["renderedHtml"]      # no free-trial watermark (removed 2026-12-02)
    assert "default-src 'none'" in body["renderedHtml"]

    r = client.post("/api/payroll/payslip-templates/preview", headers=ta,
                    json={"htmlContent": "<p>{{ employee.name }}</p>", "country": "UK"})
    assert r.status_code == 200 and "Sample Employee" in r.json()["renderedHtml"]

    assert client.delete("/api/payroll/payslip-templates/assignments/ALL", headers=ta).status_code == 200
    r = client.get(f"/api/payroll/payslips/{pid}/rendered", headers=ta)
    assert r.status_code == 404


def test_import_parses_multipart_and_refuses_script(client, world):
    ta = _h(world, "TA")
    good = b"<html><head><style>.x{color:#111}</style></head><body><p>{{ employee.name }}</p></body></html>"
    r = client.post("/api/payroll/payslip-templates/import", headers=ta,
                    data={"name": "Imported"}, files={"file": ("slip.html", good, "text/html")})
    assert r.status_code == 201, r.text
    assert ".x{color:#111}" in r.json()["latestVersion"]["cssContent"]
    bad = b"<p>{{ employee.name }}</p><script>alert(1)</script>"
    r = client.post("/api/payroll/payslip-templates/import", headers=ta,
                    data={"name": "Bad"}, files={"file": ("bad.html", bad, "text/html")})
    assert r.status_code == 400


def test_word_html_placeholders_are_listed_then_mapped_on_import(client, world):
    """Phase 5 (2026-12-26): /import/analyze lists the file's own placeholders with a suggested field (nothing
    stored); /import rewrites the chosen ones. Only fields from the list are accepted."""
    ta = _h(world, "TA")
    html = b"<p>[[Employee Name]] &lt;&lt;Net Pay&gt;&gt; {{ Basic Salary }} [[PAYE]]</p>"
    r = client.post("/api/payroll/payslip-templates/import/analyze", headers=ta, data={"country": "UK"},
                    files={"file": ("slip.html", html, "text/html")})
    assert r.status_code == 200, r.text
    tokens = {t["text"]: t for t in r.json()["tokens"]}
    assert tokens["PAYE"]["suggestion"] == "deductions_by_code.tds.amount_formatted or empty_text"
    assert tokens["Employee Name"]["suggestion"] == "employee.name"
    assert any(c["label"] == "PAYE" for c in r.json()["choices"])
    assert client.get("/api/payroll/payslip-templates", headers=ta).json()["templates"] == []      # nothing stored
    mapping = {t["token"]: t["suggestion"] for t in tokens.values()}
    r = client.post("/api/payroll/payslip-templates/import", headers=ta,
                    data={"name": "Mapped", "mapping": json.dumps(mapping)},
                    files={"file": ("slip.html", html, "text/html")})
    assert r.status_code == 201, r.text
    out = r.json()["latestVersion"]["htmlContent"]
    assert "{{ employee.name }}" in out and "{{ totals.net_pay_formatted }}" in out and "[[" not in out
    r = client.post("/api/payroll/payslip-templates/import", headers=ta,
                    data={"name": "Formula", "mapping": json.dumps({"[[PAYE]]": "totals.net_pay * 2"})},
                    files={"file": ("slip.html", html, "text/html")})
    assert r.status_code == 400
    for who in ("TB", "EA", "SA"):
        if who == "TB":
            continue
        r = client.post("/api/payroll/payslip-templates/import/analyze", headers=_h(world, who),
                        files={"file": ("slip.html", html, "text/html")})
        assert r.status_code in (401, 403), who


def test_other_tenant_employee_and_super_admin_are_refused(client, world):
    ta = _h(world, "TA")
    tid = client.post("/api/payroll/payslip-templates", headers=ta, json={"starter": "MODERN_EMERALD"}).json()["id"]
    client.post(f"/api/payroll/payslip-templates/{tid}/publish", headers=ta)
    client.post("/api/payroll/payslip-templates/assignments", headers=ta, json={"templateId": tid})
    pid = _payslip(world)

    tb = _h(world, "TB")
    assert client.get(f"/api/payroll/payslip-templates/{tid}", headers=tb).status_code == 404
    assert client.post(f"/api/payroll/payslip-templates/{tid}/publish", headers=tb).status_code in (404, 409)
    assert client.post("/api/payroll/payslip-templates/assignments", headers=tb,
                       json={"templateId": tid}).status_code == 404
    assert client.get(f"/api/payroll/payslips/{pid}/rendered", headers=tb).status_code in (403, 404)
    assert client.get("/api/payroll/payslip-templates", headers=tb).json()["templates"] == []

    for who in ("EA", "SA"):
        h = _h(world, who)
        assert client.get("/api/payroll/payslip-templates", headers=h).status_code in (401, 403), who
        assert client.get(f"/api/payroll/payslips/{pid}/rendered", headers=h).status_code in (401, 403), who


def test_word_and_pdf_imports_over_http(client, world):
    from tests._payslip_import_fixtures import make_docx, make_payslip_pdf
    ta = _h(world, "TA")
    r = client.post("/api/payroll/payslip-templates/import", headers=ta, data={"name": "From Word"},
                    files={"file": ("slip.docx", make_docx(),
                                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert r.status_code == 201, r.text
    assert "{% for earning in earnings %}" in r.json()["latestVersion"]["htmlContent"]

    r = client.post("/api/payroll/payslip-templates/import", headers=ta, data={"name": "Wrong door"},
                    files={"file": ("slip.pdf", make_payslip_pdf(), "application/pdf")})
    assert r.status_code == 400 and "Import PDF" in r.text

    r = client.post("/api/payroll/payslip-templates/import-pdf/analyze", headers=ta,
                    files={"file": ("slip.pdf", make_payslip_pdf(), "application/pdf")})
    assert r.status_code == 200, r.text
    analysis = r.json()
    r = client.post("/api/payroll/payslip-templates/import-pdf/create", headers=ta,
                    json={"name": "From PDF", "analysis": {**analysis, "includeLogo": True}})
    assert r.status_code == 201, r.text
    assert r.json()["latestVersion"]["status"] == "Draft"

    tb = _h(world, "TB")
    assert client.get(f"/api/payroll/payslip-templates/{r.json()['id']}", headers=tb).status_code == 404
    sa = _h(world, "SA")
    assert client.post("/api/payroll/payslip-templates/import-pdf/analyze", headers=sa,
                       files={"file": ("slip.pdf", make_payslip_pdf(), "application/pdf")}).status_code in (401, 403)


def test_exact_layout_pdf_import_over_http(client, world):
    from tests._payslip_import_fixtures import make_grid_payslip_pdf
    ta = _h(world, "TA")
    pdf = make_grid_payslip_pdf()
    r = client.post("/api/payroll/payslip-templates/import-pdf/analyze?mode=exact", headers=ta,
                    files={"file": ("grid.pdf", pdf, "application/pdf")})
    assert r.status_code == 200, r.text
    analysis = r.json()
    assert analysis["mode"] == "exact" and len(analysis["table"]["colWidths"]) == 5
    r = client.post("/api/payroll/payslip-templates/import-pdf/create", headers=ta,
                    json={"name": "Exact grid", "mode": "exact", "analysis": analysis})
    assert r.status_code == 201, r.text
    version = r.json()["latestVersion"]
    assert version["configurationJson"]["pdfFonts"] == "full"
    assert version["configurationJson"]["fields"]["pan"]["label"] == "Pan No."
    tid = r.json()["id"]
    assert client.post(f"/api/payroll/payslip-templates/{tid}/publish", headers=ta).status_code == 200

    r = client.post("/api/payroll/payslip-templates/import-pdf/analyze?mode=bogus", headers=ta,
                    files={"file": ("grid.pdf", pdf, "application/pdf")})
    assert r.status_code == 422
    sa = _h(world, "SA")
    assert client.post("/api/payroll/payslip-templates/import-pdf/analyze?mode=exact", headers=sa,
                       files={"file": ("grid.pdf", pdf, "application/pdf")}).status_code in (401, 403)


def test_preview_with_a_real_payslip_is_tenant_scoped(client, world):
    pid = _payslip(world)
    body = {"htmlContent": "<p>{{ employee.name }} {{ totals.net_pay_formatted }}</p>", "payslipId": pid}
    r = client.post("/api/payroll/payslip-templates/preview", headers=_h(world, "TA"), json=body)
    assert r.status_code == 200, r.text
    assert "73,000.00" in r.json()["renderedHtml"] and r.json()["diagnostics"] is None
    assert client.post("/api/payroll/payslip-templates/preview", headers=_h(world, "TB"), json=body).status_code == 404
    assert client.post("/api/payroll/payslip-templates/preview-pdf", headers=_h(world, "TB"),
                       json=body).status_code == 404
    for who in ("EA", "SA"):
        assert client.post("/api/payroll/payslip-templates/preview", headers=_h(world, who),
                           json=body).status_code in (401, 403), who
