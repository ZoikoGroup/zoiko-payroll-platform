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


def _cat(policy, key):
    return next(c for c in policy.employee_categories if c.category == key)


def _save_cats(db, org, *rows):
    from app.modules.payroll.policy.schemas import PayrollPolicyUpdate
    from app.modules.payroll.policy.service import get_active_policy, update_policy
    return update_policy(db, get_active_policy(db, org.id).id, PayrollPolicyUpdate(employeeCategories=list(rows)), org.id)


def test_intern_paid_leave_is_the_admins_choice_and_starts_off(db, organization):
    from app.modules.payroll.policy.service import get_active_policy
    assert _cat(get_active_policy(db, organization.id), "intern").paid_leave_eligible is False
    assert _cat(_save_cats(db, organization, {"category": "intern", "paidLeaveEligible": True}), "intern").paid_leave_eligible is True
    assert _cat(_save_cats(db, organization, {"category": "intern", "paidLeaveEligible": False}), "intern").paid_leave_eligible is False


def test_category_limits_apply_only_to_changed_categories(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.policy.service import get_active_policy
    for bad in ({"workingDays": 8}, {"workingDays": -1}, {"minimumHours": 9}, {"expectedHours": 25}, {"graceTimeMinutes": -5}, {"expectedWeeklyHours": 169}):
        with pytest.raises(BadRequestException):
            _save_cats(db, organization, {"category": "full_time", **bad})
    p = _save_cats(db, organization, {"category": "full_time", "workingDays": 6, "expectedWeeklyHours": 45})
    assert _cat(p, "full_time").working_days == 6 and _cat(p, "full_time").expected_weekly_hours == 45
    assert not any(c.category in ("consultant", "freelancer") for c in p.employee_categories)   # retired 2026-12-31
    _cat(get_active_policy(db, organization.id), "contract").working_days = 22      # saved before the limit existed
    db.commit()
    p = _save_cats(db, organization, {"category": "contract", "workingDays": 22, "expectedHours": 8, "minimumHours": 4, "graceTimeMinutes": 10,
                                      "paidLeaveEligible": True})
    assert _cat(p, "contract").paid_leave_eligible is True


def test_super_admin_pack_never_controls_categories_or_overtime(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import CompanyComplianceDetails, JurisdictionPack
    from app.modules.payroll.policy.schemas import PayrollPolicyUpdate
    from app.modules.payroll.policy.service import get_active_policy, sync_org_policy_from_pack, update_policy
    lock = lambda v: {"value": v, "allowOverride": False}
    pack = JurisdictionPack(pack_id="POL-T", jurisdiction_country="IN", pack_type="policy", status="Active",
                            policy_defaults={"basic_pct": lock(40), "overtime_rule": {"enabled": lock(True)},
                                             "employee_categories": {"intern": {"paid_leave_eligible": lock(False), "working_days": lock(3)}}})
    db.add(pack); db.flush()
    db.add(CompanyComplianceDetails(organization_id=organization.id, active_pack_id=pack.id)); db.commit()
    p = get_active_policy(db, organization.id)
    assert _cat(p, "intern").working_days == 5 and p.overtime_rule.enabled is False and p.basic_pct == 40
    assert set(p.policy_locks) == {"basic_pct"}
    p = update_policy(db, p.id, PayrollPolicyUpdate(employeeCategories=[{"category": "intern", "paidLeaveEligible": True}],
                                                    overtimeRule={"minimumOvertimeMinutes": 15}), organization.id)
    sync_org_policy_from_pack(db, organization.id)
    p = get_active_policy(db, organization.id)
    assert _cat(p, "intern").paid_leave_eligible is True and p.overtime_rule.minimum_overtime_minutes == 15 and p.overtime_rule.enabled is False
    with pytest.raises(BadRequestException):
        update_policy(db, p.id, PayrollPolicyUpdate(basicPct=55), organization.id)



# ── Working hours come from (Plan C, 2026-12-29) ──

def test_working_hours_follow_the_switch():
    from types import SimpleNamespace as NS
    from app.modules.payroll import standard_hours as S
    part = NS(expected_hours=4, minimum_hours=2, grace_time_minutes=5)
    standard = NS(overtime_rule=NS(threshold_source="standard_day"), standard_minimum_minutes=None, standard_grace_minutes=None)
    assert S.working_hours_for(standard, part, 480) == {"source": "standard", "expectedMinutes": 480, "minimumMinutes": 240, "graceMinutes": 10}
    assert S.working_hours_for(standard, part, 450)["minimumMinutes"] == 225, "default minimum = half the day"
    own = NS(overtime_rule=NS(threshold_source="standard_day"), standard_minimum_minutes=180, standard_grace_minutes=0)
    assert S.working_hours_for(own, part, 480) == {"source": "standard", "expectedMinutes": 480, "minimumMinutes": 180, "graceMinutes": 0}
    cats = NS(overtime_rule=NS(threshold_source="category_hours"), standard_minimum_minutes=180, standard_grace_minutes=0)
    assert S.working_hours_for(cats, part, 480) == {"source": "categories", "expectedMinutes": 240, "minimumMinutes": 120, "graceMinutes": 5}
    assert S.working_hours_for(cats, None, 480)["expectedMinutes"] == 0, "no category: nothing expected, as before"
    assert S.hours_source(NS(overtime_rule=None)) == "standard", "no overtime rule = standard working day"


def test_standard_minimum_and_grace_are_saved_defaulted_and_validated(db, organization):
    from pydantic import ValidationError
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.policy.schemas import PayrollPolicyResponse, PayrollPolicyUpdate
    from app.modules.payroll.policy.service import get_active_policy, update_policy
    p = get_active_policy(db, organization.id)
    out = PayrollPolicyResponse.model_validate(update_policy(db, p.id, PayrollPolicyUpdate(standardDayMinutes=480), organization.id)).model_dump(by_alias=True)
    assert (out["standardMinimumMinutes"], out["standardMinimumEffectiveMinutes"], out["standardGraceEffectiveMinutes"]) == (None, 240, 10)
    p = update_policy(db, p.id, PayrollPolicyUpdate(standardMinimumMinutes=180, standardGraceMinutes=5), organization.id)
    assert (p.standard_minimum_minutes, p.standard_grace_minutes, p.standard_minimum_effective_minutes) == (180, 5, 180)
    with pytest.raises(BadRequestException):
        update_policy(db, p.id, PayrollPolicyUpdate(standardMinimumMinutes=500), organization.id)
    with pytest.raises(BadRequestException):
        update_policy(db, p.id, PayrollPolicyUpdate(standardDayMinutes=120), organization.id)    # the saved 3 h minimum would exceed a 2 h day
    assert get_active_policy(db, organization.id).standard_minimum_minutes == 180
    with pytest.raises(ValidationError):
        PayrollPolicyUpdate(standardGraceMinutes=300)
    p = update_policy(db, p.id, PayrollPolicyUpdate(standardMinimumMinutes=None, standardGraceMinutes=None), organization.id)
    assert (p.standard_minimum_effective_minutes, p.standard_grace_effective_minutes) == (240, 10)


def test_consultant_and_freelancer_are_retired_new_policies_skip_them_and_old_rows_are_hidden(db, organization):
    """2026-12-31: no employee can be Consultant or Freelancer (employment_type is Full-time / Part-time / Contract / Intern). A new policy has
    only the four categories; an older policy's rows stay in the table but are never returned, and a save naming them changes nothing."""
    from app.modules.payroll.policy.models import PolicyEmployeeCategory
    from app.modules.payroll.policy.schemas import PayrollPolicyResponse
    from app.modules.payroll.policy.service import get_active_policy
    policy = get_active_policy(db, organization.id)
    assert sorted(c.category for c in policy.employee_categories) == ["contract", "full_time", "intern", "part_time"]
    db.add(PolicyEmployeeCategory(policy_id=policy.id, category="freelancer", working_days=0, expected_hours=0, minimum_hours=0,
                                  paid_leave_eligible=False))                   # a row created before the retirement
    db.commit()
    db.refresh(policy)
    shown = PayrollPolicyResponse.model_validate(policy).model_dump(by_alias=True)["employeeCategories"]
    assert sorted(c["category"] for c in shown) == ["contract", "full_time", "intern", "part_time"]
    p = _save_cats(db, organization, {"category": "freelancer", "workingDays": 6, "expectedHours": 8},
                   {"category": "full_time", "workingDays": 6})
    assert _cat(p, "full_time").working_days == 6 and _cat(p, "freelancer").working_days == 0    # the retired row is not touched
