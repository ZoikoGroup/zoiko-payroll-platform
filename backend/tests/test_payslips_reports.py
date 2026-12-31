"""
tests/test_payslips_reports.py
------------------------------
Payslips module, phase 7: server reports and a ZIP of selected payslips.

  * financial reports cover live PUBLISHED payslips only: unpublished,
    failed and cancelled / superseded payslips are left out (no double
    counting of a corrected payslip);
  * money is grouped per currency and never added across countries;
  * filters (period, financial year, department, country, employee) apply;
  * the annual statement needs an employee and a financial year;
  * distribution / failed-distribution / revision reports reuse phases 4 and 6;
  * the ZIP holds one PDF per payslip of the caller's organisation, capped.
"""
import io
import zipfile
from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.organizations.models import Organization
from app.modules.payroll import payslip_reports as reports, payslip_revisions, service
from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

D = Decimal


def _org(db, code):
    org = Organization(organization_name=f"Org {code}", organization_code=code, country="IN")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _emp(db, org, code, dept="Engineering", country="IN"):
    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code=country,
                          ctc=D("600000"), email=f"{code.lower()}@example.com", department=dept)
    db.add(emp)
    db.flush()
    return emp


def _run(db, org, code, status, pay_date):
    run = PayrollRun(organization_id=org.id, run_code=code, period_label=pay_date.strftime("%B %Y"), pay_date=pay_date,
                     period_start=pay_date.replace(day=1), period_end=pay_date, status=status)
    db.add(run)
    db.flush()
    return run


def _slip(db, org, run, emp, gross="70000", country="IN", status="Pending"):
    g = D(gross)
    item = PayslipItem(organization_id=org.id, payroll_run_id=run.id, employee_id=emp.id, employee_name=emp.name,
                       payslip_number=f"PS-{run.run_code}-{emp.employee_code}", country_code=country,
                       department=emp.department, basic_salary=g, gross_pay=g, tds=D("5000"),
                       total_deductions=D("5000"), net_pay=g - D("5000"), status=status)
    db.add(item)
    db.flush()
    return item


@pytest.fixture()
def world(db, monkeypatch):
    monkeypatch.setattr(service, "generate_payslip_pdf_bytes", lambda db, pid, org_id=None: b"%PDF-" + str(pid).encode())
    org = _org(db, "PRP1")
    e1, e2 = _emp(db, org, "E1"), _emp(db, org, "E2", dept="Sales")
    uk = _emp(db, org, "U1", dept="Sales", country="UK")
    june = _run(db, org, "JUN", "Paid", date(2026, 6, 30))
    may = _run(db, org, "MAY", "Closed", date(2026, 5, 31))
    july = _run(db, org, "JUL", "Approved", date(2026, 7, 31))           # not published
    s = {
        "e1_june": _slip(db, org, june, e1), "e2_june": _slip(db, org, june, e2, gross="50000"),
        "uk_june": _slip(db, org, june, uk, gross="4000", country="UK"),
        "e1_may": _slip(db, org, may, e1), "e2_may_failed": _slip(db, org, may, e2, status="Failed"),
        "e1_july": _slip(db, org, july, e1),
    }
    db.commit()
    return {"org": org, "e1": e1, "e2": e2, "slips": s, "other": _org(db, "PRP2")}


def _rows(out, **match):
    return [r for r in out["rows"] if all(r.get(k) == v for k, v in match.items())]


def test_register_covers_live_published_only_with_per_currency_totals(db, world):
    out = reports.build_report(db, world["org"].id, "register")
    numbers = {r["payslipNumber"] for r in out["rows"]}
    assert numbers == {"PS-JUN-E1", "PS-JUN-E2", "PS-JUN-U1", "PS-MAY-E1"}           # no Approved July, no Failed
    totals = {t["currency"]: t for t in out["totals"]}
    assert set(totals) == {"INR", "GBP"}                                               # never added across countries
    assert totals["INR"]["gross"] == 190000.0 and totals["GBP"]["gross"] == 4000.0
    assert any("never added across countries" in n for n in out["notes"])
    assert reports.build_report(db, world["other"].id, "register")["rows"] == []


