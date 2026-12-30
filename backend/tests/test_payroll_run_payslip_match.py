"""QA BUG-002: the payroll run's review row and the stored payslip show the same deductions.

BUG-002 (payslip lists PAYE, Health Surcharge and NIS, the run screen only PAYE) is a duplicate of BUG-001:
both read the same frozen engine result. This pins that, component by component."""
from datetime import date
from decimal import Decimal


def _tt_rows(org_id):
    from app.modules.payroll.models import ContributionRate, TaxSlab

    rates = [ContributionRate(organization_id=org_id, jurisdiction_country="TT", component_key=k, label=k,
                              employee_share="-", employer_share="-", total="-", flat_amount=Decimal(v))
             for k, v in {"tt_personal_allowance": "90000", "tt_health_surcharge_high": "8.25",
                          "tt_health_surcharge_low": "4.80", "tt_hs_monthly_threshold": "469.99",
                          "tt_hs_weekly_threshold": "109"}.items()]
    slabs = [TaxSlab(organization_id=org_id, jurisdiction_country="TT", min_amount=Decimal("0"),
                     max_amount=Decimal("1000000"), rate_pct=Decimal("25"), rate_label="25%", tax_formula="",
                     rule_type="MARGINAL_RATE"),
             TaxSlab(organization_id=org_id, jurisdiction_country="TT", min_amount=Decimal("13600"), max_amount=None,
                     rate_pct=Decimal("0"), rate_label="NIS", tax_formula="", rule_type="TT_NIS_CLASS",
                     filing_status="MONTHLY", flat_amount=Decimal("169.50"), adjustment_amount=Decimal("339.00"))]
    return rates, slabs


def test_tt_run_review_and_stored_payslip_match_component_by_component(db, organization, monkeypatch):
    """QA BUG-002 (a duplicate of BUG-001): the review (preview) row, the stored payslip item and the payslip
    deduction lines of the same TT employee agree on PAYE, NIS and Health Surcharge, to the cent."""
    from app.modules.payroll import service
    from tests.payslip_pdf_harness import render_payslip

    rates, slabs = _tt_rows(organization.id)
    item, _pdf, _text = render_payslip(db, organization, monkeypatch, "TT", ctc="240000", rates=rates, slabs=slabs)
    preview = service.preview_payroll_run(db, organization.id, [item.employee_id], "TT",
                                          date(2026, 11, 1), date(2026, 11, 30))["employees"][0]
    data, _i, _r = service.get_payslip_by_id(db, item.id, organization.id)
    _earnings, lines = service.payslip_line_items_coded(dict(data), "TT")
    by_code = {code: Decimal(str(amount)) for code, _label, amount in lines}

    pairs = [  # (component, review row, stored item, payslip line)
        ("PAYE", preview["monthlyTax"], item.tds, by_code["tds"]),
        ("NIS", preview["monthlySocialSecurity"], item.social_security, by_code["social_security"]),
        ("Health Surcharge", preview["monthlyPt"], item.professional_tax, by_code["professional_tax"]),
    ]
    for name, review_value, stored, line in pairs:
        assert Decimal(str(review_value)) == Decimal(stored) == line, name
    assert Decimal(str(preview["monthlyNet"])) == Decimal(item.net_pay)
    assert sum(by_code.values()) == Decimal(item.total_deductions)
    # the QA report's figures (Anil Ramsaran, TT$20,000)
    assert (by_code["tds"], by_code["social_security"], by_code["professional_tax"]) == (
        Decimal("3125.00"), Decimal("678.00"), Decimal("33.00"))


def test_tt_tax_band_label_uses_the_engines_taxable_income_after_the_allowance(db, organization, monkeypatch):
    """QA BUG-001 follow-up: the badge beside PAYE read '25%' for every TT employee, even where PAYE was 0.
    It now follows the income the engine actually taxed (after the TT$90,000 personal allowance)."""
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollEmployee

    rates, slabs = _tt_rows(organization.id)
    for r in rates:
        db.add(r)
    for s in slabs:
        db.add(s)
    db.commit()
    ids = {}
    for code, ctc in (("LOW", "72000"), ("BORDER", "96000"), ("HIGH", "240000")):   # 6,000 / 8,000 / 20,000 a month
        emp = PayrollEmployee(organization_id=organization.id, employee_code=code, name=code, country_code="TT",
                              ctc=Decimal(ctc), basic=Decimal(ctc) / 2, hra=Decimal(ctc) / 5,
                              date_of_joining=date(2024, 4, 1), date_of_birth=date(1990, 1, 1))
        db.add(emp)
        db.commit()
        ids[code] = emp.id
    out = service.preview_payroll_run(db, organization.id, list(ids.values()), "TT", date(2026, 11, 1), date(2026, 11, 30))
    rows = {r["employeeId"]: r for r in out["employees"]}
    assert rows[ids["LOW"]]["monthlyTax"] == 0.0 and rows[ids["LOW"]]["taxSlabRate"] == "0%"      # allowance covers it all
    assert rows[ids["BORDER"]]["monthlyTax"] == 125.0 and rows[ids["BORDER"]]["taxSlabRate"] == "25%"
    assert rows[ids["HIGH"]]["monthlyTax"] == 3125.0 and rows[ids["HIGH"]]["taxSlabRate"] == "25%"


