"""
modules/payroll/policy/service.py
------------------------------------
Business logic for Payroll Policy Management.

Mirrors the get-or-create convention already used in
app/modules/payroll/service.py (see get_company_details) so an organization
that has never configured a policy transparently gets a default one that
matches TODAY'S production behavior — zero behavior change until an admin
explicitly edits it.
"""

from typing import Optional
from datetime import date, datetime, timezone
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.exceptions import NotFoundException, BadRequestException
from app.modules.payroll.policy.models import (
    PayrollPolicy, PolicyEmployeeCategory, PolicyLeaveRule,
    PolicyOvertimeRule, PolicyIntegration, PolicyAllowanceComponent,
    CalculationMode, EmployeeCategoryType, LeaveRuleType,
)
from app.modules.payroll.policy.schemas import PayrollPolicyUpdate
from app.modules.payroll.service import log_activity
from app.modules.payroll.models import ActivityStatus, CompanyComplianceDetails, JurisdictionPack


# Mirrors current hardcoded production behavior exactly — this is what gets
# seeded for every organization that has never touched policy settings.
DEFAULT_INTEGRATIONS = [
    ("attendance", "zoiko_time", True), ("attendance", "manual_attendance", True),
    ("attendance", "csv_import", True), ("attendance", "biometric", False),
    ("banking", "manual_transfer", True), ("banking", "excel_export", True),
    ("banking", "csv_export", True), ("banking", "bank_api", False),
    ("notifications", "email", True), ("notifications", "sms", False),
    ("notifications", "whatsapp", False), ("notifications", "slack", False),
    ("notifications", "teams", False),
]

DEFAULT_CATEGORY_DEFAULTS = {
    EmployeeCategoryType.FULL_TIME.value:  dict(working_days=5, expected_hours=8, minimum_hours=4, paid_leave_eligible=True),
    EmployeeCategoryType.PART_TIME.value:  dict(working_days=5, expected_hours=4, minimum_hours=2, paid_leave_eligible=True),
    EmployeeCategoryType.INTERN.value:     dict(working_days=5, expected_hours=8, minimum_hours=4, paid_leave_eligible=False),  # off until the organization's admin turns it on
    EmployeeCategoryType.CONTRACT.value:   dict(working_days=5, expected_hours=8, minimum_hours=4, paid_leave_eligible=False),
}
# Consultant and Freelancer (retired 2026-12-31): no employee can be either, so a new policy does not get them, the policy API does not return
# them and a save ignores them. Rows of older policies stay in the table, unused.
RETIRED_CATEGORIES = frozenset({EmployeeCategoryType.CONSULTANT.value, EmployeeCategoryType.FREELANCER.value})


def _policy_query(db: Session):
    # employee_categories/leave_rules/integrations are one-to-many —
    # joinedload-ing all three together in one query produces a cartesian
    # product (~6 x 5 x 13 rows to hydrate ~25 real related rows). selectinload
    # runs them as separate small IN-queries instead, no row multiplication.
    # overtime_rule is a true one-to-one (uselist=False), so joinedload for
    # it alone has no such risk.
    return db.query(PayrollPolicy).options(
        selectinload(PayrollPolicy.employee_categories),
        selectinload(PayrollPolicy.leave_rules),
        joinedload(PayrollPolicy.overtime_rule),
        selectinload(PayrollPolicy.integrations),
        selectinload(PayrollPolicy.allowance_components),
    )


# Employee Categories, paid leave and Overtime Rules belong to the organization's own admin: values a pack holds for them neither lock nor seed
# anything.
_ORG_OWNED_SECTIONS = frozenset({"employee_categories", "overtime_rule"})


def _resolve_policy_lock(db: Session, organization_id: int) -> dict:
    """The org's currently-assigned JurisdictionPack's policy_defaults, if
    any. Returns {} — "fully overridable" — when the org has no compliance
    pack assigned, or its pack never set policy_defaults, so every org that
    predates this locking mechanism (or simply isn't governed by a pack)
    behaves exactly as before.

    Deliberately does NOT cross-check the pack's jurisdiction_country
    against the org's own jurisdiction_country — no such validation exists
    anywhere else in this codebase (assign_pack_to_organizations() doesn't
    check it either), so "the org's applicable pack" is simply whatever
    CompanyComplianceDetails.active_pack_id currently points to.
    """
    details = db.query(CompanyComplianceDetails).filter(
        CompanyComplianceDetails.organization_id == organization_id
    ).first()
    if not details or not details.active_pack_id:
        return {}
    pack = db.query(JurisdictionPack).filter(JurisdictionPack.id == details.active_pack_id).first()
    # Only an ACTIVE policy pack governs an organization's locks/inherited
    # values. Since the policy lifecycle is now Draft | Active only, a pack
    # that has been flipped back to Draft (unpublished) must stop governing
    # immediately — otherwise an org assigned a demoted pack would stay
    # bound by values that are no longer live. No-op for a non-policy pack
    # ever being pointed at by active_pack_id.
    if not pack or pack.pack_type != "policy" or pack.status != "Active":
        return {}
    return {k: v for k, v in (pack.policy_defaults or {}).items() if k not in _ORG_OWNED_SECTIONS}


