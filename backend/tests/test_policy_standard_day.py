"""Standard working day: stored on the Payroll Policy, defaults from the country pack (FR 7 h, JP 8 h) else 8 h, editable and clearable.
Lazy app.* imports (conftest)."""
import pytest


def test_pack_defaults_never_typed_in():
    from app.modules.payroll.standard_hours import resolve_standard_day

    fr = resolve_standard_day(None, "FR", {"fr_fulltime_monthly_hours": "151.67"})
    assert fr["minutes"] == 420 and fr["source"] == "pack" and fr["packKey"] == "fr_fulltime_monthly_hours"
    jp = resolve_standard_day(None, "JP", {"jp_statutory_hours_per_day": "8"})
    assert jp["minutes"] == 480 and jp["source"] == "pack"
    none = resolve_standard_day(None, "IN", {})
    assert none["minutes"] == 480 and none["source"] == "default" and none["packDefaultMinutes"] is None


def test_policy_value_wins_and_pack_default_is_still_reported():
    from app.modules.payroll.standard_hours import resolve_standard_day

    r = resolve_standard_day(450, "FR", {"fr_fulltime_monthly_hours": "151.67"})
    assert r["minutes"] == 450 and r["source"] == "policy" and r["packDefaultMinutes"] == 420


def test_policy_update_sets_and_clears(db, organization):
    from app.modules.payroll.policy.schemas import PayrollPolicyUpdate
    from app.modules.payroll.policy.service import get_active_policy, update_policy

    p = get_active_policy(db, organization.id)
    assert p.standard_day_minutes is None and p.standard_day_effective_minutes == 480 and p.standard_day_source == "default"
    p = update_policy(db, p.id, PayrollPolicyUpdate(standardDayMinutes=450), organization.id)
    assert p.standard_day_minutes == 450 and p.standard_day_effective_minutes == 450 and p.standard_day_source == "policy"
    p = update_policy(db, p.id, PayrollPolicyUpdate(standardDayMinutes=None), organization.id)
    assert p.standard_day_minutes is None and p.standard_day_effective_minutes == 480


def test_out_of_range_is_rejected():
    from app.modules.payroll.policy.schemas import PayrollPolicyUpdate

    for bad in (0, 1441, -5):
        with pytest.raises(Exception):
            PayrollPolicyUpdate(standardDayMinutes=bad)
