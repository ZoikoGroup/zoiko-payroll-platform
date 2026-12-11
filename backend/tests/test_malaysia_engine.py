"""Malaysia engine (ZP-MY-ENG-001 Phase 3): national contributions from signed
schedule ROWS (MY-005 / MY-011), coverage per obligation with reason codes
(MY-004 / MY-026), a missing fact failing only its obligation (MY-008), the
wage ceiling on its own base (MY-013), the LINDUNG phase by contribution month
(MY-014), HRD from the registered category (MY-016), and PCB from the LHDN 2026
computerised-calculation specification (MY-009; exact figures in
tests/test_malaysia_pcb_2026.py). Schedules are TEST rows
(tests/_my_engine_helpers.py) — never certifying values."""
from datetime import date
from decimal import Decimal

import pytest

from app.modules.payroll.engine.countries import malaysia
from app.modules.payroll.engine.countries.malaysia import MYCalculationBlockedError
from tests._my_engine_helpers import (assignment, build_pack, ctx, foreign_profile, profile, registration)


def _blocked(context) -> MYCalculationBlockedError:
    with pytest.raises(MYCalculationBlockedError) as raised:
        malaysia.calculate(context)
    return raised.value


@pytest.fixture
def with_pcb(monkeypatch):
    """Stand-in PCB (Phase 4 builds the real one from the HASiL specification)."""
    from app.modules.payroll.engine.jurisdictions.malaysia import pcb

    monkeypatch.setattr(pcb, "compute", lambda pack, **_: {"pcb": Decimal("100.00"), "trace": {"stub": True}})


# ── PCB from the LHDN 2026 specification, with every other obligation ───────
def test_pcb_is_calculated_with_everything_else():
    out = malaysia.calculate(ctx())
    r = out["my_result"]
    assert out["tds"] == Decimal("72.00")              # March, no earlier months: category 1, P 37,000.03
    assert r["my_epf"] == {"employee": "550.00", "employer": "650.00"}
    assert r["trace"]["obligations"]["EPF"]["method"] == "THIRD_SCHEDULE"
    assert (r["my_socso"]["employee"], r["my_socso"]["employer"]) == ("24.75", "86.65")
    assert (r["my_eis"]["employee"], r["my_eis"]["employer"]) == ("9.90", "9.90")
    assert r["my_hrd"] == "50.00"                                               # 1% x 5,000, employer cost
    assert r["my_net"] == "4343.35"                                             # 5000 - 72 - 584.65
    assert "MY_TAX_CATEGORY_STANDARD" in [f["code"] for f in r["fallbacks"]]


def test_full_result_and_net_with_a_stand_in_pcb(with_pcb):
    from app.modules.payroll.engine.resolver import calculate_payroll

    out = malaysia.calculate(ctx())
    r = out["my_result"]
    assert r["my_net"] == "4315.35"                     # 5000 - PCB 100 - (550 + 24.75 + 9.90)
    assert (out["tds"], out["my_employee_total"]) == (Decimal("100.00"), Decimal("584.65"))
    assert (out["employer_pension"], out["employer_esi"], out["employer_payroll_tax"]) == \
        (Decimal("650"), Decimal("96.55"), Decimal("50.00"))
    assert r["accumulatorDeltas"]["HRD_LEVY"] == "50.00" and r["exceptions"] == []
    assert r["trace"]["legalPeriods"]["PCB"] == {"basis": "DEDUCTION_MONTH", "period": "2026-03"}
    result = calculate_payroll(ctx(), "standard")                                # no double count in standard.py
    assert result.net_pay == Decimal("4315.35") and result.tds == Decimal("100.00")
    assert result.my_result["my_net"] == "4315.35"
    assert malaysia.calculate(ctx())["my_result"]["hashes"] == r["hashes"]     # deterministic


def test_wage_ceiling_caps_only_perkeso_and_eis(with_pcb):
    r = malaysia.calculate(ctx(gross="7000"))["my_result"]
    socso = r["trace"]["obligations"]["SOCSO"]
    assert socso["capped"] is True and socso["contributionWage"] == "6000.00"
    assert (r["my_socso"]["employee"], r["my_eis"]["employee"]) == ("29.75", "11.90")
    assert r["my_epf"]["employee"] == "770.00" and r["my_hrd"] == "70.00"     # EPF / HRD on the full wage