def _check_field_lock(locks: dict, path: tuple, value) -> None:
    """Raises if `path` (e.g. ("calculation_mode",) or
    ("allowance_components", "transport")) is locked
    (allowOverride is False in `locks`) and `value` differs from the
    locked default. A no-op wherever `locks` doesn't mention this path at
    all — only fields Super Admin explicitly locked are enforced."""
    node = locks
    for key in path:
        if not isinstance(node, dict):
            return
        node = node.get(key)
        if node is None:
            return
    if not isinstance(node, dict) or node.get("allowOverride", True):
        return
    if value != node.get("value"):
        field_label = ".".join(str(p) for p in path)
        raise BadRequestException(
            f"'{field_label}' is locked by your organization's compliance policy "
            f"and must stay set to {node.get('value')!r}."
        )


def _apply_policy_defaults(policy: PayrollPolicy, locks: dict) -> None:
    """Force every locked field's value onto a freshly-seeded policy so a
    brand-new org under a governed jurisdiction starts compliant on day
    one, rather than only being enforced on its first edit.

    Also applies the Super Admin's default policy name and salary structure
    values (even when not locked) so the Org Admin sees the inherited
    values immediately — they can overwrite them freely unless locked."""
    if not locks:
        return
    # Policy name — inherit from the Super Admin's pack defaults if set.
    name_node = locks.get("name")
    if isinstance(name_node, dict) and name_node.get("value"):
        policy.name = name_node["value"]
    node = locks.get("calculation_mode")
    if isinstance(node, dict) and node.get("value") is not None:
        policy.calculation_mode = node["value"]
    for field in ("basic_pct", "hra_pct"):
        node = locks.get(field)
        if isinstance(node, dict) and node.get("value") is not None:
            setattr(policy, field, node["value"])


def _seed_allowance_components_from_defaults(db: Session, policy: PayrollPolicy, locks: dict) -> None:
    """Unlike employee categories (a fixed set, always seeded: Full Time, Part Time, Intern, Contract),
    allowance components are entirely Super-Admin-defined — there is no
    default set at all. An org under a jurisdiction whose compliance pack
    defines components (policy_defaults["allowance_components"], a dict
    keyed by admin-typed slug — see PolicyAllowanceComponent's docstring)
    gets exactly those, seeded read-only or overridable per allowOverride.
    An org with no pack, or a pack that defines none, gets an empty list —
    zero behavior change from before this feature existed."""
    components = locks.get("allowance_components")
    if not isinstance(components, dict):
        return
    for key, node in components.items():
        if not isinstance(node, dict) or not isinstance(node.get("value"), dict):
            continue
        value = node["value"]
        db.add(PolicyAllowanceComponent(
            policy_id=policy.id, key=key,
            label=value.get("label") or key,
            pct=value.get("pct"), flat_amount=value.get("flat_amount"),
            allow_override=node.get("allowOverride", True),
        ))


def _check_allowance_component_lock(locks: dict, key: str, comp_data: dict) -> None:
    """Allowance components lock as a whole unit (one allowOverride per
    component), not per-field like _check_field_lock — a partially-locked
    allowance (e.g. pct fixed but label editable) isn't a real use case, and
    a single gate is simpler to reason about for something an org either
    can or can't customize. No-op if this key isn't mentioned in locks at
    all, matching _check_field_lock's same "unmentioned = unenforced"
    convention."""
    node = (locks.get("allowance_components") or {}).get(key)
    if not isinstance(node, dict) or node.get("allowOverride", True):
        return
    locked_value = node.get("value") or {}
    for field in ("label", "pct", "flat_amount"):
        submitted = comp_data.get(field)
        if submitted is not None and submitted != locked_value.get(field):
            raise BadRequestException(
                f"Allowance component '{key}' is locked by your organization's compliance policy and cannot be changed."
            )


def _force_apply_locked_policy_defaults(policy: PayrollPolicy, locks: dict) -> None:
    """Like _apply_policy_defaults, but for an ALREADY-EXISTING policy —
    only touches a field when the pack has explicitly locked it
    (allowOverride is False). An overridable field is left exactly as the
    org set it; forcing it too would defeat the entire point of marking it
    overridable."""
    if not locks:
        return
    name_node = locks.get("name")
    if isinstance(name_node, dict) and name_node.get("value") and not name_node.get("allowOverride", True):
        policy.name = name_node["value"]
    node = locks.get("calculation_mode")
    if isinstance(node, dict) and node.get("value") is not None and not node.get("allowOverride", True):
        policy.calculation_mode = node["value"]
    for field in ("basic_pct", "hra_pct"):
        node = locks.get(field)
        if isinstance(node, dict) and node.get("value") is not None and not node.get("allowOverride", True):
            setattr(policy, field, node["value"])


