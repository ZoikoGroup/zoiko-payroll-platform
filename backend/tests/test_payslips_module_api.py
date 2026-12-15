"""
tests/test_payslips_module_api.py
---------------------------------
Payslips module, phase 2: paged payslip list and dashboard summary.

  * the payslip lifecycle is derived from its run (no second approval layer);
  * runId / runStatus / lifecycleStatus now reach every payslip response
    (runId was serialized but dropped by the response model before);
  * GET /payslips/page filters, sorts and pages in SQL, org-scoped;
  * GET /payslips/summary counts by status and keeps money per country
    (never summed across currencies); distributed / viewed count emailed / opened payslips (phases 4-5).
"""
from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.organizations.models import Organization
from app.modules.payroll import service
from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

D = Decimal


def _org(db, code, country="IN"):
    org = Organization(organization_name=f"Org {code}", organization_code=code, country=country)
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _run(db, org, code, status, pay_date, label):
    run = PayrollRun(organization_id=org.id, run_code=code, period_label=label, pay_date=pay_date,
                     period_start=pay_date.replace(day=1), period_end=pay_date, status=status)
    db.add(run)
    db.flush()
    return run


def _slip(db, org, run, name, *, country="IN", dept="Engineering", gross="80000", net="73000", status="Pending",
          number=None, code=None):
    emp = PayrollEmployee(organization_id=org.id, employee_code=code or f"E-{name}", name=name, country_code=country,
                          ctc=D("960000"))
    db.add(emp)
    db.flush()
    item = PayslipItem(organization_id=org.id, payroll_run_id=run.id, employee_id=emp.id, employee_name=name,
                       department=dept, country_code=country, basic_salary=D("50000"), hra=D("20000"),
                       special_allowance=D(gross) - D("70000"), gross_pay=D(gross), tds=D("5000"),
                       total_deductions=D(gross) - D(net), net_pay=D(net), status=status, payslip_number=number)
    db.add(item)
    db.flush()
    return item


@pytest.fixture()
def world(db):
    org = _org(db, "PSM1")
    other = _org(db, "PSM2")
    draft = _run(db, org, "R-DRAFT", "Draft", date(2026, 6, 30), "June 2026")
    review = _run(db, org, "R-REVIEW", "Review", date(2026, 5, 31), "May 2026")
    approved = _run(db, org, "R-APPR", "Authorized", date(2026, 4, 30), "April 2026")
    paid = _run(db, org, "R-PAID", "Paid", date(2026, 3, 31), "March 2026")
    s = {
        "draft": _slip(db, org, draft, "Asha", number="PSL001"),
        "failed": _slip(db, org, draft, "Bilal", status="Failed", dept="Sales"),
        "review": _slip(db, org, review, "Chen", dept="Sales", net="60000"),
        "approved": _slip(db, org, approved, "Dana", country="UK", gross="5000", net="4000", code="UK-7"),
        "paid": _slip(db, org, paid, "Eli", status="Paid", net="90000", gross="95000"),
    }
    other_run = _run(db, other, "R-OTHER", "Paid", date(2026, 6, 30), "June 2026")
    _slip(db, other, other_run, "Outsider", status="Paid")
    db.commit()
    return org, other, s


# ── lifecycle ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("payslip_status,run_status,expected", [
    ("Pending", "Draft", "Generated"), ("Pending", "Review", "Under Review"),
    ("Pending", "Approved", "Approved"), ("Pending", "Authorized", "Approved"),
    ("Paid", "Paid", "Published"), ("Paid", "Closed", "Published"),
    ("Failed", "Paid", "Failed"), ("Partial", "Review", "Partial"),
    ("Paid", None, "Published"), ("Pending", None, "Generated"),
])
def test_lifecycle_is_derived_from_the_run(payslip_status, run_status, expected):
    assert service.payslip_lifecycle_status(payslip_status, run_status) == expected


