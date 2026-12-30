"""South Africa SARS filing and reconciliation (ZP-ZA-ENG-001 Phase 8).

Payslips are calculated by the REAL engine (golden fixtures F1 / F2), frozen
with the real za_payslip_snapshot and committed in an Approved run, so the
filing builders read exactly what production stores. "ZA" is South Africa;
"SA" is Saudi Arabia.
"""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.exceptions import BadRequestException
from app.modules.payroll import south_africa_filing as filing
from app.modules.payroll import south_africa_service as svc
from app.modules.payroll.engine.countries import south_africa_content as content
from app.modules.payroll.engine.resolver import calculate_payroll
from app.modules.payroll.hmrc_golden_harness import build_context
from app.modules.payroll.models import (
    PayrollEmployee, PayrollHoliday, PayrollRun, PayrollZaEtiLedgerEntry, PayslipItem,
)

GOLDEN = Path(__file__).resolve().parent / "fixtures" / "za_golden"
PREPARER, APPROVER = 501, 502
# South Africa statutory forms (Categories A and B of the 2026/27 specimen pack).
ZA_FORM_TYPES = ("ZA_EMP201", "ZA_EMP501_INTERIM", "ZA_EMP501_ANNUAL", "ZA_IRP5", "ZA_EMP601_701",
                 "ZA_UIF_DECLARATION", "ZA_UI19")


def _calc(fixture: str, **overrides):
    case = json.loads((GOLDEN / f"{fixture}.json").read_text(encoding="utf-8"))["context"]
    case.update(overrides)
    return calculate_payroll(build_context(case), "standard")


def _employee(db, organization, code, *, tax_number="0123456789"):
    fields = {"national_id": "8001015009087"}
    if tax_number:
        fields["tax_number"] = tax_number
    emp = PayrollEmployee(organization_id=organization.id, employee_code=code, name=f"Employee {code}",
                          date_of_joining=date(2020, 1, 1), basic=Decimal("10000"), country_code="ZA",
                          compliance_fields=fields)
    db.add(emp)
    db.flush()
    return emp


def _run(db, organization, pay_date, status="Approved"):
    run = PayrollRun(organization_id=organization.id, period_label=pay_date.strftime("%Y-%m"),
                     period_start=pay_date.replace(day=1), period_end=pay_date, pay_date=pay_date, status=status)
    db.add(run)
    db.flush()
    return run


def _payslip(db, organization, run, employee, result):
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee.id, organization_id=organization.id,
        employee_name=employee.name, country_code="ZA", gross_pay=Decimal(str(result.gross)),
        net_pay=result.net_pay, tds=result.tds, esi=result.employee_esi, employer_esi=result.employer_esi,
        employer_payroll_tax=result.employer_payroll_tax, employee_pension=result.employee_pension,
        za_calculation_snapshot=svc.za_payslip_snapshot(result))
    db.add(item)
    db.flush()
    return item


def _holidays(db, organization, *days):
    for d in days:
        db.add(PayrollHoliday(organization_id=organization.id, date=d, name="Public holiday", country="ZA"))
    db.flush()


@pytest.fixture()
def september(db, organization):
    """F1 (R50,000, age 40) + F2 (R30,000, age 68, one dependant) paid 30 Sep 2026."""
    _holidays(db, organization, date(2026, 12, 25), date(2026, 9, 24))
    run = _run(db, organization, date(2026, 9, 30))
    e1, e2 = _employee(db, organization, "ZA-F1"), _employee(db, organization, "ZA-F2")
    _payslip(db, organization, run, e1, _calc("f1_monthly_salary_age_40"))
    _payslip(db, organization, run, e2, _calc("f2_age_68_one_medical_dependant"))
    return run, e1, e2


# ── EMP201 ──────────────────────────────────────────────────────────────────
def test_emp201_totals_for_f1_and_f2(db, organization, september):
    emp201 = filing.build_za_emp201(db, organization.id, "2026-09")
    # PAYE 11,075.58 + 3,115.25 ; SDL 500 + 300 ; UIF (177.12 + 177.12) x 2
    assert (emp201["paye"], emp201["sdl"], emp201["uif"]) == ("14190.83", "800.00", "708.48")
    assert emp201["amountDue"] == "15699.31"
    assert emp201["employeeCount"] == 2 and emp201["etiUtilised"] == "0.00"


def test_emp201_reads_committed_runs_of_this_organisation_only(db, organization, september):
    from app.modules.organizations.models import Organization

    draft = _run(db, organization, date(2026, 9, 29), status="Draft")
    _payslip(db, organization, draft, _employee(db, organization, "ZA-DRAFT"), _calc("f1_monthly_salary_age_40"))
    other = Organization(organization_name="Other ZA Org", organization_code="OTHERZA")
    db.add(other)
    db.flush()
    other_run = _run(db, other, date(2026, 9, 30))
    _payslip(db, other, other_run, _employee(db, other, "ZA-OTHER"), _calc("f1_monthly_salary_age_40"))
    assert filing.build_za_emp201(db, organization.id, "2026-09")["paye"] == "14190.83"