def test_revised_payslips_are_not_counted_twice(db, world):
    s = world["slips"]
    payslip_revisions.cancel_payslip(db, world["org"].id, s["e1_may"].id, "Issued in error for May", None)
    numbers = {r["payslipNumber"] for r in reports.build_report(db, world["org"].id, "register")["rows"]}
    assert "PS-MAY-E1" not in numbers
    rev = reports.build_report(db, world["org"].id, "revisions")
    assert [r["payslipNumber"] for r in rev["rows"]] == ["PS-MAY-E1"] and rev["rows"][0]["action"] == "cancelled"


def test_grouped_summaries(db, world):
    org = world["org"].id
    emp = reports.build_report(db, org, "employee")
    e1 = _rows(emp, employee="Emp E1")[0]
    assert e1["payslips"] == 2 and e1["gross"] == 140000.0 and e1["currency"] == "INR"
    dept = reports.build_report(db, org, "department")
    assert {(r["department"], r["country"]) for r in dept["rows"]} == {("Engineering", "IN"), ("Sales", "IN"), ("Sales", "UK")}
    sales_in = _rows(dept, department="Sales", country="IN")[0]
    assert sales_in["employees"] == 1 and sales_in["net"] == 45000.0
    jur = reports.build_report(db, org, "jurisdiction")
    assert {r["country"]: r["employees"] for r in jur["rows"]} == {"IN": 2, "UK": 1}


def test_filters_apply(db, world):
    org = world["org"].id
    assert {r["payslipNumber"] for r in reports.build_report(db, org, "register", period="May 2026")["rows"]} == {"PS-MAY-E1"}
    assert {r["payslipNumber"] for r in reports.build_report(db, org, "register", country="UK")["rows"]} == {"PS-JUN-U1"}
    assert len(reports.build_report(db, org, "register", department="Sales")["rows"]) == 2
    assert len(reports.build_report(db, org, "register", employee_id=world["e1"].id)["rows"]) == 2
    with pytest.raises(BadRequestException):
        reports.build_report(db, org, "payroll-secrets")


def test_gross_to_net_and_annual_statement(db, world):
    org = world["org"].id
    g2n = reports.build_report(db, org, "gross_to_net")
    in_totals = {r["code"]: r["amount"] for r in _rows(g2n, country="IN", kind="Total")}
    assert in_totals == {"GROSS": 190000.0, "DEDUCTIONS": 15000.0, "NET": 175000.0}
    assert _rows(g2n, country="IN", kind="Earning") and _rows(g2n, country="IN", kind="Deduction")
    with pytest.raises(BadRequestException):
        reports.build_report(db, org, "annual_statement", employee_id=world["e1"].id)
    stmt = reports.build_report(db, org, "annual_statement", employee_id=world["e1"].id, financial_year="FY 2026-27")
    assert [r["period"] for r in stmt["rows"]] == ["May 2026", "June 2026"]
    assert stmt["employee"] == "Emp E1" and stmt["totals"][0]["net"] == 130000.0 and stmt["lineTotals"]


def test_distribution_reports(db, world, monkeypatch):
    from app.services import email_service

    org, s = world["org"].id, world["slips"]
    monkeypatch.setattr(email_service, "send_payslip_ready_email", lambda *a, **k: False)    # provider refuses
    service.send_payslip_email(db, org, s["e1_june"].id, None)
    dist = reports.build_report(db, org, "distribution")
    row = _rows(dist, payslipNumber="PS-JUN-E1")[0]
    assert row["emails"] == 1 and row["lastStatus"] == "Failed" and row["firstSent"] is None
    assert _rows(dist, payslipNumber="PS-JUN-E2")[0]["lastStatus"] == "Not emailed"
    failed = reports.build_report(db, org, "failed_distribution")
    assert [r["payslipNumber"] for r in failed["rows"]] == ["PS-JUN-E1"] and failed["rows"][0]["retryable"] == "Yes"


