"""Malaysia labour by territory (ZP-MY-ENG-001 Phase 6): the territory comes
only from the approved work assignment (MY-001 / MY-003), a transfer inside a
period needs the signed split rule, overtime is verified against approved
events with the territory's signed divisor and multipliers (MY-017), public
holidays come from signed federal + state rows, and leave entitlements from
the territory's signed tiers. LABOUR is its own obligation (MY-008). Values
are TEST rows (tests/_my_engine_helpers.py) — never certifying."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.countries import malaysia
from app.modules.payroll.engine.countries.malaysia import MYCalculationBlockedError
from tests._my_engine_helpers import assignment, build_pack, ctx, profile

# Overtime counted in EPF / SOCSO / EIS / PCB normal and kept out of the
# overtime-rate base: TEST treatments standing in for the signed ones.
OT_TREATMENTS = {("EPF", "OVERTIME"): "INCLUDED", ("SOCSO", "OVERTIME"): "INCLUDED",
                 ("EIS", "OVERTIME"): "INCLUDED", ("PCB_NORMAL", "OVERTIME"): "INCLUDED",
                 ("PCB_ADDITIONAL", "OVERTIME"): "EXCLUDED", ("OT_RATE_BASE", "OVERTIME"): "EXCLUDED"}
BASIC = Decimal("2600")                       # 2600 / 26 / 8 = 12.50 an hour


def _event(ref, day_type, on, hours, daily="8"):
    return {"event_ref": ref, "day_type": day_type, "date": on.isoformat(), "hours": hours,
            "normal_daily_hours": daily}


def _ot_ctx(overtime, events, pack=None, profile_=None, basic=BASIC, **extra):
    pack = pack or build_pack(treatments=OT_TREATMENTS)
    return ctx(gross=basic + Decimal(overtime), pack=pack, profile_=profile_ or profile(rest_day="SUN"),
               components={"BASIC_SALARY": basic, "OVERTIME": Decimal(overtime)}, my_overtime_events=events,
               **extra)


def _blocked(context) -> MYCalculationBlockedError:
    with pytest.raises(MYCalculationBlockedError) as raised:
        malaysia.calculate(context)
    return raised.value


@pytest.fixture
def with_pcb(monkeypatch):
    from app.modules.payroll.engine.jurisdictions.malaysia import pcb

    monkeypatch.setattr(pcb, "compute", lambda pack, **_: {"pcb": Decimal("0.00"), "trace": {"stub": True}})


# ── territory (MY-001 / MY-003) ────────────────────────────────────────────
def test_no_assignment_uses_peninsular_malaysia(with_pcb):
    """Owner decision 2026-12-10 (skip and continue): no territory -> Peninsular / Labuan, recorded."""
    r = malaysia.calculate(ctx(my_assignment=None))["my_result"]
    assert r["trace"]["labour"]["territory"]["territory"] == "PENINSULAR_LABUAN"
    assert "MY_TERRITORY_STANDARD" in [f["code"] for f in r["fallbacks"]]
    assert r["my_epf"]["employee"] == "550.00"


def _codes(result):
    return [f["code"] for f in result["my_result"]["fallbacks"]]


def test_a_holiday_state_outside_the_territory_is_recorded_not_blocked(with_pcb):
    out = malaysia.calculate(ctx(assignment_=assignment("SARAWAK", "SGR")))
    assert "MY_LABOUR_AS_ENTERED:MY_TERRITORY_CONFLICT" in _codes(out)
    assert out["my_result"]["trace"]["labour"]["notChecked"]["code"] == "MY_TERRITORY_CONFLICT"


def test_a_transfer_inside_the_period_uses_the_split_rule(with_pcb):
    moved = [SimpleNamespace(labour_territory="PENINSULAR_LABUAN", holiday_state="SGR", status="ACTIVE",
                             effective_from=date(2026, 1, 1), effective_to=date(2026, 3, 15), id=1),
             SimpleNamespace(labour_territory="SABAH", holiday_state="SBH", status="ACTIVE",
                             effective_from=date(2026, 3, 16), effective_to=None, id=2)]
    pending = build_pack(overrides={"my_transfer_split_rule": {"text_value": "PENDING_G1"}})
    out = malaysia.calculate(ctx(pack=pending, assignment_=moved[1], my_assignments=moved))   # standard rule
    assert out["my_result"]["trace"]["labour"]["territory"]["rule"] == "TERRITORY_AT_PERIOD_END"
    assert "MY_STANDARD_VALUE:my_transfer_split_rule" in _codes(out)
    # the owner-approved content value (2026-11-25) is TERRITORY_AT_PERIOD_END
    r = malaysia.calculate(ctx(assignment_=moved[1], my_assignments=moved))["my_result"]
    place = r["trace"]["labour"]["territory"]
    assert place["territory"] == "SABAH" and place["rule"] == "TERRITORY_AT_PERIOD_END"
    assert place["territoriesInPeriod"] == ["PENINSULAR_LABUAN", "SABAH"]
    earlier = malaysia.calculate(ctx(assignment_=moved[0], my_assignments=moved[:1]))["my_result"]
    assert earlier["trace"]["labour"]["territory"]["rule"] == "SINGLE_TERRITORY"


# ── overtime (MY-017) ──────────────────────────────────────────────────────
def test_overtime_matches_its_events_with_the_signed_rate_and_multipliers(with_pcb):
    events = [_event("T-1", "WORKDAY", date(2026, 3, 10), "4"), _event("T-2", "REST_DAY", date(2026, 3, 29), "2")]
    r = malaysia.calculate(_ot_ctx("125.00", events))["my_result"]
    overtime = r["trace"]["labour"]["overtime"]
    assert overtime["status"] == "MATCHED" and overtime["expected"] == "125.00"
    assert [(e["hourlyRate"], e["multiplier"], e["amount"]) for e in overtime["events"]] == \
        [("12.50", "1.5", "75.00"), ("12.50", "2", "50.00")]
    assert r["trace"]["minimumWage"]["basic"] == "2600.00"                         # overtime never props it up


def test_a_public_holiday_event_must_be_a_signed_holiday_of_the_state(with_pcb):
    ok = malaysia.calculate(_ot_ctx("37.50", [_event("H-1", "PUBLIC_HOLIDAY", date(2026, 5, 1), "1")]))
    assert ok["my_result"]["trace"]["labour"]["overtime"]["events"][0]["multiplier"] == "3"
    sabah_only = malaysia.calculate(_ot_ctx("37.50", [_event("H-2", "PUBLIC_HOLIDAY", date(2026, 5, 30), "1")]))
    assert "MY_LABOUR_AS_ENTERED:MY_OVERTIME_EVENT_INVALID:H-2" in _codes(sabah_only)
    sabah = malaysia.calculate(_ot_ctx("37.50", [_event("H-3", "PUBLIC_HOLIDAY", date(2026, 5, 30), "1")],
                                       assignment_=assignment("SABAH", "SBH")))
    assert sabah["my_result"]["trace"]["labour"]["territory"]["territory"] == "SABAH"


def test_overtime_without_events_is_paid_as_entered(with_pcb):
    r = malaysia.calculate(_ot_ctx("125.00", []))["my_result"]
    assert r["trace"]["labour"]["overtime"]["status"] == "AS_ENTERED"
    assert "MY_OVERTIME_AS_ENTERED" in [f["code"] for f in r["fallbacks"]]


@pytest.mark.parametrize("overtime, events, code", [
    ("120.00", [_event("T-1", "WORKDAY", date(2026, 3, 10), "4"), _event("T-2", "REST_DAY", date(2026, 3, 29), "2")],
     "MY_OVERTIME_MISMATCH"),
    ("150.00", [_event("T-1", "WORKDAY", date(2026, 3, 10), "4"), _event("T-1", "WORKDAY", date(2026, 3, 11), "4")],
     "MY_OVERTIME_DOUBLE_EVENT:T-1"),
    ("50.00", [_event("T-3", "REST_DAY", date(2026, 3, 30), "2")], "MY_OVERTIME_EVENT_INVALID:T-3"),
    ("37.50", [_event("T-4", "PUBLIC_HOLIDAY", date(2026, 3, 10), "1")], "MY_OVERTIME_EVENT_INVALID:T-4"),
    ("75.00", [_event("T-5", "NIGHT", date(2026, 3, 10), "4")], "MY_OVERTIME_EVENT_INVALID:T-5"),
    ("75.00", [_event("T-6", "WORKDAY", date(2026, 3, 10), "4", daily="0")], "MY_OVERTIME_EVENT_INVALID:T-6"),
])
def test_overtime_that_does_not_match_its_events_is_paid_as_entered(with_pcb, overtime, events, code):
    out = malaysia.calculate(_ot_ctx(overtime, events))
    assert f"MY_LABOUR_AS_ENTERED:{code}" in _codes(out)
    assert out["my_result"]["trace"]["components"]["OVERTIME"] == overtime    # paid as entered


def test_eligibility_by_wage_and_manual_work(with_pcb):
    events = [_event("T-1", "WORKDAY", date(2026, 3, 10), "4")]
    above = malaysia.calculate(_ot_ctx("999.00", events, basic=Decimal("5200")))["my_result"]
    assert above["trace"]["labour"]["overtime"]["status"] == "CONTRACTUAL"           # traced, not verified
    manual = _ot_ctx("150.00", events, basic=Decimal("5200"), profile_=profile(manual_worker=True))   # 25.00/h
    assert malaysia.calculate(manual)["my_result"]["trace"]["labour"]["overtime"]["status"] == "MATCHED"
    blank = malaysia.calculate(_ot_ctx("75.00", events, profile_=profile(manual_worker=None)))["my_result"]
    assert blank["trace"]["labour"]["overtime"]["status"] == "MATCHED"            # blank -> not a manual worker
    assert "MY_PROFILE_STANDARD_FIELDS" in [f["code"] for f in blank["fallbacks"]]


def test_pending_divisor_or_empty_multiplier_use_the_standard_values(with_pcb):
    events = [_event("T-1", "WORKDAY", date(2026, 3, 10), "4")]
    pending = build_pack(treatments=OT_TREATMENTS,
                         overrides={"my_ot_rate_divisor_rule__PEN": {"text_value": "PENDING_G1"}})
    out = malaysia.calculate(_ot_ctx("75.00", events, pack=pending))
    assert out["my_result"]["trace"]["labour"]["overtime"]["status"] == "MATCHED"
    assert "MY_STANDARD_VALUE:my_ot_rate_divisor_rule__PEN" in _codes(out)
    empty = build_pack(treatments=OT_TREATMENTS, overrides={"my_ot_multiplier_workday__PEN": {"flat_amount": None}})
    out = malaysia.calculate(_ot_ctx("75.00", events, pack=empty))
    assert out["my_result"]["trace"]["labour"]["overtime"]["events"][0]["multiplier"] == "1.5"
    # Gate removal (2026-11-25): a legacy "[PENDING G1]" marker alone no longer blocks.
    marked = build_pack(treatments=OT_TREATMENTS, unsigned=("my_ot_multiplier_workday__PEN",))
    out = malaysia.calculate(_ot_ctx("75.00", events, pack=marked))
    assert out["my_result"]["trace"]["labour"]["overtime"]["status"] == "MATCHED"
    sabah_pack = build_pack(treatments=OT_TREATMENTS, overrides={"my_ot_multiplier_workday__SBH": {"flat_amount": "2"}})
    sabah = malaysia.calculate(_ot_ctx("100.00", events, pack=sabah_pack, assignment_=assignment("SABAH", "SBH")))
    assert sabah["my_result"]["trace"]["labour"]["overtime"]["events"][0]["amount"] == "100.00"


# ── holidays and leave ─────────────────────────────────────────────────────
def _pack(**kw):
    from app.modules.payroll.engine.jurisdictions.malaysia.pack import MyPack

    rate_map, slabs = build_pack(**kw)
    return MyPack(rate_map, slabs, 1, date(2026, 3, 31))


def test_holiday_calendars_are_national_plus_state():
    from app.modules.payroll.engine.jurisdictions.malaysia import holidays

    assert sorted(holidays.calendar(_pack(), "SGR", 2026)) == [date(2026, 5, 1), date(2026, 12, 11)]
    assert sorted(holidays.calendar(_pack(), "SBH", 2026)) == [date(2026, 5, 1), date(2026, 5, 30)]
    assert holidays.calendar(_pack(), "SGR", 2027) == {}
    _rate_map, slabs = build_pack()
    assert [h["date"] for h in holidays.national_rows(slabs, 2026)] == ["2026-05-01"]
    for row in slabs:
        if row["rule_type"] == "MY_PUBLIC_HOLIDAY":
            row["rate_label"] += " [PENDING G1]"
    # Gate removal (2026-11-25): a legacy marker no longer hides or blocks a holiday; it is stripped from the name.
    listed = holidays.national_rows(slabs, 2026)
    assert [h["date"] for h in listed] == ["2026-05-01"] and "[PENDING G1]" not in listed[0]["name"]
    from app.modules.payroll.engine.jurisdictions.malaysia.pack import MyPack

    assert sorted(holidays.calendar(MyPack({}, slabs, 1, date(2026, 3, 31)), "SGR", 2026)) == \
        [date(2026, 5, 1), date(2026, 12, 11)]
    with pytest.raises(MYCalculationBlockedError, match="MY_TABLE_EMPTY"):
        holidays.calendar(_pack(holidays=()), "SGR", 2026)


def test_leave_entitlements_by_territory_and_service():
    from app.modules.payroll.engine.jurisdictions.malaysia import leave

    worker = profile(service_start=date(2023, 1, 15))
    out = leave.entitlements(_pack(), "PENINSULAR_LABUAN", worker, date(2026, 3, 31))
    assert (out["serviceYears"], out["annualDays"], out["sickDays"]) == (3, "12", "18")
    assert (out["hospitalisationDays"], out["maternityDays"], out["paternityDays"]) == ("60", "98", "7")
    assert leave.entitlements(_pack(), "SARAWAK", worker, date(2028, 1, 15))["annualDays"] == "16"
    with pytest.raises(MYCalculationBlockedError, match="MY_FACT_MISSING:service_start"):
        leave.entitlements(_pack(), "SABAH", profile(service_start=None), date(2026, 3, 31))
    pending = _pack(overrides={"my_sick_leave_tiers__SBH": {"text_value": "PENDING_G1"}})   # standard tiers
    assert leave.entitlements(pending, "SABAH", worker, date(2026, 3, 31))["sickDays"] == "18"


@pytest.mark.parametrize("text, ok", [("0:8,2:12,5:16", True), ("0:8.5", True), ("2:12", False),
                                      ("0:8,0:9", False), ("0:8,5:16,2:12", False), ("0:8.25", False),
                                      ("zero:8", False), ("", False)])
def test_leave_tier_format(text, ok):
    from app.modules.payroll.engine.jurisdictions.malaysia.leave import parse_tiers
    from app.modules.payroll.my_super_admin import _leave_tiers_problem

    assert (_leave_tiers_problem(text) is None) is ok
    if ok:
        assert parse_tiers(text)[0][0] == 0


def test_signing_vocabulary_covers_the_territorial_labour_policies():
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.my_super_admin import check_rate_value

    check_rate_value("my_ot_rate_divisor_rule__SWK", "text_value", "MONTHLY_BASE_DIV_DAYS_DIV_DAILY_HOURS")
    check_rate_value("my_annual_leave_tiers__SBH", "text_value", "0:8,2:12,5:16")
    check_rate_value("my_transfer_split_rule", "text_value", "TERRITORY_AT_PERIOD_END")
    check_rate_value("my_ot_rate_days_divisor__PEN", "flat_amount", Decimal("26"))
    with pytest.raises(BadRequestException, match="YEARS:DAYS"):
        check_rate_value("my_annual_leave_tiers__SBH", "text_value", "eight days")