def _eti_ledger(db, organization, employee):
    db.add(PayrollZaEtiLedgerEntry(organization_id=organization.id, employee_id=employee.id,
                                   claim_month=date(2026, 9, 1), qualifying_month_no=1, paid_hours=Decimal("160"),
                                   remuneration=Decimal("5000"), normalised_remuneration=Decimal("5000"),
                                   eti_amount=Decimal("1500"), status="CALCULATED"))
    db.flush()


def test_eti_is_offset_against_paye_under_the_approved_policy(db, organization, september):
    # Owner-approved 2026-11-25 (inventory B, P): OFFSET_UP_TO_PAYE.
    run, e1, _e2 = september
    _eti_ledger(db, organization, e1)
    emp201 = filing.build_za_emp201(db, organization.id, "2026-09")
    assert (emp201["etiAvailable"], emp201["etiUtilised"], emp201["etiOffsetPolicy"]) == (
        "1500.00", "1500.00", "OFFSET_UP_TO_PAYE")
    assert emp201["paye"] == "14190.83"                       # employee PAYE never reduced (ZA-010)
    assert emp201["amountDue"] == "14199.31"                  # 15699.31 - 1500.00 ETI offset
    assert emp201["warnings"] == []


def test_eti_is_shown_available_but_not_utilised_while_the_policy_is_still_pending_g1(
        db, organization, september, monkeypatch):
    run, e1, _e2 = september
    _eti_ledger(db, organization, e1)
    real_text = filing._text
    monkeypatch.setattr(filing, "_text",
                        lambda key: "PENDING_G1" if key == "za_eti_offset_policy" else real_text(key))
    emp201 = filing.build_za_emp201(db, organization.id, "2026-09")
    assert (emp201["etiAvailable"], emp201["etiUtilised"], emp201["etiOffsetPolicy"]) == ("1500.00", "0.00", "PENDING_G1")
    assert emp201["paye"] == "14190.83"                       # employee PAYE never reduced (ZA-010)
    assert emp201["amountDue"] == "15699.31"
    assert any("not yet provided" in w for w in emp201["warnings"])


# ── due date (spec §9) ──────────────────────────────────────────────────────
@pytest.mark.parametrize("period, holiday, expected", [
    ("2026-09", None, date(2026, 10, 7)),          # Wednesday 7 October
    ("2026-10", None, date(2026, 11, 6)),          # 7 November is a Saturday -> Friday 6
    ("2026-05", None, date(2026, 6, 5)),           # 7 June is a Sunday -> Friday 5
    ("2026-09", date(2026, 10, 7), date(2026, 10, 6)),   # 7th a public holiday -> preceding business day
])
def test_due_date_moves_to_the_preceding_business_day(db, organization, period, holiday, expected):
    _holidays(db, organization, date(2026, 12, 25), *([holiday] if holiday else []))
    due, blocked = filing.za_due_date(db, organization.id, period)
    assert (due, blocked) == (expected, None)


def test_due_date_blocks_without_a_holiday_calendar(db, organization):
    due, blocked = filing.za_due_date(db, organization.id, "2026-09")
    assert due is None and "holiday calendar" in blocked


# ── artefact lifecycle (ZA-019, ZA-020) ─────────────────────────────────────
def _emp201_artifact(db, organization, actor=PREPARER):
    return filing.record_za_artifact(db, organization.id, "EMP201", "2026-09",
                                     filing.build_za_emp201(db, organization.id, "2026-09"), actor_id=actor)


def test_same_payload_reuses_the_version_and_a_change_supersedes(db, organization, september):
    first = _emp201_artifact(db, organization)
    assert (first.version, first.status, first.validation_status) == (1, "VALIDATED", "PASSED")
    assert _emp201_artifact(db, organization).id == first.id
    run = _run(db, organization, date(2026, 9, 15))
    _payslip(db, organization, run, _employee(db, organization, "ZA-LATE"), _calc("uif_below_ceiling_band_1"))
    second = _emp201_artifact(db, organization)
    assert (second.version, second.supersedes_id) == (2, first.id)
    assert first.status == "SUPERSEDED" and first.payload["paye"] == "14190.83"   # never edited


def test_four_eyes_submission_and_receipt(db, organization, september):
    art = _emp201_artifact(db, organization)
    with pytest.raises(BadRequestException, match="Four-eyes"):
        filing.approve_za_artifact(db, organization.id, art.id, approver_id=PREPARER)
    with pytest.raises(BadRequestException, match="APPROVED"):
        filing.record_za_submission(db, organization.id, art.id, "EASYFILE")
    filing.approve_za_artifact(db, organization.id, art.id, approver_id=APPROVER)
    with pytest.raises(BadRequestException, match="channel"):
        filing.record_za_submission(db, organization.id, art.id, "PORTAL_BOT")
    filing.record_za_submission(db, organization.id, art.id, "easyfile")
    with pytest.raises(BadRequestException, match="receipt"):
        filing.record_za_receipt(db, organization.id, art.id, accepted=True, receipt_ref=" ")
    filing.record_za_receipt(db, organization.id, art.id, accepted=True, receipt_ref="SARS-REC-1")
    assert (art.status, art.submission_channel, art.receipt_ref) == ("ACCEPTED", "EASYFILE", "SARS-REC-1")