def test_zip_of_selected_payslips(db, world):
    org, s = world["org"].id, world["slips"]
    data, included = reports.payslips_zip(db, org, [s["e1_june"].id, s["e2_june"].id, s["e1_june"].id, 999999])
    assert sorted(included) == sorted([s["e1_june"].id, s["e2_june"].id])
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = zf.namelist()
        assert len(names) == 2 and all(n.endswith(".pdf") for n in names)
        assert zf.read(names[0]).startswith(b"%PDF-")
    with pytest.raises(BadRequestException):
        reports.payslips_zip(db, org, [])
    with pytest.raises(BadRequestException):
        reports.payslips_zip(db, org, list(range(1, reports.ZIP_MAX_PAYSLIPS + 2)))
    with pytest.raises(BadRequestException):                                   # another organisation's payslips
        reports.payslips_zip(db, world["other"].id, [s["e1_june"].id])


# ── Option A (2026-12-31): a payslip whose lines do not add up is left out of the ZIP, never the whole ZIP ──────────────
def _broken_and_good_india_slips(db):
    org = _org(db, "PRPZ")
    e1, e2 = _emp(db, org, "Z1"), _emp(db, org, "Z2")
    nov = _run(db, org, "NOV", "Paid", date(2026, 11, 30))
    good = _slip(db, org, nov, e1)
    broken = _slip(db, org, nov, e2, gross="80000")
    broken.basic_salary = D("0")                 # gross 80,000 but no Basic / HRA / Special Allowance stored
    db.commit()
    return org, nov, good, broken


def test_zip_leaves_out_a_payslip_whose_lines_do_not_add_up_and_says_why(db):
    org, _nov, good, broken = _broken_and_good_india_slips(db)
    data, included = reports.payslips_zip(db, org.id, [good.id, broken.id])
    assert included == [good.id]                 # access is logged only for what was included
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = zf.namelist()
        assert sorted(names) == sorted(["PS-NOV-Z1_Emp_Z1.pdf", "NOT_INCLUDED.txt"])
        assert zf.read("PS-NOV-Z1_Emp_Z1.pdf")[:5] == b"%PDF-"
        note = zf.read("NOT_INCLUDED.txt").decode("utf-8")
    assert "PS-NOV-Z2  Emp Z2" in note
    assert "Problem: Basic, HRA and Special Allowance not set (all ₹0.00); gross is ₹80,000.00" in note
    assert "How to fix: Open Employees → Emp Z2 → Edit → Salary structure. Enter the annual Basic and HRA" in note
    assert "Payroll Policy" not in note
    assert "PS-NOV-Z1" not in note


def test_zip_of_only_refused_payslips_is_the_clear_error_not_an_empty_zip(db):
    org, _nov, _good, broken = _broken_and_good_india_slips(db)
    with pytest.raises(BadRequestException, match="Basic, HRA and Special Allowance are not set for Emp Z2"):
        reports.payslips_zip(db, org.id, [broken.id])
    other = _slip(db, org, db.get(PayrollRun, broken.payroll_run_id), _emp(db, org, "Z3"), gross="60000")
    other.basic_salary = D("0")
    db.commit()
    with pytest.raises(BadRequestException, match="None of these 2 payslips can be downloaded"):
        reports.payslips_zip(db, org.id, [broken.id, other.id])


def test_run_download_all_leaves_out_a_refused_payslip(db):
    from types import SimpleNamespace

    from app.modules.payroll import router
    org, nov, good, broken = _broken_and_good_india_slips(db)
    user = SimpleNamespace(id=None, organization_id=org.id)
    import asyncio
    response = router.download_run_payslips(nov.id, None, db, user)

    async def read():
        return b"".join([chunk async for chunk in response.body_iterator])
    data = asyncio.run(read())
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = zf.namelist()
    assert f"payslip_Emp_Z1_{good.id}.pdf" in names and "NOT_INCLUDED.txt" in names
    assert not any(str(broken.id) in n for n in names if n.endswith(".pdf"))
