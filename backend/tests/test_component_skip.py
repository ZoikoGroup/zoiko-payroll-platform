"""Component-level skip-and-continue (owner decisions 2026-12-06), Group A.

A missing value in an EMPLOYER_ONLY / OPTIONAL / CHECK component no longer stops the employee: that component is 0, listed in
skipped_components with its reason, and the rest of gross-to-net is calculated. MANDATORY components still block the employee,
and a CHECK that finds a real breach still blocks. Synthetic data only."""
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.countries import shared
from app.modules.payroll.engine.countries.shared import ComponentLedger, MissingComplianceConfigurationError


# ── the shared ledger ───────────────────────────────────────────────────────

POLICY = {"tax": ("MANDATORY", "income tax"), "er": ("EMPLOYER_ONLY", "employer cost"),
          "check": ("CHECK", "a check")}


def _blocks(key="k1"):
    def fn():
        raise MissingComplianceConfigurationError(key, "XX")
    return fn


def test_a_skippable_component_returns_zero_and_records_why():
    ledger = ComponentLedger(POLICY)
    assert ledger.run("er", _blocks("xx_er_rate"), 0) == 0
    assert ledger.skipped[0]["component"] == "er" and ledger.skipped[0]["kind"] == "EMPLOYER_ONLY"
    assert ledger.skipped[0]["key"] == "xx_er_rate" and "employer cost not calculated" in ledger.warnings()[0]


def test_mandatory_unknown_and_non_block_errors_still_raise():
    ledger = ComponentLedger(POLICY)
    with pytest.raises(MissingComplianceConfigurationError):
        ledger.run("tax", _blocks(), 0)
    with pytest.raises(MissingComplianceConfigurationError):
        ledger.run("not_classified", _blocks(), 0)                     # unclassified = mandatory

    def boom():
        raise ZeroDivisionError("a real bug")
    with pytest.raises(ZeroDivisionError):
        ledger.run("er", boom, 0)
    assert ledger.skipped == []


def test_a_check_breach_still_blocks():
    ledger = ComponentLedger(POLICY)
    with pytest.raises(MissingComplianceConfigurationError):
        ledger.run("check", _blocks("xx_breach"), None, never_skip=("xx_breach",))
    assert ledger.run("check", _blocks("xx_missing_config"), None, never_skip=("xx_breach",)) is None


def test_only_keys_of_skippable_components_are_skippable():
    assert shared.key_is_skippable("SE", "se_er_age_pension")              # employer contribution
    assert not shared.key_is_skippable("SE", "se_sink")                     # withholding
    assert shared.key_is_skippable("IT", "it_tfr_divisor")
    assert not shared.key_is_skippable("IT", "it_ivs_additional_pct")
    assert not shared.key_is_skippable("DE", "anything")                   # not rolled out


def test_every_rolled_out_country_classifies_with_known_kinds():
    for country in ("IE", "SE", "IT", "CH", "NZ"):
        policy = shared.component_policy(country)
        assert policy, country
        assert all(entry[0] in shared.COMPONENT_KINDS for entry in policy.values()), country


# ── Sweden ──────────────────────────────────────────────────────────────────

def test_sweden_missing_employer_rates_skip_the_employer_contribution_only():
    from tests.test_sweden_engine import RATES, _calc

    full = _calc()
    partial = _calc(rates={k: v for k, v in RATES.items() if not k.startswith("se_er_")})

    assert partial.se_preliminary_tax == full.se_preliminary_tax           # employee withholding unchanged
    assert partial.net_pay == full.net_pay
    assert partial.se_employer_contribution == D("0")
    assert [s["component"] for s in partial.skipped_components] == ["employer_contribution"]


def test_sweden_missing_withholding_profile_still_blocks():
    from app.modules.payroll.engine.countries.sweden import SwedenCalculationBlockedError
    from tests.test_sweden_engine import _calc

    with pytest.raises(SwedenCalculationBlockedError):
        _calc(profile=SimpleNamespace(se_tax_status=None, se_income_role=None, se_tax_table=None, se_tax_column=None))


def test_the_readiness_gate_does_not_refuse_employer_only_keys():
    from app.modules.payroll import service

    service._assert_jurisdiction_ready(
        {k: SimpleNamespace(employee_rate_pct=D("1"), employer_rate_pct=D("1"), flat_amount=D("1"))
         for k in ("se_sink", "se_supplementary_rate", "se_slp")}, [object()], "SE", 1)


