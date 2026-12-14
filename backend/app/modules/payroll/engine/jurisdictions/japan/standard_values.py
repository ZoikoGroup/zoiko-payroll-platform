"""Japan standard values (skip-and-continue, owner decision 2026-12-13).

When the Japan pack or an organisation record does not hold a value, the calculation uses the official value below
instead of stopping, and records every value it used this way in the payslip trace ("fallbacks"). A value held by the
pack or by the organisation always wins. Nothing here is estimated: each table is transcribed from the official
publication named next to it.

Sources (fetched 2026-12-13):
- NTA, 月額表の甲欄を適用する給与等に対する税額の電算機計算の特例について (令和8年分 / 令和9年分), and
  月額表の乙欄を適用する給与等に対する税額の電算機計算について (令和8年分 / 令和9年分):
  https://www.nta.go.jp/publication/pamph/gensen/zeigakuhyo2026/data/denshi_01.pdf, denshi_02.pdf
  https://www.nta.go.jp/publication/pamph/gensen/zeigakuhyo2027/data/denshi_01.pdf, denshi_02.pdf
- 協会けんぽ 都道府県単位保険料率 令和7年度 / 令和8年度 (3月分から):
  https://www.kyoukaikenpo.or.jp/about/business/insurance_rate/rate_prefectures/r07 and .../r08
- 協会けんぽ 令和8年3月分からの健康保険・厚生年金保険の保険料額表 (石川支部), grades 1-50 / pension 1-32:
  https://www.kyoukaikenpo.or.jp/assets/R8_17ishikawa.pdf ; 日本年金機構 R08ryougaku.pdf (厚生年金 1-32 等級)
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_CEILING, ROUND_DOWN, ROUND_HALF_UP
from types import SimpleNamespace

ZERO = Decimal("0")
_D = Decimal

# ── National withholding, computer method (電算機計算の特例) ─────────────────────────────────────────────────────
# Each NTA year: 第1表 給与所得控除 bands on (A) = pay after social insurance (inclusive upper bound, None = no limit):
# (upper, rate_pct, add) -> deduction = A * rate + add, rounded UP to the yen; 第2表 31,667 per spouse / relative;
# 第3表 基礎控除 bands on (A); 第4表 tax bands on (B) = taxable: (upper, rate_pct, subtract), tax rounded to 10 yen.
_PRIMARY_RATES = (
    (_D("162500"), _D("5.105"), ZERO),
    (_D("275000"), _D("10.210"), _D("8296")),
    (_D("579166"), _D("20.420"), _D("36374")),
    (_D("750000"), _D("23.483"), _D("54113")),
    (_D("1500000"), _D("33.693"), _D("130688")),
    (_D("3333333"), _D("40.840"), _D("237893")),
    (None, _D("45.945"), _D("408061")),
)
# 乙欄 第3表 (rates before the 1.021 reconstruction factor), used inside the 乙欄 base-amount method.
_SECONDARY_RATES = (
    (_D("162500"), _D("5"), ZERO),
    (_D("275000"), _D("10"), _D("8125")),
    (_D("579166"), _D("20"), _D("35625")),
    (_D("750000"), _D("23"), _D("53000")),
    (_D("1500000"), _D("33"), _D("128000")),
    (None, _D("40"), _D("233000")),
)


def _eid_bands(first_upper, first_amount):
    return (
        (_D(first_upper), ZERO, _D(first_amount)),
        (_D("299999"), _D("30"), _D("6667")),
        (_D("549999"), _D("20"), _D("36667")),
        (_D("708330"), _D("10"), _D("91667")),
        (None, ZERO, _D("162500")),
    )


def _basic_bands(first_amount):
    return (
        (_D("2120833"), _D(first_amount)),
        (_D("2162499"), _D("40000")),
        (_D("2204166"), _D("26667")),
        (_D("2245833"), _D("13334")),
        (None, ZERO),
    )


NTA_YEARS = {
    2026: {
        "source": "NTA 令和8年分 電算機計算の特例 (甲欄) / 乙欄の電算機計算",
        "eid": _eid_bands("158333", "54167"),
        "basic": _basic_bands("48334"),
        "per_person": _D("31667"),
        # 乙欄: (A) below this -> 3.063 %; the base-amount method from here to 740,000.
        "sec_low": _D("105000"),
        "sec_high_from": _D("1710000"), "sec_mid_base": _D("259200"), "sec_high_base": _D("655400"),
    },
    2027: {
        "source": "NTA 令和9年分 電算機計算の特例 (甲欄) / 乙欄の電算機計算",
        "eid": _eid_bands("169444", "57500"),
        "basic": _basic_bands("51667"),
        "per_person": _D("31667"),
        "sec_low": _D("111000"),
        "sec_high_from": _D("1720000"), "sec_mid_base": _D("259000"), "sec_high_base": _D("659300"),
    },
}


def nta_year(pay_year: int):
    """The NTA year whose method applies to a payment, and whether it was carried from the latest year held."""
    held = sorted(NTA_YEARS)
    if pay_year in NTA_YEARS:
        return pay_year, False
    earlier = [year for year in held if year <= pay_year]
    return (earlier[-1] if earlier else held[0]), True


def _band(bands, amount):
    for band in bands:
        if band[0] is None or amount <= band[0]:
            return band
    return bands[-1]


def employment_income_deduction(amount: Decimal, year: int) -> Decimal:
    upper, rate, add = _band(NTA_YEARS[year]["eid"], amount)
    return (amount * rate / 100 + add).quantize(_D("1"), rounding=ROUND_CEILING)


def basic_deduction(amount: Decimal, year: int) -> Decimal:
    return _band(NTA_YEARS[year]["basic"], amount)[1]


def _round_10(value: Decimal) -> Decimal:
    return (value / 10).quantize(_D("1"), rounding=ROUND_HALF_UP) * 10


def primary_withholding(amount_after_si, persons: int, pay_year: int) -> dict:
    """甲欄 (PRIMARY) monthly tax by the NTA computer method. ``persons`` = source-deduction spouse + relatives."""
    year, carried = nta_year(pay_year)
    a = max(ZERO, _D(str(amount_after_si)))
    eid = employment_income_deduction(a, year)
    basic = basic_deduction(a, year)
    per = NTA_YEARS[year]["per_person"] * max(0, int(persons))
    taxable = max(ZERO, a - eid - per - basic)
    upper, rate, sub = _band(_PRIMARY_RATES, taxable)
    tax = max(ZERO, _round_10(taxable * rate / 100 - sub)) if taxable > ZERO else ZERO
    return {"tax": tax, "ntaYear": year, "carriedFromLatestYear": carried, "source": NTA_YEARS[year]["source"],
            "amountAfterSi": str(a), "employmentIncomeDeduction": str(eid), "basicDeduction": str(basic),
            "personsDeduction": str(per), "taxable": str(taxable), "ratePct": str(rate), "subtract": str(sub)}


def _round_100(value: Decimal) -> Decimal:
    """Fractions below 50 yen dropped, 50 yen and above raised to the next 100 yen."""
    hundreds, rest = divmod(value, 100)
    return hundreds * 100 + (100 if rest >= 50 else 0)


def _secondary_part(base: Decimal, multiple: Decimal, year: int) -> Decimal:
    gross = base * multiple
    taxable = gross - employment_income_deduction(gross, year) - NTA_YEARS[year]["basic"][0][1]
    upper, rate, sub = _band(_SECONDARY_RATES, taxable)
    return (taxable * rate / 100 - sub).quantize(_D("1"), rounding=ROUND_DOWN)


def secondary_withholding(amount_after_si, pay_year: int) -> dict:
    """乙欄 (SECONDARY) monthly tax by the NTA formula (no dependant credit for secondary pay is applied)."""
    year, carried = nta_year(pay_year)
    cfg = NTA_YEARS[year]
    a = max(ZERO, _D(str(amount_after_si)).quantize(_D("1"), rounding=ROUND_DOWN))
    if a < cfg["sec_low"]:
        tax = (a * _D("3.063") / 100).quantize(_D("1"), rounding=ROUND_DOWN)
        branch = "LOW_RATE"
    elif a <= _D("740000"):
        if a == _D("740000"):
            base = a
        else:
            step, low = (_D("2000"), cfg["sec_low"]) if a < _D("221000") else (_D("3000"), _D("221000"))
            base = a - ((a - low) % step)
        c = _round_100(_secondary_part(base, _D("2.5"), year) - _secondary_part(base, _D("1.5"), year))
        tax = _round_100(c * _D("1.021"))
        branch = "BASE_AMOUNT"
    elif a < cfg["sec_high_from"]:
        tax = (cfg["sec_mid_base"] + (a - _D("740000")) * _D("40.84") / 100).quantize(_D("1"), rounding=ROUND_DOWN)
        branch = "MID_RATE"
    else:
        tax = (cfg["sec_high_base"] + (a - cfg["sec_high_from"]) * _D("45.945") / 100).quantize(
            _D("1"), rounding=ROUND_DOWN)
        branch = "HIGH_RATE"
    return {"tax": max(ZERO, tax), "ntaYear": year, "carriedFromLatestYear": carried, "source": cfg["source"],
            "amountAfterSi": str(a), "branch": branch}


NON_RESIDENT_RATE_PCT = _D("20.42")       # 非居住者の給与等: 20.42 % (所得税 20 % + 復興特別所得税)


def non_resident_withholding(amount) -> Decimal:
    return (max(ZERO, _D(str(amount))) * NON_RESIDENT_RATE_PCT / 100).quantize(_D("1"), rounding=ROUND_DOWN)


# ── Kyokai Kenpo prefectural health rates (total %, employer + employee), JIS prefecture code ──────────────────
_PREFS = ("01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12", "13", "14", "15", "16", "17",
          "18", "19", "20", "21", "22", "23", "24", "25", "26", "27", "28", "29", "30", "31", "32", "33", "34",
          "35", "36", "37", "38", "39", "40", "41", "42", "43", "44", "45", "46", "47")
_FY2025 = ("10.31 9.85 9.62 10.11 10.01 9.75 9.62 9.67 9.82 9.77 9.76 9.79 9.91 9.92 9.55 9.65 9.88 9.94 9.89 "
           "9.69 9.93 9.80 10.03 9.99 9.97 10.03 10.24 10.16 10.02 10.19 9.93 9.94 10.17 9.97 10.36 10.47 10.21 "
           "10.18 10.13 10.31 10.78 10.41 10.12 10.25 10.09 10.31 9.44").split()
_FY2026 = ("10.28 9.85 9.51 10.10 10.01 9.75 9.50 9.52 9.82 9.68 9.67 9.73 9.85 9.92 9.21 9.59 9.70 9.71 9.55 "
           "9.63 9.80 9.61 9.93 9.77 9.88 9.89 10.13 10.12 9.91 10.06 9.86 9.94 10.05 9.78 10.15 10.24 10.02 "
           "9.98 10.05 10.11 10.55 10.06 10.08 10.08 9.77 10.13 9.44").split()
# (label, from, to, rates); rates apply from the March premium month (3月分).
KYOKAI_HEALTH = (
    ("FY2025", date(2025, 3, 1), date(2026, 2, 28), dict(zip(_PREFS, (_D(v) for v in _FY2025)))),
    ("FY2026", date(2026, 3, 1), None, dict(zip(_PREFS, (_D(v) for v in _FY2026)))),
)
DEFAULT_PREFECTURE = "13"                 # 東京都, used only when no registration or work conditions name one


def prefecture_code(value) -> str:
    text = str(value or "").strip()
    return text.zfill(2) if text.isdigit() and 1 <= int(text) <= 47 else ""


def kyokai_health_row(prefecture, on: date):
    """A JP_HEALTH_RATE row for a Kyokai prefecture from the official table, or None. The latest fiscal year held
    keeps applying after it (carried) until the pack holds a newer rate."""
    code = prefecture_code(prefecture)
    if not code or on is None:
        return None
    chosen = None
    for label, start, end, rates in KYOKAI_HEALTH:
        if start <= on:
            chosen = (label, start, end, rates)
    if chosen is None:
        return None
    label, start, end, rates = chosen
    carried = end is not None and on > end
    return SimpleNamespace(rule_type="JP_HEALTH_RATE", tax_regime="KYOKAI_KENPO", jurisdiction_state=code,
                           rate_pct=rates[code], effective_from=start, effective_to=None, standard_source=label,
                           carried=carried, filing_status=None, tax_table_number=None, assessment_basis=None,
                           tax_column=None, employer_rate_pct=None, min_amount=None, max_amount=None,
                           flat_amount=None, formula_expression=None, rate_label=f"Kyokai {label} {code}")


# ── Standard monthly remuneration (標準報酬月額) grades, 令和8年3月分からの保険料額表 ─────────────────────────────
# (grade, SMR, from (以上), to (未満, None = no limit)).
HEALTH_GRADES = tuple((i + 1, _D(smr), _D(low), None if high is None else _D(high)) for i, (smr, low, high) in enumerate((
    ("58000", "0", "63000"), ("68000", "63000", "73000"), ("78000", "73000", "83000"),
    ("88000", "83000", "93000"), ("98000", "93000", "101000"), ("104000", "101000", "107000"),
    ("110000", "107000", "114000"), ("118000", "114000", "122000"), ("126000", "122000", "130000"),
    ("134000", "130000", "138000"), ("142000", "138000", "146000"), ("150000", "146000", "155000"),
    ("160000", "155000", "165000"), ("170000", "165000", "175000"), ("180000", "175000", "185000"),
    ("190000", "185000", "195000"), ("200000", "195000", "210000"), ("220000", "210000", "230000"),
    ("240000", "230000", "250000"), ("260000", "250000", "270000"), ("280000", "270000", "290000"),
    ("300000", "290000", "310000"), ("320000", "310000", "330000"), ("340000", "330000", "350000"),
    ("360000", "350000", "370000"), ("380000", "370000", "395000"), ("410000", "395000", "425000"),
    ("440000", "425000", "455000"), ("470000", "455000", "485000"), ("500000", "485000", "515000"),
    ("530000", "515000", "545000"), ("560000", "545000", "575000"), ("590000", "575000", "605000"),
    ("620000", "605000", "635000"), ("650000", "635000", "665000"), ("680000", "665000", "695000"),
    ("710000", "695000", "730000"), ("750000", "730000", "770000"), ("790000", "770000", "810000"),
    ("830000", "810000", "855000"), ("880000", "855000", "905000"), ("930000", "905000", "955000"),
    ("980000", "955000", "1005000"), ("1030000", "1005000", "1055000"), ("1090000", "1055000", "1115000"),
    ("1150000", "1115000", "1175000"), ("1210000", "1175000", "1235000"), ("1270000", "1235000", "1295000"),
    ("1330000", "1295000", "1355000"), ("1390000", "1355000", None),
)))
# Pension grades 1-32 are health grades 4-35 (88,000-650,000); below 93,000 is grade 1, from 635,000 grade 32.
PENSION_GRADES = tuple((grade - 3, smr, low if grade > 4 else ZERO, high if grade < 35 else None)
                       for grade, smr, low, high in HEALTH_GRADES if 4 <= grade <= 35)


def _grades(kind: str):
    return HEALTH_GRADES if str(kind).upper() == "HEALTH" else PENSION_GRADES


def smr_for_remuneration(remuneration, kind: str):
    """(grade, SMR) for a monthly remuneration."""
    amount = max(ZERO, _D(str(remuneration)))
    for grade, smr, low, high in _grades(kind):
        if amount >= low and (high is None or amount < high):
            return grade, smr
    grade, smr, _low, _high = _grades(kind)[-1]
    return grade, smr


def smr_for_grade(grade, kind: str):
    try:
        number = int(grade)
    except (TypeError, ValueError):
        return None
    for g, smr, _low, _high in _grades(kind):
        if g == number:
            return smr
    return None


# ── Earning classifications used when the pack has none, or only REVIEW ─────────────────────────────────────────
# Remuneration for social and employment insurance includes every salary component (the commuting allowance too);
# national withholding leaves the commuting allowance out (non-taxable within the statutory limit). The bonus takes
# its own path. The overtime-premium base and the minimum-wage base are only used by the labour checks.
STANDARD_TREATMENTS = {
    "WHT": {"SALARY": "INCLUDED", "OVERTIME": "INCLUDED", "ALLOWANCE": "INCLUDED", "OTHER_EARNINGS": "INCLUDED",
            "COMMUTING_ALLOWANCE": "EXCLUDED", "BONUS": "BONUS_PATH"},
    "SI": {"SALARY": "INCLUDED", "OVERTIME": "INCLUDED", "ALLOWANCE": "INCLUDED", "OTHER_EARNINGS": "INCLUDED",
           "COMMUTING_ALLOWANCE": "INCLUDED", "BONUS": "BONUS_PATH"},
    "EI": {"SALARY": "INCLUDED", "OVERTIME": "INCLUDED", "ALLOWANCE": "INCLUDED", "OTHER_EARNINGS": "INCLUDED",
           "COMMUTING_ALLOWANCE": "INCLUDED", "BONUS": "INCLUDED"},
    "OT_BASE": {"SALARY": "INCLUDED", "OVERTIME": "EXCLUDED", "ALLOWANCE": "EXCLUDED", "OTHER_EARNINGS": "EXCLUDED",
                "COMMUTING_ALLOWANCE": "EXCLUDED", "BONUS": "EXCLUDED"},
    "MIN_WAGE": {"SALARY": "INCLUDED", "OVERTIME": "EXCLUDED", "ALLOWANCE": "EXCLUDED", "OTHER_EARNINGS": "EXCLUDED",
                 "COMMUTING_ALLOWANCE": "EXCLUDED", "BONUS": "EXCLUDED"},
}


# ── Records an organisation has not entered ──────────────────────────────────────────────────────────────────────
def default_registration(prefecture) -> SimpleNamespace:
    return SimpleNamespace(id=None, status="ACTIVE", effective_from=None, effective_to=None,
                           health_insurer_type="KYOKAI_KENPO",
                           health_insurer_prefecture=prefecture_code(prefecture) or DEFAULT_PREFECTURE,
                           health_insurer_code=None, withholding_payer_status="STANDARD", ei_industry_class="GENERAL",
                           si_deduction_timing=None, corporate_number=None, withholding_tax_office=None,
                           jps_office_symbol=None, jps_office_number=None, labour_insurance_number=None,
                           ei_office_number=None, workers_comp_rate_class=None, municipality_reporting_enabled=None,
                           evidence_ref=None, standard_default=True)


def default_worker_profile() -> SimpleNamespace:
    return SimpleNamespace(id=None, status="ACTIVE", effective_from=None, effective_to=None,
                           residency_status="RESIDENT", declaration_class="PRIMARY", declaration_received_on=None,
                           dependants_count=0, dependant_facts=None, municipality_code=None, residence_prefecture=None,
                           resident_tax_collection="SPECIAL", my_number_vault_id=None, evidence_ref=None,
                           standard_default=True)


def default_enrollment(has_date_of_birth: bool) -> SimpleNamespace:
    return SimpleNamespace(id=None, status="ACTIVE", effective_from=None, effective_to=None,
                           health_eligible=True, pension_eligible=True, health_insurer_code=None,
                           smr_health_grade=None, smr_pension_grade=None, smr_health_amount=None,
                           smr_pension_amount=None, smr_basis=None, actual_remuneration=None,
                           care_state="COVERED" if has_date_of_birth else "NOT_COVERED",
                           child_support_state="COVERED", qualification_date=None, loss_date=None,
                           evidence_ref=None, standard_default=True)


def default_ei_profile() -> SimpleNamespace:
    return SimpleNamespace(id=None, status="ACTIVE", effective_from=None, effective_to=None, insured=True,
                           ei_insured_number=None, industry_class="GENERAL", qualification_date=None,
                           loss_date=None, evidence_ref=None, standard_default=True)