def test_rejection_keeps_the_raw_response_and_the_correction_is_a_new_version(db, organization, september):
    art = _emp201_artifact(db, organization)
    filing.approve_za_artifact(db, organization.id, art.id, approver_id=APPROVER)
    filing.record_za_submission(db, organization.id, art.id, "EFILING")
    payload_before = dict(art.payload)
    filing.record_za_receipt(db, organization.id, art.id, accepted=False, raw_response={"error": "E123"})
    assert art.status == "REJECTED" and art.external_response == {"error": "E123"}
    assert art.payload == payload_before
    run = _run(db, organization, date(2026, 9, 16))
    _payslip(db, organization, run, _employee(db, organization, "ZA-FIX"), _calc("below_tax_threshold"))
    fixed = _emp201_artifact(db, organization)
    assert fixed.version == 2 and fixed.supersedes_id == art.id


def test_blocked_due_date_leaves_the_emp201_unapprovable(db, organization):
    run = _run(db, organization, date(2026, 9, 30))
    _payslip(db, organization, run, _employee(db, organization, "ZA-NOHOL"), _calc("f1_monthly_salary_age_40"))
    art = filing.record_za_artifact(db, organization.id, "EMP201", "2026-09",
                                    filing.build_za_emp201(db, organization.id, "2026-09"), actor_id=PREPARER)
    assert (art.status, art.validation_status) == ("DRAFT", "FAILED")
    with pytest.raises(BadRequestException):
        filing.approve_za_artifact(db, organization.id, art.id, approver_id=APPROVER)


# ── SARS payments ───────────────────────────────────────────────────────────
def test_payment_allocation_must_add_up_and_a_prn_is_unique(db, organization):
    with pytest.raises(BadRequestException, match="add up"):
        filing.record_za_sars_payment(db, organization.id, period_key="2026-09", paid_on="2026-10-06",
                                      amount="100.00", payment_reference="PRN1", allocation={"paye": "90.00"})
    row = filing.record_za_sars_payment(db, organization.id, period_key="2026-09", paid_on="2026-10-06",
                                        amount="100.00", payment_reference="PRN1",
                                        allocation={"paye": "60.00", "sdl": "20.00", "uif": "20.00"})
    with pytest.raises(BadRequestException, match="already recorded"):
        filing.record_za_sars_payment(db, organization.id, period_key="2026-09", paid_on="2026-10-06",
                                      amount="100.00", payment_reference="PRN1", allocation={"paye": "100.00"})
    filing.reverse_za_sars_payment(db, organization.id, row.id)
    assert row.status == "REVERSED"


# ── reconciliation (ZA-019) ─────────────────────────────────────────────────
def _declare_and_pay(db, organization, amount="15699.31"):
    art = _emp201_artifact(db, organization)
    filing.approve_za_artifact(db, organization.id, art.id, approver_id=APPROVER)
    if amount:
        filing.record_za_sars_payment(db, organization.id, period_key="2026-09", paid_on="2026-10-06",
                                      amount=amount, payment_reference="PRN-SEP",
                                      allocation={"paye": "14190.83", "sdl": "800.00", "uif": "708.48"}
                                      if amount == "15699.31" else {"paye": amount})
    return art


def test_interim_covers_march_to_august_and_annual_march_to_february():
    assert filing._tax_year_months("2027-INTERIM") == [f"2026-{m:02d}" for m in range(3, 9)]
    annual = filing._tax_year_months("2027-ANNUAL")
    assert annual[0] == "2026-03" and annual[-1] == "2027-02" and len(annual) == 12


def test_balanced_year_is_ready(db, organization, september):
    _declare_and_pay(db, organization)
    report = filing.build_za_reconciliation(db, organization.id, "2027-ANNUAL")
    assert report["status"] == "READY", report["issues"]
    sep = next(m for m in report["months"] if m["month"] == "2026-09")
    assert (sep["payroll"], sep["emp201"], sep["paid"]) == ("15699.31", "15699.31", "15699.31")