def _force_apply_locked_allowance_components(db: Session, policy: PayrollPolicy, locks: dict) -> None:
    components = locks.get("allowance_components")
    if not isinstance(components, dict):
        return
    by_key = {c.key: c for c in policy.allowance_components}
    for key, node in components.items():
        if not isinstance(node, dict) or node.get("allowOverride", True):
            continue  # only force components Super Admin explicitly locked
        value = node.get("value")
        if not isinstance(value, dict):
            continue
        existing = by_key.get(key)
        if existing:
            existing.label = value.get("label") or key
            existing.pct = value.get("pct")
            existing.flat_amount = value.get("flat_amount")
            existing.allow_override = False
        else:
            db.add(PolicyAllowanceComponent(
                policy_id=policy.id, key=key, label=value.get("label") or key,
                pct=value.get("pct"), flat_amount=value.get("flat_amount"), allow_override=False,
            ))


def sync_org_policy_from_pack(db: Session, organization_id: int) -> dict:
    """Force-applies every LOCKED (allowOverride=False) field from the
    org's currently-assigned Policy pack onto its EXISTING PayrollPolicy —
    the policy-pack equivalent of sync_org_rates_from_canonical for tax
    packs, called from assign_pack_to_organizations().

    Before this existed, assigning a Policy pack only set
    CompanyComplianceDetails.active_pack_id and started blocking future
    edits that conflicted with a locked field (_check_field_lock in
    update_policy) — an org's ALREADY-existing policy values were never
    actually updated to match, so Org Admin kept seeing its own old
    values indefinitely unless it happened to try (and get rejected on)
    an edit. This makes assignment itself immediately push locked values
    through, same as tax packs already do for rates.

    Overridable fields are left untouched — an org's own customization on
    a field Super Admin marked overridable is not overwritten, since
    that's the entire point of marking it overridable. A no-op if the org
    has no policy yet (its first policy gets seeded compliant already via
    _seed_default_policy) or the assigned pack has no policy_defaults.
    """
    locks = _resolve_policy_lock(db, organization_id)
    if not locks:
        return {"synced": False, "reason": "assigned pack has no policy defaults"}

    policy = (
        _policy_query(db)
        .filter(PayrollPolicy.organization_id == organization_id, PayrollPolicy.is_default == True)  # noqa: E712
        .first()
    )
    if not policy:
        return {"synced": False, "reason": "organization has no policy yet"}

    _force_apply_locked_policy_defaults(policy, locks)
    _force_apply_locked_allowance_components(db, policy, locks)

    db.commit()
    return {"synced": True}


DEFAULT_POLICY_NAME = "Default Policy"


def _org_policy_name(db: Session, organization_id: int) -> str:
    """"<Organization name> policy" — each organization's own policy is named after it.
    Falls back to the generic name when the organization has no usable name."""
    try:
        from app.modules.organizations.models import Organization
        org_name = (
            db.query(Organization.organization_name).filter(Organization.id == organization_id).scalar() or ""
        ).strip()
    except Exception:
        org_name = ""
    return f"{org_name} policy"[:200] if org_name else DEFAULT_POLICY_NAME


def _seed_default_policy(db: Session, organization_id: int) -> PayrollPolicy:
    policy = PayrollPolicy(
        organization_id=organization_id,
        name=_org_policy_name(db, organization_id),
        description="Auto-created default policy — matches pre-policy production behavior.",
        status="active",
        is_default=True,
        calculation_mode=CalculationMode.STANDARD.value,
        effective_date=date.today(),
    )
    db.add(policy)
    db.flush()  # get policy.id without committing yet

    # An org already governed by a compliance pack (assigned before this,
    # its very first, policy row is created) starts compliant immediately —
    # not just enforced on its first edit.
    locks = _resolve_policy_lock(db, organization_id)
    _apply_policy_defaults(policy, locks)

    for category, defaults in DEFAULT_CATEGORY_DEFAULTS.items():
        db.add(PolicyEmployeeCategory(policy_id=policy.id, category=category, **defaults))

    for rule_type in LeaveRuleType:
        db.add(PolicyLeaveRule(policy_id=policy.id, rule_type=rule_type.value, config={}))

    db.add(PolicyOvertimeRule(policy_id=policy.id, enabled=False, minimum_overtime_minutes=30, approval_required=True))

    for category, provider_key, enabled in DEFAULT_INTEGRATIONS:
        db.add(PolicyIntegration(policy_id=policy.id, category=category, provider_key=provider_key, enabled=enabled))

    _seed_allowance_components_from_defaults(db, policy, locks)

    db.commit()
    db.refresh(policy)
    return policy