# ── Italy ───────────────────────────────────────────────────────────────────

def test_italy_missing_tfr_values_skip_the_tfr_reserve_only():
    from app.modules.payroll.engine.countries import italy
    from tests.test_italy_engine import _ctx, _rate_map

    full = italy.calculate(_ctx())
    rate_map = {k: v for k, v in _rate_map().items() if not k.startswith("it_tfr")}
    partial = italy.calculate(_ctx(rate_map=rate_map))

    assert partial["it_employee_total"] == full["it_employee_total"]
    assert [s["component"] for s in partial["skipped_components"]] == ["tfr"]


def test_italy_missing_inps_classification_still_blocks():
    from app.modules.payroll.engine.countries import italy
    from tests.test_italy_engine import _ctx

    with pytest.raises(italy.ItalyCalculationBlockedError):
        italy.calculate(_ctx(employer=SimpleNamespace(csc_code=None, ca_code=None, fund_status=None,
                                                      prior_year_avg_headcount=None)))


# ── Switzerland ─────────────────────────────────────────────────────────────

def test_switzerland_missing_fak_scheme_rules_skip_the_employer_fak_contribution_only():
    from app.modules.payroll.engine.countries import switzerland
    from tests.test_switzerland_fak_floor_absence import _ctx

    full = switzerland.calculate(_ctx())
    ctx = _ctx()
    ctx.ch_fak_scheme_rules = None
    partial = switzerland.calculate(ctx)

    assert [s["component"] for s in partial["skipped_components"]] == ["fak_contribution"]
    assert partial["ch_employee_total"] == full["ch_employee_total"]


# ── Ireland ─────────────────────────────────────────────────────────────────

def test_ireland_missing_minimum_wage_configuration_skips_the_check():
    from app.modules.payroll.engine.countries import ireland
    from tests.test_engine_ireland import ie_context

    ctx = ie_context()
    ctx.rate_map = {k: v for k, v in ctx.rate_map.items() if not k.startswith("ie_nmw")}
    out = ireland.calculate(ctx)

    assert [s["component"] for s in out["skipped_components"]] == ["labour_check"]
    assert out["ie_paye"] is not None


def test_ireland_minimum_wage_breach_still_blocks():
    from app.modules.payroll.engine.countries import ireland
    from tests.test_engine_ireland import ie_context

    with pytest.raises(ireland.IrelandCalculationBlockedError) as exc:
        ireland.calculate(ie_context(gross=D("1000"), basic=D("1000")))
    assert exc.value.code == "IE_NMW_BREACH"


# ── New Zealand ─────────────────────────────────────────────────────────────

def test_nz_missing_employer_kiwisaver_values_skip_the_employer_part_only():
    from app.modules.payroll.engine.countries import new_zealand as engine
    from tests._nz_engine_helpers import build_pack, ctx

    full = engine.calculate(ctx())
    rate_map, slabs = build_pack()
    rate_map = {k: v for k, v in rate_map.items() if k not in ("nz_ks_employer_min_rate", "nz_ks_employer_min_age")}
    partial = engine.calculate(ctx(pack=(rate_map, slabs)))

    assert partial["nz_result"]["netPay"] == full["nz_result"]["netPay"]    # employee side unchanged
    assert [s["component"] for s in partial["skipped_components"]] == ["kiwisaver_employer"]
    assert partial["employer_pension"] == D("0")


# ── payslip audit record ────────────────────────────────────────────────────

def test_the_payslip_record_keeps_skipped_components_and_warnings():
    from app.modules.payroll import service

    result = SimpleNamespace(skipped_components=[{"component": "tfr", "kind": "EMPLOYER_ONLY", "key": "it_tfr_divisor",
                                                  "reason": "missing", "why": ""}],
                             calculation_warnings=["tfr: employer cost not calculated"], it_warnings=["Opening balances ..."],
                             ie_warnings=None, ch_warnings=None, nz_warnings=None)
    record = service._calculation_warnings_record(result)
    assert record["skipped"][0]["component"] == "tfr" and len(record["warnings"]) == 2
    assert service._calculation_warnings_record(SimpleNamespace()) is None
