"""Ireland, 2026-12-04: employee-level fallbacks instead of blanket blocks.

Every Irish employee of "ireland zoiko inc" was blocked with IE_EMERGENCY_WEEK_MISSING: they all have a PPSN and no
Revenue RPN, so the Emergency basis applies and the engine wanted a week counter nobody records. Now:
- emergency week = weeks already paid on the Emergency basis this tax year (committed payroll) + 1, shown as a warning;
- no NAERSA MyFutureFund status = NOT_ENROLLED (no deduction), shown as a warning;
- no contracted hours = the minimum-wage check is skipped, shown as a warning.
Mandatory statutory facts (PRSI class, ...) still block, but only that employee. Synthetic identifiers only.
"""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.modules.payroll import service
from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayrollYtdAccumulator, PayslipItem

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))
BASE_FACTS = {"ppsn": "1234567T", "prsi_class": "A1", "contracted_weekly_hours": "39"}


def _employee(db, org, code, facts, ctc="60000"):
    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code="IE",
                          ctc=Decimal(ctc), date_of_joining=date(2025, 1, 6), date_of_birth=date(1990, 5, 1),
                          compliance_fields=dict(facts))
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _preview(db, org, emps):
    return service.preview_payroll_run(db, org.id, [e.id for e in emps], "IE", *PERIOD, pay_date=PERIOD[1])


def _row(result, emp):
    return next(r for r in result["employees"] if r["employeeId"] == emp.id)


def test_ppsn_without_rpn_is_calculated_at_derived_emergency_week_1_with_warnings(db, organization):
    emp = _employee(db, organization, "IE-1", BASE_FACTS)

    row = _row(_preview(db, organization, [emp]), emp)

    assert not row.get("blocked"), row.get("blockedReasonMessage")
    assert Decimal(str(row["monthlyTax"])) > 0
    joined = " | ".join(row["warnings"])
    assert "emergency week 1 derived" in joined
    assert "MyFutureFund" in joined and "NOT_ENROLLED" in joined


def test_the_emergency_week_follows_weeks_already_paid_on_the_emergency_basis(db, organization):
    emp = _employee(db, organization, "IE-2", BASE_FACTS)
    run = PayrollRun(organization_id=organization.id, period_label="2026-10", period_start=date(2026, 10, 1),
                     period_end=date(2026, 10, 31), pay_date=date(2026, 10, 31))
    db.add(run)
    db.commit()
    slip = PayslipItem(payroll_run_id=run.id, employee_id=emp.id, organization_id=organization.id,
                       employee_name=emp.name, country_code="IE", basic_salary=Decimal("5000"),
                       gross_pay=Decimal("5000"), net_pay=Decimal("4000"), total_deductions=Decimal("1000"))
    db.add(slip)
    db.commit()
    committed = SimpleNamespace(ie_paye_basis="EMERGENCY", ie_prsi_contribution_weeks=Decimal("4.33"), ie_ytd_after=None)

    service._upsert_ie_ytd_accumulator(db, emp.id, organization.id, date(2026, 10, 31), committed, payslip_id=slip.id)
    db.commit()

    facts = service._resolve_ie_calc_inputs(db, organization.id, emp, PERIOD[1])["ireland_employee"]
    assert facts["emergency_week"] == 5                                    # 4.33 weeks paid -> week 5
    assert "derived week 5" in facts["emergency_reason"]


def test_a_preview_never_advances_the_emergency_counter(db, organization):
    emp = _employee(db, organization, "IE-3", BASE_FACTS)
    _preview(db, organization, [emp])
    _preview(db, organization, [emp])

    assert db.query(PayrollYtdAccumulator).filter(PayrollYtdAccumulator.employee_id == emp.id).count() == 0
    assert service._resolve_ie_calc_inputs(db, organization.id, emp, PERIOD[1])["ireland_employee"]["emergency_week"] == 1