def get_active_policy(db: Session, organization_id: int) -> PayrollPolicy:
    """Get-or-create, matching the existing get_company_details() convention.

    Called by generate_payslips_for_run() before every run (Step 3) — if this
    is the first time an org touches policy, it transparently gets a default
    policy that reproduces today's exact behavior. Also reached from
    regenerate_employee_payslip via _resolve_calculation_mode.

    Phase 8AU: the SELECT-then-INSERT above is a defense-in-depth
    convenience only, not the actual guarantee against a genuine two-
    connection race for the SAME organization's first-ever policy access
    (e.g. two concurrent payroll operations both finding "no default
    policy yet"). The real guarantee is PayrollPolicy's own
    uq_one_default_per_org unique constraint (models.py) — found for real
    via a true DB-level concurrency test of regenerate_employee_payslip
    (tests/test_germany_8au_regenerate_concurrency.py), where the SECOND
    transaction to commit its own freshly-seeded policy hit an unhandled
    IntegrityError. Same retry-by-refetch shape as
    app/modules/payroll/service.py's
    _attach_one_germany_overtime_premium_component allowance-item
    get-or-create: whichever transaction loses the INSERT race simply
    refetches and returns the WINNER's row — there is exactly one correct
    default policy per organization regardless of which caller created it,
    so the loser failing outright would be a spurious, unrelated error for
    a caller that did nothing wrong. This is a genuinely shared (not
    Germany-specific) code path — every country's first payroll run/
    regeneration for a brand-new organization goes through it — fixed here
    rather than only in a Germany-specific call site.
    """
    policy = (
        _policy_query(db)
        .filter(PayrollPolicy.organization_id == organization_id, PayrollPolicy.is_default == True)  # noqa: E712
        .first()
    )
    if not policy:
        try:
            policy = _seed_default_policy(db, organization_id)
        except IntegrityError:
            db.rollback()
            policy = (
                _policy_query(db)
                .filter(PayrollPolicy.organization_id == organization_id, PayrollPolicy.is_default == True)  # noqa: E712
                .first()
            )
            if not policy:
                # Lost the race to something OTHER than a same-shape default
                # policy insert (unexpected) — re-raise rather than silently
                # returning None, since every caller assumes a real policy.
                raise
    # In-memory only (not a mapped column) — lets PayrollPolicyResponse
    # surface which fields the org's compliance pack has locked, without
    # a second round trip from the frontend.
    policy.policy_locks = _resolve_policy_lock(db, organization_id)
    _attach_standard_day(db, policy, organization_id)
    return policy


# Attendance sources that actually gate manual / sheet-based writes. Zoiko Time and Biometric are not live yet and never enable anything.
ATTENDANCE_SOURCE_KEYS = {"manual": "manual_attendance", "csv_import": "csv_import"}
ATTENDANCE_SOURCE_DISABLED_MESSAGE = {
    "manual": "Manual attendance is disabled in Payroll Policy → Integrations.",
    "csv_import": "CSV import of attendance is disabled in Payroll Policy → Integrations.",
}


EMAIL_CHANNEL_OFF_MESSAGE = "Email is turned off in Payroll Policy \u2192 Integrations \u2192 Notifications. Turn it on to send payroll emails."


def email_channel_enabled(db: Session, organization_id: int) -> bool:
    """Is the Policy -> Integrations -> Notifications -> Email switch ON? It is
    the main switch for payroll emails to employees (payslip, run approved,
    payslip link, request and cancellation emails). No policy row, or no Email
    row, gets the shipped default (ON). Login, password, invitation and billing
    emails are not payroll emails and ignore it."""
    if not organization_id:
        return True
    row = (
        db.query(PolicyIntegration.enabled)
        .join(PayrollPolicy, PayrollPolicy.id == PolicyIntegration.policy_id)
        .filter(PayrollPolicy.organization_id == organization_id, PayrollPolicy.is_default == True,  # noqa: E712
                PolicyIntegration.category == "notifications", PolicyIntegration.provider_key == "email")
        .first()
    )
    return True if row is None else bool(row[0])


def require_email_channel(db: Session, organization_id: int) -> None:
    """409 with a clear reason when an admin asks for a payroll email while
    the Email switch is off."""
    if not email_channel_enabled(db, organization_id):
        from fastapi import HTTPException, status as http_status

        raise HTTPException(http_status.HTTP_409_CONFLICT, detail=EMAIL_CHANNEL_OFF_MESSAGE)