# ── foreign workers ───────────────────────────────────────────────────────
@pytest.mark.parametrize("pay_date, employee", [(date(2026, 5, 31), "0.00"), (date(2026, 6, 30), "37.50")])
def test_foreign_workers_use_their_own_schedule_and_lindung_phase(with_pcb, pay_date, employee):
    start = date(pay_date.year, pay_date.month, 1)
    r = malaysia.calculate(ctx(profile_=foreign_profile(), pay_date=pay_date, start=start, end=pay_date))["my_result"]
    assert r["coverage"]["EIS"] == {"applies": False, "reason": "EIS_FOREIGN_EXCLUDED"}
    assert r["trace"]["obligations"]["SOCSO"]["rule"] == "MY_FW_SOCSO_SCHEDULE"
    assert r["my_socso"]["employee"] == employee                               # phase chosen by the month
    assert r["my_epf"] == {"employee": "100.00", "employer": "100.00"}          # Part F 2% / 2% direct
    assert r["trace"]["obligations"]["EPF"]["method"] == "PART_F_DIRECT"


def test_a_foreign_worker_never_takes_the_local_path(with_pcb):
    """A local class recorded for a foreign worker is corrected from citizenship (2026-12-11), recorded."""
    r = malaysia.calculate(ctx(profile_=foreign_profile(socso_category="EI_AND_INVALIDITY", eis_state="COVERED"),
                               pay_date=date(2026, 6, 30), start=date(2026, 6, 1), end=date(2026, 6, 30)))["my_result"]
    assert r["trace"]["obligations"]["SOCSO"]["rule"] == "MY_FW_SOCSO_SCHEDULE"
    assert r["coverage"]["EIS"] == {"applies": False, "reason": "EIS_FOREIGN_EXCLUDED"}
    codes = [f["code"] for f in r["fallbacks"]]
    assert "MY_CLASS_CORRECTED:socso_category" in codes and "MY_CLASS_CORRECTED:eis_state" in codes


def test_non_malaysian_epf_starts_only_from_its_effective_wage_month(with_pcb):
    pack = build_pack(overrides={"my_epf_rate_non_malaysian": {}})
    old = ctx(pack=pack, profile_=foreign_profile(), pay_date=date(2026, 3, 31))
    assert malaysia.calculate(old)["my_result"]["coverage"]["EPF"]["applies"] is True
    rate_map, slabs = pack
    rate_map["my_epf_rate_non_malaysian"]["effective_from"] = date(2026, 4, 1)  # not yet in force in March
    later = malaysia.calculate(ctx(pack=(rate_map, slabs), profile_=foreign_profile()))["my_result"]
    assert later["coverage"]["EPF"] == {"applies": False, "reason": "EPF_NON_MALAYSIAN_BEFORE_EFFECTIVE_DATE"}


# ── skip and continue (owner decision 2026-12-10): a blank fact is derived ──
@pytest.mark.parametrize("change, fallback", [
    ({"epf_member_class": None}, "MY_CLASSES_DERIVED"),
    ({"socso_category": None}, "MY_CLASSES_DERIVED"),
    ({"eis_state": None}, "MY_CLASSES_DERIVED"),
    ({"date_of_birth": None}, "MY_AGE_STANDARD"),
    ({"citizenship": None}, "MY_PROFILE_STANDARD_FIELDS"),
    ({"tax_residence": None}, "MY_PROFILE_STANDARD_FIELDS"),
])
def test_a_blank_fact_is_derived_and_recorded(with_pcb, change, fallback):
    r = malaysia.calculate(ctx(profile_=profile(**change)))["my_result"]
    assert r["my_epf"] == {"employee": "550.00", "employer": "650.00"}
    assert r["my_socso"]["employee"] == "24.75" and r["my_eis"]["employee"] == "9.90"
    assert fallback in [f["code"] for f in r["fallbacks"]]


def test_no_profile_or_registration_uses_the_standard_values(with_pcb):
    r = malaysia.calculate(ctx(my_profile=None, my_registration=None))["my_result"]
    codes = [f["code"] for f in r["fallbacks"]]
    assert "MY_PROFILE_STANDARD" in codes and "MY_REGISTRATION_STANDARD" in codes
    assert r["my_epf"] == {"employee": "550.00", "employer": "650.00"}
    assert r["coverage"]["HRD"] == {"applies": False, "reason": "HRD_NOT_REGISTERED"}   # no HRD unless registered


