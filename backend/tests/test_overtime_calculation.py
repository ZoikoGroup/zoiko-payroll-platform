"""Policy/pack-driven overtime (pure calculation). Every policy-path country pays approved hours x the organisation's own hourly rate
in the employee's payroll currency; only a pack with a legal overtime multiplier (ZA, AE, or the generic ot_* keys) is priced from the
monthly base. The pack multipliers below are TEST FIXTURES, not statutory values: the real FR pack carries no overtime premium keys,
so FR is paid at the organisation's rate."""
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
    return SimpleNamespace(**{"overtime_hourly_rates": None, **kw})


def _inr(rate="250"):
    return _policy(overtime_hourly_rates={"INR": rate})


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


def test_no_pack_multiplier_and_no_rate_for_the_currency_is_not_configured():
    from app.modules.payroll import overtime as O
    for country, cur in (("FR", "EUR"), ("IN", "INR")):
        r = O.resolve_rule(country, {"fr_fulltime_monthly_hours": "151.67"}, _policy(), 480, 5, currency=cur)
        assert r["configured"] is False and f"Overtime hourly rate not set for {cur}" in r["reason"]
        assert r["fixWhere"] == "Policy > Leave & Overtime > Overtime payment rate per hour"
    assert O.overtime_units([_rec(date(2026, 1, 5), 12)], r, 0, date(2026, 1, 1), date(2026, 1, 31)) == []


def test_a_rate_in_another_currency_is_never_used_or_converted():
    from app.modules.payroll import overtime as O
    r = O.resolve_rule("UK", {}, _policy(overtime_hourly_rates={"INR": "250"}), 480, 5, currency="GBP")
    assert r["configured"] is False and "GBP" in r["reason"]
    ok = O.resolve_rule("UK", {}, _policy(overtime_hourly_rates={"INR": "250", "GBP": "12.50"}), 480, 5, currency="gbp")
    assert ok["configured"] and ok["hourlyRate"] == D("12.50") and ok["currency"] == "GBP"


def test_organisation_rate_250_for_5_hours_is_1250():
    """The spec example: rate 250 / h, 5 approved hours (one 13 h day against an 8 h standard day) -> 1,250.00. No Basic, no multiplier."""
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("IN", {}, _inr("250"), 480, 5, currency="INR")
    assert rule["configured"] and rule["mode"] == "organisation_rate" and rule["basis"] == "daily"
    assert rule["source"] == "policy:overtime_hourly_rates.INR+policy:standard working day" and rule["divisor"] is None
    assert (rule["tier1Multiplier"], rule["tier2Multiplier"]) == (D(1), None)
    units = O.overtime_units([_rec(date(2026, 1, 5), 13)], rule, 30, date(2026, 1, 1), date(2026, 1, 31))
    assert [(u["key"], u["tier1Minutes"]) for u in units] == [("2026-01-05", 300)]
    for base in (D("30000"), D("999999"), None):                      # the monthly salary plays no part
        priced = O.price_overtime(units, rule, base, True, {"day:2026-01-05": 300})
        assert priced["amount"] == D("1250.00") and priced["hours"] == D("5") and priced["hourlyRate"] == D("250")
    assert O.price_overtime(units, rule, None, True, {})["amount"] == 0             # pending: nothing paid


def test_india_daily_organisation_rate_with_decimals():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("IN", {}, _inr("250.50"), 480, 5, currency="INR")
    recs = [_rec(date(2026, 1, 5), 10), _rec(date(2026, 1, 6), 8), _rec(date(2026, 1, 7), 8.5)]
    units = O.overtime_units(recs, rule, 0, date(2026, 1, 1), date(2026, 1, 31))
    assert [(u["key"], u["tier1Minutes"]) for u in units] == [("2026-01-05", 120), ("2026-01-07", 30)]
    priced = O.price_overtime(units, rule, D("50000"), False)
    assert priced["hours"] == D("2.5") and priced["amount"] == D("626.25")          # 2.5 h x 250.50, rounded once
    third = O.price_overtime(O.overtime_units([_rec(date(2026, 1, 5), 8 + 1 / 3)], rule, 0, date(2026, 1, 1), date(2026, 1, 31)),
                             rule, None, False)
    assert third["amount"] == D("83.50")                                            # 20 min x 250.50 / 60 = 83.50