def attendance_source_enabled(db: Session, organization_id: int, source: str) -> bool:
    """Is the Policy → Integrations → Attendance switch for `source` ("manual" | "csv_import") ON? An organization with no policy row, or a policy
    without that integration row, gets the shipped default (ON) - nothing changes for organizations that never touched the switch."""
    key = ATTENDANCE_SOURCE_KEYS.get(source)
    if key is None:
        return True
    row = (
        db.query(PolicyIntegration.enabled)
        .join(PayrollPolicy, PayrollPolicy.id == PolicyIntegration.policy_id)
        .filter(PayrollPolicy.organization_id == organization_id, PayrollPolicy.is_default == True,  # noqa: E712
                PolicyIntegration.category == "attendance", PolicyIntegration.provider_key == key)
        .first()
    )
    if row is not None:
        return bool(row[0])
    return next((enabled for cat, k, enabled in DEFAULT_INTEGRATIONS if cat == "attendance" and k == key), True)


def allow_payroll_before_period_end(db: Session, organization_id: int) -> bool:
    """Policy switch "Allow payroll before the period ends" (default OFF; an organization with no policy row is OFF)."""
    row = (
        db.query(PayrollPolicy.allow_payroll_before_period_end)
        .filter(PayrollPolicy.organization_id == organization_id, PayrollPolicy.is_default == True)  # noqa: E712
        .first()
    )
    return bool(row[0]) if row else False


def _attach_standard_day(db: Session, policy: PayrollPolicy, organization_id: int) -> None:
    """In-memory (not mapped) effective standard day for the response and for callers."""
    from app.modules.payroll.standard_hours import resolve_standard_day, country_pack_rate_map
    from app.modules.payroll import service as payroll_service
    country = payroll_service._resolve_org_country(db, organization_id)
    info = resolve_standard_day(policy.standard_day_minutes, country, country_pack_rate_map(db, country))
    policy.standard_day_effective_minutes = info["minutes"]
    policy.standard_day_source = info["source"]
    policy.standard_day_pack_default_minutes = info["packDefaultMinutes"]
    policy.standard_day_pack_key = info["packKey"]
    from app.modules.payroll.standard_hours import standard_grace_minutes, standard_minimum_minutes
    policy.standard_minimum_effective_minutes = standard_minimum_minutes(policy, info["minutes"])
    policy.standard_grace_effective_minutes = standard_grace_minutes(policy)
    from app.modules.payroll.pay_period_rules import organization_timezone
    policy.organization_timezone = organization_timezone(db, organization_id).key
    name = (policy.name or "").strip()
    policy.display_name = _org_policy_name(db, organization_id) if name in ("", DEFAULT_POLICY_NAME) else name
    policy.overtime_rate_currencies = overtime_rate_currencies(db, organization_id, country)


def overtime_rate_currencies(db: Session, organization_id: int, org_country: Optional[str]) -> list:
    """In-memory, for Policy > Leave & Overtime: where the organisation's overtime rate per hour applies.
    [{currency, countries, lawCountries}] - one row per payroll currency of the org's countries (its default country and every ACTIVE
    entitled one) whose overtime runs on the policy path; `lawCountries` are those whose country pack sets a legal overtime multiplier
    (ZA BCEA, AE Labour Law), which wins over the rate. Countries whose engine owns overtime (overtime.COUNTRY_MANAGED) are left out.
    The currency is the one payroll pays that country in (org override for its own country), so the rate is never converted. Read-only."""
    from datetime import date
    from app.modules.billing.jurisdiction_entitlement import ACTIVE
    from app.modules.billing.models import OrganizationJurisdiction
    from app.modules.payroll import overtime as O
    from app.modules.payroll.overtime_service import _pack_rate_map, _payroll_currency

    rows = db.query(OrganizationJurisdiction.country_code).filter(
        OrganizationJurisdiction.organization_id == organization_id, OrganizationJurisdiction.status == ACTIVE).all()
    codes = []
    for raw in [org_country, *(r[0] for r in rows)]:
        c = (raw or "").strip().upper()
        c = "UK" if c == "GB" else c
        if c and c not in codes and c not in O.COUNTRY_MANAGED:
            codes.append(c)
    by_currency: dict = {}
    for c in codes:
        cur = _payroll_currency(db, organization_id, c)
        if not cur:
            continue
        entry = by_currency.setdefault(cur, {"currency": cur, "countries": [], "lawCountries": []})
        values, _extras = O.normalize_pack(c, _pack_rate_map(db, c, date.today()))
        entry["lawCountries" if O._hours_key(values, "ot_tier1_multiplier") is not None else "countries"].append(c)
    return list(by_currency.values())


def get_policy_by_id(db: Session, policy_id: int, organization_id: int) -> PayrollPolicy:
    policy = (
        _policy_query(db)
        .filter(PayrollPolicy.id == policy_id, PayrollPolicy.organization_id == organization_id)
        .first()
    )
    if not policy:
        raise NotFoundException("PayrollPolicy", policy_id)
    return policy