def test_a_contradictory_class_is_corrected_from_citizenship_and_age(with_pcb):
    r = malaysia.calculate(ctx(profile_=profile(epf_member_class="MY_60_PLUS")))["my_result"]   # born 1990
    assert r["trace"]["obligations"]["EPF"]["memberClass"] == "MY_PR_BELOW_60"
    assert r["my_epf"] == {"employee": "550.00", "employer": "650.00"}
    assert "MY_CLASS_CORRECTED:epf_member_class" in [f["code"] for f in r["fallbacks"]]


def test_turning_60_in_the_wage_month_uses_the_standard_transition_rule(with_pcb):
    born = profile(date_of_birth=date(1966, 3, 15))                            # 60 on 15 March 2026
    r = malaysia.calculate(ctx(profile_=born, pack=build_pack(
        overrides={"my_epf_age_transition_rule": {"text_value": None}})))["my_result"]
    assert r["trace"]["obligations"]["EPF"]["memberClass"] == "MY_PR_BELOW_60"   # from the month after
    assert "MY_STANDARD_VALUE:my_epf_age_transition_rule" in [f["code"] for f in r["fallbacks"]]
    r = malaysia.calculate(ctx(profile_=born))["my_result"]
    assert r["trace"]["obligations"]["EPF"]["memberClass"] == "MY_PR_BELOW_60"


def test_eis_covered_outside_the_age_bounds_is_corrected(with_pcb):
    r = malaysia.calculate(ctx(profile_=profile(date_of_birth=date(1960, 1, 1),
                                                epf_member_class="MY_60_PLUS")))["my_result"]
    assert r["coverage"]["EIS"] == {"applies": False, "reason": "EIS_EXEMPT_AGE"}
    assert r["my_epf"]["employer"] == "200.00"                                  # the 60+ schedule row
    assert "MY_CLASS_CORRECTED:eis_state" in [f["code"] for f in r["fallbacks"]]


def test_review_treatment_with_an_amount_uses_the_standard_treatment(with_pcb):
    r = malaysia.calculate(ctx(gross="5100", components={"BASIC_SALARY": Decimal("5000"),
                                                         "BENEFIT_IN_KIND": Decimal("100")}))["my_result"]
    assert r["my_epf"]["employee"] == "550.00"          # benefit in kind is non-cash: excluded from EPF
    assert "MY_EARNING_CLASS_STANDARD:BENEFIT_IN_KIND" in [f["code"] for f in r["fallbacks"]]


def test_a_legacy_pending_marker_on_a_schedule_row_no_longer_blocks():
    """Gate removal (2026-11-25): a "[PENDING G1]" label marker never blocks;
    the schedule row with a value calculates."""
    rate_map, slabs = build_pack()
    for s in slabs:
        if s["rule_type"] == "MY_EIS_SCHEDULE":
            s["rate_label"] += " [PENDING G1]"
    assert malaysia.calculate(ctx(pack=(rate_map, slabs)))["my_result"]["my_eis"]["employee"] == "9.90"


def test_a_legacy_pending_marker_on_a_scalar_row_with_a_value_calculates():
    """A rate row whose label still carries "[PENDING G1]" is read like any other once its value is present; an
    empty / PENDING_G1 value uses the seeded standard value, recorded (2026-12-11)."""
    from app.modules.payroll.engine.jurisdictions.malaysia.pack import MyPack

    rate_map, slabs = build_pack(unsigned=("my_socso_wage_ceiling", "my_rounding_hrd"))
    assert "[PENDING G1]" in rate_map["my_socso_wage_ceiling"]["label"]
    pack = MyPack(rate_map, slabs, 1, date(2026, 3, 31))
    assert pack.amount("my_socso_wage_ceiling") == Decimal("6000")
    assert pack.rounder("my_rounding_hrd")(Decimal("50.005")) == Decimal("50.01")
    r = malaysia.calculate(ctx(pack=(rate_map, slabs)))["my_result"]
    assert r["my_socso"]["employee"] == "24.75" and r["my_hrd"] == "50.00"
    empty = MyPack(build_pack(overrides={"my_socso_wage_ceiling": {"flat_amount": None}})[0], slabs, 1,
                   date(2026, 3, 31))
    assert empty.amount("my_socso_wage_ceiling") == Decimal("6000")
    assert empty.fallbacks[0]["code"] == "MY_STANDARD_VALUE:my_socso_wage_ceiling"
    pending = MyPack(build_pack(overrides={"my_rounding_hrd": {"text_value": "PENDING_G1"}})[0], slabs, 1,
                     date(2026, 3, 31))
    assert pending.rounder("my_rounding_hrd")(Decimal("50.005")) == Decimal("50.01")
    no_standard = MyPack(build_pack(overrides={"my_hrd_base_rule": {"text_value": "PENDING_G1"}})[0], slabs, 1,
                         date(2026, 3, 31))
    with pytest.raises(MYCalculationBlockedError, match="MY_POLICY_PENDING:my_hrd_base_rule"):
        no_standard.text("my_hrd_base_rule")                                   # nothing seeded: still blocks


