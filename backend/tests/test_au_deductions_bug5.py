"""QA BUG 5: Australian employee deductions (PAYG, Medicare, STSL, child support) are calculated, persisted, exposed and itemised
consistently by the run preview, the persisted payslip and the payslip line builder.

Every coefficient below is SYNTHETIC test data (a deliberately round formula), NOT an ATO Schedule 1 / 8 figure: these tests prove
the wiring, the declarations and the reconciliation, not the statutory numbers. Lazy app.* imports (see tests/conftest.py)."""
from datetime import date
from decimal import Decimal as D

import pytest


def _slab(org_id, scale, rule, lo, hi, a, b):
    from app.modules.payroll.models import TaxSlab

    return TaxSlab(organization_id=org_id, jurisdiction_country="AU", min_amount=D(lo), max_amount=None if hi is None else D(hi),
                   rate_pct=D(a), flat_amount=D(b), rate_label="synthetic", tax_formula="", rule_type=rule, filing_status=scale)


@pytest.fixture()
def au_bands(db, organization):
    """Synthetic: PAYG = 0.20 x - 10 for every resident scale; STSL = 0.05 x for both families (so the numbers are easy to check)."""
    for scale in ("SCALE_1", "SCALE_2", "SCALE_3", "SCALE_5", "SCALE_6"):
        db.add(_slab(organization.id, scale, "AU_PAYG_COEFFICIENT", "0", None, "0.20", "10"))
    for family in ("STSL_CLAIMED_OR_FOREIGN", "STSL_NOT_CLAIMED"):
        db.add(_slab(organization.id, family, "AU_STSL_COEFFICIENT", "0", None, "0.05", "0"))
    db.commit()


def _employee(db, org_id, code, ctc="60000", **fields):
    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"Employee {code}", country_code="AU", ctc=D(ctc),
                          au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=True, **fields)
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _preview(db, org_id, emps):
    from app.modules.payroll import service

    return service.preview_payroll_run(db, org_id, [e.id for e in emps], "AU", date(2026, 8, 1), date(2026, 8, 31))


def _lines(row):
    return {l["code"]: l for l in row["auDeductionBreakdown"]}


# ── the breakdown helper (pure) ──────────────────────────────────────────

@pytest.mark.parametrize("scale,status", [("SCALE_5", "EXEMPT"), ("SCALE_6", "EXEMPT"), ("SCALE_2", "INCLUDED"),
                                           ("SCALE_1", "INCLUDED"), ("SCALE_3", "NOT_APPLICABLE"), ("SCALE_4", "NOT_APPLICABLE")])
def test_medicare_levy_status_follows_the_scale_and_is_never_a_separate_amount(scale, status):
    from app.modules.payroll.service import au_deduction_breakdown

    lines = {l["code"]: l for l in au_deduction_breakdown({"payg": {"scale": scale}}, D("100"), D("0"), D("0"), D("0"))}
    assert lines["medicare_levy"]["status"] == status and lines["medicare_levy"]["amount"] is None      # no double deduction
    assert "SCALE_" not in "".join(str(v) for l in lines.values() for v in l.values())                   # no raw internal code leaks


def test_stsl_status_distinguishes_not_declared_from_declared_below_threshold():
    from app.modules.payroll.service import au_deduction_breakdown

    undeclared = {l["code"]: l for l in au_deduction_breakdown({"payg": {"scale": "SCALE_2"}, "stsl": {"applicable": False}}, 1, 0, 0, 0)}
    declared_zero = {l["code"]: l for l in au_deduction_breakdown({"payg": {"scale": "SCALE_2"}, "stsl": {"applicable": True}}, 1, 0, 0, 0)}
    assert undeclared["stsl"]["status"] == "NOT_DECLARED" and declared_zero["stsl"]["status"] == "NOT_APPLICABLE"


# ── STSL: only when declared; fail closed when declared and unconfigured ─────

def test_stsl_is_charged_only_to_an_employee_with_a_declared_loan(db, organization, au_bands):
    plain = _employee(db, organization.id, "AU-NO-LOAN")
    loan = _employee(db, organization.id, "AU-LOAN", study_loan_plan="AU_HELP", study_loan_balance=D("20000"))
    rows = {r["employeeId"]: r for r in _preview(db, organization.id, [plain, loan])["employees"]}
    assert rows[plain.id]["monthlyStudyLoanDeduction"] == 0 and _lines(rows[plain.id])["stsl"]["status"] == "NOT_DECLARED"
    assert rows[loan.id]["monthlyStudyLoanDeduction"] > 0 and _lines(rows[loan.id])["stsl"]["status"] == "APPLICABLE"
    assert rows[loan.id]["monthlyStudyLoanDeduction"] == _lines(rows[loan.id])["stsl"]["amount"]