# May be cleared back to "not set" (None / {}); the switches may not.
_OVERTIME_RATE_FIELDS = ("overtime_hourly_rates",)


_CATEGORY_LIMITS = {
    "working_days": ("working days per week", 7), "expected_hours": ("expected hours per day", 24), "minimum_hours": ("half-day hours per day", 24),
    "grace_time_minutes": ("grace time in minutes", 1440), "expected_weekly_hours": ("expected hours per week", 168),
}


def _validate_category_hours(category: str, data: dict, existing) -> None:
    """Days 0-7, nothing negative, minimum <= expected. Checked only for a category whose own numbers change, so a value saved before these
    limits existed never blocks an unrelated save."""
    numbers = {f: data.get(f, getattr(existing, f, None)) for f in _CATEGORY_LIMITS}
    if existing is not None and all(numbers[f] == getattr(existing, f) for f in _CATEGORY_LIMITS):
        return
    label = category.replace("_", " ").capitalize()
    for field, (name, top) in _CATEGORY_LIMITS.items():
        if numbers[field] is not None and not 0 <= numbers[field] <= top:
            raise BadRequestException(f"{label}: {name} must be from 0 to {top}.")
    if (numbers["minimum_hours"] or 0) > (numbers["expected_hours"] or 0):
        raise BadRequestException(f"{label}: half-day hours cannot be more than expected hours.")


def update_policy(db: Session, policy_id: int, data: PayrollPolicyUpdate, organization_id: int) -> PayrollPolicy:
    policy = get_policy_by_id(db, policy_id, organization_id)

    old_scalars = _policy_curated_scalars(policy)
    old_overtime = _policy_overtime_snapshot(policy)
    old_allowances = _policy_allowances_snapshot(policy)

    updates = data.model_dump(exclude_unset=True, by_alias=False)
    category_updates = updates.pop("employee_categories", None)
    if category_updates:
        category_updates = [c for c in category_updates if c.get("category") not in RETIRED_CATEGORIES]
    overtime_update = updates.pop("overtime_rule", None)
    allowance_updates = updates.pop("allowance_components", None)

    # Read-only validation pass — reject any field the org's assigned
    # compliance pack has explicitly locked (allowOverride=false) if the
    # client is trying to set it to something other than the locked value.
    # A no-op (locks == {}) for any org with no pack assigned, so this
    # changes nothing for every policy that predates jurisdiction packs.
    locks = _resolve_policy_lock(db, organization_id)
    if locks:
        for field, value in updates.items():
            _check_field_lock(locks, (field,), value)
        for comp_data in (allowance_updates or []):
            _check_allowance_component_lock(locks, comp_data.get("key"), comp_data)

    by_category = {c.category: c for c in policy.employee_categories}
    for cat_data in (category_updates or []):
        _validate_category_hours(cat_data["category"], cat_data, by_category.get(cat_data["category"]))

    for field, value in updates.items():
        if hasattr(policy, field):
            setattr(policy, field, value)
    if {"standard_minimum_minutes", "standard_day_minutes"} & set(updates) and policy.standard_minimum_minutes is not None:
        from app.modules.payroll.standard_hours import resolve_standard_day, country_pack_rate_map
        from app.modules.payroll import service as payroll_service
        country = payroll_service._resolve_org_country(db, organization_id)
        std = resolve_standard_day(policy.standard_day_minutes, country, country_pack_rate_map(db, country))["minutes"]
        if policy.standard_minimum_minutes > std:
            db.rollback()
            raise BadRequestException("Standard working day: half-day hours cannot be more than the daily hours.")

    if category_updates:
        for cat_data in category_updates:
            cat_key = cat_data["category"]
            existing = by_category.get(cat_key)
            if existing:
                for field, value in cat_data.items():
                    if hasattr(existing, field):
                        setattr(existing, field, value)
            else:
                db.add(PolicyEmployeeCategory(policy_id=policy.id, **cat_data))

    if overtime_update:
        ot = policy.overtime_rule
        if ot:
            for field, value in overtime_update.items():
                # The explicit-rate fields may be cleared back to "not set" (None); the switches may not.
                if (value is not None or field in _OVERTIME_RATE_FIELDS) and hasattr(ot, field):
                    setattr(ot, field, value)
        else:
            db.add(PolicyOvertimeRule(policy_id=policy.id, **{k: v for k, v in overtime_update.items() if v is not None}))

    if allowance_updates is not None:
        by_key = {c.key: c for c in policy.allowance_components}
        submitted_keys = {c["key"] for c in allowance_updates}
        # Delete components no longer present in the submitted list — guarded
        # against removing a locked one, since the client shouldn't have been
        # able to drop it from its payload in the first place.
        for key, existing in list(by_key.items()):
            if key in submitted_keys:
                continue
            node = (locks.get("allowance_components") or {}).get(key)
            if isinstance(node, dict) and not node.get("allowOverride", True):
                raise BadRequestException(
                    f"Allowance component '{key}' is locked by your organization's compliance policy and cannot be removed."
                )
            db.delete(existing)
        for comp_data in allowance_updates:
            comp_key = comp_data["key"]
            existing = by_key.get(comp_key)
            if existing:
                for field, value in comp_data.items():
                    if field != "key" and hasattr(existing, field):
                        setattr(existing, field, value)
            else:
                db.add(PolicyAllowanceComponent(policy_id=policy.id, **comp_data))

    # First explicit admin save unlocks the mandatory Payroll onboarding gate
    # (see useFilteredNavigation.js / payroll/index.jsx) — immutable once set,
    # so later edits don't need to touch it again.
    if policy.configured_at is None:
        policy.configured_at = datetime.now(timezone.utc)
        # Lazy per-organization naming: an existing organization's policy still carrying the generic seeded name
        # becomes "<Organization name> policy" on its first admin save (no calculation changes; an explicit name
        # in the request wins, and a custom name is never overwritten).
        if "name" not in updates and (policy.name or "").strip() == DEFAULT_POLICY_NAME:
            policy.name = _org_policy_name(db, organization_id)
            if "name" in old_scalars:
                old_scalars["name"] = policy.name  # a system rename is not an admin change: no "policy changed" email

    db.commit()
    db.info.pop("_overtime_ctx", None)      # overtime policy facts cached on this session are stale now
    db.info.pop("_short_day_policy", None)  # and the category minimums the short days review reads
    db.info.pop("_standard_day_by_country", None)
    db.refresh(policy)
    log_activity(db, organization_id, f"Payroll policy '{policy.name}' updated.", ActivityStatus.SUCCESS)
    policy.policy_locks = locks
    _attach_standard_day(db, policy, organization_id)
    _notify_policy_changed(db, policy, old_scalars, old_overtime, old_allowances, organization_id)
    return policy


