"""New Zealand: nobody blocked by an India-style salary split or an empty IRD table (owner decision 2026-12-12).

Production run (screenshot 2026-12-11): every NZ employee was blocked with "OTHER_EARNINGS (3700.00) is REVIEW for
PAYE: it needs a signed treatment" - the org's 50/20/30 Basic/HRA/Special split made half of each salary an
unclassified OTHER_EARNINGS amount. Fixes:
  1. NZ pay is all salary (service._split_period_salary, stored splits ignored; no default split on create).
  2. A REVIEW / missing PAYE, ACC, KiwiSaver or student-loan treatment takes the code standard (other earnings,
     allowances, holiday pay = salary or wages; reimbursements are not), listed on the payslip.
  3. An EMPTY secondary / ND / IETC authority table takes the IRD 2026-27 code rows (IR340 Apr 2026, ird.govt.nz).
A treatment or table signed in the pack always wins; nz_standard_values=False keeps the strict behaviour.
Synthetic data only.
"""
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.countries import new_zealand as engine
from app.modules.payroll.engine.countries import new_zealand_content as content
from app.modules.payroll.engine.jurisdictions.new_zealand import paye
from app.modules.payroll.engine.jurisdictions.new_zealand.errors import NZCalculationBlockedError
from app.modules.payroll.engine.jurisdictions.new_zealand.pack import NzPack

from tests._nz_engine_helpers import build_pack, ctx, tax_profile

PAYDAY = date(2026, 12, 15)


def _monthly(**kw):
    values = dict(pay_frequency="Monthly", pay_date=PAYDAY, period_start=date(2026, 12, 1), period_end=date(2026, 12, 31))
    values.update(kw)
    return ctx(**values)


def _annual_band_tax(annual):
    return paye.band_tax(D(annual), [dict(min_amount=lo, max_amount=hi, rate_pct=r)
                                     for lo, hi, r in content.NZ_PAYE_BANDS])[0]


# ── 1. the screenshot case: a stored 50/20 split no longer blocks ───────────────────────────────
def test_other_earnings_from_a_stored_split_is_taxed_as_salary_and_listed():
    result = engine.calculate(_monthly(gross=D("7400"), basic=D("3700")))
    nz = result["nz_result"]
    lines = {l["component"]: l for l in nz["baseLines"]["PAYE"]}
    assert lines["OTHER_EARNINGS"]["counted"] == "3700.00" and lines["SALARY"]["counted"] == "3700.00"
    assert any("NZ_STANDARD_VALUE" in w and "other earnings" in w for w in result["nz_warnings"])
    # the same PAYE as the all-salary path (P1) and as IRD's annualised bands: 7,400 x 12 = 88,800
    all_salary = engine.calculate(_monthly(gross=D("7400"), basic=D("7400")))["nz_result"]
    assert nz["obligations"] == all_salary["obligations"] and nz["netPay"] == all_salary["netPay"]
    # IRD method: 88,800 a year -> 1,638 + 6,632.50 + 7,380 + 3,531 = 19,181.50 tax -> 1,598.46 a month
    assert _annual_band_tax(88800) == D("19181.5")
    assert abs(D(all_salary["obligations"]["paye"]) - (_annual_band_tax(88800) / 12)) < D("1")


def test_strict_mode_still_blocks_the_unsigned_other_earnings():
    with pytest.raises(NZCalculationBlockedError) as raised:
        engine.calculate(_monthly(gross=D("7400"), basic=D("3700"), nz_standard_values=False))
    assert raised.value.key.startswith("NZ_EARNING_CLASS_REVIEW")


def test_a_treatment_signed_in_the_pack_wins_over_the_standard():
    rate_map, slabs = build_pack()
    for row in slabs:
        if getattr(row, "rule_type", None) == content.NZ_EARNING_CLASS_RULE and row.tax_regime == "PAYE" \
                and row.filing_status == "OTHER_EARNINGS":
            row.assessment_basis = "EXCLUDED"
    nz = engine.calculate(_monthly(pack=(rate_map, slabs), gross=D("7400"), basic=D("3700")))["nz_result"]
    assert {l["component"]: l["counted"] for l in nz["baseLines"]["PAYE"]}["OTHER_EARNINGS"] == "0.00"