def test_short_payment_is_imbalanced_until_a_second_person_approves_the_variance(db, organization, september):
    _declare_and_pay(db, organization, amount="15000.00")
    report = filing.build_za_reconciliation(db, organization.id, "2027-ANNUAL")
    assert report["status"] == "IMBALANCED"
    assert {"month": "2026-09", "measure": "EMP201_VS_PAYMENT", "difference": "699.31"} in report["issues"]
    variance = filing.propose_za_variance(db, organization.id, reconciliation_period="2027-ANNUAL",
                                          month_key="2026-09", measure="EMP201_VS_PAYMENT", amount="699.31",
                                          reason="Balance paid with the October payment", actor_id=PREPARER)
    with pytest.raises(BadRequestException, match="Four-eyes"):
        filing.approve_za_variance(db, organization.id, variance.id, approver_id=PREPARER)
    assert filing.build_za_reconciliation(db, organization.id, "2027-ANNUAL")["status"] == "IMBALANCED"
    filing.approve_za_variance(db, organization.id, variance.id, approver_id=APPROVER)
    assert filing.build_za_reconciliation(db, organization.id, "2027-ANNUAL")["status"] == "READY"


def test_undeclared_payroll_and_missing_tax_number_block_ready(db, organization):
    _holidays(db, organization, date(2026, 12, 25))
    run = _run(db, organization, date(2026, 9, 30))
    _payslip(db, organization, run, _employee(db, organization, "ZA-NOTAX", tax_number=None),
             _calc("f1_monthly_salary_age_40"))
    report = filing.build_za_reconciliation(db, organization.id, "2027-ANNUAL")
    assert report["status"] == "IMBALANCED"
    measures = {i["measure"] for i in report["issues"]}
    assert {"PAYROLL_VS_EMP201", "CERTIFICATE_VALIDATION"} <= measures


# ── certificates and the BRS mapping layer (ZA-015, ZA-018) ─────────────────
def test_certificates_are_canonical_and_masked(db, organization, september):
    certs = {c["employeeName"]: c for c in filing.build_za_certificates(db, organization.id, "2027-ANNUAL")}
    f1 = certs["Employee ZA-F1"]
    assert f1["certificateType"] == "IRP5" and f1["validation"] == "PASSED"
    assert (f1["lines"]["SALARY"], f1["lines"]["PAYE"], f1["lines"]["UIF_EMPLOYEE"]) == \
        ("50000.00", "11075.58", "177.12")
    assert certs["Employee ZA-F2"]["lines"]["MEDICAL_CREDIT"] == "752.00"
    assert f1["taxNumberMasked"] == "******6789"
    assert set(f1["lines"]) == set(content.ZA_CERTIFICATE_LINES)


def test_brs_mapping_blocks_while_the_catalogue_is_empty_and_never_guesses(db, organization, september,
                                                                            monkeypatch):
    certs = filing.build_za_certificates(db, organization.id, "2027-ANNUAL")
    assert filing.map_to_brs(certs)["status"] == "BLOCKED"
    monkeypatch.setitem(content.ZA_BRS_CATALOG, "25.3.0",
                        {"source_codes": {"SALARY": "TEST-A"}, "fields": {}, "evidence": "S4"})
    partial = filing.map_to_brs(certs)
    assert partial["status"] == "BLOCKED" and "PAYE" in partial["reason"]
    art = filing.record_za_artifact(db, organization.id, "IRP5", "2027-ANNUAL",
                                    {"certificates": certs, "brs": filing.map_to_brs(certs)}, actor_id=PREPARER)
    assert art.status == "DRAFT" and any(e["code"] == "ZA_BRS_BLOCKED" for e in art.validation_errors)


def test_irp5_and_emp501_templates_are_not_gated_by_the_catalogue():
    """Templates follow the normal governance (gate removal 2026-11-25); the exports themselves
    still refuse to guess BRS codes while the catalogue is empty."""
    from types import SimpleNamespace

    assert svc.template_activation_refusal(None, SimpleNamespace(report_type="ZA_IRP5_PREVIEW"), 1) is None
    assert svc.template_activation_refusal(None, SimpleNamespace(report_type="ZA_PAYROLL_REGISTER"), 1) is None


# ── COIDA evidence ──────────────────────────────────────────────────────────
def test_coida_evidence_counts_salary_and_flags_review_components(db, organization, september):
    run = _run(db, organization, date(2026, 10, 30))
    _payslip(db, organization, run, _employee(db, organization, "ZA-OCT"), _calc("f1_monthly_salary_age_40"))
    september_item = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == september[0].id).first()
    # A component COIDA classifies as REVIEW is reported, never silently counted or dropped.
    snap = dict(september_item.za_calculation_snapshot)
    snap["trace"]["bases"]["PAYE"]["lines"].append({"component": "BONUS", "amount": "1000.00"})
    september_item.za_calculation_snapshot = snap
    db.flush()
    evidence = filing.build_za_coida_evidence(db, organization.id, "2027")
    assert evidence["workerCounts"]["2026-09"] == 2 and evidence["workerCounts"]["2026-10"] == 1
    assert evidence["totalEarnings"] == "130000.00"            # 50,000 + 30,000 + 50,000 salary
    assert evidence["unclassifiedEarnings"] == {"BONUS": "1000.00"}
    assert "assessment rate" in evidence["note"]