def test_a_declared_loan_with_no_schedule_8_band_blocks_instead_of_a_silent_zero(db, organization):
    for scale in ("SCALE_1", "SCALE_2"):                      # PAYG bands present, STSL bands absent
        db.add(_slab(organization.id, scale, "AU_PAYG_COEFFICIENT", "0", None, "0.20", "10"))
    db.commit()
    loan = _employee(db, organization.id, "AU-LOAN-NOBAND", study_loan_plan="AU_HELP", study_loan_balance=D("20000"))
    row = _preview(db, organization.id, [loan])["employees"][0]
    assert row["blocked"] is True and "STSL" in row["blockedReasonMessage"]


# ── declarations drive the scale ────────────────────────────────────────

def test_each_declaration_selects_its_scale_and_the_label_is_plain_english(db, organization, au_bands):
    from app.modules.payroll.models import PayrollEmployee

    cases = {
        "claimed": ({}, "Scale 2 (tax-free threshold)"),
        "no-tft": ({"au_tax_free_threshold_claimed": False}, "Scale 1 (no tax-free threshold)"),
        "foreign": ({"au_residency_status": "FOREIGN_RESIDENT"}, "Scale 3 (foreign resident)"),
        "full": ({"au_medicare_levy_exemption": "FULL"}, "Scale 5 (full Medicare exemption)"),
        "half": ({"au_medicare_levy_exemption": "HALF"}, "Scale 6 (half Medicare exemption)"),
        "no-tfn": ({"au_tfn_status": "NOT_PROVIDED"}, "Scale 4 (no TFN)"),
    }
    emps = {}
    for code, (override, _label) in cases.items():
        emp = _employee(db, organization.id, f"AU-{code}")
        for k, v in override.items():
            setattr(emp, k, v)
        db.commit()
        emps[code] = emp
    rows = {r["employeeId"]: r for r in _preview(db, organization.id, list(emps.values()))["employees"]}
    for code, (_o, label) in cases.items():
        assert rows[emps[code].id]["taxSlabRate"] == label, code
    no_tfn = rows[emps["no-tfn"].id]
    assert no_tfn["monthlyTax"] == float(D("5000") * D("47") / 100)     # Scale 4 resident rate is a flat percentage of earnings


# ── reconciliation: preview == persisted payslip == line builder ───────────

def test_preview_payslip_and_pdf_lines_reconcile_to_the_cent(db, organization, au_bands):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun
    from app.modules.payroll.schemas import PayrollRunPreviewEmployee, PayslipItemCreate

    emp = _employee(db, organization.id, "AU-RECON", ctc="144000", study_loan_plan="AU_HELP", study_loan_balance=D("20000"))
    service.create_court_ordered_deduction(db, organization.id, emp.id, "AUSTRALIA", "CHILD_SUPPORT_DEDUCTION_NOTICE",
                                           date(2026, 1, 1), fixed_deduction_amount=D("300"))
    preview = _preview(db, organization.id, [emp])["employees"][0]
    PayrollRunPreviewEmployee.model_validate(preview)                # the response_model keeps the AU fields
    assert preview["monthlyAuStatutoryDeductions"] == 300.0

    run = PayrollRun(organization_id=organization.id, period_label="AU", period_start=date(2026, 8, 1), period_end=date(2026, 8, 31),
                     pay_date=date(2026, 9, 1))
    db.add(run)
    db.commit()
    item = service.add_payslip_item(db, run.id, PayslipItemCreate(employee_id=emp.id, basic_salary=D("12000")), organization.id)
    db.commit()
    # one calculation, used everywhere
    assert float(item.tds) == preview["monthlyTax"] and float(item.study_loan_deduction) == preview["monthlyStudyLoanDeduction"]
    assert float(item.net_pay) == preview["monthlyNet"]
    parts = float(item.tds + item.medicare + item.study_loan_deduction + item.au_statutory_deductions_total)
    assert abs(float(item.total_deductions) - parts) < 0.005 and abs(float(item.gross_pay - item.total_deductions - item.net_pay)) < 0.005

    data = service._serialize_payslip(item, run, "AU")
    assert {l["code"]: l["amount"] for l in data["auDeductionBreakdown"]} == {l["code"]: l["amount"] for l in preview["auDeductionBreakdown"]}
    _earn, deductions = service.payslip_line_items(data, "AU")
    labels = [d[0] for d in deductions]
    assert "PAYG Withholding" in labels and "Study and Training Support Loan (STSL)" in labels
    assert "Child Support / Garnishee Orders" in labels
    assert abs(sum(float(d[1]) for d in deductions) - float(item.total_deductions)) < 0.005      # lines add up to Total Deductions


def test_zero_payg_is_explained_not_blank(db, organization, au_bands):
    from app.modules.payroll.service import au_deduction_breakdown

    payg = au_deduction_breakdown({"payg": {"scale": "SCALE_2"}}, D("0"), D("0"), D("0"), D("0"))[0]
    assert payg["status"] == "NOT_APPLICABLE" and "no withholding" in payg["basis"]