def test_whole_unit_currency_rounds_to_whole_yen():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("XX", {}, _policy(overtime_hourly_rates={"JPY": "1500"}), 480, 5, currency="JPY")
    assert rule["decimals"] == 0
    units = O.overtime_units([_rec(date(2026, 1, 5), 8 + 0.5 + 1 / 60)], rule, 0, date(2026, 1, 1), date(2026, 1, 31))
    priced = O.price_overtime(units, rule, None, False)
    assert priced["amount"] == D("775") and "0 dp" in priced["rounding"]           # 31 min x 1500 / 60 = 775


def test_clean_hourly_rates_validates_and_formats():
    import pytest
    from app.modules.payroll import overtime as O
    assert O.clean_hourly_rates({"inr": "250", "GBP": 12.5, "JPY": "1500", "EUR": ""}) == {"INR": "250.00", "GBP": "12.50", "JPY": "1500"}
    assert O.clean_hourly_rates({"INR": "1,250.5"}) == {"INR": "1250.50"}
    assert O.clean_hourly_rates({}) == {}
    for bad, msg in (({"INR": "-1"}, "more than 0"), ({"INR": "0"}, "more than 0"), ({"INR": "abc"}, "must be a number"),
                     ({"INR": "12.345"}, "at most 2 decimal places"), ({"JPY": "10.5"}, "whole amounts only"),
                     ({"RUPEE": "10"}, "not a currency code"), ({"INR": "5000000"}, "too high"), ({"INR": True}, "must be a number"),
                     ({"INR": "NaN"}, "must be a number"), (["INR"], "must be an object")):
        with pytest.raises(ValueError, match=msg):
            O.clean_hourly_rates(bad)


def test_minimum_overtime_minutes_filters_small_excess():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("IN", {}, _inr(), 480, 5, currency="INR")
    recs = [_rec(date(2026, 1, 5), 8.25), _rec(date(2026, 1, 6), 9)]
    units = O.overtime_units(recs, rule, 30, date(2026, 1, 1), date(2026, 1, 31))
    assert [u["key"] for u in units] == ["2026-01-06"]


def test_approval_required_pays_only_approved_minutes():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("IN", {}, _inr(), 480, 5, currency="INR")
    recs = [_rec(date(2026, 1, 5), 10), _rec(date(2026, 1, 6), 10)]
    units = O.overtime_units(recs, rule, 0, date(2026, 1, 1), date(2026, 1, 31))
    none = O.price_overtime(units, rule, D("40000"), True, {})
    assert none["amount"] == 0 and none["pendingMinutes"] == 240
    one = O.price_overtime(units, rule, D("40000"), True, {"day:2026-01-05": 120})
    assert one["hours"] == D("2") and one["pendingMinutes"] == 120 and len(one["pendingUnits"]) == 1 and one["amount"] == D("500.00")
    free = O.price_overtime(units, rule, D("40000"), False, {})
    assert free["hours"] == D("4")


def test_absent_and_leave_days_do_not_count():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("IN", {}, _inr(), 480, 5, currency="INR")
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


def _ot_minutes(units):
    return sum(u["tier1Minutes"] + u["tier2Minutes"] for u in units)


def _override(rec, minutes):
    rec.overtime_minutes = minutes
    return rec


