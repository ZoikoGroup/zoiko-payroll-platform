"""Hong Kong published standard values (skip-and-continue, 2026-12-14).

Used ONLY when the pinned pack has no row for an MPF value the calculator needs,
and only while ctx.hk_standard_values is True (the default). The pack always
wins; ctx.hk_standard_values = False keeps the fail-closed behaviour.

Values: MPFA "Mandatory Contributions - Employees" and "MPF Coverage" (the same
figures scripts/seed_hong_kong_canonical_pack.py seeds). The relevant-income
levels have been HK$7,100 / HK$30,000 a month (HK$280 / HK$1,000 a day) since
1 June 2014; rates 5% / 5% (stored as fractions, like the pack rows).
"""

from decimal import Decimal

MPF_VALUES = {
    "mpf_employee_rate": Decimal("0.05"),
    "mpf_employer_rate": Decimal("0.05"),
    "mpf_min_relevant_income_monthly": Decimal("7100"),
    "mpf_max_relevant_income_monthly": Decimal("30000"),
    "mpf_min_relevant_income_daily": Decimal("280"),
    "mpf_max_relevant_income_daily": Decimal("1000"),
    "mpf_regular_employee_min_age": Decimal("18"),
    "mpf_regular_employee_max_age": Decimal("64"),
    "mpf_regular_employee_days": Decimal("60"),
    "mpf_employee_holiday_days": Decimal("30"),
    "mpf_contribution_day": Decimal("10"),
    "mpf_inbound_exempt_months": Decimal("13"),
}
MPF_TEXT_VALUES = {"mpf_partial_month_threshold_basis": "MONTHLY_LEVELS"}

# MPF relevant income is every monetary wage, salary, leave pay, fee, commission, bonus, gratuity, perquisite or
# allowance (MPFSO s2) - so a pay component with no MPF classification row is counted as relevant income.
MPF_RI_DEFAULT_TREATMENT = "INCLUDED"


def note(key: str, value) -> str:
    return f"HK_STANDARD_VALUE: {key} = {value} (published MPFA value; the pack has no row)"
