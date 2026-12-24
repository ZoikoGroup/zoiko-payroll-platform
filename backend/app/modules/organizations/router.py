"""
modules/organizations/router.py
-------------------------------
Organization endpoints.

  - Super Admin: list all orgs, create orgs, suspend/reactivate.
  - Org-scoped admins (org_admin / payroll_admin): read/update their own
    organization profile.

Registration of a brand-new org happens through /auth/register (public),
which creates the Organization + first org_admin in one transaction.
"""

import base64
import logging
import os
import uuid

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.authz.scopes import organization_scoped
from app.core.search import search_filter
from app.core.exceptions import BadRequestException, NotFoundException, ForbiddenException, ZoikoException
from app.modules.auth.schemas import SuccessResponse
from app.modules.billing.entitlements import require_writeable_workspace, require_entitlement, require_scope_limit, require_not_dunning_restricted
from app.modules.billing.feature_keys import MAX_ENTITIES, MULTI_ENTITY, MULTI_CURRENCY
from app.modules.billing.models import DunningStage
from app.core.dependencies import (
    get_current_super_admin,
    get_current_org_admin,
    get_current_payroll_operator,
    get_current_user,
    get_super_admin_organization_id,
)
from app.modules.organizations.schemas import (
    OrganizationBase,
    OrganizationUpdate,
    OrganizationResponse,
    OrganizationListResponse,
    OrganizationDashboardStats,
    OrganizationDetail,
    DepartmentHeadcount,
    RecentEmployee,
    LegalEntityCreate,
    LegalEntityResponse,
    OrganizationBillingClassificationUpdate,
)

logger = logging.getLogger("zoiko_payroll.organizations")

router = APIRouter(prefix="/organizations", tags=["Organizations"])

# Public, unauthenticated endpoint that exposes the jurisdiction tax-field
# schema used by the Register Page / Compliance tab. The frontend keeps its own
# mirror (utils/jurisdictionTax.js) so dynamic fields render instantly, but
# this is the canonical reference for "reuse the existing schema definition"
# deduplication — clients should never invent their own tax-field shapes.
jurisdiction_router = APIRouter(prefix="/jurisdictions", tags=["Jurisdictions"])


@jurisdiction_router.get("/tax-schemas")
def list_jurisdiction_tax_schemas():
    from app.core.jurisdiction import (
        ALL_CODE_TO_COUNTRY_NAME,
        JURISDICTION_TAX_SCHEMAS,
    )

    # ALL_ (not CODE_TO_COUNTRY_NAME): Canada has a tax schema (BN / RP / RQ / NEQ)
    # but its name lives only in the extended map.
    return {
        "countries": [
            {"code": code, "name": ALL_CODE_TO_COUNTRY_NAME[code]}
            for code in JURISDICTION_TAX_SCHEMAS
        ],
        "schemas": JURISDICTION_TAX_SCHEMAS,
    }

# Upload storage goes through the object-storage abstraction (Cloud Storage
# in production, local disk under UPLOAD_BASE_DIR in dev) — only the
# reference is stored on the Organization row; bytes never touch the DB.
_LOGO_SUBDIR = "organization_logos"
_LOGO_ALLOWED_MIME = {"image/jpeg", "image/jpg", "image/png", "image/svg+xml"}
_LOGO_ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".svg"}
_LOGO_MIME_BY_EXT = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_LOGO_MAX_BYTES = 2 * 1024 * 1024  # 2 MB


def _read_logo_data_uri(logo_ref: str | None) -> str | None:
    """Reused by every response that includes an org's logo, so the frontend
    can just drop it straight into an <img src> — no separate authenticated
    image route needed. Safe for SVGs too: browsers never execute script
    content inside an SVG loaded via <img src>, only inline/object-embedded SVGs."""
    if not logo_ref:
        return None
    from app.core import object_storage

    try:
        data = object_storage.read_bytes(logo_ref)
    except Exception as exc:
        # Missing/removed upload → render without logo rather than 500-ing
        # the whole org page. GCS NotFound has no FileNotFoundError twin.
        logger.warning("Could not load org logo %s: %s", logo_ref, exc)
        return None
    ext = os.path.splitext(logo_ref)[1].lower()
    mime = _LOGO_MIME_BY_EXT.get(ext, "image/jpeg")
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{encoded}"


_PHONE_CHARS = set("0123456789 +-().")
_PROFILE_TEXT_FIELDS = ("organization_name", "industry", "company_type", "address", "city", "phone")


def _same_text(a, b) -> bool:
    return (a or "").strip().lower() == (b or "").strip().lower()