def test_above_the_schedule_and_a_missing_table_are_computed_from_the_rate(with_pcb):
    r = malaysia.calculate(ctx(gross="25000"))["my_result"]
    assert r["my_epf"] == {"employee": "2750.00", "employer": "3000.00"}       # 11% / 12% of the actual wage
    assert "MY_EPF_ABOVE_SCHEDULE_COMPUTED" in [f["code"] for f in r["fallbacks"]]
    from tests._my_engine_helpers import TEST_SCHEDULES
    no_eis = build_pack(schedules=[s for s in TEST_SCHEDULES if s[0] != "MY_EIS_SCHEDULE"])
    r = malaysia.calculate(ctx(pack=no_eis))["my_result"]
    assert r["my_eis"] == {"employee": "9.90", "employer": "9.90"}
    assert "MY_SCHEDULE_COMPUTED:MY_EIS_SCHEDULE" in [f["code"] for f in r["fallbacks"]]


@pytest.mark.parametrize("gross, epf, socso, eis", [
    ("5000", ("550.00", "650.00"), ("24.75", "86.65"), ("9.90", "9.90")),     # band 4,980.01-5,000 / 4,900.01-5,000
    ("5050", ("561.00", "612.00"), ("25.25", "88.40"), ("10.10", "10.10")),   # RM100 EPF band above 5,000: 5,100
    ("7000", ("770.00", "840.00"), ("29.75", "104.15"), ("11.90", "11.90")),  # PERKESO / EIS capped at 6,000
    ("1700", ("187.00", "221.00"), ("8.25", "28.90"), ("3.30", "3.30")),      # minimum wage
])
def test_production_without_schedule_tables_computes_every_contribution(with_pcb, gross, epf, socso, eis):
    """Production 2026-12-10 has no EPF / PERKESO / EIS tables: nobody is blocked; the rate x band rule is used."""
    r = malaysia.calculate(ctx(gross=gross, pack=build_pack(schedules=[])))["my_result"]
    assert (r["my_epf"]["employee"], r["my_epf"]["employer"]) == epf
    assert (r["my_socso"]["employee"], r["my_socso"]["employer"]) == socso
    assert (r["my_eis"]["employee"], r["my_eis"]["employer"]) == eis
    codes = [f["code"] for f in r["fallbacks"]]
    assert {"MY_SCHEDULE_COMPUTED:MY_EPF_SCHEDULE", "MY_SCHEDULE_COMPUTED:MY_SOCSO_SCHEDULE",
            "MY_SCHEDULE_COMPUTED:MY_EIS_SCHEDULE"} <= set(codes)


def test_a_foreign_worker_without_tables_gets_the_employer_injury_rate_and_lindung(with_pcb):
    before = malaysia.calculate(ctx(profile_=foreign_profile(), pack=build_pack(schedules=[]),
                                    pay_date=date(2026, 5, 31), start=date(2026, 5, 1), end=date(2026, 5, 31)))
    assert before["my_result"]["my_socso"] == {"employee": "0.00", "employer": "61.90"}     # 1.25% of 4,950
    after = malaysia.calculate(ctx(profile_=foreign_profile(), pack=build_pack(schedules=[]),
                                   pay_date=date(2026, 6, 30), start=date(2026, 6, 1), end=date(2026, 6, 30)))
    assert after["my_result"]["my_socso"] == {"employee": "37.15", "employer": "61.90"}     # + LINDUNG 0.75%


