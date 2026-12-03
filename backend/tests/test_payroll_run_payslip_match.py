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