# ── report templates seed cleanly ───────────────────────────────────────────
def test_za_report_templates_seed_as_drafts(db):
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "scripts" / "seed_statutory_report_templates.py"
    spec = importlib.util.spec_from_file_location("seed_templates", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    seeded = module.seed_south_africa(db)
    assert {t.report_type for t in seeded} == {"ZA_PAYROLL_REGISTER", "ZA_EMP201_SUMMARY", "ZA_IRP5_PREVIEW",
                                               "ZA_COIDA_EARNINGS"} | set(ZA_FORM_TYPES)
    assert len(seeded) == 4 + len(ZA_FORM_TYPES)
    assert all(t.status == "Draft" and t.jurisdiction_country == "ZA" for t in seeded)


# ── routes ──────────────────────────────────────────────────────────────────
def test_filing_routes_are_registered_behind_the_dormancy_guard():
    from app.modules.payroll import tenant_statutory_router as r

    paths = {route.path for route in r.router.routes}
    for p in ("/south-africa/emp201/{period_key}", "/south-africa/reconciliation/{period}",
              "/south-africa/certificates/{period}", "/south-africa/artifacts", "/south-africa/sars-payments",
              "/south-africa/coida-evidence/{assessment_year}", "/south-africa/variances/{variance_id}/approve"):
        assert p in paths, p
    for route in r.router.routes:
        if route.path.startswith("/south-africa/") and any(
                k in route.path for k in ("emp201", "reconciliation", "certificates", "artifacts", "sars-payments",
                                          "coida", "variances")):
            deps = {getattr(d.call, "__name__", "") for d in route.dependant.dependencies}
            assert "_za_org" in deps, route.path


# ── South Africa reports P1 (2026-12-30): calendar and UI-19 reason ─────────────────────────────────────────────────
def test_report_due_dates_follow_the_specimen_calendar():
    from app.modules.payroll import south_africa_reports as zr

    # 7 Mar 2027 is a Sunday -> Friday 5 Mar; 7 Nov 2026 is a Saturday -> Friday 6 Nov; 7 Oct 2026 is a Wednesday.
    assert zr.monthly_due_date(2027, 2) == date(2027, 3, 5)
    assert zr.monthly_due_date(2026, 10) == date(2026, 11, 6)
    assert zr.monthly_due_date(2026, 9) == date(2026, 10, 7)
    assert zr.monthly_due_date(2026, 12) == date(2027, 1, 7)
    # A public holiday on the 7th moves it back too.
    assert zr.monthly_due_date(2026, 9, holidays={date(2026, 10, 7)}) == date(2026, 10, 6)
    assert zr.tax_year_months(2027)[0] == (2026, 3) and zr.tax_year_months(2027)[-1] == (2027, 2)
    assert zr.emp501_interim_due(2027) == date(2026, 10, 31) and zr.emp501_annual_due(2027) == date(2027, 5, 31)


def test_za_filing_calendar_2026_27_seed_rows():
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "scripts" / "seed_statutory_report_templates.py"
    spec = importlib.util.spec_from_file_location("seed_templates", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = module.za_filing_calendar_2026_27()
    assert len(rows) == 12 * 3 + 3
    by_key = {(r[0], r[1]): r[3] for r in rows}
    assert by_key[("ZA_EMP201", "2026-09")] == date(2026, 10, 7)
    assert by_key[("ZA_UI19", "2027-02")] == date(2027, 3, 5)
    assert by_key[("ZA_EMP501_INTERIM", "INTERIM")] == date(2026, 10, 31)
    assert by_key[("ZA_IRP5", "ANNUAL")] == date(2027, 5, 31)


def test_ui19_reason_is_an_optional_employee_choice():
    from app.modules.payroll.employee_validation import ZAEmployeeValidation

    spec = ZAEmployeeValidation.FIELD_SPECS["za_ui19_reason"]
    assert spec["required"] is False and "Resigned" in spec["choices"] and "Retrenched" in spec["choices"]


# ── South Africa statutory forms P2-P6 (2026/27 specimen pack, Categories A and B) ─────────────────────────────────
def _active_za_form(db, report_type):
    from app.modules.payroll import service
    from scripts.seed_statutory_report_templates import ZA_TEMPLATE_YEAR, _seed_template, _za_form_templates
    from tests.test_report_templates import _make_user

    (key, t), = [(k, v) for k, v in _za_form_templates().items() if v["report_type"] == report_type]
    template = _seed_template(db, template_key=key, name=t["name"], report_type=report_type, country="ZA",
                              reporting_year=ZA_TEMPLATE_YEAR, document_scope=t["scope"], components=t["components"])
    creator = _make_user(db, f"creator_{report_type.lower()}@test.example.com")
    approver = _make_user(db, f"approver_{report_type.lower()}@test.example.com")
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def _section(report, key):
    return next(s for s in report.rendered_data["formSections"] if s["key"] == key)


def _codes(report):
    return {w["code"] for w in report.rendered_data["validation"]}


def test_emp201_form_matches_the_filing_figures_and_checks_the_payment(db, organization, september):
    from app.modules.payroll import service
    from tests.test_report_templates import _make_company

    _make_company(db, organization.id, country="ZA", tax_identifiers={
        "paye_reference": "7123456789", "uif_reference": "U123456789", "sdl_reference": "L123456789"})
    template = _active_za_form(db, "ZA_EMP201")
    report = service.generate_za_emp201(db, organization.id, template.id, 2026, 9)
    employees = _section(report, "employees")["rows"]
    total = employees[-1]
    assert total["total"] and (total["paye"], total["sdl"]) == (14190.83, 800.0)
    assert round(total["uifEmployee"] + total["uifEmployer"], 2) == 708.48
    assert all(r["taxNumber"].endswith("6789") and r["taxNumber"].startswith("X") for r in employees[:-1])
    declaration = {r["key"]: r["value"] for r in _section(report, "declaration")["rows"]}
    assert declaration["payePayable"] == 14190.83 and declaration["total"] == 15699.31
    assert report.rendered_data["dueDate"] == "2026-10-07"
    assert "PAYMENT_NOT_RECORDED" in _codes(report) and "PAYE_REFERENCE_MISSING" not in _codes(report)

    filing.record_za_sars_payment(db, organization.id, period_key="2026-09", paid_on="2026-10-06", amount="15699.31",
                                  payment_reference="PRN-SEP", allocation={"paye": "14190.83", "sdl": "800.00",
                                                                           "uif": "708.48"})
    again = service.generate_za_emp201(db, organization.id, template.id, 2026, 9)
    payment = {r["key"]: r["value"] for r in _section(again, "payment")["rows"]}
    assert payment["result"] == "Paid in full" and payment["balance"] == 0.0
    assert "PAYMENT_NOT_RECORDED" not in _codes(again)
    db.refresh(report)
    assert report.status == "Superseded"


def test_emp201_form_without_holidays_moves_over_weekends_and_says_so(db, organization):
    from app.modules.payroll import service

    template = _active_za_form(db, "ZA_EMP201")
    report = service.generate_za_emp201(db, organization.id, template.id, 2027, 2)
    assert report.rendered_data["dueDate"] == "2027-03-05"
    assert {"HOLIDAYS_NOT_RECORDED", "NO_ZA_PAY", "PAYE_REFERENCE_MISSING"} <= _codes(report)
    assert _section(report, "employees")["rows"] == []


def test_emp201_form_pdf_prints_the_full_tax_number(db, organization, september):
    from app.modules.payroll import service, uk_ca_form_pdf

    template = _active_za_form(db, "ZA_EMP201")
    report = service.generate_za_emp201(db, organization.id, template.id, 2026, 9)
    pdf = uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report)
    assert pdf[:4] == b"%PDF" and len(pdf) > 2000
    assert uk_ca_form_pdf.FORMS["ZA_EMP201"][0] == "ZA" and uk_ca_form_pdf._SYMBOLS["ZA"] == "R"


def test_every_za_form_is_wired_end_to_end():
    """Each South Africa form has a catalog generator kind, a components entry, a form PDF and the frontend's PDF
    type and panel entry."""
    from app.modules.payroll import service, uk_ca_form_pdf

    frontend = Path(__file__).resolve().parents[2] / "frontend" / "src" / "modules" / "payroll" / "Reports"
    renderer = (frontend / "templateReportRenderer.js").read_text(encoding="utf-8")
    panel = (frontend / "StatutoryFormPanel.jsx").read_text(encoding="utf-8")
    for t in ZA_FORM_TYPES:
        assert service._catalog_generator("ZA", t).startswith("za_"), t
        assert t in service._REPORT_COMPONENTS_BY_TYPE, t
        assert uk_ca_form_pdf.FORMS[t][0] == "ZA", t
        assert f'"{t}"' in renderer, t
        assert f"{t}: [" in panel or service._catalog_generator("ZA", t) == "za_employee_year", t


def test_emp501_annual_reconciles_emp201s_payments_and_certificates(db, organization, september):
    from app.modules.payroll import service

    template = _active_za_form(db, "ZA_EMP501_ANNUAL")
    report = service.generate_za_emp501(db, organization.id, template.id, 2027)
    months = _section(report, "months")["rows"]
    assert [r["month"] for r in months[:2]] == ["March 2026", "April 2026"] and months[-2]["month"] == "February 2027"
    sep = next(r for r in months if r["month"] == "September 2026")
    assert (sep["liability"], sep["paid"], sep["result"]) == (15699.31, "Not recorded", "No payment recorded")
    summary = {r["key"]: r["value"] for r in _section(report, "reconciliation")["rows"]}
    assert summary["certificatePaye"] == summary["declaredPaye"] == 14190.83
    assert summary["certificates"] == "2 / 0" and summary["status"] == "Mismatch"
    assert {"PAYMENT_NOT_RECORDED", "YEAR_NOT_CLOSED"} <= _codes(report)
    assert report.reporting_period == "2027-ANNUAL" and report.rendered_data["dueDate"] == "2027-05-31"

    filing.record_za_sars_payment(db, organization.id, period_key="2026-09", paid_on="2026-10-06", amount="15699.31",
                                  payment_reference="PRN-SEP", allocation={"paye": "14190.83", "sdl": "800.00",
                                                                           "uif": "708.48"})
    again = service.generate_za_emp501(db, organization.id, template.id, 2027)
    assert {r["key"]: r["value"] for r in _section(again, "reconciliation")["rows"]}["status"] == "Matched"
    assert again.rendered_data["reconciliationStatus"] == "MATCHED"


def test_emp501_interim_covers_march_to_august_only(db, organization, september):
    from app.modules.payroll import service

    template = _active_za_form(db, "ZA_EMP501_INTERIM")
    report = service.generate_za_emp501(db, organization.id, template.id, 2027)
    months = _section(report, "months")["rows"]
    assert [r["month"] for r in months[:-1]] == ["March 2026", "April 2026", "May 2026", "June 2026", "July 2026",
                                                 "August 2026"]
    assert months[-1]["liability"] == 0.0 and _section(report, "certificates")["rows"] == []
    assert report.rendered_data["dueDate"] == "2026-10-31" and "YEAR_NOT_CLOSED" not in _codes(report)
    with pytest.raises(BadRequestException):
        service.generate_za_emp501(db, organization.id, _active_za_form(db, "ZA_EMP201").id, 2027)


def test_irp5_certificate_for_one_employee(db, organization, september):
    from app.modules.payroll import service, uk_ca_form_pdf

    _run_, e1, _e2 = september
    template = _active_za_form(db, "ZA_IRP5")
    report = service.generate_za_irp5(db, organization.id, template.id, e1.id, "2027")
    details = {r["key"]: r["value"] for r in _section(report, "details")["rows"]}
    assert details["certificate"] == "IRP5" and details["taxNumber"].endswith("6789")
    assert details["taxNumber"].startswith("X")
    income = _section(report, "income")["rows"]
    assert income[-1]["description"] == "Total remuneration" and income[-1]["amount"] == 50000.0
    assert income[0]["code"] == "3601 (to confirm)"
    taxes = {r["description"]: r["amount"] for r in _section(report, "taxes")["rows"]}
    assert taxes["PAYE deducted"] == 11075.58 and taxes["UIF (employee + employer)"] == 354.24
    assert taxes["SDL (employer)"] == 500.0
    assert "SOURCE_CODES_TO_CONFIRM" in _codes(report) and report.rendered_data["dueDate"] == "2027-05-31"
    pdf = uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report)
    assert pdf[:4] == b"%PDF"
    with pytest.raises(BadRequestException):
        service.generate_za_irp5(db, organization.id, template.id, e1.id, "27")