def test_us_run_preview_matches_the_payslips_per_filing_status_and_state(db, organization, monkeypatch):
    """Bug 26 (2026-12-30): the run preview showed other federal and state tax than the payslips. The preview picked US
    rates once per country (no state, no W-4 filing status), so every employee got the last filing-status row (Head of
    Household standard deduction) and no state income tax. It now picks them as the run does; and the run's first
    employee of a new organisation no longer gets the Head of Household row either (rates read back after seeding)."""
    import app.core.code_generation as cg
    from app.modules.payroll import service
    from app.modules.payroll.models import CompanyComplianceDetails, PayrollEmployee, PayrollRun, PayslipItem, TaxSlab

    counter = {"n": 0}

    def fake(db_, organization_id, prefix, table, code_column, date_format=None, seq_width=3):
        counter["n"] += 1
        return f"G{prefix}{counter['n']:05d}"

    monkeypatch.setattr(cg, "generate_business_code", fake)
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country="US", name="Co", address="1 St"))
    for state, rate in (("CA", "9.3"), ("NY", "6.85")):
        db.add(TaxSlab(organization_id=None, jurisdiction_country="US", jurisdiction_state=state, min_amount=Decimal("0"),
                       max_amount=None, rate_pct=Decimal(rate), rate_label=f"{rate}%", tax_formula="marginal",
                       rule_type="MARGINAL_RATE"))
    people = [("E1", "128000", "CA", "SINGLE"), ("E2", "92000", "TX", "MFJ"), ("E3", "84000", "NY", "SINGLE"),
              ("E4", "42000", "FL", "HOH"), ("E5", "128000", "TX", "SINGLE")]
    emps = []
    for code, ctc, state, status in people:
        emp = PayrollEmployee(organization_id=organization.id, employee_code=code, name=code, country_code="US",
                              ctc=Decimal(ctc), basic=Decimal(ctc) / 2, hra=Decimal(ctc) / 5, department="Ops",
                              designation="Analyst", date_of_joining=date(2024, 4, 1), work_state=state,
                              w4_filing_status=status, bank_name="Bank", bank_account="123456789")
        db.add(emp)
        emps.append(emp)
    db.commit()
    ids = [e.id for e in emps]
    # Preview first, as the run wizard does, then the run for the same period and pay date.
    preview = service.preview_payroll_run(db, organization.id, ids, "US", date(2026, 10, 1), date(2026, 10, 31),
                                          pay_date=date(2026, 11, 1))
    rows = {r["employeeId"]: r for r in preview["employees"]}
    run = PayrollRun(organization_id=organization.id, period_label="2026-10", period_start=date(2026, 10, 1),
                     period_end=date(2026, 10, 31), pay_date=date(2026, 11, 1))
    db.add(run)
    db.commit()
    service.generate_payslips_for_run(db, run, organization.id)
    items = {i.employee_id: i for i in db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id)}

    for emp in emps:
        row, item = rows[emp.id], items[emp.id]
        assert Decimal(str(row["federalIncomeTax"])) == Decimal(item.federal_income_tax), emp.employee_code
        assert Decimal(str(row["stateIncomeTax"])) == Decimal(item.state_income_tax), emp.employee_code
        assert Decimal(str(row["monthlyTax"])) == Decimal(item.tds), emp.employee_code
        assert Decimal(str(row["monthlyNet"])) == Decimal(item.net_pay), emp.employee_code
    by_code = {e.employee_code: items[e.id] for e in emps}
    # State income tax only where the work state has one (California, New York here).
    assert by_code["E1"].state_income_tax > 0 and by_code["E3"].state_income_tax > 0
    assert by_code["E2"].state_income_tax == 0 and by_code["E4"].state_income_tax == 0
    # E1 (California, first in the run) and E5 (Texas) earn the same and are both Single: the same federal tax, so
    # the first employee of a new organisation got the Single standard deduction, not Head of Household.
    assert by_code["E1"].federal_income_tax == by_code["E5"].federal_income_tax
