"""Australia: an employee with NO TFN status on file is withheld at the ATO
no-TFN rate (Schedule 1 Scale 4), not the ordinary scale (owner decision
2026-12-10). Before: unset resolved through the ordinary Scale 1/2 path."""
from decimal import Decimal
from types import SimpleNamespace


def _ctx(tfn_status):
    from app.modules.payroll.engine.base import PayrollContext
    band = SimpleNamespace(
        rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_1",
        min_amount=Decimal("0"), max_amount=None,
        rate_pct=Decimal("0.19"), flat_amount=Decimal("3.0"),
    )
    return PayrollContext(
        gross=Decimal("5000"), basic=Decimal("5000"), country="AU",
        pay_frequency="Monthly", slabs=[band], au_tfn_status=tfn_status,
        au_residency_status="RESIDENT",
    )


def _calc(tfn_status):
    from app.modules.payroll.engine.countries import australia
    return australia.calculate(_ctx(tfn_status))


def test_missing_tfn_is_withheld_at_no_tfn_rate_not_ordinary_scale():
    ordinary = _calc("PROVIDED")
    assert ordinary["au_calculation_trace"]["payg"]["scale"] == "SCALE_1"
    assert ordinary["calculation_warnings"] is None

    for unset in (None, "", "  "):
        res = _calc(unset)
        payg = res["au_calculation_trace"]["payg"]
        assert payg["scale"] == "SCALE_4"
        assert payg["method"] == "FLAT_RATE"
        assert Decimal(payg["rate_pct"]) == Decimal("47")          # resident no-TFN rate
        assert res["tds"] == Decimal("2350")               # floor(5000 * 47%)
        assert res["tds"] > ordinary["tds"]               # directional: harsher than ordinary
        assert len(res["calculation_warnings"]) == 1
        assert "no-TFN rate" in res["calculation_warnings"][0]
        assert "record their TFN status" in res["calculation_warnings"][0]


def test_tfn_status_on_file_is_unaffected():
    for status in ("PROVIDED", "EXEMPTION"):
        res = _calc(status)
        assert res["au_calculation_trace"]["payg"]["scale"] == "SCALE_1"
        assert res["calculation_warnings"] is None
    not_provided = _calc("NOT_PROVIDED")
    assert not_provided["au_calculation_trace"]["payg"]["scale"] == "SCALE_4"
    assert not_provided["tds"] == _calc(None)["tds"]
    assert not_provided["calculation_warnings"] is None    # explicit fact: no warning


def test_missing_tfn_working_holiday_maker_uses_whm_no_tfn_rate():
    from app.modules.payroll.engine.countries import australia
    ctx = _ctx(None)
    ctx.au_residency_status = "WORKING_HOLIDAY_MAKER"
    res = australia.calculate(ctx)
    assert Decimal(res["au_calculation_trace"]["payg"]["rate_pct"]) == Decimal("45")
    ctx2 = _ctx("PROVIDED")
    ctx2.au_residency_status = "WORKING_HOLIDAY_MAKER"
    assert Decimal(australia.calculate(ctx2)["au_calculation_trace"]["payg"]["rate_pct"]) == Decimal("15")


def test_schedule4_return_to_work_agrees_with_main_engine_on_blank_tfn():
    """The standalone Schedule 4 calculator and the payroll engine must treat
    a blank TFN status identically: both = no TFN on file -> Scale 4 rates."""
    from app.modules.payroll.engine.countries import australia
    amount = Decimal("1000")
    for residency, expected_rate in (("RESIDENT", Decimal("47")), ("FOREIGN_RESIDENT", Decimal("45"))):
        for blank in (None, "", "  "):
            ctx = _ctx(blank)
            ctx.au_residency_status = residency
            engine_payg = australia.calculate(ctx)["au_calculation_trace"]["payg"]
            assert Decimal(engine_payg["rate_pct"]) == expected_rate
            sched4 = australia.calculate_au_schedule4_return_to_work_withholding(amount, blank, residency)
            assert sched4 == amount * expected_rate / Decimal("100")
            # and it equals the explicit NOT_PROVIDED answer
            assert sched4 == australia.calculate_au_schedule4_return_to_work_withholding(amount, "NOT_PROVIDED", residency)
    # a TFN on file still gets the 32% return-to-work rate
    assert australia.calculate_au_schedule4_return_to_work_withholding(amount, "PROVIDED", "RESIDENT") == Decimal("320")
