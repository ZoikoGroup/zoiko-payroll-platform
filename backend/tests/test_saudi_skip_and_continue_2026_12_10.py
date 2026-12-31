"""Saudi Arabia skip-and-continue (owner decisions 2026-12-10, same pattern as NL / IE / SE).

A missing fact or setting no longer stops the employee: the documented fallback is used and kept in the payslip's frozen
snapshot (sa_result["fallbacks"] / ["skipped"]), never shown as a warning. What still blocks: an unsupported worker (GCC,
domestic, special category), no worker class and no identity document, non-monthly pay and a real labour breach. A GOSI
row or earning classification missing from the pack takes the built-in official value. Every expected figure is hand-computed. Synthetic data only."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.modules.payroll import service
from app.modules.payroll.engine.countries import saudi_arabia
from app.modules.payroll.engine.countries.saudi_arabia import SACalculationBlockedError, recorded_facts
from app.modules.payroll.engine.countries.shared import component_policy, key_is_skippable
from app.modules.payroll.hmrc_golden_harness import build_context

_FIXTURE = Path(__file__).parent / "fixtures" / "sa_golden" / "derived_wage_basic_housing.json"


def _content():
    """The full seeded GOSI content (both 2026 new-system rows, legacy, SANED, OH, earning classes)."""
    ctx = json.loads(_FIXTURE.read_text(encoding="utf-8"))["context"]
    return dict(ctx["rate_map"]), list(ctx["slabs"])


def _calc(no_profile=True, drop_branches=(), rate_map=None, **over):
    rates, slabs = _content()
    if rate_map is not None:
        rates = rate_map
    slabs = [s for s in slabs if (s.get("filing_status"), s.get("tax_regime")) not in drop_branches]
    case = {"country": "SA", "pay_frequency": "Monthly", "gross": "10000", "basic": "7000", "hra": "2000",
            "special_allowance": "1000", "pay_date": "2026-09-30", "rate_map": rates, "slabs": slabs}
    case.update(over)
    ctx = build_context(case)
    if no_profile:
        ctx.sa_statutory_profile = None
    return saudi_arabia.calculate(ctx)


# ── no profile: facts from the employee record ─────────────────────────────

def test_no_profile_iqama_is_a_non_saudi_worker_oh_only():
    # GOSI wage = basic 7,000 + housing 2,000 (allowance 1,000 is REVIEW -> excluded); OH 2% = 180.00.
    out = _calc(sa_recorded_facts={"identity_type": "IQAMA"})
    assert out["sa_worker_class"] == "NON_SAUDI"
    assert out["employee_pension"] == Decimal("0") and out["social_security"] == Decimal("0")
    assert out["employer_occupational_hazard"] == Decimal("180.00")
    fallbacks = " | ".join(out["sa_result"]["fallbacks"])
    assert "No Saudi Arabia statutory profile" in fallbacks
    assert "NON_SAUDI taken from the identity document" in fallbacks
    assert "ALLOWANCE_REGULAR" in fallbacks and "excluded" in fallbacks


def test_no_profile_national_id_prefix_is_a_saudi_worker_new_system_from_joining_date():
    # Joined 2025-02-01 (after 3 Jul 2024) -> NEW; Sep 2026 = 10%. Wage 9,000: pension 900.00 each side,
    # SANED 0.75% = 67.50 each side, OH 2% = 180.00.
    out = _calc(sa_recorded_facts={"identity_prefix": "1", "date_of_joining": "2025-02-01"})
    assert (out["sa_worker_class"], out["sa_cohort"]) == ("SAUDI", "NEW")
    assert out["employee_pension"] == Decimal("900.00") and out["employer_pension"] == Decimal("900.00")
    assert out["social_security"] == Decimal("67.50") and out["employer_social_security"] == Decimal("67.50")
    assert out["employer_occupational_hazard"] == Decimal("180.00")
    assert any("GOSI cohort not recorded: NEW" in f for f in out["sa_result"]["fallbacks"])


def test_saudi_joined_before_the_new_system_is_legacy():
    out = _calc(sa_recorded_facts={"identity_type": "NATIONAL_ID", "date_of_joining": "2019-05-01"})
    assert out["sa_cohort"] == "LEGACY"
    assert out["employee_pension"] == Decimal("810.00")            # 9% x 9,000


def test_recorded_cohort_wins_over_the_joining_date():
    out = _calc(sa_cohort="LEGACY", sa_recorded_facts={"identity_type": "NATIONAL_ID",
                                                       "date_of_joining": "2025-02-01"})
    assert out["sa_cohort"] == "LEGACY"


def test_recorded_worker_class_wins_over_the_identity_document():
    out = _calc(sa_worker_class="NON_SAUDI", sa_recorded_facts={"identity_type": "NATIONAL_ID"})
    assert out["sa_worker_class"] == "NON_SAUDI"


def test_recorded_facts_carry_only_the_first_digit_of_the_id():
    facts = recorded_facts({"identity_type": "IQAMA", "national_id_iqama": "2123456789"}, date(2025, 1, 1))  # privacy-scan: allow (synthetic)
    assert facts == {"identity_type": "IQAMA", "identity_prefix": "2", "date_of_joining": date(2025, 1, 1)}


# ── settings ────────────────────────────────────────────────────────────────

def test_missing_rounding_and_selection_settings_use_the_defaults():
    rates, _slabs = _content()
    for key in ("sa_rate_selection_basis", "sa_gosi_below_min_behaviour", "sa_rounding_mode", "sa_rounding_precision"):
        rates.pop(key)
    out = _calc(rate_map=rates, sa_recorded_facts={"identity_type": "IQAMA"})
    trace = out["sa_calculation_trace"]
    assert (trace["roundingMode"], trace["roundingPrecision"]) == ("HALF_UP", 2)
    assert (trace["rateSelectionBasis"], trace["belowMinBehaviour"]) == ("CONTRIBUTION_MONTH_END", "FLOOR")
    assert out["employer_occupational_hazard"] == Decimal("180.00")


def test_july_2026_with_pending_selection_uses_the_month_end_rate():
    out = _calc(pay_date="2026-07-31", sa_cohort="NEW", sa_recorded_facts={"identity_type": "NATIONAL_ID"})
    assert out["employee_pension"] == Decimal("900.00")            # 10% (from 3 Jul) x 9,000, never pro-rated
    assert out["sa_result"]["sa_rate_transition"] is True
    assert any("end of the contribution month" in f for f in out["sa_result"]["fallbacks"])


# ── components: OH skipped, pension / SANED still mandatory ─────────────────

def test_missing_occupational_hazards_row_uses_the_built_in_rate():
    # 2026-12-10: a GOSI row missing from the pack takes the built-in official row (2% employer on 9,000 = 180.00).
    out = _calc(drop_branches={("NON_SAUDI", "OCCUPATIONAL_HAZARDS")}, sa_recorded_facts={"identity_type": "IQAMA"})
    assert out["employer_occupational_hazard"] == Decimal("180.00")
    assert out["sa_result"]["skipped"] == []
    assert any("built-in official rate" in f for f in out["sa_result"]["fallbacks"])


def test_missing_pension_row_uses_the_built_in_rate():
    # Legacy 9% x 9,000 = 810.00 each side, from the built-in row.
    out = _calc(drop_branches={("SAUDI", "PENSION_LEGACY")}, sa_cohort="LEGACY",
                sa_recorded_facts={"identity_type": "NATIONAL_ID"})
    assert out["employee_pension"] == Decimal("810.00")
    assert any("SAUDI/PENSION_LEGACY" in f and "built-in" in f for f in out["sa_result"]["fallbacks"])


def test_a_pack_with_no_gosi_rows_and_no_earning_classes_calculates_on_the_built_in_values():
    out = _calc(sa_cohort="LEGACY", sa_recorded_facts={"identity_type": "NATIONAL_ID"},
                slabs=[], rate_map={})
    assert out["employee_pension"] == Decimal("810.00")          # basic 7,000 + housing 2,000 = 9,000 x 9%
    assert out["social_security"] == Decimal("67.50")            # SANED 0.75%
    assert any("built-in classification" in f for f in out["sa_result"]["fallbacks"])


# ── what still blocks ───────────────────────────────────────────────────────

def test_no_worker_class_and_no_identity_still_blocks():
    with pytest.raises(SACalculationBlockedError) as exc:
        _calc(sa_recorded_facts={})
    assert exc.value.key == "sa_worker_class"


@pytest.mark.parametrize("worker_class", ["GCC", "DOMESTIC"])
def test_unsupported_worker_class_still_blocks(worker_class):
    with pytest.raises(SACalculationBlockedError) as exc:
        _calc(sa_worker_class=worker_class)
    assert exc.value.key == "sa_scope"


def test_non_monthly_pay_still_blocks():
    with pytest.raises(SACalculationBlockedError) as exc:
        _calc(pay_frequency="Weekly", sa_recorded_facts={"identity_type": "IQAMA"})
    assert exc.value.key == "pay_frequency"


# ── shared machinery ────────────────────────────────────────────────────────

def test_saudi_component_policy_is_registered():
    policy = component_policy("SA")
    assert policy["occupational_hazards"][0] == "EMPLOYER_ONLY"
    assert policy["pension"][0] == policy["saned"][0] == "MANDATORY"
    assert key_is_skippable("SA", "sa_loan_cap_pct") and not key_is_skippable("SA", "sa_gosi_branch")


def test_a_text_setting_counts_as_configured(monkeypatch):
    """The bug that stopped every Saudi run: a word setting (text_value) was never counted as configured."""
    from app.modules.payroll.engine import fallback_registry

    monkeypatch.setattr(fallback_registry, "get_required_parameter_keys",
                        lambda country: [{"key": "x_mode", "side": None, "label": "Mode"},
                                         {"key": "x_amount", "side": None, "label": "Amount"}])
    rate_map = {"x_mode": SimpleNamespace(flat_amount=None, text_value="HALF_UP"),
                "x_amount": SimpleNamespace(flat_amount=None, text_value="  ")}
    missing = service._check_missing_required_keys(rate_map, [], "SA")
    assert [m["key"] for m in missing] == ["x_amount"]


def test_saudi_pack_with_text_settings_passes_the_run_gate():
    rates, slabs = _content()
    rate_map = {k: SimpleNamespace(flat_amount=v.get("flat_amount"), text_value=v.get("text_value"),
                                   employee_rate_pct=v.get("employee_rate_pct"),
                                   employer_rate_pct=v.get("employer_rate_pct")) for k, v in rates.items()}
    service._assert_jurisdiction_ready(rate_map, slabs, "SA", organization_id=1)     # no raise
