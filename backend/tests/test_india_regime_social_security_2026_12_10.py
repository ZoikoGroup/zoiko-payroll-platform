"""India: the tax regime (Old / New) never drops PF / ESI, and the run preview equals the saved payslip
(owner decision 2026-12-10).

Production pack IN-PAYROLL-FY2026-27 tags its pf / esi / esi_wage_ceiling rows "New Tax Regime". Rates are filtered by
the employee's regime, so every Old-regime employee's PF and ESI were silently 0 in saved runs, while the preview
(which loaded rates without the regime) showed PF and a tax figure that was neither regime. Synthetic data only; the
tax slabs are the published 2026-27 Old / New slabs, written here as test data."""
from datetime import date
from decimal import Decimal as D

import pytest

from app.modules.payroll import service
from app.modules.payroll.engine.tax_resolver import is_regime_independent_key, rate_applies_to_regime
from app.modules.payroll.models import (
    ContributionRate, EmployeeStatus, JurisdictionPack, PayrollEmployee, PayrollRun, PayslipItem, TaxSlab,
)
from types import SimpleNamespace

NEW_TAG = "New Tax Regime"          # the production wording


# ── the rule ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("key", ["pf", "pf_wage_ceiling", "eps_rate", "eps_wage_ceiling", "edli_rate", "esi",
                                 "esi_wage_ceiling", "pt", "pt_half_year_deduct_month_1", "lwf_employee_amt",
                                 "gratuity_max_amt"])
def test_social_security_keys_are_regime_independent(key):
    assert is_regime_independent_key(key, "IN")
    assert rate_applies_to_regime(SimpleNamespace(component_key=key, tax_regime=NEW_TAG, jurisdiction_country="IN"),
                                  "Old")


@pytest.mark.parametrize("key", ["standard_deduction", "rebate_87a_limit", "rebate_87a_max", "surcharge_cap_pct",
                                 "cess_pct", "tds", "nps_80ccd2_cap_pct"])
def test_income_tax_keys_stay_regime_specific(key):
    assert not is_regime_independent_key(key, "IN")
    row = SimpleNamespace(component_key=key, tax_regime="New", jurisdiction_country="IN")
    assert not rate_applies_to_regime(row, "Old") and rate_applies_to_regime(row, "New")


def test_the_rule_is_india_only():
    row = SimpleNamespace(component_key="pf", tax_regime="New", jurisdiction_country="XX")
    assert not is_regime_independent_key("pf", "XX") and not rate_applies_to_regime(row, "Old")


# ── both rate paths ─────────────────────────────────────────────────────────

def _rate(key, org_id=None, pack_id=None, ee=None, er=None, flat=None, regime=None):
    return ContributionRate(organization_id=org_id, jurisdiction_pack_id=pack_id, jurisdiction_country="IN",
                            tax_regime=regime, component_key=key, label=key, employee_share="—", employer_share="—",
                            total="—", employee_rate_pct=ee, employer_rate_pct=er, flat_amount=flat)


def _rows(org_id=None, pack_id=None):
    kw = {"org_id": org_id, "pack_id": pack_id}
    return [
        _rate("pf", ee=D("12"), er=D("12"), regime=NEW_TAG, **kw),
        _rate("pf_wage_ceiling", flat=D("15000"), **kw),
        _rate("esi", ee=D("0.75"), er=D("3.25"), regime=NEW_TAG, **kw),
        _rate("esi_wage_ceiling", flat=D("21000"), regime=NEW_TAG, **kw),
        _rate("standard_deduction", flat=D("75000"), regime="New", **kw),
        _rate("standard_deduction", flat=D("50000"), regime="Old", **kw),
        _rate("rebate_87a_limit", flat=D("1200000"), regime="New", **kw),
        _rate("rebate_87a_max", flat=D("60000"), regime="New", **kw),
        _rate("rebate_87a_limit", flat=D("500000"), regime="Old", **kw),
        _rate("rebate_87a_max", flat=D("12500"), regime="Old", **kw),
        _rate("cess_pct", flat=D("4"), **kw),
    ]


def _slab(lo, hi, pct, regime, org_id=None, pack_id=None, order=0):
    return TaxSlab(organization_id=org_id, jurisdiction_pack_id=pack_id, jurisdiction_country="IN",
                   min_amount=D(lo), max_amount=None if hi is None else D(hi), rate_pct=D(pct), rate_label=f"{pct}%",
                   tax_formula="", rule_type="MARGINAL_RATE", tax_regime=regime, sort_order=order)


