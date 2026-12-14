"""Policy/pack-driven overtime (pure calculation). The pack multipliers below are TEST FIXTURES, not statutory values: the real FR pack
carries no overtime premium keys, so FR reads 'not configured' until its spec supplies them."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

D = Decimal


def _rec(d, hours, status="present"):
    return SimpleNamespace(date=d, hours=str(hours), status=status)


def _week(start, hours_per_day):
    from datetime import timedelta
    return [_rec(start + timedelta(days=i), h) for i, h in enumerate(hours_per_day)]


FR_FIXTURE_PACK = {"fr_fulltime_monthly_hours": "151.67", "ot_weekly_threshold_hours": "35", "ot_tier1_multiplier": "1.25",
                   "ot_tier2_multiplier": "1.5", "ot_tier2_after_weekly_hours": "43"}


def _policy(**kw):
    return SimpleNamespace(**{"overtime_basis": None, "overtime_multiplier": None, "overtime_tier2_multiplier": None,
                              "overtime_tier2_after_weekly_hours": None, **kw})


def test_fr_weekly_example_39h_over_35h():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("FR", FR_FIXTURE_PACK, _policy(), 420, 5)
    assert rule["configured"] and rule["basis"] == "weekly" and rule["divisor"] == D("151.67")
    assert rule["divisorSource"] == "pack:fr_fulltime_monthly_hours" and rule["source"].startswith("pack:ot_tier1_multiplier")
    # Mon-Fri 8,8,8,8,7 = 39 h in week of Mon 2026-01-05
    recs = _week(date(2026, 1, 5), [8, 8, 8, 8, 7])
    units = O.overtime_units(recs, rule, 0, date(2026, 1, 1), date(2026, 1, 11))
    assert len(units) == 1 and units[0]["unit"] == "week" and units[0]["tier1Minutes"] == 240 and units[0]["tier2Minutes"] == 0
    priced = O.price_overtime(units, rule, D("3500"), False)
    assert priced["hours"] == D("4") and priced["hourlyRate"].quantize(D("0.0001")) == D("23.0764")
    assert priced["amount"] == D("115.38")     # 4 h x 23.0764 x 1.25


def test_fr_second_band_above_43h():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("FR", FR_FIXTURE_PACK, _policy(), 420, 5)
    recs = _week(date(2026, 1, 5), [10, 10, 10, 10, 6])     # 46 h
    u = O.overtime_units(recs, rule, 0, date(2026, 1, 1), date(2026, 1, 11))[0]
    assert (u["tier1Minutes"], u["tier2Minutes"]) == (8 * 60, 3 * 60)


def test_weekly_unit_belongs_to_run_holding_the_weeks_sunday():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("FR", FR_FIXTURE_PACK, _policy(), 420, 5)
    recs = _week(date(2026, 1, 26), [9, 9, 9, 9, 9])        # Sun is 1 Feb
    assert O.overtime_units(recs, rule, 0, date(2026, 1, 1), date(2026, 1, 31)) == []
    assert len(O.overtime_units(recs, rule, 0, date(2026, 2, 1), date(2026, 2, 28))) == 1


def test_no_pack_multiplier_and_no_policy_rate_is_not_configured():
    from app.modules.payroll import overtime as O
    for country in ("FR", "IN"):
        r = O.resolve_rule(country, {"fr_fulltime_monthly_hours": "151.67"}, _policy(), 480, 5)
        assert r["configured"] is False and f"Overtime rule not configured for {country}" in r["reason"]
    assert O.overtime_units([_rec(date(2026, 1, 5), 12)], r, 0, date(2026, 1, 1), date(2026, 1, 31)) == []


def test_policy_needs_basis_as_well_as_rate():
    from app.modules.payroll import overtime as O
    r = O.resolve_rule("IN", {}, _policy(overtime_multiplier="2"), 480, 5)
    assert r["configured"] is False and "no overtime basis" in r["reason"]


def test_india_daily_policy_rate():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("IN", {}, _policy(overtime_basis="daily", overtime_multiplier="2"), 480, 5)
    assert rule["configured"] and rule["basis"] == "daily" and rule["source"] == "policy:overtime_multiplier+policy:basis+standard day"
    assert rule["divisor"] == D(40) * 52 / 12 and rule["divisorSource"].startswith("policy")      # 173.333..., never rounded to 173.33
    recs = [_rec(date(2026, 1, 5), 10), _rec(date(2026, 1, 6), 8), _rec(date(2026, 1, 7), 8.5)]
    units = O.overtime_units(recs, rule, 0, date(2026, 1, 1), date(2026, 1, 31))
    assert [(u["key"], u["tier1Minutes"]) for u in units] == [("2026-01-05", 120), ("2026-01-07", 30)]
    priced = O.price_overtime(units, rule, D("50000"), False)
    exact = D(2.5) * D(50000) * 12 / (D(40) * 52) * 2          # 2.5 h x (50000 x 12 / (40 x 52)) x 2, rounded once at the end
    assert priced["hours"] == D("2.5") and priced["amount"] == exact.quantize(D("0.01")) == D("1442.31")


def test_minimum_overtime_minutes_filters_small_excess():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("IN", {}, _policy(overtime_basis="daily", overtime_multiplier="1.5"), 480, 5)
    recs = [_rec(date(2026, 1, 5), 8.25), _rec(date(2026, 1, 6), 9)]
    units = O.overtime_units(recs, rule, 30, date(2026, 1, 1), date(2026, 1, 31))
    assert [u["key"] for u in units] == ["2026-01-06"]


def test_approval_required_pays_only_approved_minutes():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("IN", {}, _policy(overtime_basis="daily", overtime_multiplier="1.5"), 480, 5)
    recs = [_rec(date(2026, 1, 5), 10), _rec(date(2026, 1, 6), 10)]
    units = O.overtime_units(recs, rule, 0, date(2026, 1, 1), date(2026, 1, 31))
    none = O.price_overtime(units, rule, D("40000"), True, {})
    assert none["amount"] == 0 and none["pendingMinutes"] == 240
    one = O.price_overtime(units, rule, D("40000"), True, {"day:2026-01-05": 120})
    assert one["hours"] == D("2") and one["pendingMinutes"] == 120 and len(one["pendingUnits"]) == 1
    free = O.price_overtime(units, rule, D("40000"), False, {})
    assert free["hours"] == D("4")


def test_absent_and_leave_days_do_not_count():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("IN", {}, _policy(overtime_basis="daily", overtime_multiplier="1.5"), 480, 5)
    recs = [_rec(date(2026, 1, 5), 12, "leave"), _rec(date(2026, 1, 6), 12, "absent")]
    assert O.overtime_units(recs, rule, 0, date(2026, 1, 1), date(2026, 1, 31)) == []


def test_both_basis_does_not_double_count_daily_excess_in_weekly():
    from app.modules.payroll import overtime as O
    pack = {"ot_daily_threshold_hours": "8", "ot_weekly_threshold_hours": "40", "ot_tier1_multiplier": "1.25"}
    rule = O.resolve_rule("XX", pack, _policy(), 480, 5)
    assert rule["basis"] == "both"
    recs = _week(date(2026, 1, 5), [10, 8, 8, 8, 8, 4])      # daily excess 2 h; week total 46 h -> weekly excess 6 h, minus 2 already
    units = O.overtime_units(recs, rule, 0, date(2026, 1, 1), date(2026, 1, 11))
    total = sum(u["tier1Minutes"] for u in units)
    assert total == 6 * 60


def test_country_managed_engines_listed():
    from app.modules.payroll.overtime import COUNTRY_MANAGED
    assert {"SG", "HK", "MX", "DE", "JP"} <= set(COUNTRY_MANAGED)
    assert "FR" not in COUNTRY_MANAGED and "IN" not in COUNTRY_MANAGED