def test_a_declared_emergency_week_wins_over_the_derived_one(db, organization):
    emp = _employee(db, organization, "IE-4", {**BASE_FACTS, "emergency_week": "3"})

    facts = service._resolve_ie_calc_inputs(db, organization.id, emp, PERIOD[1])["ireland_employee"]

    assert facts["emergency_week"] == "3"
    assert not any("Emergency tax" in n for n in facts["derived_notes"])


def test_a_declared_myfuturefund_status_is_used_without_a_warning(db, organization):
    emp = _employee(db, organization, "IE-5", {**BASE_FACTS, "myfuturefund_status": "ENROLLED"})

    row = _row(_preview(db, organization, [emp]), emp)

    assert not row.get("blocked")
    assert not any("MyFutureFund" in w for w in row["warnings"])


def test_missing_hours_skips_the_minimum_wage_check_but_a_breach_still_blocks(db, organization):
    no_hours = _employee(db, organization, "IE-6", {k: v for k, v in BASE_FACTS.items() if k != "contracted_weekly_hours"})
    underpaid = _employee(db, organization, "IE-7", {**BASE_FACTS, "contracted_weekly_hours": "39"}, ctc="12000")

    result = _preview(db, organization, [no_hours, underpaid])

    assert not _row(result, no_hours).get("blocked")
    assert any("Minimum-wage check skipped" in w for w in _row(result, no_hours)["warnings"])
    assert _row(result, underpaid)["blockedReasonCode"] == "IE_NMW_BREACH"


def test_one_employee_missing_a_mandatory_fact_does_not_stop_the_others(db, organization):
    ok = _employee(db, organization, "IE-8", BASE_FACTS)
    no_prsi = _employee(db, organization, "IE-9", {k: v for k, v in BASE_FACTS.items() if k != "prsi_class"})

    result = _preview(db, organization, [ok, no_prsi])

    assert not _row(result, ok).get("blocked")
    assert _row(result, no_prsi)["blockedReasonCode"] == "IE_PRSI_CLASS_MISSING"
    assert result["totals"]["count"] == 1
    assert Decimal(str(result["totals"]["totalGross"])) == Decimal(str(_row(result, ok)["monthlyGross"]))


def test_rows_of_other_countries_carry_no_warnings(db, organization):
    emp = PayrollEmployee(organization_id=organization.id, employee_code="IN-1", name="Emp IN", country_code="IN",
                          ctc=Decimal("1200000"), date_of_joining=date(2025, 1, 6))
    db.add(emp)
    db.commit()

    row = service.preview_payroll_run(db, organization.id, [emp.id], "IN", *PERIOD, pay_date=PERIOD[1])["employees"][0]

    assert row.get("warnings", []) == []


# ── readiness tells the truth for Ireland ───────────────────────────────────

def _readiness(db, org, emps):
    from app.modules.payroll.readiness import payroll_readiness

    return payroll_readiness(db, org.id, "IE", PERIOD, employee_ids=[e.id for e in emps])


def test_readiness_lists_an_irish_employee_without_a_prsi_class(db, organization):
    ok = _employee(db, organization, "IE-R1", BASE_FACTS)
    no_prsi = _employee(db, organization, "IE-R2", {k: v for k, v in BASE_FACTS.items() if k != "prsi_class"})

    result = _readiness(db, organization, [ok, no_prsi])

    keys = {(f["employeeId"], f["key"]) for f in result["employees"]}
    assert (no_prsi.id, "ie.employee.prsi_class") in keys
    assert not any(emp_id == ok.id for emp_id, _k in keys)


def test_readiness_does_not_report_values_that_are_derived(db, organization):
    """Emergency week, MyFutureFund status and hours are derived / skipped with a warning, so they are never 'missing'."""
    emp = _employee(db, organization, "IE-R3", {"ppsn": "1234567T", "prsi_class": "A1"})

    result = _readiness(db, organization, [emp])

    assert result["employees"] == []
