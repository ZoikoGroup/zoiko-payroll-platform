"""
Dutch wage tax / national insurance (loonbelasting/premie volksverzekeringen) by the official formula.

Source: Belastingdienst, "Rekenvoorschriften voor de geautomatiseerde loonadministratie 2026", uitgave januari 2026,
versie 2 (chapter 2), and its annex "Parameterwaarden, substitutiewaarden en herleidingsfactoren 2026" (sheets
"Nederland < AOW-leeftijd", "Nederland ≤ 1945", "Nederland ≥ 1946", column Wit / Std). The Rekenvoorschriften state
the published tables are produced by these formulas and that a formula result must equal the table (a €0.01
difference is allowed only at the maximum table wage).

Scope (everything else raises WageTaxFormulaError, never a guessed amount):
  * WHITE table, standard situation (no herleiding), employee resident in the Netherlands;
  * pay periods day / week / four weeks / month / quarter (Rekenvoorschriften table 1b);
  * with or without loonheffingskorting; for AOW age, optionally the alleenstaande-ouderenkorting.
Not covered by the Rekenvoorschriften formula: the special-remuneration (bijzondere beloningen) percentages - those
are a separate Belastingdienst table - and the jonggehandicaptenkorting (applied by the employer on top, chapter 5).
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any, Dict, Optional

ZERO = Decimal("0")


class WageTaxFormulaError(Exception):
    """The formula cannot be applied to this case (out of scope or no official parameters for the year)."""


# Age groups of Rekenvoorschriften table 2 (and the three annex sheets).
BELOW_AOW = "BELOW_AOW"                    # jonger dan de AOW-leeftijd            (symbols x.1)
AOW_BORN_1945_OR_EARLIER = "AOW_1945"      # AOW-leeftijd en ouder, geboren ≤ 1945 (symbols x.2)
AOW_BORN_1946_OR_LATER = "AOW_1946"        # AOW-leeftijd en ouder, geboren ≥ 1946 (symbols x.3; credits x.2)
AGE_GROUPS = (BELOW_AOW, AOW_BORN_1945_OR_EARLIER, AOW_BORN_1946_OR_LATER)

# Table 1b: tijdvakfactor F, keyed by wage_tax.PeriodCode values. YEAR has no factor in table 1b.
PERIOD_FACTORS = {"QUARTER": Decimal("4"), "MONTHLY": Decimal("12"), "FOUR_WEEK": Decimal("13"),
                  "WEEK": Decimal("52"), "DAY": Decimal("260")}

SOURCE_DOCUMENTS_2026 = {
    "rekenvoorschriften": {
        "title": "Rekenvoorschriften voor de geautomatiseerde loonadministratie 2026 - uitgave januari 2026, versie 2",
        "file": "rekenvoorschriften_voor_geautomatiseerde_loonadministratie_lh991z62fd.pdf",
        "sha256": "283c1857d923e8cc9ed7d0a33ae6f6c0c8f35db6c886d67ee2289324cfe58a03"},
    "annex_xlsx": {
        "title": "Bijlage parameterwaarden, substitutiewaarden en herleidingsfactoren 2026 (xlsx)",
        "file": "bijlage_rekenvoorschr_voor_geauto_loonadm_xls_lh991t61fd.xlsx",
        "sha256": "2d463a44286f7af24ed60c9889253ea4068e75b4ff6726c06ca1b12a9a0d9638"},
    "annex_pdf": {
        "title": "Bijlage parameterwaarden, substitutiewaarden en herleidingsfactoren 2026 (pdf)",
        "file": "bijlage_rekenvoorschr_voor_geauto_loonadm_pdf_lh991b61fd.pdf",
        "sha256": "fb64f97320f4e7241a2d8c8cf13540579282e5f34156be986f540eb8dbd5ab48"},
}


def _d(value) -> Decimal:
    return Decimal(str(value))


# Official 2026 values, WHITE table, standard situation, resident in the Netherlands. Percentages (b) are in percent
# as in Rekenvoorschriften table 2; the annex holds the same values as fractions. Keys follow the official symbols.
_COMMON_2026 = {"Lv": "54", "Lmax": "133110",                                     # table 1a
                "ahkg1": "29736", "ahkg2": "78426",                               # table 3
                "arkg1": "11965", "arkg2": "25845", "arkg3": "45592", "arkg4": "132920"}  # table 6
_BELOW_AOW_CREDITS_2026 = {"ahkm1": "3115", "ahka1": "0.06398",
                           "arko1": "0.08324", "arkm1": "996", "arko2": "0.31009", "arkm2": "5300",
                           "arko3": "0.01950", "arkm3": "5685", "arka1": "0.06510"}
_AOW_CREDITS_2026 = {"ahkm1": "1556", "ahka1": "0.03195",
                     "arko1": "0.04156", "arkm1": "498", "arko2": "0.15483", "arkm2": "2647",
                     "arko3": "0.00974", "arkm3": "2840", "arka1": "0.03250",
                     "oukm1": "2067", "oukg1": "46002", "ouka1": "0.15000", "oukg2": "59782",  # table 4
                     "aok1": "540"}                                                             # table 5
WAGE_TAX_PARAMETERS: Dict[int, Dict[str, Dict[str, Decimal]]] = {
    2026: {
        BELOW_AOW: {k: _d(v) for k, v in {**_COMMON_2026, **_BELOW_AOW_CREDITS_2026,
                                          "a2": "38883", "a3": "78426", "b1": "35.75", "b2": "37.56", "b3": "49.50",
                                          "c2": "13900", "c3": "28752"}.items()},
        AOW_BORN_1945_OR_EARLIER: {k: _d(v) for k, v in {**_COMMON_2026, **_AOW_CREDITS_2026,
                                                         "a2": "41123", "a3": "78426", "b1": "17.85", "b2": "37.56",
                                                         "b3": "49.50", "c2": "7340", "c3": "21351"}.items()},
        AOW_BORN_1946_OR_LATER: {k: _d(v) for k, v in {**_COMMON_2026, **_AOW_CREDITS_2026,
                                                       "a2": "38883", "a3": "78426", "b1": "17.85", "b2": "37.56",
                                                       "b3": "49.50", "c2": "6940", "c3": "21792"}.items()},
    },
}
SOURCE_DOCUMENTS = {2026: SOURCE_DOCUMENTS_2026}


def _round(value: Decimal, places: int, mode=ROUND_HALF_UP) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=mode)


def _whole(value: Decimal, mode) -> Decimal:
    return value.quantize(Decimal(1), rounding=mode)


@dataclass(frozen=True)
class FormulaResult:
    """Per-period withholding with every intermediate (NL-007/NL-054 audit trail)."""
    tax_year: int
    age_group: str
    period: str
    with_tax_credit: bool
    single_elderly_credit: bool
    period_wage: Decimal          # tvl
    annual_wage: Decimal          # L
    above_lmax: bool
    tax_before_credits: Decimal   # X1
    general_credit: Decimal       # AHK (after topping off)
    elderly_credit: Decimal       # OUK
    single_elderly: Decimal       # AOK
    employment_credit: Decimal    # ARK
    annual_withholding: Decimal   # X
    withholding: Decimal          # x = X / F, 2 decimals
    employment_credit_period: Decimal  # ark = ARK / F, recorded on the loonstaat

    def as_dict(self) -> Dict[str, Any]:
        return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in asdict(self).items()}


def latest_year(on_or_before: int) -> Optional[int]:
    """The most recent year whose official figures are held here that is not after `on_or_before`. A new year whose
    Rekenvoorschriften are not added yet keeps using the latest figures (owner decision 2026-12-09: no Dutch payroll
    blocked at the year change; the real year's figures take over as soon as they are added)."""
    years = [y for y in WAGE_TAX_PARAMETERS if y <= on_or_before]
    return max(years) if years else None


def parameters_for(tax_year: int, age_group: str) -> Dict[str, Decimal]:
    year = WAGE_TAX_PARAMETERS.get(tax_year)
    if year is None:
        raise WageTaxFormulaError(f"no official Rekenvoorschriften parameters for tax year {tax_year} - add that "
                                  f"year's Belastingdienst annex before running Netherlands payroll for it")
    if age_group not in year:
        raise WageTaxFormulaError(f"unknown age group {age_group!r} (expected one of {AGE_GROUPS})")
    return year[age_group]


def age_group_for(birth_year: Optional[int], reached_aow: bool) -> str:
    """Table 2 group. `reached_aow` is true from the 1st day of the calendar month in which the AOW age is reached."""
    if not reached_aow:
        return BELOW_AOW
    if birth_year is None:
        raise WageTaxFormulaError("AOW-age employee without a birth year - the 1945/1946 group cannot be chosen")
    return AOW_BORN_1945_OR_EARLIER if birth_year <= 1945 else AOW_BORN_1946_OR_LATER


def _bracket(p: Dict[str, Decimal], L: Decimal):
    """(a, b, c) of table 2."""
    if L <= p["a2"]:
        return ZERO, p["b1"], ZERO
    if L <= p["a3"]:
        return p["a2"], p["b2"], p["c2"]
    return p["a3"], p["b3"], p["c3"]


def _general_credit(p, L):                                   # 2.2.3.1
    if L <= p["ahkg1"]:
        return p["ahkm1"]
    if L <= p["ahkg2"]:
        return max(ZERO, _whole(p["ahkm1"] - (L - p["ahkg1"]) * p["ahka1"], ROUND_CEILING))
    return ZERO


def _elderly_credit(p, L):                                   # 2.2.3.2
    if L <= p["oukg1"]:
        return p["oukm1"]
    if L <= p["oukg2"]:
        return max(ZERO, _whole(p["oukm1"] - (L - p["oukg1"]) * p["ouka1"], ROUND_CEILING))
    return ZERO


def _employment_credit(p, L):                                # 2.2.3.4
    if L > p["arkg4"]:
        return ZERO
    pos = lambda v: max(ZERO, v)  # noqa: E731
    step1 = min(_round(p["arko1"] * L, 5), p["arkm1"])
    step2 = min(step1 + _round(p["arko2"] * pos(L - p["arkg1"]), 5), p["arkm2"])
    step3 = min(step2 + _round(p["arko3"] * pos(L - p["arkg2"]), 5), p["arkm3"])
    ark = step3 - _round(p["arka1"] * pos(L - p["arkg3"]), 5)
    return max(ZERO, _whole(ark, ROUND_CEILING))


def period_withholding(period_wage, period: str, *, tax_year: int, age_group: str, with_tax_credit: bool,
                       single_elderly_credit: bool = False) -> FormulaResult:
    """Wage tax / national insurance for one pay period (Rekenvoorschriften 2.2, systematiek 2 above Lmax)."""
    period = getattr(period, "value", period)
    F = PERIOD_FACTORS.get(period)
    if F is None:
        raise WageTaxFormulaError(f"pay period {period!r} has no factor in Rekenvoorschriften table 1b "
                                  f"(day, week, four weeks, month, quarter)")
    if single_elderly_credit and age_group == BELOW_AOW:
        raise WageTaxFormulaError("the alleenstaande-ouderenkorting applies only from the AOW age")
    p = parameters_for(tax_year, age_group)
    tvl = _d(period_wage)
    raw = tvl * F
    Lmax, Lv = p["Lmax"], p["Lv"]
    # 2.2.5: a period wage up to Lmax/F (rounded UP to cents) is a table wage, even when tvl * F exceeds Lmax.
    lmax_period = _round(Lmax / F, 2, ROUND_CEILING)
    if raw <= 0:
        L, above = ZERO, False
    elif raw <= Lmax or tvl <= lmax_period:
        L, above = min(_whole(raw / Lv, ROUND_FLOOR) * Lv, Lmax), False
    else:
        L, above = _round(raw, 5), True

    if not above:                                            # 2.2.4, L <= Lmax
        a, b, c = _bracket(p, L)
        X1 = max(ZERO, _whole((L - a) * b / 100 + c, ROUND_FLOOR))
    else:                                                    # systematiek 2 (rekenregel)
        a, b, c = p["a3"], p["b3"], p["c3"]
        y = _round(_whole((Lmax - a) * b / 100 + c, ROUND_FLOOR) / F, 2)
        Y = _round(y * F, 5)
        above_period = _round((L - Lmax) / F, 5)
        Xboven = _round(_round(above_period * b / 100, 2, ROUND_DOWN) * F, 5)
        X1 = _round(Y + Xboven, 5)

    ahk = ouk = aok = ark = ZERO
    if with_tax_credit:
        ahk = _general_credit(p, L)
        ark = _employment_credit(p, L)                       # WHITE table only
        if age_group != BELOW_AOW:
            ouk = _elderly_credit(p, L)
            aok = p["aok1"] if single_elderly_credit else ZERO
    credits = ahk + ouk + ark + aok
    if X1 >= credits:
        X = X1 - credits
        X = _whole(X, ROUND_FLOOR) if not above else _round(X, 5)
    else:
        X = ZERO
        # Top off the credits in the order AOK, ARK, OUK, AHK so that their sum equals X1.
        excess = credits - X1
        cut = {}
        for name, amount in (("aok", aok), ("ark", ark), ("ouk", ouk), ("ahk", ahk)):
            take = min(amount, excess)
            cut[name] = amount - take
            excess -= take
        aok, ark, ouk, ahk = cut["aok"], cut["ark"], cut["ouk"], cut["ahk"]

    return FormulaResult(
        tax_year=tax_year, age_group=age_group, period=period, with_tax_credit=with_tax_credit,
        single_elderly_credit=single_elderly_credit, period_wage=tvl, annual_wage=L, above_lmax=above,
        tax_before_credits=X1, general_credit=ahk, elderly_credit=ouk, single_elderly=aok, employment_credit=ark,
        annual_withholding=X, withholding=_round(X / F, 2), employment_credit_period=_round(ark / F, 2))
