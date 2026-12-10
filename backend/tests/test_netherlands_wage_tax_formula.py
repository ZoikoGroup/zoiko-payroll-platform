"""Dutch wage tax by the official Rekenvoorschriften 2026 formula (engine/jurisdictions/netherlands/wage_tax_formula)."""

from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path

import pytest

from app.modules.payroll.engine.jurisdictions.netherlands import wage_tax_formula as wf
from app.modules.payroll.engine.jurisdictions.netherlands.wage_tax_formula import (
    AOW_BORN_1945_OR_EARLIER, AOW_BORN_1946_OR_LATER, BELOW_AOW, WageTaxFormulaError, period_withholding)

D = Decimal
JUR_DOC = Path(__file__).resolve().parents[2] / "Jur_doc" / "netherlands"


def _x(wage, period="MONTHLY", group=BELOW_AOW, credit=True, **kw):
    return period_withholding(D(wage), period, tax_year=2026, age_group=group, with_tax_credit=credit, **kw)


def test_spec_golden_vector_f1_white_monthly_5000_with_credit():
    # ZP-NL-ENG-001 fixture F1: €5,000 monthly, below AOW age, loonheffingskorting applied -> €1,325.08.
    r = _x("5000")
    assert r.annual_wage == D("59994")          # 60,000 rounded down to a multiple of Lv = 54
    assert r.tax_before_credits == D("21829")
    assert r.general_credit == D("1180")
    assert r.employment_credit == D("4748")
    assert r.annual_withholding == D("15901")
    assert r.withholding == D("1325.08")
    assert r.employment_credit_period == D("395.67")


def test_without_tax_credit_is_bracket_tax_only():
    r = _x("5000", credit=False)
    assert r.general_credit == r.employment_credit == D("0")
    assert r.withholding == (D("21829") / 12).quantize(D("0.01"))


def test_annual_wage_is_rounded_down_to_lv_steps():
    # €4.50 monthly steps (54 / 12): every wage within one step gives the same withholding.
    assert _x("2997.00").annual_wage == D("35964")          # 666 x 54
    assert _x("2997.00").withholding == _x("3001.49").withholding
    assert _x("3001.50").annual_wage == D("36018")          # next step


def test_zero_or_negative_wage_withholds_nothing():
    assert _x("0").withholding == D("0")
    assert _x("-10").annual_wage == D("0")


def test_credits_never_exceed_tax_and_are_topped_off_from_employment_credit_first():
    r = _x("500")                                # low wage: credits exceed the bracket tax
    assert r.withholding == D("0")
    assert r.general_credit + r.employment_credit == r.tax_before_credits
    # Topped off in the order AOK, ARK, OUK, AHK: the employment credit goes first, then the general credit.
    assert r.employment_credit == D("0") and r.general_credit == r.tax_before_credits == D("2142")


def test_daily_wage_inside_lmax_rounding_margin_uses_the_table():
    # Rekenvoorschriften 2.2.5: €511.97 x 260 > Lmax but is still a table wage; €511.98 is not.
    inside = _x("511.97", "DAY", credit=False)
    outside = _x("511.98", "DAY", credit=False)
    assert not inside.above_lmax and inside.annual_wage == D("133110")
    assert outside.above_lmax


def test_above_lmax_uses_top_rate_on_the_excess():
    at_max = _x(str(D("133110") / 12), credit=False)
    above = _x("20000", credit=False)
    assert above.above_lmax
    excess = (D("20000") - D("133110") / 12) * D("0.495")
    assert abs(above.withholding - at_max.withholding - excess) <= D("0.02")


@pytest.mark.parametrize("period,factor", [("QUARTER", 4), ("MONTHLY", 12), ("FOUR_WEEK", 13), ("WEEK", 52),
                                           ("DAY", 260)])
def test_every_period_converts_through_its_factor(period, factor):
    r = _x(str(D("60000") / factor), period)
    assert r.annual_wage == D("59994")
    assert r.withholding == (D("15901") / factor).quantize(D("0.01"))


def test_year_period_and_unknown_year_are_refused():
    with pytest.raises(WageTaxFormulaError):
        _x("5000", "YEAR")
    with pytest.raises(WageTaxFormulaError):
        period_withholding(D("5000"), "MONTHLY", tax_year=2027, age_group=BELOW_AOW, with_tax_credit=True)


