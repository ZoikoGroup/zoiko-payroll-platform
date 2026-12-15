"""
engine/jurisdictions/france/standard_values.py
----------------------------------------------
Published France statutory values used when payroll would otherwise stop on a missing value (skip-and-continue,
owner-approved 2026-12-14). Every value is dated from the official text it comes from; a pack / organisation row that
is at least as recent as the value here still wins (france.py decides), and every use of a value from this file is
recorded on the payslip under `fallbacks`.

Sources (read 2026-12-14):
* PAS default grids (taux par défaut, métropole et hors de France) — BOFiP BOI-BAREME-000037:
  - version 10/04/2025 (grid "à compter du 1er mai 2025", loi n° 2025-127 du 14 février 2025 art. 2) — in force until the
    1 May 2026 grid; it is therefore the grid for January–April 2026;
  - versions 07/04/2026 and 06/07/2026 (grid "à compter du 1er mai 2026", loi n° 2026-103 du 19 février 2026 de finances
    pour 2026) — identical band for band. Lower limit inclusive, upper limit exclusive.
* Short-contract abatement (CGI art. 204 H III 1 d) — BOI-BAREME-000037: 748 € from 1 Jan 2026 (1 495,04 / 2), 766 € from
  1 Jun 2026 (1 531,12 / 2). The BOFiP has not yet restated it for the 1 Dec 2026 SMIC, so 766 € is carried.
* SMIC — 12,02 € / 1 823,03 € (1 Jan 2026), 12,31 € / 1 867,02 € (1 Jun 2026), 12,51 € / 1 897,35 € (1 Dec 2026,
  décret n° 2026-1082 du 25 novembre 2026; service-public.gouv.fr A17008, 26 Nov 2026). The 1 Jan 2027 revaluation is
  not published yet: the 1 Dec 2026 SMIC is carried (it can only stay or rise).
* PASS / PMSS — 48 060 / 4 005 (2026); 48 900 / 4 075 (2027, arrêté du 18 novembre 2026, JO 28 Nov 2026;
  service-public.gouv.fr A15386, updated 2 Dec 2026).
* RGDU frozen SMIC reference (décret n° 2026-509): the 1 January SMIC × 1 820 h. 2027: the 1 Jan 2027 SMIC is not yet
  published, so 12,51 € (the SMIC in force on 31 Dec 2026, which the January revaluation cannot lower) is carried.
* National average AT/MP rate 2026: 2,08 % (arrêté du 30 décembre 2025, JO 31 Dec 2025) — used only for an establishment
  with no AT/MP rate on record.
"""

from datetime import date
from decimal import Decimal
from typing import Optional

# ── PAS default grids: (valid_from, [(lower, upper_or_None, rate_pct), ...]) newest last ─────────────────────────────
_GRID_MAY_2025 = [
    ("0", "1620", "0"), ("1620", "1683", "0.5"), ("1683", "1791", "1.3"), ("1791", "1911", "2.1"),
    ("1911", "2042", "2.9"), ("2042", "2151", "3.5"), ("2151", "2294", "4.1"), ("2294", "2714", "5.3"),
    ("2714", "3107", "7.5"), ("3107", "3539", "9.9"), ("3539", "3983", "11.9"), ("3983", "4648", "13.8"),
    ("4648", "5574", "15.8"), ("5574", "6974", "17.9"), ("6974", "8711", "20"), ("8711", "12091", "24"),
    ("12091", "16376", "28"), ("16376", "25706", "33"), ("25706", "55062", "38"), ("55062", None, "43"),
]
_GRID_MAY_2026 = [
    ("0", "1635", "0"), ("1635", "1698", "0.5"), ("1698", "1807", "1.3"), ("1807", "1928", "2.1"),
    ("1928", "2060", "2.9"), ("2060", "2170", "3.5"), ("2170", "2315", "4.1"), ("2315", "2738", "5.3"),
    ("2738", "3135", "7.5"), ("3135", "3571", "9.9"), ("3571", "4019", "11.9"), ("4019", "4690", "13.8"),
    ("4690", "5624", "15.8"), ("5624", "7037", "17.9"), ("7037", "8789", "20"), ("8789", "12200", "24"),
    ("12200", "16523", "28"), ("16523", "25937", "33"), ("25937", "55558", "38"), ("55558", None, "43"),
]
PAS_GRIDS = [
    (date(2025, 5, 1), "BOI-BAREME-000037 grille métropole 1er mai 2025", _GRID_MAY_2025),
    (date(2026, 5, 1), "BOI-BAREME-000037 grille métropole 1er mai 2026", _GRID_MAY_2026),
]

