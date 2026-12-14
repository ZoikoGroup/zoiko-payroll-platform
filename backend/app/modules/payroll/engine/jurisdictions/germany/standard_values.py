"""
Germany published standard values, built into the code (skip-and-continue, 2026-12-14).

The Germany engine reads its statutory values from effective-dated registry records (contribution ceilings,
long-term-care (PV) rates, Minijob/Midijob parameters, health funds). When a record is missing, or the only
record is an open-ended one from an EARLIER year (so a January 2027 payroll would otherwise silently reuse the
2026 ceilings), the engine uses the published value for the payroll year from this file instead and records a
note on the payslip's calculation trace. A registry record that starts in the payroll year always wins.

Sources:
- Contribution ceilings: Sozialversicherungs-Rechengroessenverordnung 2026 and 2027 (Bundesrat 20 Nov 2026):
  RV/ALV 8,450 -> 8,850 EUR a month; GKV/PV 5,812.50 -> 6,375 EUR a month.
- Average supplementary health contribution (durchschnittlicher Zusatzbeitragssatz, BMG): 2.9% for 2026 and 2027.
- PV rates (SGB XI sections 55 and 58): unchanged for 2027 until a change is law.
- Minijob limit (section 8 Abs. 1a SGB IV, minimum wage x 130 / 3, rounded up): 603 EUR (2026), 633 EUR (2027,
  minimum wage 14.60 EUR; DRV announcement 9 Dec 2026). Midijob upper limit 2,000 EUR (section 20 Abs. 2 SGB IV).
- Midijob formula (section 20 Abs. 2a SGB IV): total base = F x G + ((O - G x F) / (O - G)) x (AE - G) and
  employee base = (O / (O - G)) x (AE - G), written as multiplier x AE - subtrahend. Factor F 2026 = 0.6619;
  the 2027 factor F is announced by the BMAS by 31 Dec 2026 - total contribution rates are unchanged, so 0.6619 is
  carried and noted until it is published.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Optional

D = Decimal

# (monthly, annual) per branch.
CEILINGS = {
    2026: {"GKV_PV": (D("5812.50"), D("69750.00")), "RV_ALV": (D("8450.00"), D("101400.00"))},
    2027: {"GKV_PV": (D("6375.00"), D("76500.00")), "RV_ALV": (D("8850.00"), D("106200.00"))},
}

AVERAGE_SUPPLEMENTARY_RATE = {2026: D("2.9"), 2027: D("2.9")}

# child_category -> (total, standard employee, employer, saxony employee, saxony employer)
_PV_2026 = {
    "1": (D("3.60"), D("1.80"), D("1.80"), D("2.30"), D("1.30")),
    "2": (D("3.35"), D("1.55"), D("1.80"), D("2.05"), D("1.30")),
    "3": (D("3.10"), D("1.30"), D("1.80"), D("1.80"), D("1.30")),
    "4": (D("2.85"), D("1.05"), D("1.80"), D("1.55"), D("1.30")),
    "5_PLUS": (D("2.60"), D("0.80"), D("1.80"), D("1.30"), D("1.30")),
    "CHILDLESS": (D("4.20"), D("2.40"), D("1.80"), D("2.90"), D("1.30")),
}
PV_RATES = {2026: _PV_2026, 2027: dict(_PV_2026)}

_MINI_MIDI_2026 = {
    "employer_insolvency_levy_rate": D("0.15"),
    "midijob_employee_base_multiplier": D("1.4316392269"),
    "midijob_employee_base_subtrahend": D("863.2784538207"),
    "midijob_pv_childless_surcharge_rate": D("0.6"),
    "midijob_total_base_multiplier": D("1.1459372226"),
    "midijob_total_base_subtrahend": D("291.8744452399"),
    "midijob_upper_threshold": D("2000"),
    "minijob_employee_pension_topup_rate": D("3.6"),
    "minijob_employer_health_rate": D("13"),
    "minijob_employer_pension_rate": D("15"),
    "minijob_flat_tax_rate": D("2"),
    "minijob_u1_rate": D("0.8"),
    "minijob_u2_rate": D("0.22"),
    "minijob_u3_rate": D("0.15"),
    "minijob_upper_threshold": D("603"),
}
# 2027: Minijob limit 633 (G); Midijob coefficients recomputed with G = 633, O = 2000, F = 0.6619 (carried).
MINIJOB_MIDIJOB = {
    2026: _MINI_MIDI_2026,
    2027: {
        **_MINI_MIDI_2026,
        "minijob_upper_threshold": D("633"),
        "midijob_total_base_multiplier": D("1.1565598391"),
        "midijob_total_base_subtrahend": D("313.1196781273"),
        "midijob_employee_base_multiplier": D("1.4630577908"),
        "midijob_employee_base_subtrahend": D("926.1155815655"),
    },
}
MIDIJOB_FACTOR_F_CARRIED = {2027}  # years whose factor F is not yet published (0.6619 carried)

FIRST_YEAR, LAST_YEAR = min(CEILINGS), max(CEILINGS)

# Defaults for an employee with no Germany statutory profile, or a profile missing a fact.
DEFAULT_TAX_CLASS = "I"
DEFAULT_HEALTH_STATUS = "PUBLIC"
FALLBACK_CHURCH_TAX_RATE = D("9")  # 14 of 16 Laender; Bavaria and Baden-Wuerttemberg are 8%

# Free-text organization state -> ISO Land code used by CHURCH_TAX_LAND_RATES.
_LAND_NAMES = {
    "DE-BW": ("bw", "baden-wurttemberg", "baden-wuerttemberg", "baden-württemberg"),
    "DE-BY": ("by", "bayern", "bavaria"),
    "DE-BE": ("be", "berlin"),
    "DE-BB": ("bb", "brandenburg"),
    "DE-HB": ("hb", "bremen"),
    "DE-HH": ("hh", "hamburg"),
    "DE-HE": ("he", "hessen", "hesse"),
    "DE-MV": ("mv", "mecklenburg-vorpommern", "mecklenburg-western pomerania", "mecklenburg western pomerania"),
    "DE-NI": ("ni", "niedersachsen", "lower saxony"),
    "DE-NW": ("nw", "nrw", "nordrhein-westfalen", "north rhine-westphalia", "north rhine westphalia"),
    "DE-RP": ("rp", "rheinland-pfalz", "rhineland-palatinate", "rhineland palatinate"),
    "DE-SL": ("sl", "saarland"),
    "DE-SN": ("sn", "sachsen", "saxony"),
    "DE-ST": ("st", "sachsen-anhalt", "saxony-anhalt", "saxony anhalt"),
    "DE-SH": ("sh", "schleswig-holstein"),
    "DE-TH": ("th", "thuringen", "thueringen", "thüringen", "thuringia"),
}
_LAND_LOOKUP = {name: code for code, names in _LAND_NAMES.items() for name in names}


def land_code(state: Optional[str]) -> Optional[str]:
    """'Bayern' / 'Bavaria' / 'BY' / 'DE-BY' -> 'DE-BY'; None when not recognised."""
    text = (state or "").strip().lower()
    if not text:
        return None
    if text.startswith("de-") and text.upper() in _LAND_NAMES:
        return text.upper()
    return _LAND_LOOKUP.get(text)


def year_used(pay_date: Optional[date]) -> tuple[int, bool]:
    """(table year to use, carried?) - a year past the table carries the newest year forward."""
    year = (pay_date or date.today()).year
    if year in CEILINGS:
        return year, False
    return (LAST_YEAR, True) if year > LAST_YEAR else (FIRST_YEAR, True)


def ceiling(branch: str, pay_date: Optional[date]) -> SimpleNamespace:
    year, _ = year_used(pay_date)
    monthly, annual = CEILINGS[year][branch]
    return SimpleNamespace(id=None, branch=branch, monthly_ceiling=monthly, annual_ceiling=annual,
                           effective_from=date(year, 1, 1), effective_to=None, status="STANDARD_VALUE")


def pv_configuration(child_category: str, is_saxony: bool, pay_date: Optional[date]) -> SimpleNamespace:
    year, _ = year_used(pay_date)
    total, ee, er, sx_ee, sx_er = PV_RATES[year][child_category]
    return SimpleNamespace(id=None, child_category=child_category, is_saxony=bool(is_saxony), total_rate_pct=total,
                           standard_employee_rate_pct=ee, employer_rate_pct=er, saxony_employee_rate_pct=sx_ee,
                           saxony_employer_rate_pct=sx_er, effective_from=date(year, 1, 1), effective_to=None,
                           status="STANDARD_VALUE")


def average_health_fund(fund_code: Optional[str], pay_date: Optional[date]) -> SimpleNamespace:
    year, _ = year_used(pay_date)
    return SimpleNamespace(id=None, health_fund_id=(fund_code or None),
                           fund_name="Average supplementary rate (BMG durchschnittlicher Zusatzbeitragssatz)",
                           supplementary_rate_pct=AVERAGE_SUPPLEMENTARY_RATE[year], is_average_rate=True,
                           u1_rate_pct=None, u2_rate_pct=None, effective_from=date(year, 1, 1), effective_to=None,
                           status="STANDARD_VALUE")


def minijob_midijob_parameter(code: str, pay_date: Optional[date]) -> Optional[SimpleNamespace]:
    year, _ = year_used(pay_date)
    value = MINIJOB_MIDIJOB[year].get(code)
    if value is None:
        return None
    return SimpleNamespace(id=None, parameter_code=code, value=value, effective_from=date(year, 1, 1),
                           effective_to=None, status="STANDARD_VALUE")


def record_year(record) -> Optional[int]:
    start = getattr(record, "effective_from", None)
    return getattr(start, "year", None)


def is_stale(record, pay_date: Optional[date]) -> bool:
    """True when `record` is an open-ended record from an earlier year than the payroll year AND this file has
    the payroll year's own value (so a January 2027 run does not silently reuse a 2026 record)."""
    if record is None or pay_date is None:
        return False
    start_year = record_year(record)
    return start_year is not None and start_year < pay_date.year and pay_date.year in CEILINGS