def _refuse_protected_changes(org, fields: dict, *, by_super_admin: bool) -> None:
    """Jurisdiction fields an ordinary profile edit must never change (statutory packs, tax, contributions, compliance
    records and reports are all built for them). Resending the value the organization already has is accepted and not
    written (older screens post the whole record); anything else is refused before any field is saved.

      * country:  fixed once set. An empty country is filled only by a Super Admin (once, through the jurisdiction check).
      * currency: follows the country; a different currency is refused for everyone.
      * state:    used by payroll (the German church-tax default, state-scoped packs); only a Super Admin may change it.
    """
    if "country" in fields:
        new, have = (fields["country"] or "").strip(), (org.country or "").strip()
        if not new or _same_text(new, have):
            fields.pop("country")
        elif have:
            raise BadRequestException(
                "The organization's country is permanently fixed. It was set at registration. Contact support if it "
                "was registered wrongly.")
        elif not by_super_admin:
            raise BadRequestException("The organization's country isn't set. Ask support to set it.")
        else:
            fields["country"] = new
    if "currency" in fields:
        new = (fields["currency"] or "").strip().upper()
        current = (org.currency or "").strip().upper()
        country = fields.get("country") or org.country
        if not current and (country or "").strip():
            from app.core.jurisdiction import get_jurisdiction_code
            from app.modules.payroll.service import get_currency_for_jurisdiction

            current = (get_currency_for_jurisdiction(get_jurisdiction_code(country)) or "").upper()
        if new and current and new != current:
            raise BadRequestException(
                "The organization's currency cannot be changed. It follows the organization's country.")
        if not new or current:       # empty, or the currency it already has: nothing to write
            fields.pop("currency")
    if "state" in fields:
        new, have = (fields["state"] or "").strip(), (org.state or "").strip()
        if _same_text(new, have):
            fields.pop("state")
        elif not by_super_admin:
            raise BadRequestException(
                "The organization's state is used by payroll (for example the German church-tax default). Ask "
                "support to change it.")
        else:
            fields["state"] = new or None


def _clean_profile_fields(fields: dict) -> None:
    """Ordinary profile fields: trimmed; an empty name is refused; an empty value clears any other field; the phone may
    hold digits, spaces and + - ( ) only. Fields that were not sent are never touched."""
    for key in _PROFILE_TEXT_FIELDS:
        if key in fields and fields[key] is not None:
            fields[key] = str(fields[key]).strip()
    if "organization_name" in fields and not fields["organization_name"]:
        raise BadRequestException("Organization name is required.")
    for key in ("industry", "company_type", "address", "city", "phone"):
        if key in fields and fields[key] == "":
            fields[key] = None
    phone = fields.get("phone")
    if phone and (len(phone) > 40 or not set(phone) <= _PHONE_CHARS):
        raise BadRequestException("Phone number can contain digits, spaces and + - ( ) . only (at most 40 characters).")


# ── Org-scoped (own organization only) ──────────────────────────────────────