# ── Dated parameters: key -> [(valid_from, value), ...] oldest first ─────────────────────────────────────────────────
PARAMETERS = {
    "fr_pass_annual": [(date(2026, 1, 1), "48060"), (date(2027, 1, 1), "48900")],
    "fr_pmss": [(date(2026, 1, 1), "4005"), (date(2027, 1, 1), "4075")],
    "fr_smic_hourly": [(date(2026, 1, 1), "12.02"), (date(2026, 6, 1), "12.31"), (date(2026, 12, 1), "12.51")],
    "fr_smic_monthly": [(date(2026, 1, 1), "1823.03"), (date(2026, 6, 1), "1867.02"), (date(2026, 12, 1), "1897.35")],
    "fr_smic_rgdu_hourly": [(date(2026, 1, 1), "12.02"), (date(2027, 1, 1), "12.51")],
    "fr_smic_rgdu_annual": [(date(2026, 1, 1), "21876.64"), (date(2027, 1, 1), "22768.20")],
    "fr_pas_short_contract_abatement": [(date(2026, 1, 1), "748"), (date(2026, 6, 1), "766")],
    "fr_pas_apprentice_threshold": [(date(2026, 1, 1), "21876")],
}
# Keys whose newest value above is carried (the next official figure is not published yet), by year.
CARRIED = {
    2027: {"fr_smic_hourly", "fr_smic_monthly", "fr_smic_rgdu_hourly", "fr_smic_rgdu_annual",
           "fr_pas_short_contract_abatement", "fr_pas_apprentice_threshold"},
}

NATIONAL_AVERAGE_ATMP_RATE_PCT = {2026: Decimal("2.08")}

# FNAL / CFP employer-size thresholds (Code de la sécurité sociale L.834-1, Code du travail L.6331-1).
FNAL_50_EMPLOYEES = 50
CFP_11_EMPLOYEES = 11


def parameter(key: str, pay_date: date) -> Optional[tuple]:
    """(value, valid_from) of the published value in force on pay_date, or None when this file has no value for key.
    A date before the first entry uses the first entry; after the last, the last (carried)."""
    entries = PARAMETERS.get(key)
    if not entries:
        return None
    chosen = entries[0]
    for valid_from, value in entries:
        if valid_from <= pay_date:
            chosen = (valid_from, value)
    return Decimal(chosen[1]), chosen[0]


def is_carried(key: str, pay_date: date) -> bool:
    return key in CARRIED.get(pay_date.year, set())


def pas_grid(pay_date: date) -> tuple:
    """(label, bands) of the default PAS grid in force on pay_date; bands are (lower, upper_or_None, rate_pct) Decimals."""
    chosen = PAS_GRIDS[0]
    for entry in PAS_GRIDS:
        if entry[0] <= pay_date:
            chosen = entry
    label = chosen[1]
    bands = [(Decimal(lo), Decimal(hi) if hi is not None else None, Decimal(rate)) for lo, hi, rate in chosen[2]]
    return label, bands


def pas_grid_rate(pay_date: date, monthly_base: Decimal) -> tuple:
    """(rate_pct, band_label) for monthly_base on the default grid in force on pay_date."""
    label, bands = pas_grid(pay_date)
    for lo, hi, rate in bands:
        if monthly_base >= lo and (hi is None or monthly_base < hi):
            return rate, f"{label}: band {lo} to {hi if hi is not None else 'no limit'} at {rate}%"
    lo, hi, rate = bands[-1]
    return rate, f"{label}: band {lo} to no limit at {rate}%"


def national_average_atmp_rate(pay_date: date) -> tuple:
    """(rate_pct, carried) — the newest published year at or before pay_date's year."""
    years = sorted(y for y in NATIONAL_AVERAGE_ATMP_RATE_PCT if y <= pay_date.year) or sorted(NATIONAL_AVERAGE_ATMP_RATE_PCT)
    year = years[-1]
    return NATIONAL_AVERAGE_ATMP_RATE_PCT[year], year != pay_date.year


def fnal_class_for(headcount: int) -> str:
    return "0p50" if (headcount or 0) >= FNAL_50_EMPLOYEES else "0p10"


def cfp_class_for(headcount: int) -> str:
    return "1p00" if (headcount or 0) >= CFP_11_EMPLOYEES else "0p55"