def set_integration_enabled(
    db: Session, policy_id: int, category: str, provider_key: str,
    enabled: bool, organization_id: int,
) -> PolicyIntegration:
    policy = get_policy_by_id(db, policy_id, organization_id)  # enforces org scoping

    row = (
        db.query(PolicyIntegration)
        .filter(
            PolicyIntegration.policy_id == policy.id,
            PolicyIntegration.category == category,
            PolicyIntegration.provider_key == provider_key,
        )
        .first()
    )
    if not row:
        raise NotFoundException("PolicyIntegration", f"{category}/{provider_key}")

    old_enabled = bool(row.enabled)
    row.enabled = enabled
    db.commit()
    db.refresh(row)
    action = "enabled" if enabled else "disabled"
    log_activity(
        db, organization_id,
        f"Integration '{provider_key}' ({category}) {action} on policy '{policy.name}'.",
        ActivityStatus.SUCCESS,
    )
    if old_enabled != bool(row.enabled):
        _notify_integration_status_changed(db, policy, category, provider_key, bool(row.enabled), organization_id)
    return row


# ── Curated-change snapshots & best-effort notifications ────────────────────

_POLICY_CURATED_FIELDS = (
    "name", "description", "status", "effective_date", "calculation_mode",
    "basic_pct", "hra_pct", "bank_export_format", "attendance_required",
    "ctc_includes_employer_contributions", "pf_on_full_basic", "standard_day_minutes", "short_day_choice_required",
    "standard_minimum_minutes", "standard_grace_minutes",
)


def _policy_curated_scalars(policy: PayrollPolicy) -> dict:
    return {f: getattr(policy, f) for f in _POLICY_CURATED_FIELDS if hasattr(policy, f)}


def _policy_overtime_snapshot(policy: PayrollPolicy) -> dict:
    ot = policy.overtime_rule
    if not ot:
        return {}
    return {
        "enabled": bool(ot.enabled),
        "minimum_overtime_minutes": ot.minimum_overtime_minutes,
        "approval_required": bool(ot.approval_required),
        "overtime_hourly_rates": _rates_text(ot.overtime_hourly_rates),
        "overtime_income_tax": "Income tax only" if getattr(ot, "overtime_income_tax", True) is not False else "Not taxed",
        "threshold_source": _THRESHOLD_TEXT.get(getattr(ot, "threshold_source", None) or "standard_day"),
        "weekly_overtime_enabled": bool(getattr(ot, "weekly_overtime_enabled", False)),
        "holiday_work_pay": _HOLIDAY_WORK_TEXT.get(getattr(ot, "holiday_work_pay", None) or "normal"),
    }


_THRESHOLD_TEXT = {"standard_day": "Standard working day", "category_hours": "Employee categories"}
_HOLIDAY_WORK_TEXT = {"normal": "Normal working day", "overtime": "Overtime"}