def test_override_lowers_or_stops_overtime_but_never_adds_hours_not_worked():
    from app.modules.payroll import overtime as O
    start, end = date(2026, 1, 5), date(2026, 1, 11)
    daily = O.resolve_rule("IN", {}, _inr(), 480, 5, currency="INR")
    run = lambda rule, recs, **kw: _ot_minutes(O.overtime_units(recs, rule, 0, start, end, **kw))
    ten = lambda: _rec(start, 10)
    assert run(daily, [ten()]) == 120 and run(daily, [_override(ten(), None)]) == 120
    assert run(daily, [_override(ten(), 0)]) == 0
    assert run(daily, [_override(ten(), 60)]) == 60
    assert run(daily, [_override(ten(), 600)]) == 120, "more than was worked is never paid"
    assert run(daily, [_override(_rec(start, 7), 60)]) == 0, "a short day has no extra time to pay"

    weekly = O.resolve_rule("IN", {"ot_weekly_threshold_hours": "40"}, _inr(), 480, 5, currency="INR")   # a pack's weekly threshold
    week = lambda: _week(start, [9, 8, 8, 8, 8])
    assert run(weekly, week()) == 60
    recs = week(); _override(recs[0], 0)
    assert run(weekly, recs) == 0
    saturday = week() + [_rec(date(2026, 1, 10), 6)]
    # Bug 3 (2027-01-01): under an organisation rate a weekly-off day is never hourly overtime (it is paid as OT - Full / Half day).
    assert run(weekly, saturday) == 60, "a weekly-off day's hours are not hourly overtime"
    _override(saturday[-1], 0)
    assert run(weekly, saturday) == 60


def test_override_on_a_premium_rest_day_limits_the_whole_day():
    from app.modules.payroll import overtime as O
    sunday = date(2026, 1, 11)
    rule = {"configured": True, "basis": "daily", "dailyThresholdMin": 480, "standardDayMin": 480, "sundayMultiplier": D("2"), "restDayScope": "sunday"}
    units = lambda rec: O.overtime_units([rec], rule, 0, sunday, sunday)
    assert _ot_minutes(units(_rec(sunday, 5))) == 300
    assert _ot_minutes(units(_override(_rec(sunday, 5), 120))) == 120
    assert units(_override(_rec(sunday, 5), 0)) == []


def test_threshold_can_be_the_categorys_expected_hours():
    """Attendance phase 2: "category_hours" makes a 6 h day on a 4 h category 2 h of overtime; the default stays the standard day."""
    from app.modules.payroll import overtime as O
    recs = [_rec(date(2026, 1, 5), 6)]
    std = O.resolve_rule("IN", {}, _inr(), 480, 5, currency="INR")
    assert O.overtime_units(recs, std, 0, date(2026, 1, 1), date(2026, 1, 31)) == []
    cat = O.resolve_rule("IN", {}, _inr(), 480, 5, currency="INR", threshold_day_minutes=240, threshold_label="Part Time expected hours")
    assert cat["thresholdLabel"] == "Part Time expected hours" and "policy:category expected hours" in cat["source"]
    assert _ot_minutes(O.overtime_units(recs, cat, 0, date(2026, 1, 1), date(2026, 1, 31))) == 120


def test_weekly_overtime_counts_above_the_week_without_double_counting():
    from app.modules.payroll import overtime as O
    rule = O.resolve_rule("IN", {}, _inr(), 480, 5, currency="INR", weekly_threshold_minutes=40 * 60)
    assert rule["basis"] == "both"
    recs = _week(date(2026, 1, 5), [10, 8, 8, 8, 8, 4])      # 2 h daily excess; the Saturday (weekly off) is left out of the week
    # Bug 3 (2027-01-01): Mon-Fri 42 h -> 2 h above 40, already counted as the daily excess, so nothing is paid twice.
    assert _ot_minutes(O.overtime_units(recs, rule, 0, date(2026, 1, 1), date(2026, 1, 11))) == 2 * 60
    statutory = O.resolve_rule("IN", {"ot_tier1_multiplier": "2"}, _inr(), 480, 5, currency="INR", weekly_threshold_minutes=40 * 60)
    assert _ot_minutes(O.overtime_units(recs, statutory, 0, date(2026, 1, 1), date(2026, 1, 11))) == 6 * 60, "a statutory pack keeps its law"


def test_a_country_packs_own_thresholds_ignore_the_policy_choice():
    from app.modules.payroll import overtime as O
    pack = {"ot_daily_threshold_hours": "8", "ot_tier1_multiplier": "1.25"}
    rule = O.resolve_rule("XX", pack, _policy(), 480, 5, threshold_day_minutes=240, weekly_threshold_minutes=1200)
    assert rule["thresholdLabel"] == "the country's overtime hours"
    assert _ot_minutes(O.overtime_units([_rec(date(2026, 1, 5), 6)], rule, 0, date(2026, 1, 1), date(2026, 1, 31))) == 0
