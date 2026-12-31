"""South Africa published standard values (skip-and-continue, 2026-12-14).

Used ONLY when the statutory pack has no row (or an empty row) for a value the
engine needs, and only while ctx.za_standard_values is True (the default). The
pack always wins; the strict mode (ctx.za_standard_values = False) keeps the
fail-closed behaviour for pack verification.

The values are the 2026-27 tax year (1 March 2026 - 28 February 2027) figures
already shipped in south_africa_content (SARS Budget 2026 tables, UIF / SDL
Acts) - this module only makes them available to the engine as a fallback, it
never introduces a second copy of a number. A pay date from 1 March 2027 uses
the same values, recorded as CARRIED, until the 2027-28 Budget figures are
added here.
"""

from datetime import date
from decimal import Decimal

from app.modules.payroll.engine.countries import south_africa_content as _content

TAX_YEAR_2026_FROM = date(2026, 3, 1)
NEXT_TAX_YEAR_FROM = date(2027, 3, 1)        # 2027-28 values not published yet: carried

# key -> (kind, value): amount / employee_pct / employer_pct / text, from the shipped content.
_SCALARS = {}
for (_key, _label, _ee, _er, _flat, _text, _src, _pending, _from, _to) in _content.ZA_SCALAR_CONTENT:
    if _key in _content.ZA_EMPTY_BY_DESIGN:
        continue
    if _text is not None and str(_text).strip().upper() == "PENDING_G1":
        continue
    _SCALARS[_key] = {"employee_rate_pct": _ee, "employer_rate_pct": _er, "flat_amount": _flat,
                      "text_value": _text, "label": _label, "from": _from or TAX_YEAR_2026_FROM}

PAYE_BANDS = tuple(
    {"min_amount": Decimal(lo), "max_amount": None if hi is None else Decimal(hi),
     "rate_pct": Decimal(rate), "flat_amount": Decimal(base), "label": label}
    for (lo, hi, rate, base, label, _src) in _content.ZA_PAYE_BANDS
)

# Standard treatment of OTHER_EARNINGS (any earning that is not one of the named
# components, e.g. a salary remainder or an organisation allowance): ordinary
# remuneration for every base. Used only when the pack row is REVIEW or missing.
OTHER_EARNINGS_TREATMENT = {"PAYE": "INCLUDED", "UIF": "INCLUDED", "SDL": "INCLUDED",
                            "ETI": "INCLUDED", "COIDA": "INCLUDED"}

# Extra pay (owner decision 2026-12-31): overtime, bonus, commission and leave payout are remuneration for UIF, SDL
# and ETI as they are for PAYE, so a payslip with extra pay is calculated like in other countries instead of
# stopping on a REVIEW row. Used only when the pack row is REVIEW or missing; COIDA is not a payslip amount.
VARIABLE_PAY_TREATMENT = {component: {"UIF": "INCLUDED", "SDL": "INCLUDED", "ETI": "INCLUDED"}
                          for component in ("OVERTIME", "BONUS", "COMMISSION", "LEAVE_PAYOUT")}

# SDL: an employer whose annual leviable remuneration does not exceed this is exempt
# (Skills Development Levies Act s4(b)). Used when the registration does not say.
SDL_EXEMPTION_THRESHOLD = Decimal("500000")


def is_carried(pay_date) -> bool:
    return pay_date is not None and pay_date >= NEXT_TAX_YEAR_FROM


def scalar(key: str, attr: str, pay_date):
    """(value, note) for a scalar the pack lacks, or (None, None) when no published value exists."""
    row = _SCALARS.get(key)
    if row is None or row.get(attr) is None:
        return None, None
    if pay_date is not None and pay_date < row["from"]:
        return None, None
    value = row[attr]
    note = f"ZA_STANDARD_VALUE: {key} = {value} (published 2026-27 value"
    note += ", carried until the 2027-28 value is added)" if is_carried(pay_date) else ")"
    return value, note


def paye_bands_note(pay_date) -> str:
    note = "ZA_STANDARD_PAYE_BANDS: SARS 2026-27 PAYE tables used (the pack has no band rows"
    return note + "; carried until the 2027-28 tables are added)" if is_carried(pay_date) else note + ")"