def _rates_text(rates) -> str | None:
    """{"INR": "250.00", "GBP": "12.50"} -> "GBP 12.50 / h, INR 250.00 / h" for the change notice (None when no rate)."""
    return ", ".join(f"{c} {a} / h" for c, a in sorted((rates or {}).items())) or None


def _policy_allowances_snapshot(policy: PayrollPolicy) -> dict:
    return {
        c.key: {"label": c.label, "pct": c.pct, "flat_amount": c.flat_amount}
        for c in (policy.allowance_components or [])
    }


def _policy_value_text(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _policy_curated_changes(policy: PayrollPolicy, old_scalars: dict, old_overtime: dict, old_allowances: dict) -> list:
    changes = []
    for field in _POLICY_CURATED_FIELDS:
        if field not in old_scalars:
            continue
        old_val = old_scalars[field]
        new_val = getattr(policy, field, None)
        if _policy_value_text(old_val) != _policy_value_text(new_val):
            changes.append((field.replace("_", " ").title(), _policy_value_text(old_val), _policy_value_text(new_val)))
    for field, old_val in old_overtime.items():
        new_val = getattr(policy.overtime_rule, field, None)
        if field == "overtime_hourly_rates":
            new_val = _rates_text(new_val)
        elif field == "overtime_income_tax":
            new_val = "Income tax only" if new_val is not False else "Not taxed"
        elif field == "threshold_source":
            new_val = _THRESHOLD_TEXT.get(new_val or "standard_day")
        elif field == "holiday_work_pay":
            new_val = _HOLIDAY_WORK_TEXT.get(new_val or "normal")
        if _policy_value_text(old_val) != _policy_value_text(new_val):
            changes.append((f"Overtime · {field.replace('_', ' ').title()}", _policy_value_text(old_val), _policy_value_text(new_val)))
    for key, old_comp in old_allowances.items():
        comp = next((c for c in (policy.allowance_components or []) if c.key == key), None)
        if comp is None:
            changes.append(("Allowance", key, "—"))
            continue
        for field, old_comp_val in old_comp.items():
            new_comp_val = getattr(comp, field, None)
            if _policy_value_text(old_comp_val) != _policy_value_text(new_comp_val):
                changes.append((f"Allowance · {key} · {field.replace('_', ' ').title()}",
                                f"{old_comp.get('label', key)}: {_policy_value_text(old_comp_val)}",
                                f"{comp.label}: {_policy_value_text(new_comp_val)}"))
    for comp in (policy.allowance_components or []):
        if comp.key not in old_allowances:
            changes.append(("Allowance", "—", f"{comp.label} ({comp.key})"))
    return changes


def _notify_policy_changed(db: Session, policy, old_scalars, old_overtime, old_allowances, organization_id: int) -> None:
    import logging
    logger = logging.getLogger("zoiko")
    try:
        changes = _policy_curated_changes(policy, old_scalars, old_overtime, old_allowances)
        if not changes:
            return
        from app.services.email_service import _get_org_contact_email, send_payroll_policy_changed_email
        org_email = _get_org_contact_email(db, organization_id)
        if not org_email:
            return
        from app.modules.communications.service import queue_email, repeatable_idempotency_key
        queue_email(
            "payroll", "payroll.policy_changed", None, org_email,
            repeatable_idempotency_key(
                organization_id, "payroll.policy_changed", org_email, None, f"policy:{policy.id}", changes,
            ),
            send_payroll_policy_changed_email, org_email, policy.name or "", list(changes),
            send_kwargs={"organization_id": organization_id},
            organization_id=organization_id, db=db,
        )
    except Exception as exc:
        logger.warning(f"[payroll-mail] policy-changed email failed for org {organization_id}: {exc}")


def _notify_integration_status_changed(db: Session, policy, category, provider_key, enabled, organization_id: int) -> None:
    import logging
    logger = logging.getLogger("zoiko")
    try:
        from app.services.email_service import _get_org_contact_email, send_integration_status_changed_email
        org_email = _get_org_contact_email(db, organization_id)
        if not org_email:
            return
        from app.modules.communications.service import queue_email, repeatable_idempotency_key
        # Repeatable toggle: keyed on the integration + new state.
        queue_email(
            "payroll", "payroll.integration_status_changed", None, org_email,
            repeatable_idempotency_key(
                organization_id, "payroll.integration_status_changed", org_email, None,
                f"policy:{policy.id}:integration:{category}:{provider_key}", {"enabled": bool(enabled)},
            ),
            send_integration_status_changed_email, org_email, policy.name or "", provider_key, category, enabled,
            send_kwargs={"organization_id": organization_id},
            organization_id=organization_id, db=db,
        )
    except Exception as exc:
        logger.warning(f"[payroll-mail] integration-status email failed for org {organization_id}: {exc}")