# ── HRD (employer cost, registered category) ───────────────────────────────
def test_hrd_follows_the_registered_category(with_pcb):
    assert malaysia.calculate(ctx(registration_=registration(hrd_category="NOT_REGISTERED")))["my_result"][
        "my_hrd"] == "0.00"
    assert malaysia.calculate(ctx(registration_=registration(hrd_category="OPTIONAL_REGISTERED")))["my_result"][
        "my_hrd"] == "25.00"
    later = malaysia.calculate(ctx(registration_=registration(hrd_category_from=date(2026, 6, 1))))["my_result"]
    assert later["my_hrd"] == "0.00" and later["coverage"]["HRD"]["reason"] == "HRD_NOT_YET_REGISTERED"
    excluded = build_pack(overrides={"my_hrd_non_malaysian_rule": {"text_value": "MALAYSIAN_EMPLOYEES_ONLY"}})
    r = malaysia.calculate(ctx(pack=excluded, profile_=foreign_profile()))["my_result"]
    assert r["coverage"]["HRD"] == {"applies": False, "reason": "HRD_NON_MALAYSIAN_EXCLUDED"}


# ── minimum wage (exception, never silent) ─────────────────────────────────
def test_minimum_wage_breach_and_not_evaluated_are_exceptions(with_pcb):
    r = malaysia.calculate(ctx(gross="1500"))["my_result"]
    assert [e["code"] for e in r["exceptions"]] == ["MIN_WAGE_BREACH"]
    part = malaysia.calculate(ctx(start=date(2026, 3, 10)))["my_result"]
    assert part["exceptions"][0]["code"] == "MIN_WAGE_NOT_EVALUATED"
    part_time = malaysia.calculate(ctx(profile_=profile(normal_hours_week=Decimal("30"))))["my_result"]
    assert "part-time hours" in part_time["exceptions"][0]["detail"]
    sabah = malaysia.calculate(ctx(assignment_=assignment("SABAH", "SBH")))["my_result"]
    assert sabah["trace"]["minimumWage"]["territory"] == "SABAH" and sabah["exceptions"] == []


# ── nothing refuses the whole payslip (owner decision 2026-12-11) ─────────
@pytest.mark.parametrize("change, code", [
    ({"contract_type": "DOMESTIC"}, "MY_CONTRACT_STANDARD:DOMESTIC"),
    ({"contract_type": "GIG_PLATFORM"}, "MY_CONTRACT_STANDARD:GIG_PLATFORM"),
    ({"pay_frequency": "WEEKLY"}, "MY_PAY_FREQUENCY_STANDARD:WEEKLY"),
])
def test_an_unsupported_worker_is_calculated_as_standard_and_recorded(with_pcb, change, code):
    r = malaysia.calculate(ctx(profile_=profile(**change)))["my_result"]
    assert code in [f["code"] for f in r["fallbacks"]] and r["my_epf"]["employee"] == "550.00"


def test_missing_or_inconsistent_inputs_use_standard_values(with_pcb):
    assert _blocked(ctx(pay_date=None, my_pay_date=None, end=None)).key == "MY_PAY_DATE_MISSING"   # nothing to date
    r = malaysia.calculate(ctx(start=None))["my_result"]
    assert r["trace"]["period"] == ["2026-03-01", "2026-03-31"]
    assert "MY_PERIOD_STANDARD" in [f["code"] for f in r["fallbacks"]]
    r = malaysia.calculate(ctx(gross="5000", components={"BASIC_SALARY": Decimal("4000")}))["my_result"]
    assert "MY_COMPONENTS_FROM_SALARY_STRUCTURE" in [f["code"] for f in r["fallbacks"]]
    r = malaysia.calculate(ctx(components={"SALARY": Decimal("5000")}))["my_result"]
    assert "MY_COMPONENT_STANDARD:SALARY" in [f["code"] for f in r["fallbacks"]]


def test_no_statutory_number_in_the_engine_modules():
    import pathlib
    import re

    folder = pathlib.Path(malaysia.__file__).parents[1] / "jurisdictions" / "malaysia"
    files = list(folder.glob("*.py")) + [pathlib.Path(malaysia.__file__)]
    for path in files:
        text = re.sub(r'""".*?"""', "", path.read_text(encoding="utf-8"), flags=re.S)
        code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
        for literal in ("1700", "5000", "6000", "20000", "4000", "0.75", "0.2", "0.5", " 11", " 13", " 12",
                        " 30", " 45", " 98", " 60", " 18", " 90"):
            assert literal not in code, (path.name, literal)