@router.get("/me", response_model=OrganizationResponse)
def get_my_organization(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id
    org_id = get_organization_id(current_user)
    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")
    return org


    dependencies=[Depends(require_writeable_workspace())],
def _prepare_tax_identifier_edit(org, fields: dict):
    """Turns a `tax_identifiers` change in `fields` into the validated full set
    (blank = clear; the main ID cannot be cleared) and keeps tax_no on the main ID.
    Returns (changed, removed) for the Company Compliance copy, or None."""
    if "tax_identifiers" not in fields:
        return None
    from app.core.jurisdiction import primary_tax_value
    from app.modules.payroll.service import validate_organization_tax_identifier_edit

    country = fields.get("country") or org.country
    new_ids, changed, removed = validate_organization_tax_identifier_edit(
        country, org.tax_identifiers, fields.pop("tax_identifiers"))
    if not changed and not removed:
        return None
    fields["tax_identifiers"] = new_ids
    if "tax_no" not in fields:
        fields["tax_no"] = primary_tax_value(country, new_ids) or org.tax_no
    return changed, removed


@router.put("/me", response_model=OrganizationResponse)
def update_my_organization(
    data: OrganizationUpdate,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id
    org_id = get_organization_id(current_user)
    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    fields = data.model_dump(exclude_unset=True)
    # An explicit currency override beyond the org's jurisdiction-derived
    # default is a MULTI_CURRENCY-gated capability (Core: off, Professional:
    # on) — only checked when currency is actually being set to a real value,
    # not when it's absent from the request or being cleared back to None.
    if fields.get("currency"):
        require_entitlement(MULTI_CURRENCY)(current_user=current_user, db=db)

    # Country, currency and state are jurisdiction settings, not profile details: never changed from here.
    _refuse_protected_changes(org, fields, by_super_admin=False)
    _clean_profile_fields(fields)

    if "country" in fields:
        from app.modules.payroll.engine.tax_resolver import get_jurisdiction_change_block_reason

        block_reason = get_jurisdiction_change_block_reason(db, org.country, fields["country"], org.id)
        if block_reason:
            raise BadRequestException(block_reason)
    # Registration IDs (TAN, PAN, GSTIN, ...): checked against the country's formats
    # like sign-up, the main tax number kept in step, then copied into the Company
    # Compliance record the reports read (only the IDs that changed).
    tax_edit = _prepare_tax_identifier_edit(org, fields)
    for field, value in fields.items():
        setattr(org, field, value)
    db.commit()
    db.refresh(org)
    if tax_edit:
        from app.modules.payroll.service import sync_organization_tax_identifiers_to_company

        sync_organization_tax_identifiers_to_company(db, org.id, *tax_edit)
        db.refresh(org)
    return org


@router.get("/me/legal-entities", response_model=list[LegalEntityResponse])
def list_my_legal_entities(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id
    from app.modules.organizations.models import LegalEntity

    org_id = get_organization_id(current_user)
    return (
        db.query(LegalEntity)
        .filter(LegalEntity.organization_id == org_id, LegalEntity.is_active == True)  # noqa: E712
        .order_by(LegalEntity.created_at.asc())
        .all()
    )


@router.post(
    "/me/legal-entities", response_model=LegalEntityResponse,
    dependencies=[
        Depends(require_writeable_workspace()),
        Depends(require_not_dunning_restricted(DunningStage.RESTRICT_EXPANSION.value)),
    ],
)
def create_my_legal_entity(
    data: LegalEntityCreate,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    """Register a legal entity under the caller's organization — gated by
    MAX_ENTITIES (every org's plan caps how many it may have) and, for the
    2nd entity onward, by MULTI_ENTITY (a plan may permit exactly one entity
    without ever granting multi-entity operation at all)."""
    from app.core.dependencies import get_organization_id
    from app.modules.organizations.models import LegalEntity

    org_id = get_organization_id(current_user)
    current_count = (
        db.query(LegalEntity)
        .filter(LegalEntity.organization_id == org_id, LegalEntity.is_active == True)  # noqa: E712
        .count()
    )

    if current_count >= 1:
        require_entitlement(MULTI_ENTITY)(current_user=current_user, db=db)
    require_scope_limit(MAX_ENTITIES, requested_qty=current_count + 1)(current_user=current_user, db=db)

    entity = LegalEntity(
        organization_id=org_id,
        name=data.name,
        registration_number=data.registration_number,
        country=data.country,
    )
    db.add(entity)
    db.commit()
    db.refresh(entity)
    return entity


    dependencies=[Depends(require_writeable_workspace())],
@router.post("/me/logo", response_model=OrganizationDetail)
async def upload_my_organization_logo(
    file: UploadFile = File(...),
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id
    from app.modules.organizations.models import Organization

    org_id = get_organization_id(current_user)
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    ext = os.path.splitext(file.filename or "")[1].lower()
    if file.content_type not in _LOGO_ALLOWED_MIME or ext not in _LOGO_ALLOWED_EXT:
        raise BadRequestException("Logo must be a JPG, PNG or SVG image.")

    contents = await file.read()
    if len(contents) > _LOGO_MAX_BYTES:
        raise BadRequestException("Logo must be smaller than 2 MB.")
    if ext == ".png" and not contents.startswith(_PNG_SIGNATURE):
        raise BadRequestException("That file is not a valid PNG image.")
    if ext in (".jpg", ".jpeg") and not contents.startswith(b"\xff\xd8\xff"):
        raise BadRequestException("That file is not a valid JPG image.")

    from app.core import object_storage

    new_ref = object_storage.save_upload(
        subdir=_LOGO_SUBDIR,
        filename=f"{uuid.uuid4().hex}{ext}",
        data=contents,
    )

    old_ref = org.logo_path
    org.logo_path = new_ref
    db.commit()
    db.refresh(org)

    if old_ref:
        object_storage.delete_ref(old_ref)

    return get_my_organization_detail(current_user=current_user, db=db)


@router.get("/me/dashboard-stats", response_model=OrganizationDashboardStats)
def get_my_organization_dashboard_stats(
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    """Org-scoped KPIs for the Organization Admin / HR Admin dashboard —
    computed from the payroll module's own tables (this standalone platform
    has no separate departments/designations/assets modules, so headcount by
    department/designation is derived from PayrollEmployee.department /
    .designation instead)."""
    from app.core.dependencies import get_organization_id
    from app.modules.auth.models import User, UserRole
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayrollLeaveRequest

    org_id = get_organization_id(current_user)

    employees = db.query(PayrollEmployee).filter(PayrollEmployee.organization_id == org_id).all()
    total_employees = len(employees)
    active_employees = sum(1 for e in employees if e.status == "Active")

    dept_counts = {}
    for e in employees:
        if e.department:
            dept_counts[e.department] = dept_counts.get(e.department, 0) + 1
    department_headcount = [
        DepartmentHeadcount(
            name=name, count=count,
            pct=round(count / total_employees * 100) if total_employees else 0,
        )
        for name, count in sorted(dept_counts.items(), key=lambda kv: kv[1], reverse=True)
    ]
    designations = len({e.designation for e in employees if e.designation})

    hr_admins = (
        db.query(User)
        .filter(User.organization_id == org_id, User.role == UserRole.PAYROLL_ADMIN)
        .count()
    )
    pending_leave_requests = (
        db.query(PayrollLeaveRequest)
        .filter(PayrollLeaveRequest.organization_id == org_id, PayrollLeaveRequest.status == "pending")
        .count()
    )
    pending_approvals = (
        db.query(PayrollRun)
        .filter(PayrollRun.organization_id == org_id, PayrollRun.status == "Review")
        .count()
    )
    latest_run = (
        db.query(PayrollRun)
        .filter(PayrollRun.organization_id == org_id)
        .order_by(PayrollRun.created_at.desc())
        .first()
    )
    monthly_payroll = float(latest_run.total_net) if latest_run and latest_run.total_net is not None else None

    recent_employees = [
        RecentEmployee(
            name=e.name,
            initials="".join(w[0] for w in e.name.split()[:2]).upper() or "U",
            dept=e.department,
            designation=e.designation,
            status=e.status,
            statusColor="teal" if e.status == "Active" else "amber" if e.status == "On Leave" else "off",
        )
        for e in sorted(employees, key=lambda e: e.id, reverse=True)[:5]
    ]

    return OrganizationDashboardStats(
        total_employees=total_employees,
        active_employees=active_employees,
        departments=len(dept_counts),
        designations=designations,
        hr_admins=hr_admins,
        pending_leave_requests=pending_leave_requests,
        pending_approvals=pending_approvals,
        monthly_payroll=monthly_payroll,
        assets=0,
        department_headcount=department_headcount,
        recent_employees=recent_employees,
    )


@router.get("/me/detail", response_model=OrganizationDetail)
def get_my_organization_detail(
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    """Richer org profile for the "My Organization" page — extends the plain
    /me record with computed workforce counts and the org_admin's identity,
    since this standalone platform has no subscription/billing module to
    source plan/seat data from."""
    from app.core.dependencies import get_organization_id
    from app.modules.organizations.models import Organization
    from app.modules.auth.models import User, UserRole
    from app.modules.payroll.models import PayrollEmployee

    org_id = get_organization_id(current_user)
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    admin = (
        db.query(User)
        .filter(User.organization_id == org_id, User.role == UserRole.ORG_ADMIN)
        .order_by(User.created_at.asc())
        .first()
    )
    total_employees = organization_scoped(db, PayrollEmployee, org_id).count()
    active_employees = (
        organization_scoped(db, PayrollEmployee, org_id)
        .filter(PayrollEmployee.status == "Active")
        .count()
    )
    hr_admins = (
        db.query(User)
        .filter(User.organization_id == org_id, User.role == UserRole.PAYROLL_ADMIN)
        .count()
    )

    # Derive currency: explicit override on the org row takes precedence,
    # otherwise fall back to the jurisdiction's default currency.
    org_currency = org.currency
    if not org_currency and org.country:
        from app.core.jurisdiction import get_jurisdiction_code
        from app.modules.payroll.service import get_currency_for_jurisdiction
        jurisdiction_code = get_jurisdiction_code(org.country)
        org_currency = get_currency_for_jurisdiction(jurisdiction_code) or "USD"

    return OrganizationDetail(
        id=org.id,
        name=org.organization_name,
        code=org.organization_code,
        status="active" if org.is_active else "deactivated",
        admin_name=f"{admin.first_name} {admin.last_name}".strip() if admin else None,
        admin_email=admin.email if admin else None,
        industry=org.industry,
        company_type=org.company_type,
        address=org.address,
        city=org.city,
        state=org.state,
        country=org.country,
        tax_no=org.tax_no,
        registration_number=org.registration_number,
        tax_identifiers=org.tax_identifiers,
        email=org.email,
        phone=org.phone,
        logo_data_uri=_read_logo_data_uri(org.logo_path),
        created_at=org.created_at,
        total_employees=total_employees,
        active_employees=active_employees,
        hr_admins=hr_admins,
        currency=org_currency or "USD",
    )


# ── Super Admin only ────────────────────────────────────────────────────────

@router.get("/", response_model=OrganizationListResponse)
def list_organizations(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = Query("", description="Search by name or code"),
    include_inactive: bool = Query(True),
    country_code: str = Query("", description="Only organizations whose country resolves to this jurisdiction code (e.g. FR)"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from sqlalchemy import func

    from app.core.jurisdiction import ALL_COUNTRY_NAME_TO_CODE
    from app.modules.organizations.models import Organization

    query = db.query(Organization)
    if country_code:
        # Organization.country holds a full name ("France") or, for some
        # older rows, the code itself — match both, case-insensitively.
        code = country_code.strip().upper()
        names = {name for name, c in ALL_COUNTRY_NAME_TO_CODE.items() if c == code} | {code.lower()}
        query = query.filter(func.lower(func.trim(Organization.country)).in_(names))
    if search:
        query = query.filter(search_filter(search, Organization.organization_name, Organization.organization_code))
    if not include_inactive:
        query = query.filter(Organization.is_active == True)
    total = query.count()
    orgs = (
        query.order_by(Organization.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return OrganizationListResponse(organizations=orgs, total=total)


@router.get("/{organization_id}", response_model=OrganizationResponse)
def get_organization(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")
    return org


    dependencies=[Depends(require_writeable_workspace())],
@router.put("/{organization_id}", response_model=OrganizationResponse)
def update_organization(
    organization_id: int,
    data: OrganizationUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")
    updates = data.model_dump(exclude_unset=True)
    _refuse_protected_changes(org, updates, by_super_admin=True)
    _clean_profile_fields(updates)

    _org_change_labels = {
        "organization_name": "Organization name",
        "industry": "Industry",
        "company_type": "Company type",
        "address": "Address",
        "city": "City",
        "state": "State",
        "country": "Country",
        "email": "Contact email",
        "phone": "Contact phone",
        "tax_no": "Tax number",
        "registration_number": "Registration number",
        "tax_identifiers": "Tax registration IDs",
    }
    _old_values = {k: (str(getattr(org, k)) if getattr(org, k) is not None else None) for k in updates}
    if "country" in updates:
        from app.modules.payroll.engine.tax_resolver import get_jurisdiction_change_block_reason

        block_reason = get_jurisdiction_change_block_reason(db, org.country, updates["country"], org.id)
        if block_reason:
            raise BadRequestException(block_reason)

    # Registration IDs (TAN, PAN, GSTIN, ...): checked against the country's formats
    # like sign-up, the main tax number kept in step, then copied into the Company
    # Compliance record the reports read (only the IDs that changed).
    tax_edit = _prepare_tax_identifier_edit(org, updates)
    for field, value in updates.items():
        setattr(org, field, value)
    db.commit()
    db.refresh(org)
    if tax_edit:
        from app.modules.payroll.service import sync_organization_tax_identifiers_to_company

        sync_organization_tax_identifiers_to_company(db, org.id, *tax_edit)
        db.refresh(org)

    logger.info("Super Admin %s updated organization %s", current_user.email, org.organization_code)
    for _key in ("country", "state"):
        if _key in _old_values and _old_values[_key] != getattr(org, _key):
            logger.warning("Super Admin %s changed the %s of organization %s: %r -> %r", current_user.email, _key,
                           org.organization_code, _old_values[_key], getattr(org, _key))

    # Notify the org's own contact email of any registered-detail changes
    # (old → new), best-effort only — a failed mail never changes the update.
    changes = []
    for k, old_value in _old_values.items():
        new_value = str(getattr(org, k)) if getattr(org, k) is not None else None
        if old_value != new_value:
            changes.append((_org_change_labels.get(k, k), old_value, new_value))
    if changes and org.email:
        try:
            from app.modules.communications.service import queue_email, repeatable_idempotency_key
            from app.services.email_service import send_organization_details_changed_email
            queue_email(
                "organizations", "organizations.details_changed", None, org.email,
                repeatable_idempotency_key(
                    organization_id, "organizations.details_changed", org.email, None,
                    f"org:{organization_id}", changes,
                ),
                send_organization_details_changed_email, org.email, changes,
                send_kwargs={"organization_id": organization_id},
                organization_id=organization_id, actor_user_id=current_user.id, db=db,
            )
        except Exception as exc:
            logger.warning(
                "Organization details-changed email failed for org %s: %s", organization_id, exc,
            )
    return org


    dependencies=[Depends(require_writeable_workspace())],
@router.post("/", response_model=OrganizationResponse)
def create_organization(
    data: OrganizationBase,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.code_generation import generate_organization_code
    from app.core.jurisdiction import (
        primary_tax_value,
        validate_tax_identifiers_or_raise,
    )
    from app.modules.organizations.models import Organization
    from app.modules.payroll.engine.tax_resolver import get_jurisdiction_onboarding_block_reason

    # Same gate as public self-registration (auth/service.py's
    # register_enterprise) — reused, not duplicated, so Super Admin can't
    # bypass the "no active compliance pack" rejection just by using this
    # endpoint instead. Checked before any tax-ID validation for the same
    # reason: an unsupported country should surface this message, not a
    # confusing tax-ID schema error.
    from app.modules.payroll.italy_dormancy import refusal as italy_refusal
    from app.modules.payroll.mexico_dormancy import pause_refusal as mexico_refusal
    from app.modules.payroll.brazil_dormancy import pause_refusal as brazil_refusal

    block_reason = (italy_refusal(data.country) or mexico_refusal(data.country) or brazil_refusal(data.country)
                    or get_jurisdiction_onboarding_block_reason(db, data.country))
    if block_reason:
        raise BadRequestException(block_reason)

    tax_identifiers = validate_tax_identifiers_or_raise(data.country, data.tax_identifiers) \
        if data.tax_identifiers else None

    code = generate_organization_code(data.organization_name, db)
    org = Organization(
        organization_name=data.organization_name,
        organization_code=code,
        industry=data.industry,
        company_type=data.company_type,
        address=data.address,
        city=data.city,
        state=data.state,
        country=data.country,
        email=data.email,
        phone=data.phone,
        tax_no=data.tax_no or primary_tax_value(data.country, tax_identifiers),
        tax_identifiers=tax_identifiers,
        registration_number=data.registration_number,
        is_active=True,
        created_by_user_id=current_user.id,
    )
    db.add(org)
    db.commit()
    db.refresh(org)
    # The Company Compliance record the reports and forms read (TAN, PAN, ...),
    # filled from the sign-up details now instead of on the page's first visit.
    from app.modules.payroll.service import ensure_company_compliance_record

    ensure_company_compliance_record(db, org.id)
    logger.info("Super Admin %s created organization %s (%s)", current_user.email, org.organization_name, code)

    try:
        from app.modules.communications.service import idempotency_key, queue_email
        from app.modules.organizations.notifications import (
            ORG_CREATED_EVENT,
            ORG_CREATED_TEMPLATE_ID,
            queue_super_admin_org_created_alerts,
        )
        from app.services.email_service import send_organization_created_email
        if org.email:
            # Same key as auth's self-serve register_enterprise COM-001 send, so
            # an organization is only ever welcomed once whichever path created it.
            queue_email(
                "organizations", ORG_CREATED_EVENT, ORG_CREATED_TEMPLATE_ID, org.email,
                idempotency_key(org.id, ORG_CREATED_EVENT, org.email, ORG_CREATED_TEMPLATE_ID),
                send_organization_created_email,
                send_kwargs=dict(
                    email=org.email,
                    recipient_first_name="Admin",
                    organization_name=org.organization_name,
                    reference_id=f"ORG-{org.id:04d}-INIT",
                    organization_id=org.id,
                ),
                organization_id=org.id, actor_user_id=current_user.id, db=db,
            )
        # Notify Super Admins of the new organization created (ADM-001)
        queue_super_admin_org_created_alerts(db, org, module="organizations", actor_user_id=current_user.id)
    except Exception as exc:
        logger.warning("Failed to dispatch org creation notification emails for org %s: %s", org.id, exc)

    return org


    dependencies=[Depends(require_writeable_workspace())],
@router.patch("/{organization_id}/status", response_model=OrganizationResponse)
def update_organization_status(
    organization_id: int,
    is_active: bool,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")
    org.is_active = is_active
    db.commit()
    db.refresh(org)
    logger.info(
        "Super Admin %s set organization %s is_active=%s",
        current_user.email, org.organization_code, is_active,
    )
    org_name = getattr(org, "organization_name", None) or org.organization_code or ""
    org_email = getattr(org, "email", None) or ""
    try:
        from app.modules.communications.service import queue_email, repeatable_idempotency_key
        from app.services.email_service import send_organization_suspended_email
        if org_email:
            # Repeatable (suspend → reactivate → suspend): keyed on the new
            # state within the dedup window, not on the organization alone.
            queue_email(
                "organizations", "organizations.status_changed", None, org_email,
                repeatable_idempotency_key(
                    org.id, "organizations.status_changed", org_email, None,
                    f"org:{org.id}", {"is_active": is_active},
                ),
                send_organization_suspended_email, org_email, org_name,
                send_kwargs=dict(suspended=not is_active, reason="", organization_id=org.id),
                organization_id=org.id, actor_user_id=current_user.id, db=db,
            )
    except Exception as exc:  # pragma: no cover — notification never blocks the status flip
        logger.warning("Failed to send org status email for org %s: %s", org.id, exc)
    return org


_VALID_BILLING_CLASSIFICATIONS = {"COMMERCIAL_ACTIVE", "NON_CHARGEABLE", "LEGACY", "INTERNAL", "DEMO", "QA"}


@router.patch("/{organization_id}/billing-classification", response_model=OrganizationResponse)
def update_organization_billing_classification(
    organization_id: int,
    data: OrganizationBillingClassificationUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Super Admin only — moves an org between billing_classification
    values (e.g. DEMO -> COMMERCIAL_ACTIVE). Setting COMMERCIAL_ACTIVE also
    sets charge_enabled=True; moving away from it sets charge_enabled=False,
    since those two fields should never disagree with each other outside
    the self-service checkout auto-promotion path (billing/router.py)."""
    from app.modules.organizations.models import Organization
    from app.modules.billing.models import BillingCommercialAuditEvent

    if data.billing_classification not in _VALID_BILLING_CLASSIFICATIONS:
        raise BadRequestException(
            f"'{data.billing_classification}' is not a valid billing_classification. "
            f"Must be one of: {', '.join(sorted(_VALID_BILLING_CLASSIFICATIONS))}."
        )

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    previous = org.billing_classification
    org.billing_classification = data.billing_classification
    org.charge_enabled = data.billing_classification == "COMMERCIAL_ACTIVE"
    db.add(org)
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id,
        actor_user_id=current_user.id,
        event_type="BILLING_CLASSIFICATION_CHANGED",
        payload={"from": previous, "to": data.billing_classification, "reason": data.reason},
    ))
    db.commit()
    db.refresh(org)
    logger.info(
        "Super Admin %s changed organization %s billing_classification %s -> %s (%s)",
        current_user.email, org.organization_code, previous, data.billing_classification, data.reason,
    )
    return org


    dependencies=[Depends(require_writeable_workspace())],
@router.delete("/{organization_id}", response_model=SuccessResponse)
def delete_organization(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Hard-delete an organization and ALL of its data.

    Every payroll/org-scoped table is deleted in dependency order inside one
    transaction (PostgreSQL enforces the FKs, so order matters). Global
    tables that are NOT org-scoped (platform_settings, platform_statutory_rates,
    payroll_jurisdiction_packs) are untouched. Super Admin only.
    """
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", "id")

    # ZP-PRIV F03: no tenant data is destroyed while any legal hold is active.
    from app.modules.security import governance

    governance.assert_not_on_hold(db, organization_id)

    org_name = org.organization_name
    org_code = org.organization_code
    org_email = org.email

    # Child → parent order. Org-scoped rows only. Three tables (inbound
    # attachments, policy sub-rules) carry no organization_id column — they
    # are scoped transitively via message_id / policy_id and get deleted
    # through an IN-subquery against their parent. Those subqueries MUST run
    # before their parent table is deleted, or the parent rows are gone and
    # the subquery selects nothing (orphans on FK-disabled SQLite, FK
    # violation on Postgres).
    from sqlalchemy import text
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(db.get_bind())
    existing_tables = set(inspector.get_table_names())

    _org_direct = [
        "payroll_email_settings",
        "payroll_update_form_submissions",
        "payroll_update_form_sends",
        "payroll_update_forms",
        "payroll_custom_field_definitions",
        "payroll_activity_log",
        "payroll_leave_requests",
        "payroll_leave_allocations",
        "payroll_compliance_documents",
        "payroll_tax_slabs",
        "payroll_contribution_rates",
        "payroll_company_compliance",
        "payroll_holidays",
        "payroll_enterprise_jurisdictions",
        # These three reference payslip_items/payroll_runs/payroll_employees
        # (NO ACTION) and must be deleted before those tables below, or the
        # later DELETE fails with a foreign-key violation.
        "payroll_generated_reports",
        "payroll_super_guarantee_liabilities",
        "organization_ytd_accumulators",
        "payroll_ch_absence_benefit_events",
        "payroll_ch_family_allowance_entitlements",
        "payroll_ch_elm_submissions",
        "payroll_ch_entity_profiles",
        # Payslip audit events (c7e2a9d4f1b6): before the payslips / runs.
        "payslip_audit_events",
        # Cancelled / superseded payslips (9a4f6c2d8b31): before the payslips.
        "payslip_revisions",
        # Employee payslip links (7d2b9e4c1a60): events and requests before the
        # links, all before the payslips / employees they point at.
        "payslip_access_events",
        "payslip_requests",
        "payslip_access_links",
        # Payslip email history (3c8e1a5f7b20): before the payslips it points at.
        "payslip_distributions",
        "payslip_items",
        "payroll_attendance_records",
        # Approval history (f6a9c4a63f0d): before the runs it belongs to.
        "payroll_run_status_events",
        "payroll_runs",
        "payroll_employees",
        # Payslip templates (f3a9c1d7e2b4): after payslip_items (which point at
        # a template version) and before users (created/published/assigned by).
        "payroll_payslip_template_assignments",
        "payroll_payslip_template_versions",
        "payroll_payslip_templates",
    ]
    _org_via_parent = [
        ("payroll_inbound_attachments", "message_id", "payroll_inbound_messages"),
        ("payroll_policy_integrations", "policy_id", "payroll_policies"),
        ("payroll_policy_overtime_rules", "policy_id", "payroll_policies"),
        ("payroll_policy_leave_rules", "policy_id", "payroll_policies"),
        ("payroll_policy_employee_categories", "policy_id", "payroll_policies"),
        # Not organization-scoped directly (no organization_id column) — scoped
        # transitively via employee_id, and its last_updated_payslip_id FK
        # (NO ACTION) blocks payslip_items from being deleted below unless
        # this runs first.
        ("payroll_ytd_accumulators", "employee_id", "payroll_employees"),
    ]

    # Inbound attachments reference inbound messages — must go first, before
    # the messages themselves are removed. Policy sub-rules must be removed
    # before payroll_policies. So the via-parent deletes run BEFORE any
    # parent-table row is deleted; payroll_policies is removed in the
    # second, explicit pass below.
    for table, fk_column, parent in _org_via_parent:
        if table not in existing_tables:
            continue
        db.execute(
            text(
                f'DELETE FROM "{table}" WHERE "{fk_column}" IN '
                f'(SELECT id FROM "{parent}" WHERE organization_id = :org_id)'
            ),
            {"org_id": organization_id},
        )
    for table in _org_direct:
        if table not in existing_tables:
            continue
        db.execute(
            text(f'DELETE FROM "{table}" WHERE organization_id = :org_id'),
            {"org_id": organization_id},
        )
    if "payroll_inbound_messages" in existing_tables:
        db.execute(
            text('DELETE FROM "payroll_inbound_messages" WHERE organization_id = :org_id'),
            {"org_id": organization_id},
        )
    if "payroll_policies" in existing_tables:
        db.execute(
            text('DELETE FROM "payroll_policies" WHERE organization_id = :org_id'),
            {"org_id": organization_id},
        )

    # Billing audit events have their own organization_id FK (nullable --
    # some events are platform-level) AND an actor_user_id FK to users,
    # neither with ondelete=CASCADE. Not DB-cascaded by anything below --
    # must be cleared explicitly here, before both the org delete and the
    # users delete right after this.
    if "billing_commercial_audit_events" in existing_tables:
        db.execute(
            text('DELETE FROM "billing_commercial_audit_events" WHERE organization_id = :org_id'),
            {"org_id": organization_id},
        )

    # Tax-config audit log has no organization_id column at all — it's scoped
    # purely by actor_id (NO ACTION FK to users), so it must be cleared by
    # actor before the users delete below or that delete is blocked.
    if "payroll_tax_configuration_audit" in existing_tables:
        # G5 F-6: audit rows are append-only. Organisation hard-delete keeps its
        # previous behaviour (it purges the org's configuration / auth audit rows)
        # only while settings.AUDIT_PURGE_ON_ORG_HARD_DELETE is true (default) -
        # an OPEN decision for Security and counsel (sign-off packets 03 / 04).
        # When false, the hard-delete is refused and nothing is deleted.
        from app.config import settings as _settings
        from app.core.audit_immutability import audit_purge_scope

        has_audit_rows = db.execute(
            text('SELECT 1 FROM "payroll_tax_configuration_audit" WHERE actor_id IN '
                 '(SELECT id FROM "users" WHERE organization_id = :org_id) LIMIT 1'),
            {"org_id": organization_id},
        ).first() is not None
        if has_audit_rows and not _settings.AUDIT_PURGE_ON_ORG_HARD_DELETE:
            db.rollback()
            raise ZoikoException(
                409, "AUDIT_PURGE_DISABLED",
                "This organisation has audit records, and purging audit records on hard-delete is disabled "
                "(AUDIT_PURGE_ON_ORG_HARD_DELETE=false). Nothing was deleted.")
        with audit_purge_scope(db, f"organization hard-delete {organization_id} by {current_user.email}"):
            db.execute(
                text(
                    'DELETE FROM "payroll_tax_configuration_audit" WHERE actor_id IN '
                    '(SELECT id FROM "users" WHERE organization_id = :org_id)'
                ),
                {"org_id": organization_id},
            )
            if "auth_audit_events" in existing_tables:
                db.execute(
                    text('DELETE FROM "auth_audit_events" WHERE user_id IN '
                         '(SELECT id FROM "users" WHERE organization_id = :org_id)'),
                    {"org_id": organization_id},
                )

    if "payroll_ch_scheme_profiles" in existing_tables:
        db.execute(
            text(
                'UPDATE "payroll_ch_scheme_profiles" SET previous_version_id = NULL '
                'WHERE organization_id = :org_id'
            ),
            {"org_id": organization_id},
        )

    if "payroll_ch_entity_profiles" in existing_tables:
        db.execute(
            text(
                'UPDATE "payroll_ch_entity_profiles" SET previous_version_id = NULL '
                'WHERE organization_id = :org_id'
            ),
            {"org_id": organization_id},
        )

    if "payroll_ch_elm_submissions" in existing_tables:
        db.execute(
            text(
                'UPDATE "payroll_ch_elm_submissions" SET correction_of_id = NULL '
                'WHERE organization_id = :org_id'
            ),
            {"org_id": organization_id},
        )

    if "payroll_ch_idempotency_records" in existing_tables:
        db.execute(
            text(
                "DELETE FROM payroll_ch_idempotency_records WHERE scope_key = 'org:' || :org_id"
            ),
            {"org_id": organization_id},
        )

    # Login users + their action tokens (users has ondelete CASCADE from org).
    db.execute(
        text('DELETE FROM "security_action_tokens" WHERE organization_id = :org_id'),
        {"org_id": organization_id},
    )
    # Multi-organization M1: the login identities of these users are removed with them unless the
    # person still has a user row in another organization (no email outlives its accounts).
    identity_ids = [row[0] for row in db.execute(
        text('SELECT identity_id FROM "users" WHERE organization_id = :org_id AND identity_id IS NOT NULL'),
        {"org_id": organization_id},
    )]
    # Multi-organization: a person's authenticator stored on one of these rows moves to their
    # account in another organization first, so they keep it there.
    from app.modules.auth.models import hand_over_person_factor
    hand_over_person_factor(db.connection(), [row[0] for row in db.execute(
        text('SELECT id FROM "users" WHERE organization_id = :org_id'), {"org_id": organization_id})])
    db.execute(
        text('DELETE FROM "users" WHERE organization_id = :org_id'),
        {"org_id": organization_id},
    )
    from app.modules.auth.models import delete_orphan_identities
    delete_orphan_identities(db, identity_ids)

    db.delete(org)
    db.commit()
    logger.info(
        "Super Admin %s hard-deleted organization %s (%s) and all its data",
        current_user.email, org_name, org_code,
    )
    try:
        from app.modules.communications.service import idempotency_key, queue_email
        from app.services.email_service import send_organization_deleted_email
        if org_email:
            # organization_id is still recorded on the audit row: the column is
            # deliberately FK-free so the evidence outlives the deleted tenant.
            queue_email(
                "organizations", "organizations.deleted", None, org_email,
                idempotency_key(organization_id, "organizations.deleted", org_email, None, f"org:{organization_id}"),
                send_organization_deleted_email, org_email, org_name,
                organization_id=organization_id, actor_user_id=current_user.id, db=db,
            )
    except Exception as exc:  # pragma: no cover — notification never blocks the deletion
        logger.warning("Failed to send org deletion email for org %s: %s", organization_id, exc)
    return {"message": f"Organization '{org_name}' and all of its data deleted."}