# ── 2. the platform split: NZ pay is all salary ─────────────────────────────────────────────────
def test_nz_split_ignores_a_stored_basic_hra_split():
    from app.modules.payroll import service

    employee = SimpleNamespace(basic=D("44400"), hra=D("17760"))
    basic, hra, special, _items, total = service._split_period_salary(
        None, None, employee, "NZ", D("7400"), D("12"), [])
    assert (basic, hra, special, total) == (D("7400"), D("0"), D("0"), D("0"))


def test_a_new_nz_employee_is_not_given_a_default_split():
    from app.modules.payroll import service

    fields = {"country_code": "NZ", "ctc": D("88800"), "basic": None, "hra": None}
    service._fill_missing_basic_hra(fields)
    assert fields["basic"] is None and fields["hra"] is None


# ── 3. empty IRD tables use the IR340 2026-27 values ───────────────────────────────────────────
def _empty(*rule_types, standard=True):
    rate_map, slabs = build_pack(drop_tables=rule_types)
    pack = NzPack(rate_map, slabs, 1, PAYDAY)
    pack.standard = standard
    return pack


def test_secondary_codes_use_the_ir340_rates():
    pack = _empty("NZ_SECONDARY_RATE")
    for code, rate in (("SB", "10.5"), ("S", "17.5"), ("SH", "30"), ("ST", "33"), ("SA", "39")):
        tc = paye.resolve_tax_code(tax_profile(tax_code=code), pack)
        assert paye.calculate_paye(D("1000"), tc, tax_profile(tax_code=code), "WEEKLY", PAYDAY, pack).paye == \
            (D("1000") * D(rate) / 100).quantize(D("0.01")), code
    assert any("paye_secondary_rates" in w for w in pack.warnings)


def test_nd_uses_the_non_declaration_rate():
    pack = _empty("NZ_ND_RATE")
    profile = tax_profile(tax_code="ND", tax_code_source="NO_NOTIFICATION", ird_number_state="MISSING")
    tc = paye.resolve_tax_code(profile, pack)
    assert paye.calculate_paye(D("1000"), tc, profile, "WEEKLY", PAYDAY, pack).paye == D("450.00")


def test_ietc_full_and_abated():
    rows = _empty("NZ_IETC").table(content.NZ_IETC_RULE, "ietc_parameters")
    pack = _empty("NZ_IETC")
    assert paye.ietc_credit(D("40000"), rows, pack) == D("520")
    assert paye.ietc_credit(D("68000"), rows, pack) == D("260")            # 520 - 2,000 x 13c
    assert paye.ietc_credit(D("70000"), rows, pack) == D("0")
    assert paye.ietc_credit(D("20000"), rows, pack) == D("0")


def test_strict_pack_and_a_filled_pack_table_are_never_replaced():
    with pytest.raises(NZCalculationBlockedError):
        _empty("NZ_IETC", standard=False).table(content.NZ_IETC_RULE, "ietc_parameters")
    filled = NzPack(*build_pack(), 1, PAYDAY)
    assert all(not str(getattr(r, "id", "")).startswith("standard") for r in
               filled.table(content.NZ_SECONDARY_RATE_RULE, "paye_secondary_rates"))
    assert not filled.warnings


def test_code_rows_start_with_the_2026_27_tax_year():
    early = NzPack(*build_pack(drop_tables=("NZ_IETC",)), 1, date(2026, 3, 31))
    with pytest.raises(NZCalculationBlockedError):
        early.table(content.NZ_IETC_RULE, "ietc_parameters")


# ── 4. readiness no longer says "waiting on Zoiko compliance" for these tables ─────────────────
def test_readiness_tables_card_is_a_notice_and_skips_the_covered_tables():
    from app.modules.payroll import readiness

    requirement = next(r for r in readiness.REQUIREMENTS if r.key == "nz.pack.authority_tables")
    assert requirement.severity == "warning"
    for name in ("paye_main_method", "paye_secondary_rates", "paye_nd_rate", "ietc_parameters"):
        assert ("NZ", name) in readiness._TABLES_WITH_DOCUMENTED_FALLBACK
