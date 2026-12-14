"""Each organization's policy is named after it; existing "Default Policy" rows rename lazily on first admin save.
Lazy app.* imports (conftest)."""


def test_new_policy_named_after_org(db, organization):
    from app.modules.payroll.policy.service import get_active_policy

    p = get_active_policy(db, organization.id)
    assert p.name == f"{organization.organization_name.strip()} policy"


def test_legacy_default_renames_only_on_first_save(db, organization):
    from app.modules.payroll.policy.schemas import PayrollPolicyUpdate
    from app.modules.payroll.policy.service import get_active_policy, update_policy

    p = get_active_policy(db, organization.id)
    p.name = "Default Policy"
    p.configured_at = None
    db.commit()
    p = get_active_policy(db, organization.id)
    assert p.name == "Default Policy"  # reading changes nothing
    basic_before = p.basic_pct
    p = update_policy(db, p.id, PayrollPolicyUpdate(standardDayMinutes=450), organization.id)
    assert p.name == f"{organization.organization_name.strip()} policy"
    assert p.basic_pct == basic_before and p.configured_at is not None


def test_custom_name_never_overwritten(db, organization):
    from app.modules.payroll.policy.service import get_active_policy, update_policy
    from app.modules.payroll.policy.schemas import PayrollPolicyUpdate

    p = get_active_policy(db, organization.id)
    p.name = "My own name"
    p.configured_at = None
    db.commit()
    p = update_policy(db, p.id, PayrollPolicyUpdate(standardDayMinutes=450), organization.id)
    assert p.name == "My own name"
