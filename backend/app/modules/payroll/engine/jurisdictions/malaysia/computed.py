"""Contribution schedules worked out from the statutory rate (owner decision 2026-12-11: nobody is blocked).

Used only through ``MyPack.schedule_or_computed`` when the official schedule table is not loaded or has no band
for the wage. The band construction, rates' row keys and rounding live in malaysia_content (no statutory number
here); the rates themselves are the pack's rows. Returns the same shape as ``MyPack.schedule``.
"""
from __future__ import annotations

from decimal import Decimal

from app.modules.payroll.engine.countries import malaysia_content as content
from app.modules.payroll.engine.jurisdictions.malaysia.pack import (HUNDRED, ZERO, MyPack, dec, money, round_by)

TWO = Decimal("2")


def _result(rule: str, member_class: str, wage, employee, employer, band, basis) -> dict:
    return {"employee": employee, "employer": employer, "rule": rule, "memberClass": member_class,
            "wage": money(wage), "rows": {"employee": None, "employer": None},
            "band": [money(band[0]), None if band[1] is None else money(band[1])],
            "computed": {"basis": money(basis), "source": content.SCHEDULE_COMPUTED_SOURCE}}


def _ceil_to(value: Decimal, width: Decimal) -> Decimal:
    steps = (value / width).to_integral_value(rounding="ROUND_CEILING")
    return steps * width


def epf(pack: MyPack, member_class: str, wage) -> dict:
    """Third Schedule construction: the rate on the band's upper limit, rounded up to the next ringgit; above the
    last band the rate on the actual wage."""
    wage = dec(wage)
    low_key, high_key = content.EPF_COMPUTED_RATE_KEYS[member_class]
    key = high_key if wage > pack.amount("my_epf_wage_band_threshold") else low_key
    rule = content.MY_EPF_SCHEDULE_RULE
    if wage <= dec(content.EPF_COMPUTED_NIL_UP_TO):
        return _result(rule, member_class, wage, ZERO, ZERO, (ZERO, dec(content.EPF_COMPUTED_NIL_UP_TO)), ZERO)
    basis, band = wage, (dec(content.EPF_COMPUTED_BANDS[-1][0]), None)
    previous = ZERO
    for up_to, width in content.EPF_COMPUTED_BANDS:
        if wage <= dec(up_to):
            basis = _ceil_to(wage - previous, dec(width)) + previous
            band = (basis - dec(width), basis)
            break
        previous = dec(up_to)

    def side(name):
        return round_by(content.EPF_COMPUTED_ROUNDING, basis * pack.pct(key, name) / HUNDRED)

    return _result(rule, member_class, wage, side("employee"), side("employer"), band, basis)


def _assumed_wage(wage: Decimal) -> tuple:
    lower = ZERO
    for up_to in content.SOCSO_COMPUTED_LOW_BANDS:
        if wage <= dec(up_to):
            return (lower + dec(up_to)) / TWO, (lower, dec(up_to))
        lower = dec(up_to)
    width = dec(content.SOCSO_COMPUTED_BAND_WIDTH)
    upper = _ceil_to(wage, width)
    return upper - width / TWO, (upper - width, upper)


def perkeso(pack: MyPack, rule: str, category: str, wage) -> dict:
    """Act 4 construction: the category's rate on the band's assumed wage (midpoint), rounded up to 5 sen. A foreign
    worker's LINDUNG 24 JAM employee component applies from its own row's date."""
    wage = dec(wage)
    if wage <= ZERO:
        return _result(rule, category, wage, ZERO, ZERO, (ZERO, ZERO), ZERO)
    assumed, band = _assumed_wage(wage)
    ee_pct, er_pct = (dec(v) for v in content.SOCSO_COMPUTED_RATES[category])
    if category == "FOREIGN_WORKER" and pack.in_force("my_fw_lindung_employee_rate"):
        ee_pct += pack.pct("my_fw_lindung_employee_rate", "employee")
    employee = round_by(content.SOCSO_COMPUTED_ROUNDING, assumed * ee_pct / HUNDRED)
    employer = round_by(content.SOCSO_COMPUTED_ROUNDING, assumed * er_pct / HUNDRED)
    return _result(rule, category, wage, employee, employer, band, assumed)


def eis(pack: MyPack, wage) -> dict:
    """Act 800 construction: the EIS rate (pack row) on the band's assumed wage, rounded up to 5 sen."""
    wage = dec(wage)
    rule = content.MY_EIS_SCHEDULE_RULE
    if wage <= ZERO:
        return _result(rule, "COVERED", wage, ZERO, ZERO, (ZERO, ZERO), ZERO)
    assumed, band = _assumed_wage(wage)
    employee = round_by(content.SOCSO_COMPUTED_ROUNDING, assumed * pack.pct("my_eis_rate_ref", "employee") / HUNDRED)
    employer = round_by(content.SOCSO_COMPUTED_ROUNDING, assumed * pack.pct("my_eis_rate_ref", "employer") / HUNDRED)
    return _result(rule, "COVERED", wage, employee, employer, band, assumed)