def _slabs(org_id=None, pack_id=None):
    new = [("0", "400000", "0"), ("400000", "800000", "5"), ("800000", "1200000", "10"), ("1200000", "1600000", "15"),
           ("1600000", "2000000", "20"), ("2000000", "2400000", "25"), ("2400000", None, "30")]
    old = [("0", "250000", "0"), ("250000", "500000", "5"), ("500000", "1000000", "20"), ("1000000", None, "30")]
    return ([_slab(*s, "New", org_id, pack_id, i) for i, s in enumerate(new)]
            + [_slab(*s, "Old", org_id, pack_id, 10 + i) for i, s in enumerate(old)])


def test_canonical_pack_path_gives_an_old_regime_employee_pf_and_esi(db):
    from app.modules.payroll.engine.tax_resolver import resolve_tax_configuration

    pack = JurisdictionPack(pack_id="IN-SS-TEST", jurisdiction_country="IN", pack_type="tax", version="1.0",
                            status="Active")
    db.add(pack)
    db.flush()
    db.add_all(_rows(pack_id=pack.id) + _slabs(pack_id=pack.id))
    db.commit()
    for regime, sd in (("Old", D("50000")), ("New", D("75000"))):
        rates, _slabs_, _pack = resolve_tax_configuration(db, "IN", tax_regime=regime, payroll_date=date(2026, 11, 30))
        by_key = {r.component_key: r for r in rates}
        assert by_key["pf"].employee_rate_pct == D("12") and "esi" in by_key and "esi_wage_ceiling" in by_key
        assert by_key["standard_deduction"].flat_amount == sd               # income-tax values stay per regime


def test_organisation_rate_copy_gives_an_old_regime_employee_pf_and_esi(db, organization):
    db.add_all(_rows(org_id=organization.id))
    db.commit()
    rows = service.get_contribution_rates(db, organization.id, country="IN", tax_regime="Old")
    by_key = {r.component_key: r for r in rows}
    assert "pf" in by_key and "esi" in by_key
    assert by_key["standard_deduction"].flat_amount == D("50000")


# ── end to end: preview == saved payslip, Old and New ──────────────────────

@pytest.fixture()
def india_org(db, organization):
    db.add_all(_rows(org_id=organization.id) + _slabs(org_id=organization.id))
    db.commit()
    return organization


def _employee(db, org_id, code, regime):
    emp = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"Employee {code}", country_code="IN",
                          ctc=D("1650000"), tax_regime=regime, status=EmployeeStatus.ACTIVE,
                          date_of_joining=date(2021, 8, 2))
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def test_old_regime_preview_equals_the_saved_payslip_with_pf(db, india_org, monkeypatch):
    original = db.execute

    def no_lock(statement, *args, **kwargs):                # SQLite has no Postgres advisory lock
        if "pg_advisory_xact_lock" in str(statement):
            return None
        return original(statement, *args, **kwargs)
    monkeypatch.setattr(db, "execute", no_lock)

    old = _employee(db, india_org.id, "IN-OLD", "Old")
    new = _employee(db, india_org.id, "IN-NEW", "New")
    start, end = date(2026, 11, 1), date(2026, 11, 30)
    preview = service.preview_payroll_run(db, india_org.id, [old.id, new.id], "IN", start, end, pay_date=end)
    rows = {r["employeeId"]: r for r in preview["employees"]}

    run = PayrollRun(organization_id=india_org.id, period_label="Nov 2026", period_start=start, period_end=end,
                     pay_date=end)
    db.add(run)
    db.commit()
    service.generate_payslips_for_run(db, run, india_org.id, employee_ids=[old.id, new.id])
    items = {i.employee_id: i for i in db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id)}

    for emp in (old, new):
        item, row = items[emp.id], rows[emp.id]
        assert item.pf == D("1800.00") and item.employer_pf == D("1800.00")        # PF on the 15,000 ceiling
        assert float(item.pf) == row["monthlyPf"]
        assert float(item.tds) == row["monthlyTax"]
        assert float(item.net_pay) == row["monthlyNet"]
    # Annual 16,50,000. Old: (16,50,000 - 50,000) -> 12,500 + 1,00,000 + 30% x 6,00,000 = 2,92,500 + 4% cess
    # = 3,04,200 -> 25,350.00 a month. New: (16,50,000 - 75,000) -> 20,000 + 40,000 + 15% x 3,75,000 = 1,16,250
    # + 4% cess = 1,20,900 -> 10,075.00 a month.
    assert items[old.id].tds == D("25350.00")
    assert items[new.id].tds == D("10075.00")