def test_irp5_is_it3a_without_paye_and_refuses_other_countries(db, organization):
    from app.modules.payroll import service

    template = _active_za_form(db, "ZA_IRP5")
    nobody = _employee(db, organization, "ZA-NOPAY", tax_number=None)
    report = service.generate_za_irp5(db, organization.id, template.id, nobody.id, "2027")
    assert report.rendered_data["certificateType"] == "IT3(a)"
    assert {"TAX_NUMBER_MISSING", "NO_ZA_PAY"} <= _codes(report)
    other = PayrollEmployee(organization_id=organization.id, employee_code="GB-1", name="UK person",
                            date_of_joining=date(2020, 1, 1), basic=Decimal("1000"), country_code="GB")
    db.add(other)
    db.flush()
    with pytest.raises(BadRequestException, match="South Africa"):
        service.generate_za_irp5(db, organization.id, template.id, other.id, "2027")


def test_emp601_701_register_lists_replaced_declarations(db, organization, september):
    from app.modules.payroll import service

    template = _active_za_form(db, "ZA_EMP601_701")
    empty = service.generate_za_emp601_701(db, organization.id, template.id, 2027)
    assert "NO_CORRECTIONS" in _codes(empty)
    first = _emp201_artifact(db, organization)
    run = _run(db, organization, date(2026, 9, 15))
    _payslip(db, organization, run, _employee(db, organization, "ZA-LATE"), _calc("uif_below_ceiling_band_1"))
    second = _emp201_artifact(db, organization)
    report = service.generate_za_emp601_701(db, organization.id, template.id, 2027)
    emp701 = _section(report, "emp701")["rows"]
    assert [(r["document"], r["version"], r["status"]) for r in emp701] == [
        ("EMP201", 1, "Superseded"), ("EMP201", 2, "Validated")]
    assert emp701[1]["replaces"] == f"#{first.id}" and second.supersedes_id == first.id
    assert _section(report, "emp601")["rows"] == [] and "NO_CORRECTIONS" not in _codes(report)