def test_existing_list_now_carries_run_and_lifecycle(db, world):
    from app.modules.payroll.schemas import PayslipItemResponse
    org, _other, s = world
    rows = service.list_payslips(db, org.id)
    out = {r["employee"]: PayslipItemResponse.model_validate(r).model_dump(by_alias=True) for r in rows}
    assert out["Chen"]["runId"] == s["review"].payroll_run_id
    assert out["Chen"]["runStatus"] == "Review" and out["Chen"]["lifecycleStatus"] == "Under Review"
    assert out["Eli"]["lifecycleStatus"] == "Published"


# ── page ─────────────────────────────────────────────────────────────────────

def test_page_is_org_scoped_paged_and_sorted(db, world):
    org, other, _s = world
    first = service.list_payslips_page(db, org.id, page=1, page_size=2, sort="net", direction="asc")
    assert first["total"] == 5 and len(first["items"]) == 2 and first["page"] == 1
    nets = [i["netPay"] for i in first["items"]]
    assert nets == sorted(nets)
    second = service.list_payslips_page(db, org.id, page=3, page_size=2, sort="net", direction="asc")
    assert len(second["items"]) == 1
    assert {i["employee"] for i in service.list_payslips_page(db, other.id)["items"]} == {"Outsider"}


@pytest.mark.parametrize("filters,expected", [
    ({"statuses": ["Under Review"]}, {"Chen"}),
    ({"statuses": ["Approved", "Published"]}, {"Dana", "Eli"}),
    ({"statuses": ["Failed"]}, {"Bilal"}),
    ({"statuses": ["Generated"]}, {"Asha"}),
    ({"department": "Sales"}, {"Bilal", "Chen"}),
    ({"country": "UK"}, {"Dana"}),
    ({"country": "IN"}, {"Asha", "Bilal", "Chen", "Eli"}),
    ({"month": "2026-05"}, {"Chen"}),
    ({"financial_year": "FY 2025-26"}, {"Eli"}),            # India: Apr 2025 – Mar 2026
    ({"financial_year": "FY 2026"}, {"Asha", "Bilal", "Chen", "Dana", "Eli"}),
    ({"search": "PSL001"}, {"Asha"}),
    ({"search": "UK-7"}, {"Dana"}),
    ({"run_status": "Draft"}, {"Asha", "Bilal"}),
    ({"period": "April 2026"}, {"Dana"}),
])
def test_page_filters(db, world, filters, expected):
    org, _other, _s = world
    out = service.list_payslips_page(db, org.id, page_size=50, **filters)
    assert {i["employee"] for i in out["items"]} == expected and out["total"] == len(expected)


def test_page_items_have_employee_code_and_lifecycle(db, world):
    org, _other, _s = world
    item = service.list_payslips_page(db, org.id, search="Dana")["items"][0]
    assert item["employeeCode"] == "UK-7" and item["lifecycleStatus"] == "Approved" and item["runStatus"] == "Authorized"


@pytest.mark.parametrize("kwargs", [
    {"sort": "salary_of_ceo"}, {"statuses": ["Distributed"]}, {"month": "2026-13"}, {"financial_year": "2026"},
])
def test_bad_input_is_refused(db, world, kwargs):
    org, _other, _s = world
    with pytest.raises(BadRequestException):
        service.list_payslips_page(db, org.id, **kwargs)


# ── summary ──────────────────────────────────────────────────────────────────

def test_summary_counts_and_money_per_country(db, world):
    org, _other, _s = world
    out = service.payslip_summary(db, org.id)
    assert out["total"] == 5
    assert out["byStatus"] == {"Generated": 1, "Under Review": 1, "Approved": 1, "Published": 1, "Failed": 1, "Partial": 0,
                                "Cancelled": 0, "Superseded": 0}
    assert out["distributed"] == 0 and out["viewed"] == 0
    countries = {c["country"]: c for c in out["byCountry"]}
    assert set(countries) == {"IN", "UK"}
    assert countries["UK"]["gross"] == 5000.0 and countries["UK"]["payslips"] == 1      # never mixed with INR
    assert countries["IN"]["published"] == 1
    months = {m["month"]: m for m in out["byMonth"]}
    assert set(months["2026-04"]["byCountry"]) == {"UK"}
    assert out["facets"]["countries"] == ["IN", "UK"]
    assert "FY 2025-26" in out["facets"]["financialYears"] and "2026-06" in out["facets"]["months"]
    assert out["facets"]["periods"][0] == "June 2026"


