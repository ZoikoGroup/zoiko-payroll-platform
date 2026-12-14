"""Malaysia PCB / MTD 2026 (owner decision 2026-12-10): LHDN's computerised calculation, reconciled to the worked
examples of Exhibit 5 of "Amendment to: Specification for MTD Calculations using Computerized Calculation for 2026"
(updated 01 January 2026). Employee married, spouse working (category 3), 3 children, salary RM5,500, EPF RM605;
bonus RM8,250 with EPF RM908 in April. Expected: January 110.00, February 110.00, March 108.20 (RM300 TP1),
April 106.20 normal + 727.50 additional = 833.70."""
from datetime import date
from decimal import Decimal

import pytest

from app.modules.payroll.engine.countries import malaysia_content as content
from app.modules.payroll.engine.jurisdictions.malaysia import pcb
from app.modules.payroll.engine.jurisdictions.malaysia.pack import MyPack

FACTS = {"category": 3, "child_units": 3}


def _ytd(months, mtd_paid, additional=Decimal("0"), epf_additional=Decimal("0")):
    return {"PCB_GROSS_NORMAL": Decimal("5500") * months, "PCB_GROSS_ADDITIONAL": additional,
            "PCB_EPF_RELIEF_USED": Decimal("605") * months + epf_additional, "PCB_PAID": Decimal(mtd_paid),
            "ZAKAT_PAID": Decimal("0")}


def _run(month, ytd, *, additional="0", epf_total="605", declarations=(), tp1_earlier="0", facts=FACTS):
    pack = MyPack({}, [], 1, date(2026, month, 28))
    start, end = date(2026, month, 1), date(2026, month, 28)
    return pcb.compute(pack, normal=Decimal("5500"), additional=Decimal(additional), epf_normal=Decimal("605"),
                       epf_total=Decimal(epf_total), declarations=list(declarations), residence="RESIDENT",
                       ytd=ytd, period_start=start, period_end=end, tax_facts=facts,
                       tp1_earlier=Decimal(tp1_earlier)), pack


def _tp1(amount, month):
    return {"declaration_type": "TP1", "status": "APPROVED", "effective_from": date(2026, month, 1),
            "effective_to": date(2026, month, 28), "value": {"claims": {"books": str(amount)}}}


def test_january():
    result, _pack = _run(1, _ytd(0, "0"))
    assert result["pcb"] == Decimal("110.00")
    assert result["trace"]["K2"] == "308.63" and result["trace"]["P"] == "47000.07"


def test_february():
    result, _pack = _run(2, _ytd(1, "110"))
    assert result["pcb"] == Decimal("110.00") and result["trace"]["P"] == "47000.00"


def test_march_with_tp1_deductions():
    result, _pack = _run(3, _ytd(2, "220"), declarations=[_tp1("300", 3)])
    assert result["pcb"] == Decimal("108.20") and result["trace"]["P"] == "46700.07"


def test_april_with_a_bonus():
    result, _pack = _run(4, _ytd(3, "328.20"), additional="8250", epf_total="1513",
                         declarations=[_tp1("300", 4)], tp1_earlier="300")
    assert result["trace"]["mtdNormal"] == "106.20"
    assert result["trace"]["yearMtd"] == "1284.00"
    assert result["trace"]["PWithAdditional"] == "54650.00"
    assert result["additional"] == Decimal("727.50")
    assert result["pcb"] == Decimal("833.70")
    assert result["accumulate"]["PCB_EPF_RELIEF_USED"] == Decimal("1513")


def test_table_one_bands():
    table = content.PCB_TABLES[2026]
    assert pcb.annual_tax(table, Decimal("5000"), 1) == 0
    assert pcb.annual_tax(table, Decimal("47000.07"), 3) == Decimal("1320.0042")
    assert pcb.annual_tax(table, Decimal("54650"), 3) == Decimal("2011.50")
    assert pcb.annual_tax(table, Decimal("30000"), 2) == 0                   # rebate covers it
    assert pcb.annual_tax(table, Decimal("2500000"), 1) == Decimal("678400")


def test_under_ten_ringgit_is_not_deducted():
    # RM3,700, EPF RM407, single: P 31,400.07, annual tax 92.0021, 7.66 a month -> 7.70 -> under RM10 -> nil.
    pack = MyPack({}, [], 1, date(2026, 1, 31))
    result = pcb.compute(pack, normal=Decimal("3700"), additional=Decimal("0"), epf_normal=Decimal("407"),
                         epf_total=Decimal("407"), declarations=[], residence="RESIDENT", ytd={},
                         period_start=date(2026, 1, 1), period_end=date(2026, 1, 31), tax_facts={"category": 1})
    assert result["trace"]["P"] == "31400.07"
    assert result["pcb"] == Decimal("0")


def test_rounded_up_to_five_sen():
    assert pcb._five_sen_up(Decimal("287.02")) == Decimal("287.05")
    assert pcb._five_sen_up(Decimal("152.06")) == Decimal("152.10")
    assert pcb._t2(Decimal("123.4534")) == Decimal("123.45")


def test_non_resident_flat_rate():
    pack = MyPack({}, [], 1, date(2026, 5, 31))
    result = pcb.compute(pack, normal=Decimal("3000"), additional=Decimal("0"), epf_normal=Decimal("0"),
                         epf_total=Decimal("0"), declarations=[], residence="NON_RESIDENT", ytd={},
                         period_start=date(2026, 5, 1), period_end=date(2026, 5, 31))
    assert result["pcb"] == Decimal("900.00")                                # the specification's own example


def test_no_category_recorded_uses_single_and_says_so():
    result, pack = _run(1, _ytd(0, "0"), facts={})
    assert result["trace"]["category"] == 1
    assert any(f["code"] == "MY_TAX_CATEGORY_STANDARD" for f in pack.fallbacks)


def test_a_special_scheme_uses_the_ordinary_schedule_and_is_recorded():
    out, pack = _run(1, _ytd(0, "0"), facts={"category": 3, "child_units": 3, "scheme": "REP"})
    assert out["pcb"] == Decimal("110.00")
    assert pack.fallbacks[0]["code"] == "MY_PCB_SCHEME_STANDARD:REP"


def test_2027_uses_the_2026_table_and_says_so():
    pack = MyPack({}, [], 1, date(2027, 1, 31))
    pcb.compute(pack, normal=Decimal("5500"), additional=Decimal("0"), epf_normal=Decimal("605"),
                epf_total=Decimal("605"), declarations=[], residence="RESIDENT", ytd={},
                period_start=date(2027, 1, 1), period_end=date(2027, 1, 31), tax_facts=FACTS)
    assert any(f["code"] == "MY_PCB_TABLE_CARRIED_FORWARD" for f in pack.fallbacks)