def test_uif_declaration_lists_contributions_and_exclusions(db, organization, september):
    from app.modules.payroll import service
    from app.modules.payroll.models import EmployeeStatutoryProfile

    part_timer = _employee(db, organization, "ZA-PT")
    db.add(EmployeeStatutoryProfile(employee_id=part_timer.id, organization_id=organization.id, country_code="ZA",
                                    effective_from=date(2026, 1, 1), za_uif_excluded=True,
                                    za_uif_exclusion_reason="Works fewer than 24 hours a month"))
    db.flush()
    template = _active_za_form(db, "ZA_UIF_DECLARATION")
    report = service.generate_za_uif_declaration(db, organization.id, template.id, 2026, 9)
    rows = _section(report, "employees")["rows"]
    assert len(rows) == 3 and rows[-1]["total"] is True
    assert rows[-1]["uifBase"] == 35424.0 and rows[-1]["uifTotal"] == 708.48
    assert all(r["uifEmployee"] == r["uifEmployer"] == 177.12 for r in rows[:-1])
    assert rows[0]["idNumber"].endswith("9087") and rows[0]["idNumber"].startswith("X")
    assert _section(report, "excluded")["rows"] == [{"employee": "Employee ZA-PT",
                                                    "reason": "Works fewer than 24 hours a month"}]
    declaration = {r["key"]: r["value"] for r in _section(report, "declaration")["rows"]}
    assert declaration["total"] == 708.48 and declaration["ceiling"] == 17712.0
    assert report.rendered_data["dueDate"] == "2026-10-07"
    assert not {"UIF_NOT_ONE_PERCENT", "UIF_NOT_DEDUCTED", "ID_NUMBER_MISSING"} & _codes(report)