def test_summary_respects_filters_but_facets_do_not(db, world):
    org, _other, _s = world
    out = service.payslip_summary(db, org.id, department="Sales")
    assert out["total"] == 2 and out["byStatus"]["Failed"] == 1
    assert out["facets"]["departments"] == ["Engineering", "Sales"]


def test_summary_is_org_scoped(db, world):
    _org_, other, _s = world
    out = service.payslip_summary(db, other.id)
    assert out["total"] == 1 and out["byStatus"]["Published"] == 1


def test_page_filters_by_run(db, world):
    org, _other, s = world
    out = service.list_payslips_page(db, org.id, run_id=s["draft"].payroll_run_id)
    assert {i["employee"] for i in out["items"]} == {"Asha", "Bilal"}


# ── search (app/core/search.py: the one rule every list endpoint uses) ───────

@pytest.fixture()
def people(db):
    org = _org(db, "PSRCH")
    run = _run(db, org, "R-SRCH", "Paid", date(2026, 3, 31), "March 2026")
    for name, code, dept in (("Aoi Takahashi", "JP-001", "Engineering"), ("Ken Takahashi", "JP-002", "Sales"),
                             ("\u9ad8\u6a4b \u8475", "JP-003", "Sales"), ("Ann 100%_Sure", "JP-004", "Sales")):
        _slip(db, org, run, name, code=code, dept=dept)
    db.query(PayrollEmployee).filter(PayrollEmployee.employee_code == "JP-001").update(
        {"email": "aoi@example.test", "department": "Engineering", "designation": "Analyst"})
    db.commit()
    return org


ALL_CODES = {"JP-001", "JP-002", "JP-003", "JP-004"}


@pytest.mark.parametrize("query,expected", [
    ("AOI TAKAHASHI", {"JP-001"}), ("aoi takahashi", {"JP-001"}), ("aOi tAKAhashi", {"JP-001"}),
    ("kahas", {"JP-001", "JP-002"}),                                    # part of a word
    ("takahashi aoi", {"JP-001"}), ("hashi ao", {"JP-001"}),            # any order
    ("  aoi    takahashi  ", {"JP-001"}),                               # extra spaces
    ("takahashi jp-002", {"JP-002"}),                                   # words from different fields
    ("takahashi nobody", set()),                                        # every word is required
    ("\u9ad8\u6a4b", {"JP-003"}),
    ("\uff41\uff4f\uff49\u3000\uff34\uff41\uff4b\uff41", {"JP-001"}),   # full-width letters and space
    ("%", {"JP-004"}), ("_", {"JP-004"}), ("100%_s", {"JP-004"}), ("!", set()), ("a.*i", set()), ("(", set()), ("\\", set()),
    ("zzz", set()), ("", ALL_CODES), ("   ", ALL_CODES),
])
def test_search_rule_on_payslips_and_employees(db, people, query, expected):
    page = service.list_payslips_page(db, people.id, page_size=1, search=query)
    assert page["total"] == len(expected)                               # the count follows the search, not the page
    slips = service.list_payslips_page(db, people.id, page_size=50, search=query)["items"]
    assert {i["employeeCode"] for i in slips} == expected
    assert {e.employee_code for e in service.get_employees(db, people.id, search=query)} == expected


@pytest.mark.parametrize("query", ["AOI@EXAMPLE", "engineer aoi", "analyst"])
def test_employee_search_covers_email_department_and_designation(db, people, query):
    assert {e.employee_code for e in service.get_employees(db, people.id, search=query)} == {"JP-001"}
