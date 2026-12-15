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


def test_overtime_base_basic_falls_back_to_gross_where_no_basic_split():
    from types import SimpleNamespace as NS
    from app.modules.payroll.overtime_service import overtime_base

    row = NS(overtime_base="basic")
    b, choice, source = overtime_base("FR", {}, row, NS(allowance_components=[]), 3500, 2000, [])
    assert choice == "gross" and float(b) == 3500 and "not available for FR" in source
    b, choice, _ = overtime_base("IN", {}, row, NS(allowance_components=[]), 3500, 2000, [])
    assert choice == "basic" and float(b) == 2000  # India unchanged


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