def test_aow_age_groups_use_their_own_brackets_and_elderly_credits():
    below = _x("3000")
    born_1946 = _x("3000", group=AOW_BORN_1946_OR_LATER)
    born_1945 = _x("3000", group=AOW_BORN_1945_OR_EARLIER)
    assert born_1946.elderly_credit == D("2067") and below.elderly_credit == D("0")
    assert born_1946.withholding < below.withholding
    # Above €38,883 the groups differ: the ≤1945 first band runs to €41,123 (table 2).
    assert _x("3500", group=AOW_BORN_1945_OR_EARLIER).tax_before_credits \
        != _x("3500", group=AOW_BORN_1946_OR_LATER).tax_before_credits
    assert born_1945.withholding == born_1946.withholding    # same first band below €38,883
    plain = _x("4500", group=AOW_BORN_1946_OR_LATER)
    single = _x("4500", group=AOW_BORN_1946_OR_LATER, single_elderly_credit=True)
    assert single.single_elderly == D("540") and single.withholding == plain.withholding - D("45.00")
    with pytest.raises(WageTaxFormulaError):
        _x("3000", single_elderly_credit=True)


def test_age_group_selection():
    assert wf.age_group_for(1990, reached_aow=False) == BELOW_AOW
    assert wf.age_group_for(1945, reached_aow=True) == AOW_BORN_1945_OR_EARLIER
    assert wf.age_group_for(1958, reached_aow=True) == AOW_BORN_1946_OR_LATER
    with pytest.raises(WageTaxFormulaError):
        wf.age_group_for(None, reached_aow=True)


# ── The embedded figures equal the official annex (runs where Jur_doc/netherlands holds the Belastingdienst file;
#    Jur_doc/ is not in git, so CI skips it) ─────────────────────────────────────────────────────────────────────

_ANNEX = JUR_DOC / wf.SOURCE_DOCUMENTS_2026["annex_xlsx"]["file"]
_SHEETS = {BELOW_AOW: ("Nederland < AOW-leeftijd", "1", "1"),
           AOW_BORN_1945_OR_EARLIER: ("Nederland ≤ 1945", "2", "2"),
           AOW_BORN_1946_OR_LATER: ("Nederland ≥ 1946", "3", "2")}


@pytest.mark.skipif(not _ANNEX.exists(), reason="official annex not present (Jur_doc/ is local only)")
def test_embedded_parameters_match_the_official_annex():
    assert hashlib.sha256(_ANNEX.read_bytes()).hexdigest() == wf.SOURCE_DOCUMENTS_2026["annex_xlsx"]["sha256"]
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.load_workbook(_ANNEX, data_only=True, read_only=True)
    for group, (sheet, bracket_sfx, credit_sfx) in _SHEETS.items():
        official = {row[0]: row[1] for row in wb[sheet].iter_rows(min_row=5, values_only=True) if row[0]}
        p = wf.WAGE_TAX_PARAMETERS[2026][group]
        for sym in ("a2", "a3", "c2", "c3"):
            assert p[sym] == D(str(official[f"{sym}.{bracket_sfx}"])), (group, sym)
        for sym in ("b1", "b2", "b3"):                  # annex holds fractions, Rekenvoorschriften percent
            assert p[sym] == D(str(official[f"{sym}.{bracket_sfx}"])) * 100, (group, sym)
        for sym in ("ahkm1", "ahka1", "arko1", "arkm1", "arko2", "arkm2", "arko3", "arkm3", "arka1"):
            assert p[sym] == D(str(official[f"{sym}.{credit_sfx}"])), (group, sym)
        for sym in ("ahkg1", "ahkg2", "arkg1", "arkg2", "arkg3", "arkg4", "Lmax"):
            assert p[sym] == D(str(official[sym])), (group, sym)
        if group != BELOW_AOW:
            for sym in ("oukm1", "oukg1", "ouka1", "oukg2", "aok1"):
                assert p[sym] == D(str(official[f"{sym}.{credit_sfx}"])), (group, sym)


@pytest.mark.parametrize("key", ["rekenvoorschriften", "annex_pdf"])
def test_source_documents_are_the_recorded_versions(key):
    doc = JUR_DOC / wf.SOURCE_DOCUMENTS_2026[key]["file"]
    if not doc.exists():
        pytest.skip("official document not present (Jur_doc/ is local only)")
    assert hashlib.sha256(doc.read_bytes()).hexdigest() == wf.SOURCE_DOCUMENTS_2026[key]["sha256"]
