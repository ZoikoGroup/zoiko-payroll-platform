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
    assert _cat(p, "freelancer").working_days == 0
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
