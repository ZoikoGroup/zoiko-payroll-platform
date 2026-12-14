"""Malaysia skip and continue (owner decisions 2026-12-10): employee-record facts feed the engine, TP1 reliefs of
earlier months reach the LHDN formula (LP), pay is the monthly salary, 2027 carries the 2026 pack, and records are
approved by one person. Synthetic test data only."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.payroll import service
from tests.test_malaysia_service import PAY_DATE, PERIOD, _declaration, world  # noqa: F401


# ── facts from the employee record (form / import) ─────────────────────────
def test_employee_record_facts_are_read_and_blanks_left_to_the_engine():
    from app.modules.payroll import malaysia_service as my

    employee = SimpleNamespace(date_of_birth=date(1990, 1, 1), compliance_fields={
        "my_citizenship": "permanent_resident", "my_tax_category": "3", "my_child_units": "2",
        "my_disabled": "NO", "my_spouse_disabled": "YES"})
    facts, tax = my.my_employee_facts(employee)
    assert facts == {"citizenship": "PERMANENT_RESIDENT", "date_of_birth": date(1990, 1, 1)}
    assert tax == {"category": 3, "child_units": "2", "spouse_disabled": True}
    assert my.my_employee_facts(SimpleNamespace(date_of_birth=None, compliance_fields=None)) == ({}, {})


def test_the_tax_category_on_the_record_reaches_pcb():
    """LHDN Exhibit 5 (category 3, three children, RM5,500, EPF 605) - January gives 110.00."""
    from app.modules.payroll.engine.countries import malaysia
    from tests._my_engine_helpers import ctx

    out = malaysia.calculate(ctx(gross="5500", pay_date=date(2026, 1, 31), start=date(2026, 1, 1),
                                 end=date(2026, 1, 31), my_tax_facts={"category": 3, "child_units": "3"}))
    assert out["tds"] == Decimal("110.00")
    assert "MY_TAX_CATEGORY_STANDARD" not in [f["code"] for f in out["my_result"]["fallbacks"]]


def test_tp1_reliefs_of_earlier_months_are_summed_for_the_tax_year(world):  # noqa: F811
    from app.modules.payroll import malaysia_service as my

    w = world
    _declaration(w, "TP1", {"claims": {"MEDICAL": "300"}}, start="2026-02-01")
    _declaration(w, "TP1", {"claims": {"LIFESTYLE": "200"}}, start="2026-03-01")       # this month: LP1, not LP
    w.db.commit()
    assert my.my_tp1_earlier(w.db, w.org, w.employee.id, 2026, date(2026, 3, 1)) == Decimal("300")
    inputs = my.calc_inputs(w.db, None, w.employee, None, as_of=PAY_DATE, period=PERIOD)
    assert inputs["my_tp1_earlier"] == Decimal("300") and inputs["my_tax_facts"] == {}


def test_new_inputs_survive_the_frozen_snapshot():
    from app.modules.payroll import malaysia_service as my
    from tests._my_engine_helpers import ctx

    context = ctx(my_tax_facts={"category": 2}, my_tp1_earlier=Decimal("300"),
                  my_employee_facts={"citizenship": "CITIZEN"})
    thawed = my.my_thaw_context(my.my_freeze_context(context))
    assert thawed.my_tax_facts == {"category": 2} and Decimal(str(thawed.my_tp1_earlier)) == Decimal("300")
    assert thawed.my_employee_facts == {"citizenship": "CITIZEN"}


# ── one person ──────────────────────────────────────────────────────────────
def test_the_preparer_may_approve_their_own_declaration(world):  # noqa: F811
    from app.modules.payroll import malaysia_service as my

    w = world
    row = my.record_my_declaration(w.db, w.org, w.employee.id, {
        "declaration_type": "ZAKAT", "value": {"amount": "50"}, "received_at": "2026-01-05",
        "effective_from": "2026-01-01", "source_channel": "PAPER", "evidence_ref": "scan"}, w.a)
    assert my.approve_my_declaration(w.db, w.org, row.id, w.a).approved_by_id == w.a


# ── pay structure and the year change ───────────────────────────────────────
def test_malaysian_pay_is_the_monthly_salary_not_an_india_split(db):
    employee = SimpleNamespace(basic=Decimal("48000"), hra=Decimal("19200"))
    basic, hra, special, _items, allowances = service._split_period_salary(
        db, None, employee, "MY", Decimal("6000"), Decimal("1"), [])
    assert (basic, hra, special, allowances) == (Decimal("6000"), Decimal("0"), Decimal("0"), Decimal("0"))


def test_malaysia_carries_the_2026_pack_into_2027():
    from app.modules.payroll.engine.tax_resolver import CARRY_FORWARD_COUNTRIES

    assert "MY" in CARRY_FORWARD_COUNTRIES


@pytest.mark.parametrize("key", ["my_citizenship", "my_tax_residence", "my_tax_category", "my_child_units",
                                 "my_disabled", "my_spouse_disabled"])
def test_every_malaysia_import_column_is_optional(key):
    from app.modules.payroll.declared_profiles import field_specs

    assert field_specs("MY")[key]["required"] is False


# ── 2026-12-11: nobody blocked, production shape ───────────────────────────
def test_an_employee_with_no_records_on_a_pack_without_schedules_is_paid(world):  # noqa: F811
    """Production 2026-12-10: no payroll_my_* records and no EPF / PERKESO / EIS tables. The payslip is calculated
    from standard values and the statutory rates, with every substitution recorded."""
    from app.modules.payroll import malaysia_service as my
    from app.modules.payroll.engine.base import PayrollContext
    from app.modules.payroll.engine.resolver import calculate_payroll
    from tests._my_engine_helpers import build_pack

    w = world
    w.employee.date_of_birth = date(1990, 1, 1)
    w.employee.compliance_fields = {"my_tax_category": "1"}
    inputs = my.calc_inputs(w.db, None, w.employee, None, as_of=PAY_DATE, period=PERIOD)
    rate_map, slabs = build_pack(schedules=[])
    result = calculate_payroll(PayrollContext(gross=Decimal("5000"), basic=Decimal("5000"), country="MY",
                                              rate_map=rate_map, slabs=slabs, pay_date=PAY_DATE, **inputs),
                               "standard")
    r = result.my_result
    assert r["my_epf"] == {"employee": "550.00", "employer": "650.00"}
    assert r["my_socso"]["employee"] == "24.75" and r["my_eis"]["employee"] == "9.90"
    assert r["my_pcb"] == "72.00" and r["my_net"] == "4343.35"
    codes = {f["code"] for f in r["fallbacks"]}
    assert {"MY_PROFILE_STANDARD", "MY_REGISTRATION_STANDARD", "MY_TERRITORY_STANDARD",
            "MY_SCHEDULE_COMPUTED:MY_EPF_SCHEDULE"} <= codes


def test_a_run_without_a_pay_date_uses_its_period_end(world):  # noqa: F811
    from app.modules.payroll import malaysia_service as my

    w = world
    run = SimpleNamespace(pay_date=None, period_start=PERIOD[0], period_end=PERIOD[1])
    assert my.calc_inputs(w.db, run, w.employee)["my_pay_date"] == PERIOD[1]


# ── QA bug 9 (2026-12-12): a first run in Zoiko after January says why PCB may be low ──
def test_pcb_note_when_no_earlier_pay_this_year_is_recorded():
    """The LHDN formula treats a month with no year-to-date pay as the first income of the year (RM 8,000 in September:
    PCB 0). Nothing is blocked or changed; the run row carries a note. No note in January, once earlier pay exists, or for
    someone who joined in this period."""
    from app.modules.payroll.engine.countries import malaysia
    from tests._my_engine_helpers import ctx

    sept = dict(gross="8000", pay_date=date(2026, 9, 30), start=date(2026, 9, 1), end=date(2026, 9, 30))
    out = malaysia.calculate(ctx(**sept))
    assert out["tds"] == Decimal("0")
    assert len(out["calculation_warnings"]) == 1 and "no earlier 2026 pay" in out["calculation_warnings"][0]
    assert "September" in out["calculation_warnings"][0]

    with_history = malaysia.calculate(ctx(**sept, my_ytd={"PCB_GROSS_NORMAL": Decimal("64000")}))
    assert not with_history["calculation_warnings"] and with_history["tds"] > 0
    assert not malaysia.calculate(ctx(**sept, date_of_joining=date(2026, 9, 1)))["calculation_warnings"]
    assert not malaysia.calculate(ctx(gross="8000", pay_date=date(2026, 1, 31), start=date(2026, 1, 1),
                                      end=date(2026, 1, 31)))["calculation_warnings"]