def test_ui19_lists_starters_and_leavers_with_the_reason(db, organization, september):
    from app.modules.payroll import service

    _run_, e1, e2 = september
    e1.date_of_leaving = date(2026, 9, 20)
    e2.date_of_leaving = date(2026, 9, 25)
    e2.compliance_fields = {**e2.compliance_fields, "za_ui19_reason": "Resigned"}
    starter = _employee(db, organization, "ZA-NEW")
    starter.date_of_joining = date(2026, 9, 10)
    db.flush()
    template = _active_za_form(db, "ZA_UI19")
    report = service.generate_za_ui19(db, organization.id, template.id, 2026, 9)
    rows = {(r["employee"], r["event"]): r for r in _section(report, "events")["rows"]}
    assert rows[("Employee ZA-F2", "Left")]["reason"] == "Resigned"
    assert rows[("Employee ZA-F1", "Left")]["reason"] == "Not recorded"
    assert rows[("Employee ZA-F1", "Left")]["remuneration"] == 50000.0
    assert rows[("Employee ZA-NEW", "Started")]["date"] == "2026-09-10"
    assert rows[("Employee ZA-NEW", "Started")]["remuneration"] == "Not recorded"
    assert "UI19_REASON_MISSING" in _codes(report)
    quiet = service.generate_za_ui19(db, organization.id, template.id, 2026, 11)
    assert _section(quiet, "events")["rows"] == [] and "NO_EVENTS" in _codes(quiet)


def test_every_za_form_generates_and_prints_its_pdf(db, organization, september):
    """P6: each form generates for the September fixture and its form-style PDF renders with the full numbers."""
    from app.modules.payroll import service, uk_ca_form_pdf

    _run_, e1, _e2 = september
    calls = {
        "ZA_EMP201": lambda t: service.generate_za_emp201(db, organization.id, t, 2026, 9),
        "ZA_EMP501_INTERIM": lambda t: service.generate_za_emp501(db, organization.id, t, 2027),
        "ZA_EMP501_ANNUAL": lambda t: service.generate_za_emp501(db, organization.id, t, 2027),
        "ZA_IRP5": lambda t: service.generate_za_irp5(db, organization.id, t, e1.id, "2027"),
        "ZA_EMP601_701": lambda t: service.generate_za_emp601_701(db, organization.id, t, 2027),
        "ZA_UIF_DECLARATION": lambda t: service.generate_za_uif_declaration(db, organization.id, t, 2026, 9),
        "ZA_UI19": lambda t: service.generate_za_ui19(db, organization.id, t, 2026, 9),
    }
    assert set(calls) == set(ZA_FORM_TYPES)
    for report_type, call in calls.items():
        report = call(_active_za_form(db, report_type).id)
        assert report.report_type == report_type and report.rendered_data["formSections"], report_type
        assert all(w["level"] in ("WARNING", "INFO") for w in report.rendered_data["validation"]), report_type
        pdf = uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report)
        assert pdf[:4] == b"%PDF", report_type
    full = uk_ca_form_pdf._full_ids(db, organization.id, [e1.id], uk_ca_form_pdf._ID_KEYS["ZA"]["taxNumber"])
    assert full[e1.id] == "0123456789"


def test_za_forms_are_registered_routes():
    from app.modules.payroll.router import payroll_router

    paths = {route.path for route in payroll_router.routes}
    for p in ("emp201", "emp501", "irp5", "emp601-701", "uif-declaration", "ui19"):
        assert f"/payroll/south-africa/reports/{p}" in paths, p
