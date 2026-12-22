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


def test_statutory_overtime_base_is_gross_or_the_laws_basic_and_none_for_an_organisation_rate():
    """The policy 'Overtime base' (Basic / Basic + DA / gross) is gone: an organisation rate needs no base; only a legal multiplier
    (ZA, AE) is priced from the monthly base, the UAE on Basic Wage."""
    from app.modules.payroll.overtime_service import statutory_base

    assert statutory_base({"hourlyRate": 250}, 3500, 2000) == (None, None)
    b, choice = statutory_base({"hourlyRate": None, "baseLock": None}, 3500, 2000)
    assert choice == "gross" and float(b) == 3500
    b, choice = statutory_base({"hourlyRate": None, "baseLock": "basic"}, 3500, 2000)
    assert choice == "basic" and float(b) == 2000


def test_display_name_is_the_org_name_even_for_a_legacy_default(db, organization):
    from app.modules.payroll.policy.service import get_active_policy

    p = get_active_policy(db, organization.id)
    p.name = "Default Policy"
    db.commit()
    p = get_active_policy(db, organization.id)
    assert p.name == "Default Policy"  # stored name untouched until the first save
    assert p.display_name == f"{organization.organization_name.strip()} policy"
    p.name = "My own name"
    db.commit()
    assert get_active_policy(db, organization.id).display_name == "My own name"
