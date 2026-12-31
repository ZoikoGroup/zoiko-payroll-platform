"""
modules/super_admin/router.py
-----------------------------
Super Admin endpoints: platform dashboard stats, platform-wide user
management (org admins / payroll admins / employees), admin-initiated
password resets, and PlatformSetting configuration.
"""

import io
import logging
import os
import uuid
from datetime import date
from typing import List, Optional

from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends, Query, Body, File, Form, Request, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from app.core import object_storage
from app.core.search import search_filter
from app.core.dependencies import get_current_super_admin
from app.database import get_db
from app.modules.auth.models import User
from app.modules.auth.schemas import SuccessResponse
from app.modules.organizations.models import Organization
from app.modules.super_admin import aggregates
from app.modules.super_admin.schemas import (
    ApplicableOrganization,
    AssignPolicyRequest,
    DashboardChartsResponse,
    DashboardStats,
    FinanceOverviewResponse,
    FinanceSummaryResponse,
    FinanceByOrganizationResponse,
    PolicyStatusUpdate,
    SgDecisionCreate,
    HkCatalogueRowSplit,
    HkConfigRowUpdate,
    HkNewVersionRequest, HkSoftwareApprovalTransition, HkEmpfConfigurationCreate, HkRetentionProposal, HkReasonBody,
    HkServiceRegistryTransition, HkEvidenceReview, HkContributionDayDisruption,
    ServiceRegistryTransition,
    SgServiceRegistryResponse,
    SgServiceRegistryTransition,
    SgEvidenceReview,
    SourceArtifactSupersede,
    ReportsListResponse,
    SgpPwmSchedulePageResponse,
    SgpStatutoryAdminSummaryResponse,
    UpdateCurrencyRequest,
    SettingCreate,
    SettingResponse,
    SettingUpdate,
    SuperAdminUserDetailResponse,
    SuperAdminUserListResponse,
    SuperAdminUserResponse,
)
from app.modules.payroll.schemas import (
    CollectiveAgreementResponse, CollectiveAgreementStatusUpdate, CollectiveAgreementUpsert,
    SwedenCalculationPreviewRequest, SwedenReadinessResponse,
    ItalyCalculationPreviewRequest, ItalyReadinessResponse,
    SaudiArabiaCalculationPreviewRequest, SaudiArabiaReadinessResponse,
    SaEmployerProfileCreateRequest, SaEmployerProfileResponse,
    SaContractVersionCreateRequest, SaContractVersionResponse,
    SaGosiLiabilityResponse, SaGosiLiabilityPaidRequest,
    SaEosAccrualResponse,
    SaFinalSettlementCreateRequest, SaFinalSettlementResponse, SaFinalSettlementPayRequest,
    SaWpsFileResponse, SaWpsObservationResponse, SaWpsFileBuildResponse, SaWpsRejectRequest,
    JurisdictionPackResponse, JurisdictionPackUpsert,
    CanonicalTaxSlabResponse, CanonicalTaxSlabUpsert,
    CanonicalContributionRateResponse, CanonicalContributionRateUpsert,
    TaxConfigurationAuditResponse, ActiveTaxConfigurationResponse,
    EmployerTaxProfileResponse, EmployerTaxProfileUpsert,
    ReciprocityRuleResponse, ReciprocityRuleUpsert,
    SourceArtifactResponse, SourceArtifactCreate,
    StateLocalProgramReadinessResponse, StateLocalProgramReadinessUpsert,
    TaxabilityRuleResponse, TaxabilityRuleUpsert,
    PapAlgorithmAssetResponse,
    SingaporeCalculationPreviewRequest,
    GermanyPapReleaseResponse, GermanyPapReleaseGateStatusResponse,
    GermanyPapReleaseSourceFinalityUpdate, GermanyPapReleaseLicensingUpdate,
    GermanyPapReleaseGoldenVectorUpdate, GermanyPapReleaseNotesUpdate,
    GermanyPapReleaseRejectRequest, GermanyPapReleaseRollbackRequest,
    GermanyHealthFundResponse, GermanyHealthFundCreate, GermanyHealthFundU1TariffResponse,
    GermanyAccidentInsuranceProfileResponse, GermanyAccidentInsuranceProfileCreate,
    GermanyHealthFundU1TariffCreate,
    GermanyContributionCeilingResponse, GermanyContributionCeilingCreate,
    GermanyMinijobMidijobParameterResponse, GermanyMinijobMidijobParameterCreate,
    GermanyPvConfigurationResponse, GermanyPvConfigurationCreate,
    GermanyEarningTaxabilityRuleResponse, GermanyEarningTaxabilityRuleCreate,
    GermanyOvertimePremiumCategoryResponse, GermanyOvertimePremiumCategoryCreate,
    GermanyOvertimeGrundlohnCapResponse, GermanyOvertimeGrundlohnCapCreate,
    GermanyChurchTaxExceptionResponse, GermanyChurchTaxExceptionCreate,
    LocalityRateResponse, LocalityRateUpsert,
    LocalityDatasetResponse, LocalityDatasetImportRequest, LocalityDatasetDiffResponse,
    BulkStateTaxImportRequest,
    ReportTemplateResponse, ReportTemplateUpsert, ReportTemplateStatusUpdate,
    ReportTemplateComponentResponse, ReportTemplateComponentUpsert,
    ReportTemplateFieldResponse, ReportTemplateFieldUpsert,
    AvailableComponentItem, AvailableDataFieldItem,
    FilingCalendarResponse, FilingCalendarUpsert, FilingCalendarStatusUpdate,
    JurisdictionPackImpactPreviewResponse, JurisdictionPackDiffResponse,
    PackHotfixActivateRequest, PackHotfixReviewRequest, PackHotfixActivationResponse,
    RtiFormsSummaryEntry, TestCertificationRunResponse, TestCertificationRunRequest,
    SalaryTdsDeclarationResponse, SalaryTdsClaimResponse, GeneratedReportResponse,
    EmployerFranceProfileUpsert, EmployerFranceProfileResponse,
    FranceEstablishmentRatePackUpsert, FranceEstablishmentRatePackResponse,
    FrancePASRateUpsert, FrancePASRateResponse, FranceEffectifRecord,
    FranceDsnSubmissionResponse, FranceDsnOutboxItemResponse,
    FranceEstablishmentUpsert, FranceEstablishmentResponse,
    FranceEstablishmentRatePackUpdate, FranceRatePackClose,
    FranceEffectifCorrection, FranceGoLiveRequest,
    IrelandRpnSnapshotUpsert, IrelandRpnSnapshotResponse,
)

logger = logging.getLogger("zoiko_payroll.super_admin")

router = APIRouter(prefix="/super-admin", tags=["Super Admin"])


@router.get("/dashboard/stats", response_model=DashboardStats)
def dashboard_stats(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll.models import PayrollEmployee, PayrollRun

    aggregates.guard_aggregate_request(current_user.id, {})

    total_orgs = db.query(Organization).count()
    active_orgs = db.query(Organization).filter(Organization.is_active == True).count()
    # Temporary JIT support logins are not platform users (ZP-PRIV D.3).
    total_users = db.query(User).filter(User.is_temporary.is_(False)).count()

    recent_orgs = (
        db.query(Organization)
        .order_by(Organization.created_at.desc())
        .limit(5)
        .all()
    )

    # ZP-PRIV B.2: the two worker-touching cells are suppressed below k so a
    # tiny platform can't be enumerated from here. Organization/user counts
    # are platform administration data, not worker data.
    payroll_employees = db.query(PayrollEmployee).count()
    payroll_runs = db.query(PayrollRun).count()

    return DashboardStats(
        total_organizations=total_orgs,
        active_organizations=active_orgs,
        total_users=total_users,
        super_admins=db.query(User).filter(User.role == "super_admin").count(),
        org_admins=db.query(User).filter(User.role == "org_admin").count(),
        payroll_admins=db.query(User).filter(User.role == "payroll_admin").count(),
        total_payroll_employees=aggregates.suppress(payroll_employees, payroll_employees),
        total_payroll_runs=aggregates.suppress(payroll_runs, payroll_runs),
        recent_organizations=[
            {
                "id": o.id,
                "organization_name": o.organization_name,
                "organization_code": o.organization_code,
                "is_active": o.is_active,
                "created_at": o.created_at,
            }
            for o in recent_orgs
        ],
    )


@router.get("/users", response_model=SuperAdminUserListResponse)
def list_platform_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = Query(""),
    role: str = Query(""),
    organization_id: int = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    query = db.query(User, Organization).outerjoin(
        Organization, Organization.id == User.organization_id
    )
    if search:
        query = query.filter(search_filter(search, User.email, User.first_name, User.last_name, Organization.organization_name))
    if role:
        query = query.filter(User.role == role)
    if organization_id:
        query = query.filter(User.organization_id == organization_id)

    total = query.count()
    rows = query.order_by(User.created_at.desc()).offset(skip).limit(limit).all()

    users = [
        SuperAdminUserResponse(
            id=u.id,
            email=u.email,
            role=u.role,
            organization_id=u.organization_id,
            organization_name=o.organization_name if o else None,
            organization_code=o.organization_code if o else None,
            first_name=u.first_name,
            last_name=u.last_name,
            is_active=u.is_active,
            is_verified=bool(u.is_verified),
            workspace_type=o.workspace_type if o else None,
            created_at=_as_utc(u.created_at),
            updated_at=_as_utc(u.updated_at),
        )
        for u, o in rows
    ]
    return SuperAdminUserListResponse(users=users, total=total)


def _as_utc(value):
    """Stored datetimes are naive UTC; mark them so they serialise with "Z"."""
    from datetime import timezone

    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


@router.get("/users/{user_id}", response_model=SuperAdminUserDetailResponse)
def get_platform_user_detail(
    user_id: int,
    request: Request,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """One user's account, the organisation details captured at registration,
    and sign-in security activity - read-only, for the Platform Users panel.
    Each view is recorded as a PRIVILEGED_READ security event."""
    from datetime import datetime, timedelta

    from app.core.exceptions import NotFoundException
    from app.core.jurisdiction import get_jurisdiction_schema
    from app.modules.auth import audit as auth_audit
    from app.modules.auth.models import AuthAuditEvent, MfaCredential, SecurityActionPurpose, SecurityActionToken
    from app.modules.auth.service import is_privileged
    from app.modules.billing.models import BillingPlan, BillingPlanVersion, BillingSubscription
    from app.modules.security import events as security_events

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise NotFoundException("User", "id")
    org = (db.query(Organization).filter(Organization.id == user.organization_id).first()
           if user.organization_id else None)

    invite = (db.query(SecurityActionToken)
              .filter(SecurityActionToken.email == user.email,
                      SecurityActionToken.purpose == SecurityActionPurpose.INVITE)
              .order_by(SecurityActionToken.created_at.asc()).first())
    accepted = (db.query(AuthAuditEvent)
                .filter(AuthAuditEvent.user_id == user.id,
                        AuthAuditEvent.event_type == auth_audit.INVITATION_ACCEPTED)
                .order_by(AuthAuditEvent.occurred_at.asc()).first())

    # Users carry no created_by column: the channel is inferred from the
    # account flags, the invitation and the organisation's own origin.
    if user.is_temporary:
        created_via = "SUPPORT_ACCESS"
    elif invite is not None:
        created_via = "INVITED"
    elif org is None:
        created_via = "PLATFORM_ACCOUNT"
    else:
        first_user_id = (db.query(User.id).filter(User.organization_id == org.id)
                         .order_by(User.id.asc()).limit(1).scalar())
        if org.created_by_user_id is None and first_user_id == user.id:
            created_via = "TRIAL_SIGNUP" if org.workspace_type == "EVALUATION" else "REGISTRATION"
        else:
            created_via = "ADDED_BY_ADMIN"

    accepted_at = accepted.occurred_at if accepted else (invite.used_at if invite else None)
    account = {
        "id": user.id, "email": user.email, "first_name": user.first_name, "last_name": user.last_name,
        "phone": user.phone or None, "role": user.role, "is_active": user.is_active,
        "is_verified": bool(user.is_verified), "is_temporary": bool(user.is_temporary),
        "access_expires_at": _as_utc(user.access_expires_at), "created_at": _as_utc(user.created_at),
        "updated_at": _as_utc(user.updated_at), "created_via": created_via,
        "invitation_sent_at": _as_utc(invite.created_at) if invite else None,
        "invitation_accepted_at": _as_utc(accepted_at),
    }

    organization = None
    if org is not None:
        schema = get_jurisdiction_schema(org.country) or {}
        labels = {f["key"]: f["label"] for f in schema.get("fields", [])}
        identifiers = [{"key": str(k), "label": labels.get(k, str(k)), "value": None if v is None else str(v)}
                       for k, v in (org.tax_identifiers or {}).items()]
        creator = (db.query(User.email).filter(User.id == org.created_by_user_id).scalar()
                   if org.created_by_user_id else None)
        plan = None
        sub = (db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id)
               .order_by(BillingSubscription.created_at.desc()).first())
        if sub is not None:
            row = (db.query(BillingPlan.code, BillingPlan.name)
                   .join(BillingPlanVersion, BillingPlanVersion.plan_id == BillingPlan.id)
                   .filter(BillingPlanVersion.id == sub.plan_version_id).first()
                   if sub.plan_version_id else None)
            plan = {"code": row[0] if row else None, "name": row[1] if row else None, "status": sub.status,
                    "current_period_end": _as_utc(sub.current_period_end)}
        organization = {
            "id": org.id, "name": org.organization_name, "code": org.organization_code,
            "industry": org.industry, "company_type": org.company_type, "address": org.address,
            "city": org.city, "state": org.state, "country": org.country, "email": org.email,
            "phone": org.phone, "tax_no": org.tax_no, "registration_number": org.registration_number,
            "tax_identifiers": identifiers, "currency": org.currency, "data_region": org.data_region,
            "timezone": org.timezone,
            "workspace_type": org.workspace_type, "billing_onboarding_status": org.billing_onboarding_status,
            "billing_classification": org.billing_classification, "is_active": org.is_active,
            "terms_accepted_at": _as_utc(org.terms_accepted_at), "created_at": _as_utc(org.created_at),
            "created_by_email": creator, "plan": plan,
        }

    def _latest(event_type):
        return (db.query(AuthAuditEvent)
                .filter(AuthAuditEvent.user_id == user.id, AuthAuditEvent.event_type == event_type)
                .order_by(AuthAuditEvent.occurred_at.desc()).first())

    last_login = _latest(auth_audit.LOGIN_SUCCESS)
    last_failed = _latest(auth_audit.LOGIN_FAILED)
    last_reset = _latest(auth_audit.PASSWORD_RESET)
    failed_30d = (db.query(AuthAuditEvent)
                  .filter(AuthAuditEvent.user_id == user.id,
                          AuthAuditEvent.event_type == auth_audit.LOGIN_FAILED,
                          AuthAuditEvent.occurred_at >= datetime.utcnow() - timedelta(days=30)).count())
    from app.modules.auth.mfa import factor_user_id

    # MFA belongs to the person (multi-organization): show the person's factor.
    mfa = db.query(MfaCredential).filter(MfaCredential.user_id == factor_user_id(db, user)).first()
    security = {
        "mfa_required": is_privileged(user),
        "mfa_enrolled_at": _as_utc(mfa.enrolled_at) if mfa else None,
        "mfa_confirmed_at": _as_utc(mfa.confirmed_at) if mfa else None,
        "last_login_at": _as_utc(last_login.occurred_at) if last_login else None,
        "last_login_ip": last_login.client_address if last_login else None,
        "last_login_user_agent": last_login.user_agent if last_login else None,
        "failed_logins_30d": failed_30d,
        "last_failed_login_at": _as_utc(last_failed.occurred_at) if last_failed else None,
        "last_password_reset_at": _as_utc(last_reset.occurred_at) if last_reset else None,
    }

    security_events.emit(db, "PRIVILEGED_READ", result="allow", actor_user_id=current_user.id,
                         actor_role="super_admin", organization_id=user.organization_id,
                         target_type="user", target_id=f"user:{user.id}", action="read",
                         reason_code="PLATFORM_USER_DETAIL", request=request)
    return SuperAdminUserDetailResponse(account=account, organization=organization, security=security)


@router.put("/users/{user_id}/status", response_model=SuccessResponse)
def set_user_status(
    user_id: int,
    is_active: bool,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException, NotFoundException

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise NotFoundException("User", "id")
    if user.id == current_user.id and not is_active:
        raise BadRequestException("You cannot deactivate your own account.")
    user.is_active = is_active
    db.commit()
    try:
        from app.modules.communications.service import queue_email, repeatable_idempotency_key
        from app.services.email_service import send_user_status_changed_email
        if user.email:
            # Repeatable toggle: keyed on the user + new state within the window.
            queue_email(
                "super_admin", "identity.user_status_changed", None, user.email,
                repeatable_idempotency_key(
                    user.organization_id, "identity.user_status_changed", user.email, None,
                    f"user:{user.id}", {"is_active": is_active},
                ),
                send_user_status_changed_email, user.email, user.full_name or "there", is_active,
                send_kwargs={"organization_id": user.organization_id},
                organization_id=user.organization_id, actor_user_id=current_user.id,
                recipient_user_id=user.id, db=db,
            )
    except Exception as exc:  # pragma: no cover — notification never blocks the status flip
        import logging
        logging.getLogger("zoiko").warning(f"[super-admin] user-status email failed for user {user_id}: {exc}")
    return {"message": "User status updated."}


@router.put("/users/{user_id}/reset-password", response_model=SuccessResponse)
def admin_reset_password(
    user_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Force a password reset: email the user a single-use reset link.

    ZP-PRIV A03: a platform-staff reset of a *tenant* user's credentials is a
    takeover path, so it is refused unless the target is a platform user or a
    live tenant-approved support grant covers the organization. No session is
    ever created for the actor; only the target receives a single-use link.
    """
    from app.core.exceptions import NotFoundException
    from app.modules.auth import service as auth_service
    from app.modules.super_admin import consent

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise NotFoundException("User", "id")

    from app.core.exceptions import ForbiddenException
    from app.modules.security import events as security_events

    def _credential_reset_event(result, reason):
        security_events.emit(db, "CREDENTIAL_RESET", result=result, actor_user_id=current_user.id,
                             actor_role="super_admin", organization_id=user.organization_id,
                             target_type="account", target_id=f"user:{user.id}", action="update",
                             reason_code=reason)

    try:
        consent.require_tenant_consent_for_credential_action(
            db, user, current_user.id, action="reset_password",
        )
    except ForbiddenException:
        _credential_reset_event("deny", "NO_TENANT_CONSENT")
        raise
    auth_service.admin_initiated_password_reset(db, user, current_user)
    _credential_reset_event("allow", "TENANT_CONSENT_OR_PLATFORM_USER")
    logger.info("Super Admin %s reset password for %s", current_user.email, user.email)
    return {"message": "Password reset link sent to the user."}


# ── Platform settings ───────────────────────────────────────────────────────

@router.get("/settings", response_model=list[SettingResponse])
def list_settings(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.super_admin.models import PlatformSetting

    return db.query(PlatformSetting).order_by(PlatformSetting.key).all()


@router.put("/settings/{key}", response_model=SettingResponse)
def update_setting(
    key: str,
    data: SettingUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.super_admin.models import PlatformSetting

    setting = db.query(PlatformSetting).filter(PlatformSetting.key == key).first()
    if setting is None:
        setting = PlatformSetting(key=key)
        db.add(setting)
    if data.value is not None:
        setting.value = data.value
    if data.description is not None:
        setting.description = data.description
    if data.is_public is not None:
        setting.is_public = data.is_public
    db.commit()
    db.refresh(setting)
    return setting


# The old "Global statutory rate table" endpoints (seed-defaults, list,
# create, update, delete against GlobalStatutoryRate) were removed here —
# that table was never read by the live payroll engine (see its former
# model docstring). The Statutory Rates page now reads canonical tax-pack
# data directly via GET /compliance/active-tax-configuration below;
# editing happens on the Compliance page. list_organization_contribution_rates
# right below is unaffected — it always read the real, live ContributionRate
# table and still does.

@router.get(
    "/statutory-rates/organization-rates",
    summary="Every organization's actual, currently-configured contribution rates (not the platform defaults)",
)
def list_organization_contribution_rates(
    country: Optional[str] = Query(None),
    organization_id: Optional[int] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import service as sa_service

    return sa_service.list_contribution_rates(
        db, country=country, organization_id=organization_id, start_date=start_date, end_date=end_date,
    )


# ── Compliance ───────────────────────────────────────────────────────────────
# Reuses app.modules.payroll's JurisdictionPack model/schemas and service
# functions directly — the org-scoped endpoint at
# PUT /api/payroll/compliance/jurisdiction-packs already exposes
# service.upsert_jurisdiction_pack to a payroll operator; these routes
# expose the SAME service functions to Super Admin under a cross-org,
# Super-Admin-only path. No parallel model or business logic exists here.
#
# DEPRECATION NOTICE (Phase 9 cleanup inventory, see
# backend/scripts/HIERARCHY_V2_CLEANUP_INVENTORY.md): this whole
# JurisdictionPack/ContributionRate/TaxSlab surface is what the
# app/modules/payroll/hierarchy/* (Tax/TaxVersion/TaxRule) engine is meant
# to eventually replace for organizations cut over to it. NOT deprecated
# functionally here — every real organization's live payroll still runs on
# this exact code path (zero orgs are on the hierarchy engine yet). Keep
# fully working until the inventory doc's per-org cutover is actually done.

@router.get("/compliance/jurisdictions", summary="Countries/states the app supports or already has configured")
def list_compliance_jurisdictions(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.super_admin import service as sa_service

    return sa_service.list_known_jurisdictions(db)


@router.post(
    "/compliance/singapore/calculation-preview",
    summary="Read-only: preview a Singapore CPF/SDL/SHG/FWL calculation against one Singapore pack's rows — writes nothing",
)
def preview_singapore_calculation(
    data: SingaporeCalculationPreviewRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Same production engine as a payroll run (calculate_payroll →
    engine/countries/singapore.py); the frontend never computes statutory
    figures itself. Creates/changes no run, payslip, employee, YTD
    accumulator or pack (see service.preview_singapore_calculation)."""
    from app.modules.payroll import service as payroll_service

    return payroll_service.preview_singapore_calculation(db, data)


@router.get(
    "/compliance/sweden/readiness", response_model=SwedenReadinessResponse, response_model_by_alias=True,
    summary="Read-only: Sweden release-gate / activation-readiness checklist for one SE tax pack (ZP-SE-ENG-001 §16/§37)",
)
def get_sweden_readiness(
    pack_id: Optional[int] = Query(None, alias="packId", description="SE tax pack id (default: the latest)"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_se_readiness(db, pack_id)


@router.post(
    "/compliance/sweden/calculation-preview",
    summary="Read-only: simulate a Sweden calculation against one SE pack's rows — writes nothing",
)
def preview_sweden_calculation(
    data: SwedenCalculationPreviewRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Same production engine as a payroll run (engine/countries/sweden.py);
    the frontend never computes statutory figures itself (spec §13
    "simulation before activation")."""
    from app.modules.payroll import service as payroll_service

    return payroll_service.preview_sweden_calculation(db, data)


@router.get(
    "/compliance/italy/readiness", response_model=ItalyReadinessResponse, response_model_by_alias=True,
    summary="Read-only: Italy release gates G1-G8 for one IT tax pack (ZP-IT-ENG-001 §27)",
)
def get_italy_readiness(
    pack_id: Optional[int] = Query(None, alias="packId", description="IT tax pack id (default: the one in force)"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import italy_service

    return italy_service.get_it_readiness(db, pack_id)


@router.post(
    "/compliance/italy/calculation-preview",
    summary="Read-only: simulate an Italy calculation against one IT pack's rows — writes nothing",
)
def preview_italy_calculation(
    data: ItalyCalculationPreviewRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Same production engine as a payroll run (engine/countries/italy.py);
    the frontend never computes statutory figures itself."""
    from app.modules.payroll import italy_service

    return italy_service.preview_italy_calculation(db, data)


# ── Saudi Arabia (ZP-SA-ENG-001) — readiness, preview, golden-check ─────────

@router.get(
    "/compliance/saudi-arabia/readiness", response_model=SaudiArabiaReadinessResponse, response_model_by_alias=True,
    summary="Read-only: Saudi Arabia release gates for one SA tax pack (ZP-SA-ENG-001 §16/§17)",
)
def get_saudi_arabia_readiness(
    pack_id: Optional[int] = Query(None, alias="packId", description="SA tax pack id (default: the one in force)"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service

    return saudi_arabia_service.get_sa_readiness(db, pack_id)


@router.post(
    "/compliance/saudi-arabia/calculation-preview",
    summary="Read-only: simulate a Saudi Arabia calculation against one SA pack's rows — writes nothing",
)
def preview_saudi_arabia_calculation(
    data: SaudiArabiaCalculationPreviewRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Same production engine as a payroll run (engine/countries/saudi_arabia.py);
    the frontend never computes statutory figures itself."""
    from app.modules.payroll import saudi_arabia_service

    return saudi_arabia_service.preview_saudi_arabia_calculation(db, data)


@router.get(
    "/compliance/saudi-arabia/packs/{pack_row_id}/golden-check",
    summary="Read-only: re-prove one Saudi pack against every SA golden vector in its window",
)
def saudi_arabia_pack_golden_check(
    pack_row_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    from app.modules.payroll.models import JurisdictionPack

    pack = db.query(JurisdictionPack).filter(JurisdictionPack.id == pack_row_id,
                                             JurisdictionPack.jurisdiction_country == "SA",
                                             JurisdictionPack.pack_type == "tax").first()
    if pack is None:
        from fastapi import HTTPException, status as http_status
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Saudi Arabia tax pack not found")
    return {"packId": pack.pack_id, "version": pack.version, **saudi_arabia_service.pack_golden_check(db, pack)}


@router.get(
    "/compliance/saudi-arabia/runs/{run_id}/preflight",
    summary="Read-only: re-run every SA resolver check for every payslip in the run — empty list means approvable",
)
def saudi_arabia_run_preflight(
    run_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    from app.modules.payroll.models import PayrollRun

    run = db.query(PayrollRun).filter(PayrollRun.id == run_id).first()
    if run is None:
        from fastapi import HTTPException, status as http_status
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Payroll run not found")
    return saudi_arabia_service.sa_run_preflight(db, run)


@router.get(
    "/compliance/saudi-arabia/runs/{run_id}/fingerprint",
    summary="Read-only: the approval fingerprint and its components for one SA run",
)
def saudi_arabia_approval_fingerprint(
    run_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    from app.modules.payroll.models import PayrollRun

    run = db.query(PayrollRun).filter(PayrollRun.id == run_id).first()
    if run is None:
        from fastapi import HTTPException, status as http_status
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Payroll run not found")
    return saudi_arabia_service.sa_approval_fingerprint(db, run)


@router.post(
    "/compliance/saudi-arabia/payslips/{payslip_id}/correction",
    summary="Create a correction for a finalized Saudi payslip — restates inputs, books delta, posts YTD",
)
def saudi_arabia_create_correction(
    payslip_id: int,
    organization_id: int = Body(..., alias="organizationId"),
    reason: str = Body(...),
    affected_obligations: list = Body(..., alias="affectedObligations"),
    corrected_inputs: Optional[dict] = Body(None, alias="correctedInputs"),
    idempotency_key: Optional[str] = Body(None, alias="idempotencyKey"),
    correlation_id: Optional[str] = Body(None, alias="correlationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.create_sa_correction(
        db, organization_id, payslip_id, reason, affected_obligations,
        corrected_inputs, current_user.id if hasattr(current_user, "id") else None,
        idempotency_key, correlation_id,
    )


@router.get(
    "/compliance/saudi-arabia/payslips/{payslip_id}/corrections",
    summary="List the correction chain for a Saudi payslip",
)
def saudi_arabia_list_corrections(
    payslip_id: int,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.list_sa_corrections(db, organization_id, payslip_id)


# ── Saudi Arabia ledgers (ZP-SA-ENG-001 §7/§12) ─────────────────────────────
# Employer GOSI registration, employee contracts, the monthly GOSI liability,
# the EOS accrual ledger, final settlement and the WPS SIE extract. Every one
# builds from committed payroll and configured content — never a guess.

@router.get(
    "/compliance/saudi-arabia/employer-profiles", response_model=list[SaEmployerProfileResponse],
    response_model_by_alias=True,
    summary="List an employer's effective-dated GOSI registration versions (SA-011)",
)
def list_sa_employer_profiles(
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.list_sa_employer_profiles(db, organization_id)


@router.post(
    "/compliance/saudi-arabia/employer-profiles", response_model=SaEmployerProfileResponse,
    response_model_by_alias=True,
    summary="Record a new employer GOSI registration version (closes the open one)",
)
def create_sa_employer_profile(
    data: SaEmployerProfileCreateRequest,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.create_sa_employer_profile(
        db, organization_id, data, current_user.id if hasattr(current_user, "id") else None)


@router.post(
    "/compliance/saudi-arabia/employer-profiles/{profile_id}/approve",
    response_model=SaEmployerProfileResponse, response_model_by_alias=True,
    summary="Approve a DRAFT employer GOSI profile",
)
def approve_sa_employer_profile(
    profile_id: int,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.approve_sa_employer_profile(
        db, organization_id, profile_id, current_user.id if hasattr(current_user, "id") else None)


@router.get(
    "/compliance/saudi-arabia/employees/{employee_id}/contracts",
    response_model=list[SaContractVersionResponse], response_model_by_alias=True,
    summary="List an employee's effective-dated contract versions (SA-014)",
)
def list_sa_contract_versions(
    employee_id: int,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.list_sa_contract_versions(db, organization_id, employee_id)


@router.post(
    "/compliance/saudi-arabia/employees/{employee_id}/contracts",
    response_model=SaContractVersionResponse, response_model_by_alias=True,
    summary="Record a new employee contract version (closes the open one)",
)
def create_sa_contract_version(
    employee_id: int,
    data: SaContractVersionCreateRequest,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.create_sa_contract_version(
        db, organization_id, employee_id, data, current_user.id if hasattr(current_user, "id") else None)


@router.post(
    "/compliance/saudi-arabia/employees/{employee_id}/contracts/{contract_id}/approve",
    response_model=SaContractVersionResponse, response_model_by_alias=True,
    summary="Approve a DRAFT employee contract",
)
def approve_sa_contract_version(
    employee_id: int,
    contract_id: int,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.approve_sa_contract_version(
        db, organization_id, employee_id, contract_id,
        current_user.id if hasattr(current_user, "id") else None)


@router.get(
    "/compliance/saudi-arabia/gosi-liabilities", response_model=list[SaGosiLiabilityResponse],
    response_model_by_alias=True,
    summary="List the org's monthly GOSI liabilities (SA-024)",
)
def list_sa_gosi_liabilities(
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.list_sa_gosi_liabilities(db, organization_id)


@router.post(
    "/compliance/saudi-arabia/runs/{run_id}/gosi-liability", response_model=SaGosiLiabilityResponse,
    response_model_by_alias=True,
    summary="Aggregate one committed run into the org's monthly GOSI liability (idempotent)",
)
def build_sa_gosi_liability(
    run_id: int,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.build_sa_gosi_liability(
        db, organization_id, run_id, current_user.id if hasattr(current_user, "id") else None)


@router.post(
    "/compliance/saudi-arabia/gosi-liabilities/{liability_id}/paid",
    response_model=SaGosiLiabilityResponse, response_model_by_alias=True,
    summary="Mark a DRAFT GOSI liability paid",
)
def mark_sa_gosi_liability_paid(
    liability_id: int,
    data: SaGosiLiabilityPaidRequest,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.mark_sa_gosi_liability_paid(
        db, organization_id, liability_id, data.paymentReference,
        current_user.id if hasattr(current_user, "id") else None)


@router.post(
    "/compliance/saudi-arabia/runs/{run_id}/eos-accrual", response_model=SaEosAccrualResponse,
    response_model_by_alias=True,
    summary="Accrue one month of end-of-service for every Saudi employee in a committed run (SA-020/SA-021)",
)
def accrue_sa_eos(
    run_id: int,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.accrue_sa_eos_for_run(
        db, organization_id, run_id, current_user.id if hasattr(current_user, "id") else None)


@router.get(
    "/compliance/saudi-arabia/eos-ledger",
    summary="List the EOS accrual ledger (optionally one employee)",
)
def list_sa_eos_ledger(
    organization_id: int = Query(..., alias="organizationId"),
    employee_id: Optional[int] = Query(None, alias="employeeId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.list_sa_eos_ledger(db, organization_id, employee_id)


@router.get(
    "/compliance/saudi-arabia/final-settlements", response_model=list[SaFinalSettlementResponse],
    response_model_by_alias=True,
    summary="List final settlements (optionally one employee)",
)
def list_sa_final_settlements(
    organization_id: int = Query(..., alias="organizationId"),
    employee_id: Optional[int] = Query(None, alias="employeeId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.list_sa_final_settlements(db, organization_id, employee_id)


@router.post(
    "/compliance/saudi-arabia/final-settlements", response_model=SaFinalSettlementResponse,
    response_model_by_alias=True,
    summary="Compute one final settlement as DRAFT (EOS + recorded dues) — SA-026/SA-027",
)
def build_sa_final_settlement(
    data: SaFinalSettlementCreateRequest,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.build_sa_final_settlement(
        db, organization_id, data, current_user.id if hasattr(current_user, "id") else None)


@router.post(
    "/compliance/saudi-arabia/final-settlements/{settlement_id}/approve",
    response_model=SaFinalSettlementResponse, response_model_by_alias=True,
    summary="Approve a DRAFT final settlement (four-eyes)",
)
def approve_sa_final_settlement(
    settlement_id: int,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.approve_sa_final_settlement(
        db, organization_id, settlement_id, current_user.id if hasattr(current_user, "id") else None)


@router.post(
    "/compliance/saudi-arabia/final-settlements/{settlement_id}/pay",
    response_model=SaFinalSettlementResponse, response_model_by_alias=True,
    summary="Mark an APPROVED final settlement paid",
)
def pay_sa_final_settlement(
    settlement_id: int,
    data: SaFinalSettlementPayRequest,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.pay_sa_final_settlement(
        db, organization_id, settlement_id, data.paymentReference,
        current_user.id if hasattr(current_user, "id") else None)


@router.get(
    "/compliance/saudi-arabia/wps-files", response_model=list[SaWpsFileResponse],
    response_model_by_alias=True,
    summary="List WPS SIE file submissions (SA-025)",
)
def list_sa_wps_files(
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.list_sa_wps_files(db, organization_id)


@router.post(
    "/compliance/saudi-arabia/runs/{run_id}/wps-file", response_model=SaWpsFileBuildResponse,
    response_model_by_alias=True,
    summary="Build (or return) the content-addressed WPS SIE extract for one committed run",
)
def build_sa_wps_file(
    run_id: int,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.build_sa_wps_file(
        db, organization_id, run_id, current_user.id if hasattr(current_user, "id") else None)


@router.get(
    "/compliance/saudi-arabia/wps-files/{wps_file_id}/observations",
    response_model=list[SaWpsObservationResponse], response_model_by_alias=True,
    summary="List the per-employee observations on one WPS file",
)
def list_sa_wps_observations(
    wps_file_id: int,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.list_sa_wps_observations(db, organization_id, wps_file_id)


@router.post(
    "/compliance/saudi-arabia/wps-files/{wps_file_id}/accepted", response_model=SaWpsFileResponse,
    response_model_by_alias=True,
    summary="Record that the WPS file was accepted",
)
def accept_sa_wps_file(
    wps_file_id: int,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.mark_sa_wps_file_accepted(db, organization_id, wps_file_id)


@router.post(
    "/compliance/saudi-arabia/wps-files/{wps_file_id}/rejected", response_model=SaWpsFileResponse,
    response_model_by_alias=True,
    summary="Record that the WPS file was rejected (reason required)",
)
def reject_sa_wps_file(
    wps_file_id: int,
    data: SaWpsRejectRequest,
    organization_id: int = Query(..., alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service
    return saudi_arabia_service.mark_sa_wps_file_rejected(db, organization_id, wps_file_id, data.reason)


@router.get(
    "/compliance/collective-agreements", response_model=List[CollectiveAgreementResponse], response_model_by_alias=True,
    summary="List governed collective-agreement definitions/assignments (ZP-SE-ENG-001 §9)",
)
def list_collective_agreements(
    country: str = Query("SE"),
    organization_id: Optional[int] = Query(None, alias="organizationId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service as payroll_service

    # ZP-PRIV B.1: agreement DEFINITIONS are platform content; an employer's
    # own assignments are tenant configuration (/api/payroll/compliance/
    # collective-agreements).
    if organization_id is not None:
        raise BadRequestException("Employer assignments are managed by the organization itself.")
    return payroll_service.list_collective_agreements(db, country, None)


@router.post(
    "/compliance/collective-agreements", response_model=CollectiveAgreementResponse, response_model_by_alias=True,
    summary="Create or edit a Draft collective-agreement version (no national default type exists)",
)
def upsert_collective_agreement(
    data: CollectiveAgreementUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.models import CollectiveAgreement

    if data.organizationId is not None:
        raise BadRequestException("Employer assignments are managed by the organization itself.")
    if data.id:
        row = db.query(CollectiveAgreement).filter(CollectiveAgreement.id == data.id).first()
        if row is not None and row.organization_id is not None:
            raise BadRequestException("Employer assignments are managed by the organization itself.")
    return payroll_service.upsert_collective_agreement(db, data, actor_id=current_user.id)


@router.post(
    "/compliance/collective-agreements/{agreement_id}/status", response_model=CollectiveAgreementResponse,
    response_model_by_alias=True,
    summary="Move a collective agreement through Draft → In Review → Approved → Active (four-eyes)",
)
def set_collective_agreement_status(
    agreement_id: int,
    data: CollectiveAgreementStatusUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.models import CollectiveAgreement

    row = db.query(CollectiveAgreement).filter(CollectiveAgreement.id == agreement_id).first()
    if row is None or row.organization_id is not None:
        # An employer's own assignment is not addressable from the platform.
        raise NotFoundException("CollectiveAgreement", agreement_id)
    return payroll_service.set_collective_agreement_status(db, agreement_id, data.status,
                                                           actor_id=current_user.id, reason=data.reason)


@router.get(
    "/compliance/singapore/statutory-summary", response_model=SgpStatutoryAdminSummaryResponse,
    summary="Read-only: point-in-time Singapore statutory configuration summary (CPF/SDL/SHG/FWL/LQS/PWM/IRAS/IR21/"
            "EZPay/report templates/readiness) — tenant-independent, writes nothing",
)
def get_singapore_statutory_summary(
    as_of: Optional[date] = Query(None, description="Point-in-time date (default: today)"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Only canonical (organization_id IS NULL) configuration and global
    reference data — never an organization's payroll records. Values missing
    from the persisted pack are NOT_CONFIGURED, never defaulted."""
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_sg_statutory_summary(db, as_of)


@router.get(
    "/compliance/jurisdictions/{country}/statutory-summary",
    summary="Read-only: a jurisdiction's statutory configuration / readiness summary (SG, HK) — the per-country URLs "
            "are aliases; each country's document keeps its own shape",
)
def get_jurisdiction_statutory_summary(
    country: str,
    as_of: Optional[date] = Query(None, description="Point-in-time date (Singapore; default: today)"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.payroll import jurisdiction_hooks, service as payroll_service

    code = (country or "").upper()
    if code == "SG":
        return SgpStatutoryAdminSummaryResponse.model_validate(payroll_service.get_sg_statutory_summary(db, as_of))
    if jurisdiction_hooks.has_module(code):
        return jurisdiction_hooks.call(code, "statutory_summary", db)
    raise NotFoundException("statutory summary", country)


@router.get(
    "/compliance/singapore/pwm-schedules", response_model=SgpPwmSchedulePageResponse,
    summary="Read-only, paginated: Singapore PWM overtime gross requirement schedule (statutory reference data)",
)
def list_singapore_pwm_schedules(
    sector: Optional[str] = Query(None),
    occupation_group: Optional[str] = Query(None),
    job_level: Optional[str] = Query(None),
    role_label: Optional[str] = Query(None, max_length=120, description="Exact MOM table heading"),
    effective_on: Optional[date] = Query(None, description="Rows in force on this date"),
    effective_from: Optional[date] = Query(None, description="Windows starting on or after this date"),
    effective_to: Optional[date] = Query(None, description="Windows ending on or before this date"),
    overtime_hours: Optional[int] = Query(None, ge=0, le=72),
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None, max_length=100),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_sg_pwm_schedules(
        db, sector=sector, occupation_group=occupation_group, job_level=job_level, role_label=role_label,
        effective_on=effective_on,
        effective_from=effective_from, effective_to=effective_to, overtime_hours=overtime_hours, status=status,
        search=search, skip=skip, limit=limit,
    )


@router.get(
    "/compliance/caribbean-jurisdictions",
    summary="Full Caribbean jurisdiction master (region-grouped), including Coming Soon entries — read-only, gates nothing",
)
def list_caribbean_jurisdictions(current_user=Depends(get_current_super_admin)):
    from app.core.caribbean_regions import list_caribbean_master

    return list_caribbean_master()


@router.get(
    "/compliance/engine-fallback-defaults",
    summary="Read-only: every hardcoded fallback value the payroll engine uses when no canonical/org rate exists",
)
def get_engine_fallback_defaults(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll.engine.fallback_registry import get_engine_fallback_inventory

    return get_engine_fallback_inventory()


@router.get(
    "/compliance/readiness",
    summary="Read-only: which organizations are actually ready for fail-fast validation, per jurisdiction — the audit that was missing before India's brief enablement attempt broke 35 tests",
)
def get_jurisdiction_readiness(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import service as payroll_service

    rows = []
    orgs = db.query(Organization).filter(Organization.is_active == True).all()  # noqa: E712
    for org in orgs:
        country = payroll_service._resolve_org_country(db, org.id)
        if not country:
            rows.append({
                "organizationId": org.id, "organizationName": org.organization_name,
                "country": None, "ready": False, "missingKeys": [], "missingSlabs": False,
                "reason": "No jurisdiction configured for this organization yet.",
            })
            continue
        readiness = payroll_service.check_jurisdiction_readiness(db, org.id, country)
        rows.append({
            "organizationId": org.id, "organizationName": org.organization_name,
            **readiness,
        })
    return {"organizations": rows}


@router.get(
    "/compliance/jurisdiction-summary",
    summary="One row per jurisdiction with real counts (tax/policy packs, statutory rates, orgs) — powers the jurisdiction card grid",
)
def get_jurisdiction_summary(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.super_admin import service as sa_service

    return sa_service.get_jurisdiction_summary(db)


@router.get(
    "/compliance/configurations",
    summary="Every organization's actual, currently-configured compliance setup (not the policy templates)",
)
def list_compliance_configurations(
    country: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import service as sa_service

    return sa_service.list_compliance_configurations(db, country=country, search=search)


@router.get(
    "/compliance/policies", response_model=List[JurisdictionPackResponse], response_model_by_alias=True,
    summary="Cross-jurisdiction compliance policy list (latest version per policy)",
)
def list_compliance_policies(
    country: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    packType: Optional[str] = Query(None, description="Filter to 'tax' or 'policy' packs"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_all_jurisdiction_packs(
        db, country=country, state=state, status=status, search=search, pack_type=packType,
    )


@router.put(
    "/compliance/policies", response_model=JurisdictionPackResponse, response_model_by_alias=True,
    summary="Create a policy, or a new version of an existing policy (identity/metadata never overwritten across versions)",
)
def upsert_compliance_policy(
    payload: JurisdictionPackUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_jurisdiction_pack(db, payload, actor_id=current_user.id)


@router.get(
    "/compliance/pack-health",
    summary="Read-only health check of every tax pack: Active pack per country, overlaps, exact-copy rows",
)
def get_compliance_pack_health(
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_compliance_pack_health(db)


@router.get(
    "/compliance/policies/{id}/overview",
    summary="Overview summary of one pack: lifecycle, configuration counts, regions, missing metadata",
)
def get_compliance_policy_overview(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_jurisdiction_pack_overview(db, id)


@router.get(
    "/compliance/policies/{pack_id}/versions", response_model=List[JurisdictionPackResponse], response_model_by_alias=True,
    summary="Full version history for one policy, oldest first",
)
def get_compliance_policy_versions(
    pack_id: str,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_jurisdiction_pack_versions(db, pack_id)


@router.put(
    "/compliance/policies/{id}/status", response_model=JurisdictionPackResponse, response_model_by_alias=True,
    summary="Activate/deactivate/retire a specific policy version",
)
def set_compliance_policy_status(
    id: int,
    payload: PolicyStatusUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_jurisdiction_pack_status(db, id, payload.status, actor_id=current_user.id,
                                                         reason=payload.reason)


@router.put(
    "/compliance/policies/{id}/approve", response_model=JurisdictionPackResponse, response_model_by_alias=True,
    summary="Record the calling Super Admin as this pack's approver (maker-checker: must differ from the last editor before Active)",
)
def approve_compliance_policy(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_jurisdiction_pack_approver(db, id, actor_id=current_user.id)


@router.get(
    "/compliance/policies/{id}/organizations", response_model=List[ApplicableOrganization],
    summary="Organizations currently assigned to this policy version",
)
def get_compliance_policy_organizations(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_pack_applicable_organizations(db, id)


@router.get(
    "/compliance/policies/{id}/eligible-organizations", response_model=List[ApplicableOrganization],
    summary="Organizations whose own jurisdiction matches this pack's, for the Assign picker",
)
def get_compliance_policy_eligible_organizations(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_organizations_eligible_for_pack(db, id)


# ── Super Admin UI completion (§19 gap-closure Part 11, 2026-09-09) ─────

@router.get(
    "/compliance/policies/{id}/impact-preview", response_model=JurisdictionPackImpactPreviewResponse, response_model_by_alias=True,
    summary="Which organizations/employees/scheduled runs would actually be affected before publishing this pack version",
)
def get_compliance_policy_impact_preview(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_jurisdiction_pack_impact_preview(db, id)


@router.get(
    "/compliance/policies/{id}/compare/{other_id}", response_model=JurisdictionPackDiffResponse, response_model_by_alias=True,
    summary="Rate-level diff between two versions of the same pack (Tax Year/Release Manager, gap-closure Plan Phase 4)",
)
def compare_compliance_policy_versions(
    id: int,
    other_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.diff_jurisdiction_pack_versions(db, id, other_id)


@router.put(
    "/compliance/policies/{id}/hotfix-activate", response_model=JurisdictionPackResponse, response_model_by_alias=True,
    summary="Emergency hotfix activation — bypasses the distinct-approver gate, requires an incident ID, always flagged for mandatory retrospective review",
)
def hotfix_activate_compliance_policy(
    id: int,
    payload: PackHotfixActivateRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.activate_jurisdiction_pack_hotfix(
        db, id, payload.incident_id, payload.justification, actor_id=current_user.id,
    )


@router.get(
    "/compliance/hotfix-activations", response_model=list[PackHotfixActivationResponse], response_model_by_alias=True,
    summary="List emergency hotfix activations, optionally filtered by review status",
)
def list_compliance_hotfix_activations(
    reviewed: Optional[bool] = None,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_pack_hotfix_activations(db, reviewed)


@router.put(
    "/compliance/hotfix-activations/{activation_id}/review", response_model=PackHotfixActivationResponse, response_model_by_alias=True,
    summary="Mark a hotfix activation as retrospectively reviewed",
)
def review_compliance_hotfix_activation(
    activation_id: int,
    payload: PackHotfixReviewRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.review_pack_hotfix_activation(db, activation_id, payload.review_notes, actor_id=current_user.id)


@router.get(
    "/compliance/rti-forms", response_model=list[RtiFormsSummaryEntry], response_model_by_alias=True,
    summary="Cross-org UK RTI filing summary (FPS/EPS/P45/P60) with submission tracking status",
)
def get_rti_forms_summary(
    organization_id: Optional[int] = None,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_rti_forms_summary(db, organization_id)


@router.post(
    "/compliance/test-certification/run", response_model=TestCertificationRunResponse, response_model_by_alias=True,
    summary="Run the golden-test harness for a jurisdiction now and record the result (UK/HMRC, or CA/CRA-RQ)",
)
def trigger_test_certification_run(
    data: TestCertificationRunRequest = Body(default=TestCertificationRunRequest()),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.run_golden_test_certification(
        db, jurisdiction_country=data.jurisdiction_country, actor_id=current_user.id,
    )


@router.get(
    "/compliance/test-certification/runs", response_model=list[TestCertificationRunResponse], response_model_by_alias=True,
    summary="Golden-test certification run history, newest first",
)
def list_test_certification_runs(
    limit: int = Query(20, ge=1, le=100),
    jurisdiction_country: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_test_certification_runs(db, limit, jurisdiction_country=jurisdiction_country)


@router.post(
    "/compliance/policies/{id}/assign", response_model=SuccessResponse,
    summary="Assign this policy version as the active compliance pack for the given organizations",
)
def assign_compliance_policy(
    id: int,
    payload: AssignPolicyRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    result = payroll_service.assign_pack_to_organizations(db, id, payload.organizationIds, actor_id=current_user.id)
    try:
        from app.modules.payroll.models import JurisdictionPack
        from app.services.email_service import (
            _get_org_contact_email, send_policy_assigned_to_organization_email,
        )
        pack = db.query(JurisdictionPack).filter(JurisdictionPack.id == id).first()
        pack_label = (pack.pack_id if pack else "") or f"policy #{id}"
        version = str(pack.version) if pack and pack.version is not None else ""
        country_label = ""
        if pack and pack.jurisdiction_country:
            country_label = {
                "US": "United States", "UK": "United Kingdom", "AU": "Australia",
                "DE": "Germany", "CA": "Canada", "IN": "India",
            }.get(str(pack.jurisdiction_country).upper(), str(pack.jurisdiction_country))
        from app.modules.communications.service import queue_email, repeatable_idempotency_key
        for org_id in payload.organizationIds:
            org_email = _get_org_contact_email(db, org_id)
            if not org_email:
                continue
            # Repeatable: the same pack can be re-assigned later (after another
            # pack was active); keyed on org + pack version within the window.
            queue_email(
                "super_admin", "payroll.compliance_policy_assigned", None, org_email,
                repeatable_idempotency_key(
                    org_id, "payroll.compliance_policy_assigned", org_email, None,
                    f"org:{org_id}", {"pack": id, "version": version},
                ),
                send_policy_assigned_to_organization_email, org_email, pack_label,
                send_kwargs=dict(version=version, country_label=country_label, organization_id=org_id),
                organization_id=org_id, actor_user_id=current_user.id, db=db,
            )
    except Exception as exc:  # pragma: no cover — notification never blocks the assignment
        import logging
        logging.getLogger("zoiko").warning(f"[super-admin] policy-assign emails failed for pack {id}: {exc}")
    if result["isTax"]:
        return {
            "message": f"Tax applied to {result['updated']} organization(s) — "
                       f"rates synced for {result['ratesSynced']} of them."
        }
    return {
        "message": f"Policy applied to {result['updated']} organization(s) — "
                   f"locked fields synced for {result['ratesSynced']} of them."
    }


# Hard-delete route intentionally removed (Production-Grade Refactor:
# Remove Hardcoded Payroll Fallbacks, Enforce Active Compliance Packs).
# Production compliance packs should never be permanently destroyed —
# use PUT /compliance/policies/{id}/status to Deactivate/Retire instead,
# which every resolver already treats as unresolvable (status=="Active" is
# the only status every pack-lookup function filters on). The underlying
# service function (payroll/service.py's hard_delete_jurisdiction_pack)
# is kept, unexposed, for one-off maintenance use only — see its own
# docstring before reintroducing a route to it.


# ── Report Templates (jurisdiction-wide, Super Admin-authored statutory
# report blueprints — separate from JurisdictionPack, since a report
# template has no rates/slabs/org-assignment) ────────────────────────────
# Reuses app.modules.payroll's ReportTemplate model/schemas/service
# functions directly, exactly like the /compliance/policies/* block above
# reuses JurisdictionPack — no parallel model or business logic here.

@router.get(
    "/report-templates", response_model=List[ReportTemplateResponse], response_model_by_alias=True,
    summary="Cross-jurisdiction report template list (latest version per template)",
)
def list_report_templates(
    country: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    reportingYear: Optional[str] = Query(None),
    reportType: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    includeStates: bool = Query(False, description="With a country and no state, also return its state-level templates"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    rows = payroll_service.list_report_templates(
        db, country=country, state=state, reporting_year=reportingYear, report_type=reportType,
        status=status, search=search, include_states=includeStates,
    )
    # Per request, for the calling Super Admin; a transient attribute, never stored.
    # No user (a direct call, e.g. a test) = no actor: the actor-dependent
    # four-eyes rule then simply does not apply to the dry run.
    actor_id = getattr(current_user, "id", None)
    for row in rows:
        row.activation_readiness = payroll_service.report_template_list_readiness(db, row, actor_id)
    return rows


@router.get(
    "/report-templates/available-components", response_model=List[AvailableComponentItem],
    summary="Components a report of this type may have — never a generic unrelated dropdown",
)
def get_available_report_components(
    reportType: str = Query(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_available_report_components(reportType)


@router.get(
    "/report-templates/available-data-fields", response_model=List[AvailableDataFieldItem],
    summary="Real, already-computed data fields a template field may map to for this jurisdiction — never free-typed",
)
def get_available_report_data_fields(
    jurisdictionCountry: str = Query(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_available_report_data_fields(jurisdictionCountry)


# NOTE: the filing-calendar list route (a literal "filing-calendar" path
# segment) is registered here, BEFORE "/report-templates/{id}" below —
# FastAPI/Starlette matches routes in registration order, and an {id}
# route registered first would swallow "filing-calendar" as an attempted
# integer id, producing a 422 instead of ever reaching this handler
# (found and fixed during the Super Admin stabilization audit). See the
# "Statutory Filing Calendar" section further down for the rest of this
# resource's endpoints (PUT/status), which don't collide with {id}.
@router.get(
    "/report-templates/filing-calendar", response_model=List[FilingCalendarResponse], response_model_by_alias=True,
    summary="List statutory filing-calendar entries",
)
def list_filing_calendar_entries(
    country: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    reportType: Optional[str] = Query(None),
    reportingYear: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_filing_calendar(
        db, country=country, state=state, report_type=reportType, reporting_year=reportingYear, status=status,
    )


@router.get(
    "/report-templates/{id}", response_model=ReportTemplateResponse, response_model_by_alias=True,
    summary="Full template detail with nested components and fields",
)
def get_report_template_detail(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    detail = payroll_service.get_report_template_detail(db, id)
    # Full readiness (a pure dry run of the status change's checks), computed
    # per request for the calling Super Admin — never cached across users.
    detail["activation_readiness"] = payroll_service.report_template_activation_readiness(
        db, payroll_service.get_report_template(db, id), getattr(current_user, "id", None))
    return detail


@router.put(
    "/report-templates", response_model=ReportTemplateResponse, response_model_by_alias=True,
    summary="Create a report template, or a new version of an existing one",
)
def upsert_report_template(
    payload: ReportTemplateUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_report_template(db, payload, actor_id=current_user.id)


@router.get(
    "/report-templates/by-key/{template_key}/versions", response_model=List[ReportTemplateResponse], response_model_by_alias=True,
    summary="Full version history for one report template, oldest first",
)
def get_report_template_versions(
    template_key: str,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_report_template_versions(db, template_key)


@router.put(
    "/report-templates/{id}/status", response_model=ReportTemplateResponse, response_model_by_alias=True,
    summary="Advance/supersede a report template's lifecycle status",
)
def set_report_template_status(
    id: int,
    payload: ReportTemplateStatusUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_report_template_status(db, id, payload.status, actor_id=current_user.id,
                                                      reason=payload.reason)


@router.put(
    "/report-templates/{id}/approve", response_model=ReportTemplateResponse, response_model_by_alias=True,
    summary="Record the calling Super Admin as this template's approver (maker-checker: must differ from the last editor before Published/Active)",
)
def approve_report_template(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_report_template_approver(db, id, actor_id=current_user.id)


@router.get(
    "/report-templates/{id}/audit", response_model=List[TaxConfigurationAuditResponse], response_model_by_alias=True,
    summary="Audit trail for one report template",
)
def get_report_template_audit(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    rows = payroll_service.get_report_template_audit(db, id)
    names = payroll_service.audit_actor_names(db, (r.actor_id for r in rows))
    for row in rows:                       # transient display attribute, never stored
        row.actor_name = names.get(row.actor_id)
    return rows


@router.delete(
    "/report-templates/{id}", response_model=SuccessResponse,
    summary="Permanently delete a report template — only allowed with no generated-report history and not Published/Active",
)
def hard_delete_report_template(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    result = payroll_service.hard_delete_report_template(db, id, actor_id=current_user.id)
    return {"message": f"{result['templateKey']} v{result['version']} permanently deleted."}


@router.put(
    "/report-templates/{template_id}/components", response_model=ReportTemplateComponentResponse, response_model_by_alias=True,
    summary="Add or update a component on a report template",
)
def upsert_report_template_component(
    template_id: int,
    payload: ReportTemplateComponentUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_report_component(db, template_id, payload, actor_id=current_user.id)


@router.delete(
    "/report-templates/components/{component_id}", response_model=SuccessResponse,
    summary="Remove a component (and its fields) from a report template",
)
def delete_report_template_component(
    component_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    payroll_service.delete_report_component(db, component_id, actor_id=current_user.id)
    return {"message": "Component deleted."}


@router.put(
    "/report-templates/components/{component_id}/fields", response_model=ReportTemplateFieldResponse, response_model_by_alias=True,
    summary="Add or update a field on a report template component (source_column validated against the real-data allow-list)",
)
def upsert_report_template_field(
    component_id: int,
    payload: ReportTemplateFieldUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_report_field(db, component_id, payload, actor_id=current_user.id)


@router.delete(
    "/report-templates/fields/{field_id}", response_model=SuccessResponse,
    summary="Remove a field from a report template component",
)
def delete_report_template_field(
    field_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    payroll_service.delete_report_field(db, field_id, actor_id=current_user.id)
    return {"message": "Field deleted."}


# ── Statutory Filing Calendar (jurisdiction-wide; Super Admin-authored) ──
# A genuinely new asset — Organizations read this to know when a report is
# actually due (e.g. India Form 138's Q1-Q4 dates); never hardcoded
# client-side. The GET list route lives earlier in this file (before
# "/report-templates/{id}") to avoid the route-ordering collision fixed
# during the Super Admin stabilization audit — only the PUT routes remain
# here.

@router.put(
    "/report-templates/filing-calendar", response_model=FilingCalendarResponse, response_model_by_alias=True,
    summary="Create or correct a filing-calendar entry (a correction is a new version, never an edit of a published due date)",
)
def upsert_filing_calendar_entry(
    payload: FilingCalendarUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_filing_calendar_entry(db, payload, actor_id=current_user.id)


@router.put(
    "/report-templates/filing-calendar/{id}/status", response_model=FilingCalendarResponse, response_model_by_alias=True,
    summary="Advance/supersede a filing-calendar entry's lifecycle status",
)
def set_filing_calendar_entry_status(
    id: int,
    payload: FilingCalendarStatusUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_filing_calendar_status(db, id, payload.status, actor_id=current_user.id)


# ── India: Salary TDS / Forms status (gap-closure Phase F, 2026-09-11) ──
# Thin Super-Admin-authenticated pass-throughs over the EXISTING org-
# scoped list functions (list_salary_tds_declarations/list_salary_tds_
# claims/get_generated_reports — all built in earlier phases, zero new
# business logic here) — the org-facing payroll_router versions derive
# their organization scope from current_user.organization_id, which a
# Super Admin token has no meaningful value for (a Super Admin isn't a
# member of any one organization). These three let a Super Admin pick
# ANY organization (organizationId, required — same "cross-org view via
# an explicit org filter" shape as finance_overview/finance_summary
# above) to see that org's Form 122/123/124/130/138 status, instead of
# duplicating the underlying query logic.

@router.get(
    "/india/salary-tds-declarations", response_model=List[SalaryTdsDeclarationResponse], response_model_by_alias=True,
    summary="Cross-org view: an organization's Form 122 salary TDS declarations",
)
def super_admin_list_india_salary_tds_declarations(
    organizationId: int = Query(...),
    taxYear: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_salary_tds_declarations(db, organizationId, tax_year=taxYear)


@router.get(
    "/india/salary-tds-claims", response_model=List[SalaryTdsClaimResponse], response_model_by_alias=True,
    summary="Cross-org view: an organization's Form 124 salary TDS claims",
)
def super_admin_list_india_salary_tds_claims(
    organizationId: int = Query(...),
    taxYear: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_salary_tds_claims(db, organizationId, tax_year=taxYear)


@router.get(
    "/india/forms", response_model=List[GeneratedReportResponse], response_model_by_alias=True,
    summary="Cross-org view: an organization's generated India Form 122/123/124/130/138 reports",
)
def super_admin_list_india_forms(
    organizationId: int = Query(...),
    reportType: Optional[str] = Query(None, description="FORM_122 | FORM_123 | FORM_124 | FORM_130 | FORM_138"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_generated_reports(db, organizationId, report_type=reportType)


# ── Canonical Tax Configuration (government-mandated values; Super Admin-only) ──
# organization_id IS NULL rows on payroll_tax_slabs/payroll_contribution_rates —
# the single source of truth these tax packs' rules resolve to. Org-scoped
# rows (what the engine actually reads) are populated FROM these via
# sync_org_rates_from_canonical (Milestone 2) — not duplicated tables.

@router.get(
    "/compliance/tax-configuration/slabs", response_model=List[CanonicalTaxSlabResponse], response_model_by_alias=True,
    summary="List canonical tax slabs for a pack or country",
)
def list_canonical_tax_slabs(
    jurisdictionPackId: Optional[int] = Query(None),
    country: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_canonical_tax_slabs(db, jurisdiction_pack_id=jurisdictionPackId, country=country)


@router.put(
    "/compliance/tax-configuration/slabs", response_model=CanonicalTaxSlabResponse, response_model_by_alias=True,
    summary="Create or update a canonical tax slab row (Super Admin only)",
)
def upsert_canonical_tax_slab(
    payload: CanonicalTaxSlabUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_canonical_tax_slab(db, payload, actor_id=current_user.id)


@router.delete(
    "/compliance/tax-configuration/slabs/{id}", response_model=SuccessResponse,
    summary="Permanently delete a canonical tax slab row (Super Admin only)",
)
def delete_canonical_tax_slab(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    payroll_service.delete_canonical_tax_slab(db, id, actor_id=current_user.id)
    return {"message": "Tax slab deleted."}


@router.get(
    "/compliance/tax-configuration/contribution-rates", response_model=List[CanonicalContributionRateResponse], response_model_by_alias=True,
    summary="List canonical contribution rates for a pack or country",
)
def list_canonical_contribution_rates(
    jurisdictionPackId: Optional[int] = Query(None),
    country: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_canonical_contribution_rates(db, jurisdiction_pack_id=jurisdictionPackId, country=country)


@router.put(
    "/compliance/tax-configuration/contribution-rates", response_model=CanonicalContributionRateResponse, response_model_by_alias=True,
    summary="Create or update a canonical contribution rate row (Super Admin only)",
)
def upsert_canonical_contribution_rate(
    payload: CanonicalContributionRateUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_canonical_contribution_rate(db, payload, actor_id=current_user.id)


@router.delete(
    "/compliance/tax-configuration/contribution-rates/{id}", response_model=SuccessResponse,
    summary="Permanently delete a canonical contribution rate row (Super Admin only)",
)
def delete_canonical_contribution_rate(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    payroll_service.delete_canonical_contribution_rate(db, id, actor_id=current_user.id)
    return {"message": "Contribution rate deleted."}


@router.post(
    "/compliance/tax-configuration/state-import", response_model=JurisdictionPackResponse, response_model_by_alias=True,
    summary="Bulk-import a brand-new US state's full bracket table + standard deduction as a new Draft pack (Super Admin only)",
)
def bulk_import_state_tax_pack(
    payload: BulkStateTaxImportRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.bulk_import_state_tax_pack(
        db,
        jurisdiction_state=payload.jurisdictionState,
        version=payload.version,
        pack_id=payload.packId,
        effective_from=payload.effectiveFrom,
        source_document_id=payload.sourceDocumentId,
        bracket_rows=[r.model_dump() for r in payload.bracketRows],
        standard_deduction_rows=[r.model_dump() for r in payload.standardDeductionRows],
        actor_id=current_user.id,
    )


@router.get(
    "/compliance/tax-configuration/audit", response_model=List[TaxConfigurationAuditResponse], response_model_by_alias=True,
    summary="Audit trail for canonical tax configuration changes",
)
def list_tax_configuration_audit(
    jurisdictionPackId: Optional[int] = Query(None),
    entityType: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    # ZP-PRIV B.1: platform configuration entries only - tenant/worker
    # audit rows (employee profiles, payslip corrections, ...) never leave
    # the tenant plane.
    return payroll_service.list_tax_configuration_audit(
        db, jurisdiction_pack_id=jurisdictionPackId, entity_type=entityType, platform_only=True)


@router.get(
    "/compliance/active-tax-configuration", response_model=ActiveTaxConfigurationResponse, response_model_by_alias=True,
    summary="Read-only: the canonical rates/slabs from whichever tax pack is currently Active for this jurisdiction",
)
def get_active_tax_configuration(
    country: str = Query(...),
    state: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_active_tax_configuration_for_display(db, country, state=state)


# ── US: Employer-Specific Tax Profiles (SUI and similar) ─────────────────
# Tenant-specific, agency-assigned rates — NOT canonical ContributionRate
# data (see EmployerTaxProfile's model docstring). Managed here (Super
# Admin / Tax Ops), not by the org itself, since entering these requires
# the agency's rate notice as evidence — the same reasoning the standard's
# §11.1 "SUI Employer Rates" Super Admin module is built around.

@router.get(
    "/compliance/employer-tax-profiles", response_model=List[EmployerTaxProfileResponse], response_model_by_alias=True,
    summary="List employer-specific tax profiles (SUI and similar), optionally filtered",
)
def list_employer_tax_profiles(
    organizationId: Optional[int] = Query(None),
    jurisdictionId: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_employer_tax_profiles(db, organization_id=organizationId, jurisdiction_id=jurisdictionId)


@router.put(
    "/compliance/employer-tax-profiles", response_model=EmployerTaxProfileResponse, response_model_by_alias=True,
    summary="Create or update an employer-specific tax profile (Super Admin only)",
)
def upsert_employer_tax_profile(
    payload: EmployerTaxProfileUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_employer_tax_profile(db, payload, actor_id=current_user.id)


# ── France: employer identity / PAS / establishment rate packs ───────────
# Authority-supplied data (SIREN identity, DGFiP PAS rates, Urssaf AT/MP
# decisions, governed effectif) — Super Admin / connector-managed exactly
# as §11's panels C/D; the org itself only opens DSN filings (payroll
# router /payroll/france/*).


def _france_organization_id(organizationId: int = Query(...), db: Session = Depends(get_db)) -> int:
    """Validates the France endpoints' organizationId: must exist and be a
    France (FR) organization — see payroll_service.require_france_organization."""
    from app.modules.payroll import service as payroll_service

    payroll_service.require_france_organization(db, organizationId)
    return organizationId


@router.get(
    "/compliance/france/employer-profile", response_model=EmployerFranceProfileResponse, response_model_by_alias=True,
    summary="Read a France employer profile (Super Admin only)",
)
def get_employer_france_profile(
    organizationId: int = Depends(_france_organization_id),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_employer_france_profile(db, organizationId)


@router.put(
    "/compliance/france/employer-profile", response_model=EmployerFranceProfileResponse, response_model_by_alias=True,
    summary="Create or update a France employer profile (FR §11 panels C/D; authority-held write-once facts are not payload-editable)",
)
def upsert_employer_france_profile(
    organizationId: int = Depends(_france_organization_id),
    payload: EmployerFranceProfileUpsert = Body(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_employer_france_profile(db, organizationId, payload, actor_id=current_user.id)


@router.post(
    "/compliance/france/effectif", response_model=EmployerFranceProfileResponse, response_model_by_alias=True,
    summary="Record a governed annual France effectif with threshold history (FR-015/FR-036)",
)
def record_france_effectif(
    organizationId: int = Depends(_france_organization_id),
    payload: FranceEffectifRecord = Body(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.record_france_effectif(db, organizationId, payload, actor_id=current_user.id)


@router.put(
    "/compliance/france/establishment-rate-packs",
    response_model=FranceEstablishmentRatePackResponse, response_model_by_alias=True,
    summary="Append a France establishment (SIRET) rate pack period row (FR-002/FR-013); Jan/Jul history is never rewritten",
)
def upsert_france_establishment_rate_pack(
    organizationId: int = Depends(_france_organization_id),
    payload: FranceEstablishmentRatePackUpsert = Body(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_france_establishment_rate_pack(db, organizationId, payload, actor_id=current_user.id)


@router.get(
    "/compliance/france/establishment-rate-packs",
    response_model=List[FranceEstablishmentRatePackResponse], response_model_by_alias=True,
    summary="List France establishment rate packs, optionally by SIRET",
)
def list_france_establishment_rate_packs(
    organizationId: int = Depends(_france_organization_id),
    siret: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_france_establishment_rate_packs(db, organizationId, siret=siret)


@router.post(
    "/compliance/france/pas-rates", response_model=FrancePASRateResponse, response_model_by_alias=True,
    summary="Ingest a France PAS rate (FR-008/FR-010): PERSONALIZED is DGFiP CRM supply with provenance; NEUTRAL carries no percentage",
)
def ingest_france_pas_rate(
    organizationId: int = Depends(_france_organization_id),
    payload: FrancePASRateUpsert = Body(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.ingest_france_pas_rate(db, organizationId, payload, actor_id=current_user.id)


@router.get(
    "/compliance/france/pas-rates", response_model=List[FrancePASRateResponse], response_model_by_alias=True,
    summary="List France PAS rates (read-only; corrections keep lineage, never overwrite)",
)
def list_france_pas_rates(
    organizationId: int = Depends(_france_organization_id),
    employeeId: Optional[int] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_france_pas_rates(db, organizationId, employee_id=employeeId)


@router.get(
    "/compliance/france/dsn-submissions", response_model=List[FranceDsnSubmissionResponse], response_model_by_alias=True,
    summary="Inspect an organization's France DSN submissions (transport/CRM diagnostics view)",
)
def list_france_dsn_submissions(
    organizationId: int = Depends(_france_organization_id),
    status: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_france_dsn_submissions(db, organizationId, status)


@router.get(
    "/compliance/france/dsn-outbox", response_model=List[FranceDsnOutboxItemResponse], response_model_by_alias=True,
    summary="Inspect an organization's France DSN outbox items (transport diagnostics view)",
)
def list_france_dsn_outbox_items(
    organizationId: int = Depends(_france_organization_id),
    submissionId: Optional[int] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_france_dsn_outbox_items(db, organizationId, submission_id=submissionId)


@router.get(
    "/compliance/france/readiness",
    summary="France launch readiness for an organization (FR §11 gate H + FR-031 dry-run)",
)
def get_france_readiness(
    organizationId: int = Depends(_france_organization_id),
    for_period: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_france_readiness(db, organizationId, for_period=for_period)


@router.post(
    "/compliance/france/effectif/corrections", response_model=EmployerFranceProfileResponse, response_model_by_alias=True,
    summary="Correct an already-recorded France effectif year (prior value kept in that year's history)",
)
def correct_france_effectif(
    organizationId: int = Depends(_france_organization_id),
    payload: FranceEffectifCorrection = Body(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.correct_france_effectif(db, organizationId, payload, actor_id=current_user.id)


@router.get(
    "/compliance/france/establishments", response_model=List[FranceEstablishmentResponse], response_model_by_alias=True,
    summary="List an organization's France establishments (SIRET registry, FR §11 panel B)",
)
def list_france_establishments(
    organizationId: int = Depends(_france_organization_id),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_france_establishments(db, organizationId)


@router.post(
    "/compliance/france/establishments", response_model=FranceEstablishmentResponse, response_model_by_alias=True,
    summary="Register a France establishment (SIRET)",
)
def create_france_establishment(
    organizationId: int = Depends(_france_organization_id),
    payload: FranceEstablishmentUpsert = Body(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_france_establishment(db, organizationId, payload, actor_id=current_user.id)


@router.put(
    "/compliance/france/establishments/{establishment_id}", response_model=FranceEstablishmentResponse,
    response_model_by_alias=True,
    summary="Update or deactivate a France establishment (its SIRET is immutable)",
)
def update_france_establishment(
    establishment_id: int,
    organizationId: int = Depends(_france_organization_id),
    payload: FranceEstablishmentUpsert = Body(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_france_establishment(
        db, organizationId, payload, establishment_id=establishment_id, actor_id=current_user.id,
    )


@router.patch(
    "/compliance/france/establishment-rate-packs/{pack_id}",
    response_model=FranceEstablishmentRatePackResponse, response_model_by_alias=True,
    summary="Edit a France rate-pack period that has not started yet (in-force periods are append-only)",
)
def update_france_establishment_rate_pack(
    pack_id: int,
    organizationId: int = Depends(_france_organization_id),
    payload: FranceEstablishmentRatePackUpdate = Body(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.update_france_establishment_rate_pack(
        db, organizationId, pack_id, payload, actor_id=current_user.id,
    )


@router.post(
    "/compliance/france/establishment-rate-packs/{pack_id}/close",
    response_model=FranceEstablishmentRatePackResponse, response_model_by_alias=True,
    summary="Close an open France rate-pack period",
)
def close_france_establishment_rate_pack(
    pack_id: int,
    organizationId: int = Depends(_france_organization_id),
    payload: FranceRatePackClose = Body(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.close_france_establishment_rate_pack(
        db, organizationId, pack_id, payload, actor_id=current_user.id,
    )


@router.post(
    "/compliance/france/packs/{pack_id}/load-statutory-defaults",
    summary="Fill a France tax pack's missing statutory rows from the 2026 content catalog (insert-only, editable packs only)",
)
def load_france_statutory_defaults(
    pack_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.load_france_statutory_defaults(db, pack_id, actor_id=current_user.id)


@router.post(
    "/compliance/france/go-live",
    summary="Mark France payroll LIVE for an organization (only when every computed readiness check passes)",
)
def set_france_live(
    organizationId: int = Depends(_france_organization_id),
    payload: FranceGoLiveRequest = Body(default_factory=FranceGoLiveRequest),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_france_live(db, organizationId, payload, actor_id=current_user.id)


# ── Ireland: RPN (Revenue Payroll Notification) ingestion (ZP-IE-ENG-001) ──────
# The RPN is the frozen authority instruction for Irish PAYE/USC/PRSI/LPT.
# Content-addressed by raw_hash so historical payrolls are reproducible from
# the exact snapshot in force (IE-022/IE-033/IE-045).


def _ireland_organization_id(organizationId: int = Query(...), db: Session = Depends(get_db)) -> int:
    """Validates the Ireland endpoints' organizationId: must exist and be an
    Ireland (IE) organization - see payroll_service.require_ireland_organization."""
    from app.modules.payroll import service as payroll_service
    payroll_service.require_ireland_organization(db, organizationId)
    return organizationId


@router.post(
    "/compliance/ireland/rpn-snapshots",
    response_model=IrelandRpnSnapshotResponse,
    response_model_by_alias=True,
    summary="Ingest a frozen Revenue Payroll Notification for an Irish employee (Super Admin only)",
)
def upsert_ireland_rpn_snapshot(
    organizationId: int = Depends(_ireland_organization_id),
    payload: IrelandRpnSnapshotUpsert = Body(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    return payroll_service.upsert_ie_rpn_snapshot(
        db=db,
        organization_id=organizationId,
        employee_id=payload.employeeId,
        rpn_number=payload.rpnNumber,
        issued_at=payload.issuedAt,
        tax_year=payload.taxYear,
        calculation_basis=payload.calculationBasis,
        ppsn_supplied=payload.ppsnSupplied,
        standard_rate_band=payload.standardRateBand,
        tax_credit=payload.taxCredit,
        standard_rate_band_period=payload.standardRateBandPeriod,
        tax_credit_period=payload.taxCreditPeriod,
        previous_taxable_pay_ytd=payload.previousTaxablePayYtd,
        previous_pay_ytd=payload.previousPayYtd,
        periods_elapsed=payload.periodsElapsed,
        lpt_instructed=payload.lptInstructed,
        lpt_rate_pct=payload.lptRatePct,
        emergency_tax_credit_weekly=payload.emergencyTaxCreditWeekly,
        raw_hash=payload.rawHash,
        raw_payload=payload.rawPayload,
        statutory_profile_id=payload.statutoryProfileId,
    )


@router.get(
    "/compliance/ireland/rpn-snapshots",
    response_model=List[IrelandRpnSnapshotResponse],
    response_model_by_alias=True,
    summary="List RPN snapshots for an Irish organization/employee (Super Admin only)",
)
def list_ireland_rpn_snapshots(
    organizationId: int = Depends(_ireland_organization_id),
    employeeId: Optional[int] = Query(None, alias="employeeId"),
    taxYear: Optional[str] = Query(None, alias="taxYear"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    query = db.query(payroll_service.IrelandRpnSnapshot).filter(
        payroll_service.IrelandRpnSnapshot.organization_id == organizationId
    )
    if employeeId is not None:
        query = query.filter(payroll_service.IrelandRpnSnapshot.employee_id == employeeId)
    if taxYear is not None:
        query = query.filter(payroll_service.IrelandRpnSnapshot.tax_year == taxYear)
    return query.order_by(payroll_service.IrelandRpnSnapshot.issued_at.desc()).all()


@router.delete(
    "/compliance/ireland/rpn-snapshots/{snapshot_id}",
    response_model=SuccessResponse,
    summary="Delete an RPN snapshot (Super Admin only) — use with extreme caution; only for test data cleanup",
)
def delete_ireland_rpn_snapshot(
    snapshot_id: int,
    organizationId: int = Depends(_ireland_organization_id),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    row = db.query(payroll_service.IrelandRpnSnapshot).filter(
        payroll_service.IrelandRpnSnapshot.id == snapshot_id,
        payroll_service.IrelandRpnSnapshot.organization_id == organizationId,
    ).first()
    if not row:
        from app.core.exceptions import NotFoundException
        raise NotFoundException(f"RPN snapshot {snapshot_id} not found.")
    db.delete(row)
    db.commit()
    return {"message": "RPN snapshot deleted."}


# ── Ireland Revenue Integration (ZP-IE-ENG-001 WP2) — NOT EXPOSED ─────────
# Real-time payroll submission, monthly return reconciliation and payment
# tracking (IE-022/IE-026/IE-027) have no endpoints, because they have no
# implementation to call: the service layer lost these functions on 2026-09-28
# along with the payroll_ie_revenue_submissions /
# payroll_ie_revenue_monthly_returns tables they depended on, and there is no
# ROS transport behind them. See the matching note in
# app/modules/payroll/service.py.
#
# These routes are deliberately absent rather than stubbed. A submit endpoint
# that returns 200 without Revenue having received anything is worse than a
# 404: an operator would believe a filing obligation had been met. The RPN
# snapshot routes above are unaffected and remain live.


@router.delete(
    "/compliance/employer-tax-profiles/{id}", response_model=SuccessResponse,
    summary="Permanently delete an employer-specific tax profile (Super Admin only)",
)
def delete_employer_tax_profile(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    payroll_service.delete_employer_tax_profile(db, id, actor_id=current_user.id)
    return {"message": "Employer tax profile deleted."}


# ── Germany: Accident Insurance Profile maker-checker (Phase 8AJ, 2nd pass)
# Separate from EmployerTaxProfile above — see
# models.GermanyAccidentInsuranceProfile's own docstring. Same
# Super-Admin-only security tier; organization-scoped (unlike every
# other Germany registry, all global) because accident insurance is
# carrier/employer-specific (spec DE-D06).

@router.get(
    "/compliance/germany/accident-insurance-profiles",
    response_model=List[GermanyAccidentInsuranceProfileResponse], response_model_by_alias=True,
    summary="List Germany accident-insurance profiles, optionally filtered by organization",
)
def list_germany_accident_insurance_profiles(
    organizationId: Optional[int] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_germany_accident_insurance_profiles(db, organization_id=organizationId)


@router.get(
    "/compliance/germany/accident-insurance-profiles/{id}",
    response_model=GermanyAccidentInsuranceProfileResponse, response_model_by_alias=True,
    summary="Get a single Germany accident-insurance profile",
)
def get_germany_accident_insurance_profile(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_germany_accident_insurance_profile_by_id(db, id)


@router.post(
    "/compliance/germany/accident-insurance-profiles",
    response_model=GermanyAccidentInsuranceProfileResponse, response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
    summary="Record a new DRAFT Germany accident-insurance profile version for one organization",
)
def create_germany_accident_insurance_profile(
    payload: GermanyAccidentInsuranceProfileCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.create_germany_accident_insurance_profile_record(db, payload, actor_id=current_user.id)


@router.put(
    "/compliance/germany/accident-insurance-profiles/{id}/approve",
    response_model=GermanyAccidentInsuranceProfileResponse, response_model_by_alias=True,
    summary="Record that the calling Super Admin approves this accident-insurance profile",
)
def approve_germany_accident_insurance_profile(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_germany_accident_insurance_profile_approver(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/accident-insurance-profiles/{id}/status",
    response_model=GermanyAccidentInsuranceProfileResponse, response_model_by_alias=True,
    summary="Advance a Germany accident-insurance profile's lifecycle status",
)
def set_germany_accident_insurance_profile_status(
    id: int,
    status_value: str = Query(..., alias="status"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_germany_accident_insurance_profile_status(db, id, status_value, actor_id=current_user.id)


# ── US: Cross-State Reciprocity ───────────────────────────────────────────

@router.get(
    "/compliance/reciprocity-rules", response_model=List[ReciprocityRuleResponse], response_model_by_alias=True,
    summary="List all cross-state reciprocity agreements",
)
def list_reciprocity_rules(
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_reciprocity_rules(db)


@router.put(
    "/compliance/reciprocity-rules", response_model=ReciprocityRuleResponse, response_model_by_alias=True,
    summary="Create or update a cross-state reciprocity agreement (Super Admin only)",
)
def upsert_reciprocity_rule(
    payload: ReciprocityRuleUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_reciprocity_rule(db, payload, actor_id=current_user.id)


@router.delete(
    "/compliance/reciprocity-rules/{id}", response_model=SuccessResponse,
    summary="Permanently delete a cross-state reciprocity agreement (Super Admin only)",
)
def delete_reciprocity_rule(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    payroll_service.delete_reciprocity_rule(db, id, actor_id=current_user.id)
    return {"message": "Reciprocity rule deleted."}


# ── US: Locality (county/municipal/school-district) Tax Rates ────────────
# Manually-entered, same pattern as Employer Tax Profiles above (no
# licensed geocoding provider is wired up — Tax Ops types in a real
# published rate against a known locality code, evidenced optionally by a
# SourceArtifact). See service.py's get_locality_rate.

@router.get(
    "/compliance/locality-rates", response_model=List[LocalityRateResponse], response_model_by_alias=True,
    summary="List locality tax rates for a country/state",
)
def list_locality_rates(
    country: str = Query("US"),
    state: str = Query(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_locality_rates(db, country, state)


@router.put(
    "/compliance/locality-rates", response_model=LocalityRateResponse, response_model_by_alias=True,
    summary="Create or update a locality tax rate (Super Admin only)",
)
def upsert_locality_rate(
    payload: LocalityRateUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_locality_rate(db, payload, actor_id=current_user.id)


@router.delete(
    "/compliance/locality-rates/{id}", response_model=SuccessResponse,
    summary="Permanently delete a locality tax rate (Super Admin only)",
)
def delete_locality_rate(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    payroll_service.delete_locality_rate(db, id, actor_id=current_user.id)
    return {"message": "Locality rate deleted."}


# ── US: Locality Dataset Manager (gap-closure Plan Phase 3, 2026-09-14) ──
# The full Draft/Staged/Active/Retired import/diff/stage/approve/activate/
# rollback workflow ZP-TAX-US-2026-001 §10/§11.1 requires, alongside (not
# replacing) the manual-entry endpoints just above.

def _dataset_to_response(dataset, rate_count: int = None) -> dict:
    resp = LocalityDatasetResponse.model_validate(dataset)
    if rate_count is not None:
        resp = resp.model_copy(update={"rateCount": rate_count})
    return resp


@router.get(
    "/compliance/locality-datasets", response_model=List[LocalityDatasetResponse], response_model_by_alias=True,
    summary="List all locality datasets (any status) for a country/state",
)
def list_locality_datasets(
    country: str = Query("US"),
    state: str = Query(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    datasets = payroll_service.list_locality_datasets(db, country, state)
    return [_dataset_to_response(d, rate_count=len(payroll_service.list_locality_dataset_rates(db, d.id))) for d in datasets]


@router.get(
    "/compliance/locality-datasets/{id}/rates", response_model=List[LocalityRateResponse], response_model_by_alias=True,
    summary="Inspect the rate rows within one locality dataset",
)
def get_locality_dataset_rates(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    payroll_service.get_locality_dataset(db, id)  # 404s if not found
    return payroll_service.list_locality_dataset_rates(db, id)


@router.post(
    "/compliance/locality-datasets/import", response_model=LocalityDatasetResponse, response_model_by_alias=True,
    summary="Bulk-import a new Draft locality dataset (Super Admin only)",
)
def import_locality_dataset(
    payload: LocalityDatasetImportRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    dataset = payroll_service.import_locality_dataset(
        db, payload.jurisdictionCountry, payload.jurisdictionState, payload.version,
        [r.model_dump() for r in payload.rows],
        effective_from=payload.effectiveFrom, source_document_id=payload.sourceDocumentId,
        actor_id=current_user.id,
    )
    return _dataset_to_response(dataset, rate_count=len(payload.rows))


@router.get(
    "/compliance/locality-datasets/{id}/diff", response_model=LocalityDatasetDiffResponse, response_model_by_alias=True,
    summary="Diff a dataset's rows against the currently Active dataset for its jurisdiction",
)
def diff_locality_dataset(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.diff_locality_dataset(db, id)


@router.put(
    "/compliance/locality-datasets/{id}/stage", response_model=LocalityDatasetResponse, response_model_by_alias=True,
    summary="Draft -> Staged (Super Admin only)",
)
def stage_locality_dataset(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.stage_locality_dataset(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/locality-datasets/{id}/approve", response_model=LocalityDatasetResponse, response_model_by_alias=True,
    summary="Record the calling Super Admin as this dataset's approver (maker-checker: must differ from whoever imported it)",
)
def approve_locality_dataset(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.approve_locality_dataset(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/locality-datasets/{id}/activate", response_model=LocalityDatasetResponse, response_model_by_alias=True,
    summary="Staged -> Active, retiring the jurisdiction's previous Active dataset (Super Admin only)",
)
def activate_locality_dataset(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.activate_locality_dataset(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/locality-datasets/{id}/rollback", response_model=LocalityDatasetResponse, response_model_by_alias=True,
    summary="Reactivate a Retired dataset, retiring whatever is currently Active (Super Admin only)",
)
def rollback_locality_dataset(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.rollback_locality_dataset(db, id, actor_id=current_user.id)


# ── Source Evidence (ZP-TAX-US-2026-001 §14) ──────────────────────────────
# Platform-wide, not US-only — one row per official publication a
# statutory value was taken from.

@router.get(
    "/compliance/source-artifacts", response_model=List[SourceArtifactResponse], response_model_by_alias=True,
    summary="List all source evidence artifacts",
)
def list_source_artifacts(
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    rows = payroll_service.list_source_artifacts(db)
    return [
        SourceArtifactResponse.model_validate(r).model_copy(update={"hasFile": bool(r.file_path)})
        for r in rows
    ]


@router.post(
    "/compliance/source-artifacts", response_model=SourceArtifactResponse, response_model_by_alias=True,
    summary="Record a new source evidence artifact (Super Admin only)",
)
def create_source_artifact(
    payload: SourceArtifactCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.create_source_artifact(db, payload, actor_id=current_user.id)


@router.put(
    "/compliance/source-artifacts/{id}/review", response_model=SourceArtifactResponse, response_model_by_alias=True,
    summary="Record that the calling Super Admin has reviewed this source artifact",
)
def review_source_artifact(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    row = payroll_service.mark_source_artifact_reviewed(db, id, reviewer_id=current_user.id)
    return SourceArtifactResponse.model_validate(row).model_copy(update={"hasFile": bool(row.file_path)})


@router.put(
    "/compliance/source-artifacts/{id}/sg-review", response_model=SourceArtifactResponse, response_model_by_alias=True,
    summary="Singapore gate / decision evidence: record the review outcome (ACCEPTED with optional validity, or REJECTED with notes)",
)
def review_sg_gate_evidence(
    id: int,
    payload: SgEvidenceReview,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    row = payroll_service.review_sg_gate_evidence(db, id, payload.outcome, payload.notes, payload.validUntil,
                                                  actor_id=current_user.id)
    return SourceArtifactResponse.model_validate(row).model_copy(update={"hasFile": bool(row.file_path)})


@router.post(
    "/compliance/singapore/decisions", response_model=SourceArtifactResponse, response_model_by_alias=True,
    summary="Record Singapore owner decision D1 / D2 / D3 (selected option + reason); counts after memo upload + second-admin review",
)
def record_sg_decision(
    payload: SgDecisionCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    row = payroll_service.record_sg_decision(db, payload.key, payload.selectedValue, payload.reason,
                                             actor_id=current_user.id)
    return SourceArtifactResponse.model_validate(row).model_copy(update={"hasFile": bool(row.file_path)})


@router.post(
    "/compliance/singapore/service-registry", response_model=SgServiceRegistryResponse,
    summary="Singapore registry step: AVAILABLE (opens onboarding; refused unless every readiness requirement is met, "
            "re-checked server-side) or PLANNED (closes it). Audited, reason required",
)
def transition_sg_service_registry(
    payload: SgServiceRegistryTransition,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    return _jurisdiction_registry_step(db, "SG", payload.availability, payload.reason, current_user.id)


def _jurisdiction_registry_step(db: Session, country: str, availability: str, reason: str, actor_id: int):
    from app.modules.payroll import service as payroll_service

    row = payroll_service.transition_jurisdiction_service_registry(db, country, availability, reason, actor_id=actor_id)
    return SgServiceRegistryResponse(country=row.country, availability=row.availability, updatedAt=row.updated_at)


@router.post(
    "/compliance/jurisdictions/{country}/service-registry", response_model=SgServiceRegistryResponse,
    summary="Governed registry step for a jurisdiction (SG, HK): AVAILABLE (refused unless every readiness requirement "
            "is met, re-checked server-side) or PLANNED. Audited, reason required. The per-country URLs are aliases.",
)
def transition_jurisdiction_service_registry(
    country: str,
    payload: ServiceRegistryTransition,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    return _jurisdiction_registry_step(db, country, payload.availability, payload.reason, current_user.id)


@router.put(
    "/compliance/source-artifacts/{id}/supersede", response_model=SourceArtifactResponse, response_model_by_alias=True,
    summary="Singapore / Hong Kong governed evidence: mark this artifact superseded by its replacement (kept, audited)",
)
def supersede_source_artifact(
    id: int,
    payload: SourceArtifactSupersede,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    row = payroll_service.supersede_governed_evidence(db, id, payload.replacementId, actor_id=current_user.id)
    return SourceArtifactResponse.model_validate(row).model_copy(update={"hasFile": bool(row.file_path)})


@router.post(
    "/compliance/source-artifacts/{id}/upload", response_model=SourceArtifactResponse, response_model_by_alias=True,
    summary="Upload the preserved source document and compute its real SHA-256 checksum (gap-closure Plan Phase 4)",
)
async def upload_source_artifact_file(
    id: int,
    file: UploadFile = File(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    contents = await file.read()
    row = payroll_service.upload_source_artifact_file(
        db, id, file.filename, file.content_type, contents, actor_id=current_user.id,
    )
    return SourceArtifactResponse.model_validate(row).model_copy(update={"hasFile": True})


@router.get(
    "/compliance/source-artifacts/{id}/download",
    summary="Download the preserved source document",
)
def download_source_artifact_file(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    data, content_type, filename = payroll_service.download_source_artifact_file(db, id)
    return StreamingResponse(
        io.BytesIO(data),
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Taxability rules (India Code Wages classification, §7/§8) ────────────

@router.get(
    "/compliance/taxability-rules", response_model=List[TaxabilityRuleResponse], response_model_by_alias=True,
    summary="List taxability rules (e.g. India Code Wages classification)",
)
def list_taxability_rules(
    country: Optional[str] = Query(None), taxComponent: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_taxability_rules(db, country=country, tax_component=taxComponent)


@router.post(
    "/compliance/taxability-rules", response_model=TaxabilityRuleResponse, response_model_by_alias=True,
    summary="Create or update a taxability rule (Super Admin only)",
)
def upsert_taxability_rule(
    payload: TaxabilityRuleUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_taxability_rule(
        db, payload.jurisdictionCountry, payload.taxComponent, payload.earningType, payload.isTaxable,
        state=payload.jurisdictionState, effective_from=payload.effectiveFrom, effective_to=payload.effectiveTo,
    )


@router.delete(
    "/compliance/taxability-rules/{id}", response_model=SuccessResponse,
    summary="Delete a taxability rule (Super Admin only)",
)
def delete_taxability_rule(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    payroll_service.delete_taxability_rule(db, id)
    return {"message": "Taxability rule deleted."}


# ── India: state/local statutory readiness registry (§16) ────────────────
# One row per (state/UT, optional local authority, program) — prevents
# silent gaps when a tenant adds a work location. Informational only in
# this pass; no calculation or onboarding path enforces it yet.

@router.get(
    "/compliance/state-local-readiness", response_model=List[StateLocalProgramReadinessResponse], response_model_by_alias=True,
    summary="List India state/local statutory program readiness rows",
)
def list_state_local_program_readiness(
    country: Optional[str] = Query(None), state: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_state_local_program_readiness(db, country=country, state=state)


@router.post(
    "/compliance/state-local-readiness", response_model=StateLocalProgramReadinessResponse, response_model_by_alias=True,
    summary="Create or update a state/local statutory program readiness row (Super Admin only)",
)
def upsert_state_local_program_readiness(
    payload: StateLocalProgramReadinessUpsert,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_state_local_program_readiness(
        db, payload.jurisdictionCountry, payload.jurisdictionState, payload.program, payload.legalStatus,
        locality=payload.jurisdictionLocality, local_authority_required=payload.localAuthorityRequired,
        registration_required=payload.registrationRequired, source_document_id=payload.sourceDocumentId,
        notes=payload.notes,
    )


# ── Germany: BMF PAP Algorithm Asset (ZP-TAX-DE-2026-001 §5, §17, §18) ────
# Container/evidence/lifecycle only — see models.PapAlgorithmAsset and
# service.py's PAP functions. Every endpoint here is Super-Admin-only:
# this is canonical Germany statutory configuration, a different security
# domain from tenant-owned employee data (Phase 2) — no tenant payroll
# operator role can reach any endpoint in this section.

@router.get(
    "/compliance/germany/pap-assets", response_model=List[PapAlgorithmAssetResponse], response_model_by_alias=True,
    summary="List Germany BMF PAP algorithm assets",
)
def list_pap_assets(
    tax_year: Optional[str] = Query(None, alias="taxYear"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_pap_assets(db, jurisdiction_country="DE", tax_year=tax_year)


@router.get(
    "/compliance/germany/pap-assets/resolve", response_model=Optional[PapAlgorithmAssetResponse],
    response_model_by_alias=True, summary="Resolve the PUBLISHED PAP asset applicable on a payroll date",
)
def resolve_pap_asset(
    payroll_date: date = Query(..., alias="payrollDate"),
    tax_year: Optional[str] = Query(None, alias="taxYear"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.resolve_germany_pap_asset(db, payroll_date, jurisdiction_country="DE", tax_year=tax_year)


@router.get(
    "/compliance/germany/pap-assets/{id}", response_model=PapAlgorithmAssetResponse, response_model_by_alias=True,
    summary="Get a single Germany PAP algorithm asset",
)
def get_pap_asset(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_pap_asset_by_id(db, id)


@router.post(
    "/compliance/germany/pap-assets", response_model=PapAlgorithmAssetResponse, response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest a new DRAFT Germany PAP algorithm asset (raw source content + metadata)",
)
async def ingest_pap_asset(
    tax_year: str = Form(..., alias="taxYear"),
    pap_version: str = Form(..., alias="papVersion"),
    effective_from: date = Form(..., alias="effectiveFrom"),
    effective_to: Optional[date] = Form(None, alias="effectiveTo"),
    source_agency: str = Form(..., alias="sourceAgency"),
    source_title: str = Form(..., alias="sourceTitle"),
    source_url: Optional[str] = Form(None, alias="sourceUrl"),
    source_publication_date: Optional[date] = Form(None, alias="sourcePublicationDate"),
    file: UploadFile = File(..., description="The official BMF PAP source file/content"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    contents = await file.read()
    ext = os.path.splitext(file.filename or "")[1] or ".bin"
    unique_name = f"{uuid.uuid4().hex}{ext}"
    stored_path = object_storage.save_upload(
        subdir="germany_pap_assets", filename=unique_name, data=contents,
    )
    return payroll_service.ingest_pap_asset(
        db, jurisdiction_country="DE", tax_year=tax_year, pap_version=pap_version,
        effective_from=effective_from, effective_to=effective_to,
        source_content=contents, source_agency=source_agency, source_title=source_title,
        source_url=source_url, source_publication_date=source_publication_date,
        source_content_path=stored_path, actor_id=current_user.id,
    )


@router.put(
    "/compliance/germany/pap-assets/{id}/approve", response_model=PapAlgorithmAssetResponse,
    response_model_by_alias=True, summary="Record that the calling Super Admin approves this PAP asset",
)
def approve_pap_asset(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_pap_asset_approver(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/pap-assets/{id}/status", response_model=PapAlgorithmAssetResponse,
    response_model_by_alias=True, summary="Advance a Germany PAP asset's lifecycle status",
)
def set_pap_asset_status(
    id: int,
    status_value: str = Query(..., alias="status"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_pap_asset_status(db, id, status_value, actor_id=current_user.id)


# ── Germany: BMF PAP Production Release Governance (Phase 8G-1) ──────────
# Internal release/activation governance, entirely separate from the PAP
# asset lifecycle above (see models.GermanyPapRelease's own docstring).
# Every endpoint here is Super-Admin-only, same security domain as the
# PAP asset section — no tenant payroll operator role can reach any
# endpoint in this section, and none of these endpoints can activate
# Germany PAP in production: activate_pap_release only flips this
# governance row's own status and never touches resolve_pap_executor().

@router.get(
    "/compliance/germany/pap-releases", response_model=List[GermanyPapReleaseResponse], response_model_by_alias=True,
    summary="List Germany PAP production-release governance records",
)
def list_pap_releases(
    tax_year: Optional[str] = Query(None, alias="taxYear"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_pap_releases(db, jurisdiction_country="DE", tax_year=tax_year)


@router.get(
    "/compliance/germany/pap-releases/{id}", response_model=GermanyPapReleaseResponse, response_model_by_alias=True,
    summary="Get a single Germany PAP release governance record",
)
def get_pap_release(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_pap_release_by_id(db, id)


@router.get(
    "/compliance/germany/pap-releases/{id}/gate-status", response_model=GermanyPapReleaseGateStatusResponse,
    response_model_by_alias=True, summary="Preview the compound production gate for a release (read-only)",
)
def get_pap_release_gate_status(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    result = payroll_service.evaluate_pap_release_gate(db, id)
    return {
        "releaseId": id, "gates": result.gates,
        "failedGates": list(result.failed_gates), "isActivationEligible": result.is_activation_eligible,
    }


@router.post(
    "/compliance/germany/pap-assets/{pap_asset_id}/release", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, status_code=status.HTTP_201_CREATED,
    summary="Start a production release/activation-governance attempt for a PAP asset",
)
def create_pap_release(
    pap_asset_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.create_pap_release(db, pap_asset_id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/pap-releases/{id}/source-identity", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, summary="Record source-identity verification evidence",
)
def record_pap_release_source_identity(
    id: int,
    body: GermanyPapReleaseNotesUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.record_pap_release_source_identity(db, id, actor_id=current_user.id, notes=body.notes)


@router.put(
    "/compliance/germany/pap-releases/{id}/source-hash", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, summary="Record independent re-verification of the bound source hash",
)
def record_pap_release_source_hash(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.record_pap_release_source_hash_verification(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/pap-releases/{id}/source-finality", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, summary="Record source-finality evidence (independent of PAP_SOURCE_FINALITY)",
)
def record_pap_release_source_finality(
    id: int,
    body: GermanyPapReleaseSourceFinalityUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.record_pap_release_source_finality(
        db, id, actor_id=current_user.id, status=body.status,
        authority=body.authority, reference=body.reference, notes=body.notes,
    )


@router.put(
    "/compliance/germany/pap-releases/{id}/licensing", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, summary="Record licensing/commercial-use authorization evidence",
)
def record_pap_release_licensing(
    id: int,
    body: GermanyPapReleaseLicensingUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.record_pap_release_licensing(
        db, id, actor_id=current_user.id, status=body.status, authority=body.authority, reference=body.reference,
        authorization_date=body.authorizationDate, effective_date=body.effectiveDate, expiry_date=body.expiryDate,
        evidence_location=body.evidenceLocation, evidence_hash=body.evidenceHash, notes=body.notes,
    )


@router.put(
    "/compliance/germany/pap-releases/{id}/golden-vectors", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, summary="Record golden-vector certification bound to this release's exact hash",
)
def record_pap_release_golden_vectors(
    id: int,
    body: GermanyPapReleaseGoldenVectorUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.engine.jurisdictions.germany.pap.golden_vector import GermanyPapGoldenVector

    vectors = [
        GermanyPapGoldenVector(
            vector_id=v.vectorId, source_document=v.sourceDocument, source_page=v.sourcePage,
            source_hash_sha256=v.sourceHashSha256, description=v.description, inputs=v.inputs,
            expected_outputs=v.expectedOutputs, source_classification=v.sourceClassification,
        )
        for v in body.vectors
    ]
    actual_outputs = {v.vectorId: v.actualOutputs for v in body.vectors}
    return payroll_service.record_pap_release_golden_vectors(
        db, id, actor_id=current_user.id, source_sha256=body.sourceSha256,
        vectors=vectors, actual_outputs=actual_outputs, notes=body.notes,
    )


@router.put(
    "/compliance/germany/pap-releases/{id}/security-certification", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, summary="Record security certification",
)
def record_pap_release_security_certification(
    id: int,
    body: GermanyPapReleaseNotesUpdate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.record_pap_release_security_certification(db, id, actor_id=current_user.id, notes=body.notes)


@router.put(
    "/compliance/germany/pap-releases/{id}/ready", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, summary="Mark a release ready for an independent checker",
)
def mark_pap_release_ready(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.mark_pap_release_ready(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/pap-releases/{id}/approve", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, summary="Approve a release (maker-checker: must differ from preparer)",
)
def approve_pap_release(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.approve_pap_release(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/pap-releases/{id}/reject", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, summary="Reject a release back to NOT_READY",
)
def reject_pap_release(
    id: int,
    body: GermanyPapReleaseRejectRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.reject_pap_release(db, id, actor_id=current_user.id, reason=body.reason)


@router.post(
    "/compliance/germany/pap-releases/{id}/activate", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True,
    summary="Activate a release — requires every compound gate satisfied AND a distinct activator",
)
def activate_pap_release(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.activate_pap_release(db, id, actor_id=current_user.id)


@router.post(
    "/compliance/germany/pap-releases/{id}/rollback/request", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, summary="Request rollback of an ACTIVE release (maker-checker step 1 of 2)",
)
def request_pap_rollback(
    id: int,
    body: GermanyPapReleaseRollbackRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.request_pap_rollback(db, id, actor_id=current_user.id, reason=body.reason)


@router.post(
    "/compliance/germany/pap-releases/{id}/rollback/reject", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True, summary="Reject a requested rollback — the release remains ACTIVE",
)
def reject_pap_rollback(
    id: int,
    body: GermanyPapReleaseRejectRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.reject_pap_rollback(db, id, actor_id=current_user.id, reason=body.reason)


@router.post(
    "/compliance/germany/pap-releases/{id}/rollback/approve", response_model=GermanyPapReleaseResponse,
    response_model_by_alias=True,
    summary="Approve a requested rollback (maker-checker step 2 of 2, distinct from requester); optionally restore a prior activated release",
)
def approve_pap_rollback(
    id: int,
    body: GermanyPapReleaseRollbackRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    rolled_back, restored = payroll_service.approve_pap_rollback(
        db, id, actor_id=current_user.id, target_release_id=body.targetReleaseId,
    )
    return rolled_back


# ── Germany: Krankenkasse (Health Fund) Registry (ZP-TAX-DE-2026-001 §11) ─
# Configuration/registry only — see models.GermanyHealthFund and
# service.py's health-fund functions. Every endpoint here is Super-Admin-
# only, same security domain as the PAP asset section above (canonical
# Germany statutory configuration, not tenant-owned data) — no tenant
# payroll operator role can reach any endpoint in this section.

@router.get(
    "/compliance/germany/health-funds", response_model=List[GermanyHealthFundResponse], response_model_by_alias=True,
    summary="List Germany health-fund registry records",
)
def list_health_funds(
    health_fund_id: Optional[str] = Query(None, alias="healthFundId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_health_funds(db, health_fund_id=health_fund_id)


@router.get(
    "/compliance/germany/health-funds/{health_fund_id}/resolve", response_model=Optional[GermanyHealthFundResponse],
    response_model_by_alias=True, summary="Resolve the PUBLISHED rate for one fund applicable on a date",
)
def resolve_health_fund(
    health_fund_id: str,
    as_of: Optional[date] = Query(None, alias="as_of"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    as_of_resolved = as_of or date.today()
    pack = payroll_service.resolve_applicable_germany_pack(db, as_of=as_of_resolved)
    return payroll_service.resolve_germany_health_fund(db, health_fund_id, as_of=as_of, jurisdiction_pack_id=pack.id if pack else None)


# ── Germany: U1 Tariff (Sickness Reimbursement) (Phase 8W) ────────────
# Configuration/registry only — see models.GermanyHealthFundU1Tariff and
# service.py's U1 tariff functions. Every endpoint here is Super-Admin-only,
# same security domain as the PAP asset / health-fund sections above.
#
# NOTE: the list route below (a literal "u1-tariffs" path segment) MUST be
# registered before "/compliance/germany/health-funds/{id}" further down —
# FastAPI/Starlette matches routes in registration order, and an {id}
# route registered first would swallow "u1-tariffs" as an attempted
# integer id, producing a 422 instead of ever reaching this handler
# (found and fixed during the Super Admin stabilization audit).

@router.get(
    "/compliance/germany/health-funds/u1-tariffs", response_model=List[GermanyHealthFundU1TariffResponse],
    response_model_by_alias=True, summary="List Germany health-fund U1 tariff records",
)
def list_u1_tariffs(
    health_fund_id: Optional[str] = Query(None, alias="healthFundId"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_u1_tariffs(db, health_fund_id=health_fund_id)


@router.get(
    "/compliance/germany/health-funds/{id}", response_model=GermanyHealthFundResponse, response_model_by_alias=True,
    summary="Get a single Germany health-fund registry record",
)
def get_health_fund(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_health_fund_by_id(db, id)


@router.post(
    "/compliance/germany/health-funds", response_model=GermanyHealthFundResponse, response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
    summary="Record a new DRAFT Germany health-fund rate version",
)
def create_health_fund(
    payload: GermanyHealthFundCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.create_health_fund_record(db, payload, actor_id=current_user.id)


@router.put(
    "/compliance/germany/health-funds/{id}/approve", response_model=GermanyHealthFundResponse,
    response_model_by_alias=True, summary="Record that the calling Super Admin approves this health-fund record",
)
def approve_health_fund(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_health_fund_approver(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/health-funds/{id}/status", response_model=GermanyHealthFundResponse,
    response_model_by_alias=True, summary="Advance a Germany health-fund record's lifecycle status",
)
def set_health_fund_status(
    id: int,
    status_value: str = Query(..., alias="status"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_health_fund_status(db, id, status_value, actor_id=current_user.id)


@router.get(
    "/compliance/germany/health-funds/u1-tariffs/{id}", response_model=GermanyHealthFundU1TariffResponse,
    response_model_by_alias=True, summary="Get a single Germany health-fund U1 tariff record",
)
def get_u1_tariff(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_u1_tariff_by_id(db, id)


@router.post(
    "/compliance/germany/health-funds/u1-tariffs", response_model=GermanyHealthFundU1TariffResponse,
    response_model_by_alias=True, status_code=status.HTTP_201_CREATED,
    summary="Record a new DRAFT Germany health-fund U1 tariff version",
)
def create_u1_tariff(
    payload: GermanyHealthFundU1TariffCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.create_u1_tariff_record(db, payload, actor_id=current_user.id)


@router.put(
    "/compliance/germany/health-funds/u1-tariffs/{id}/approve", response_model=GermanyHealthFundU1TariffResponse,
    response_model_by_alias=True, summary="Record that the calling Super Admin approves this U1 tariff record",
)
def approve_u1_tariff(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_u1_tariff_approver(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/health-funds/u1-tariffs/{id}/status", response_model=GermanyHealthFundU1TariffResponse,
    response_model_by_alias=True, summary="Advance a Germany U1 tariff record's lifecycle status",
)
def set_u1_tariff_status(
    id: int,
    status_value: str = Query(..., alias="status"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_u1_tariff_status(db, id, status_value, actor_id=current_user.id)


# ── Germany: Contribution Ceiling Configuration (ZP-TAX-DE-2026-001 §9) ──
# Configuration/registry only — see models.GermanyContributionCeiling and
# service.py's contribution-ceiling functions. Every endpoint here is
# Super-Admin-only, same security domain as the PAP asset / health-fund
# sections above.

@router.get(
    "/compliance/germany/contribution-ceilings", response_model=List[GermanyContributionCeilingResponse],
    response_model_by_alias=True, summary="List Germany contribution ceiling configuration records",
)
def list_contribution_ceilings(
    branch: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_contribution_ceilings(db, branch=branch)


@router.get(
    "/compliance/germany/contribution-ceilings/resolve", response_model=Optional[GermanyContributionCeilingResponse],
    response_model_by_alias=True, summary="Resolve the PUBLISHED ceiling for one branch applicable on a date",
)
def resolve_contribution_ceiling(
    branch: str = Query(...),
    as_of: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    as_of_resolved = as_of or date.today()
    pack = payroll_service.resolve_applicable_germany_pack(db, as_of=as_of_resolved)
    return payroll_service.resolve_germany_contribution_ceiling(db, branch, as_of=as_of, jurisdiction_pack_id=pack.id if pack else None)


# ── Germany: Compliance Pack completeness (Phase 8DJ, Part 6) ────────────
# Exposes service.assess_germany_pack_completeness() — the authoritative
# COMPLETE/PARTIAL/INVALID calculation designed in Phase 8DI. Deliberately
# excludes PAP/ELStAM/ELSTER/DEÜV from required components (see that
# function's own docstring) — none of those are live functionality in
# this project.

@router.get(
    "/compliance/germany/compliance-pack/{pack_id}/completeness", response_model=dict,
    summary="Assess a Germany Compliance Pack's registry-linkage completeness (COMPLETE/PARTIAL/INVALID)",
)
def get_germany_pack_completeness(
    pack_id: int,
    as_of: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    result = payroll_service.assess_germany_pack_completeness(db, pack_id, as_of=as_of)
    # dict keys are already the wire-friendly shape assess_germany_pack_completeness
    # itself defines (snake_case component keys with their own "label" field) —
    # deliberately not routed through a Pydantic response model, since this
    # endpoint's shape is intentionally a direct pass-through of that
    # function's own documented return contract, not a persisted ORM row.
    return result


# ── Germany: read-only views for the shared pack layout ─────────────────────
# The Contributions rows (registries + the engine's fallback constants, read
# from the constants themselves) and the section 32a tariff zones read from
# engine/jurisdictions/germany/tax.py. Read-only (payroll/germany_overview.py).

@router.get(
    "/compliance/germany/compliance-pack/{pack_id}/contributions", response_model=dict,
    summary="Germany pack Contributions view: registry rows and engine fallback constants (read-only)",
)
def get_germany_pack_contributions(
    pack_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from fastapi import HTTPException

    from app.modules.payroll import germany_overview
    from app.modules.payroll.models import JurisdictionPack

    pack = db.query(JurisdictionPack).filter(JurisdictionPack.id == pack_id).first()
    if pack is None or (pack.jurisdiction_country or "").upper() != "DE":
        raise HTTPException(status_code=404, detail="No Germany pack with that id.")
    return germany_overview.germany_contribution_rows(db, pack)


@router.get(
    "/compliance/germany/wage-tax-tariff", response_model=dict,
    summary="Germany section 32a wage-tax tariff zones built into the engine (read-only, not BMF-certified)",
)
def get_germany_wage_tax_tariff(
    pack_id: Optional[int] = Query(None, description="Mark the tariff that applies to this German pack (by its tax year)"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from fastapi import HTTPException

    from app.modules.payroll import germany_overview
    from app.modules.payroll.models import JurisdictionPack

    pack = None
    if pack_id is not None:
        pack = db.query(JurisdictionPack).filter(JurisdictionPack.id == pack_id).first()
        if pack is None or (pack.jurisdiction_country or "").upper() != "DE":
            raise HTTPException(status_code=404, detail="No Germany pack with that id.")
    return germany_overview.germany_wage_tax_tariff(pack=pack)


@router.get(
    "/compliance/germany/contribution-ceilings/{id}", response_model=GermanyContributionCeilingResponse,
    response_model_by_alias=True, summary="Get a single Germany contribution ceiling record",
)
def get_contribution_ceiling(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_contribution_ceiling_by_id(db, id)


@router.post(
    "/compliance/germany/contribution-ceilings", response_model=GermanyContributionCeilingResponse,
    response_model_by_alias=True, status_code=status.HTTP_201_CREATED,
    summary="Record a new DRAFT Germany contribution ceiling version",
)
def create_contribution_ceiling(
    payload: GermanyContributionCeilingCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.create_contribution_ceiling_record(db, payload, actor_id=current_user.id)


@router.put(
    "/compliance/germany/contribution-ceilings/{id}/approve", response_model=GermanyContributionCeilingResponse,
    response_model_by_alias=True,
    summary="Record that the calling Super Admin approves this contribution ceiling record",
)
def approve_contribution_ceiling(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_contribution_ceiling_approver(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/contribution-ceilings/{id}/status", response_model=GermanyContributionCeilingResponse,
    response_model_by_alias=True, summary="Advance a Germany contribution ceiling record's lifecycle status",
)
def set_contribution_ceiling_status(
    id: int,
    status_value: str = Query(..., alias="status"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_contribution_ceiling_status(db, id, status_value, actor_id=current_user.id)


# ── Germany: Minijob / Midijob statutory parameters (Phase 8BK) ─────────
# Identical CRUD/lifecycle pattern as the contribution-ceiling section
# immediately above. Super-Admin-only, same security domain.

@router.get(
    "/compliance/germany/minijob-midijob-parameters", response_model=List[GermanyMinijobMidijobParameterResponse],
    response_model_by_alias=True, summary="List Germany Minijob/Midijob statutory parameter records",
)
def list_minijob_midijob_parameters(
    parameter_code: Optional[str] = Query(None, alias="parameterCode"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_minijob_midijob_parameters(db, parameter_code=parameter_code)


@router.get(
    "/compliance/germany/minijob-midijob-parameters/resolve",
    response_model=Optional[GermanyMinijobMidijobParameterResponse],
    response_model_by_alias=True, summary="Resolve the PUBLISHED parameter record applicable on a date",
)
def resolve_minijob_midijob_parameter(
    parameter_code: str = Query(..., alias="parameterCode"),
    as_of: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    as_of_resolved = as_of or date.today()
    pack = payroll_service.resolve_applicable_germany_pack(db, as_of=as_of_resolved)
    return payroll_service.resolve_minijob_midijob_parameter(db, parameter_code, as_of=as_of, jurisdiction_pack_id=pack.id if pack else None)


@router.get(
    "/compliance/germany/minijob-midijob-parameters/{id}", response_model=GermanyMinijobMidijobParameterResponse,
    response_model_by_alias=True, summary="Get a single Germany Minijob/Midijob parameter record",
)
def get_minijob_midijob_parameter(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_minijob_midijob_parameter_by_id(db, id)


@router.post(
    "/compliance/germany/minijob-midijob-parameters", response_model=GermanyMinijobMidijobParameterResponse,
    response_model_by_alias=True, status_code=status.HTTP_201_CREATED,
    summary="Record a new DRAFT Germany Minijob/Midijob parameter version",
)
def create_minijob_midijob_parameter(
    payload: GermanyMinijobMidijobParameterCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.create_minijob_midijob_parameter_record(db, payload, actor_id=current_user.id)


@router.put(
    "/compliance/germany/minijob-midijob-parameters/{id}/approve", response_model=GermanyMinijobMidijobParameterResponse,
    response_model_by_alias=True,
    summary="Record that the calling Super Admin approves this Minijob/Midijob parameter record",
)
def approve_minijob_midijob_parameter(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_minijob_midijob_parameter_approver(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/minijob-midijob-parameters/{id}/status", response_model=GermanyMinijobMidijobParameterResponse,
    response_model_by_alias=True, summary="Advance a Germany Minijob/Midijob parameter record's lifecycle status",
)
def set_minijob_midijob_parameter_status(
    id: int,
    status_value: str = Query(..., alias="status"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_minijob_midijob_parameter_status(db, id, status_value, actor_id=current_user.id)


# ── Germany: PV (Long-Term Care Insurance) Child/Saxony Configuration ────
# Configuration/registry only — see models.GermanyPvConfiguration and
# service.py's PV configuration functions. Every endpoint here is
# Super-Admin-only, same security domain as the PAP asset / health-fund /
# contribution-ceiling sections above.

@router.get(
    "/compliance/germany/pv-configurations", response_model=List[GermanyPvConfigurationResponse],
    response_model_by_alias=True, summary="List Germany PV configuration records",
)
def list_pv_configurations(
    child_category: Optional[str] = Query(None, alias="childCategory"),
    is_saxony: Optional[bool] = Query(None, alias="isSaxony"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_pv_configurations(db, child_category=child_category, is_saxony=is_saxony)


@router.get(
    "/compliance/germany/pv-configurations/resolve", response_model=Optional[GermanyPvConfigurationResponse],
    response_model_by_alias=True, summary="Resolve the PUBLISHED PV configuration for a child category and Saxony status",
)
def resolve_pv_configuration(
    child_category: str = Query(..., alias="childCategory"),
    is_saxony: bool = Query(..., alias="isSaxony"),
    as_of: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    as_of_resolved = as_of or date.today()
    pack = payroll_service.resolve_applicable_germany_pack(db, as_of=as_of_resolved)
    return payroll_service.resolve_germany_pv_configuration(db, child_category, is_saxony, as_of=as_of, jurisdiction_pack_id=pack.id if pack else None)


@router.get(
    "/compliance/germany/pv-configurations/{id}", response_model=GermanyPvConfigurationResponse,
    response_model_by_alias=True, summary="Get a single Germany PV configuration record",
)
def get_pv_configuration(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_pv_configuration_by_id(db, id)


@router.post(
    "/compliance/germany/pv-configurations", response_model=GermanyPvConfigurationResponse,
    response_model_by_alias=True, status_code=status.HTTP_201_CREATED,
    summary="Record a new DRAFT Germany PV configuration version",
)
def create_pv_configuration(
    payload: GermanyPvConfigurationCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.create_pv_configuration_record(db, payload, actor_id=current_user.id)


@router.put(
    "/compliance/germany/pv-configurations/{id}/approve", response_model=GermanyPvConfigurationResponse,
    response_model_by_alias=True,
    summary="Record that the calling Super Admin approves this PV configuration record",
)
def approve_pv_configuration(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_pv_configuration_approver(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/pv-configurations/{id}/status", response_model=GermanyPvConfigurationResponse,
    response_model_by_alias=True, summary="Advance a Germany PV configuration record's lifecycle status",
)
def set_pv_configuration_status(
    id: int,
    status_value: str = Query(..., alias="status"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_pv_configuration_status(db, id, status_value, actor_id=current_user.id)


# ── Germany: Earning/Deduction Taxability (ZP-TAX-DE-2026-001 §15, Phase 8T) ─
# Configuration/registry only — see models.GermanyEarningTaxabilityRule and
# service.py's earning-taxability functions. Every endpoint here is
# Super-Admin-only, same security domain as every other Germany registry
# section above.

@router.get(
    "/compliance/germany/earning-taxability-rules", response_model=List[GermanyEarningTaxabilityRuleResponse],
    response_model_by_alias=True, summary="List Germany earning/deduction taxability rules",
)
def list_earning_taxability_rules(
    earning_type: Optional[str] = Query(None, alias="earningType"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_earning_taxability_rules(db, earning_type=earning_type)


@router.get(
    "/compliance/germany/earning-taxability-rules/resolve", response_model=Optional[GermanyEarningTaxabilityRuleResponse],
    response_model_by_alias=True, summary="Resolve the PUBLISHED taxability rule for one earning type",
)
def resolve_earning_taxability_rule(
    earning_type: str = Query(..., alias="earningType"),
    as_of: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    as_of_resolved = as_of or date.today()
    pack = payroll_service.resolve_applicable_germany_pack(db, as_of=as_of_resolved)
    return payroll_service.resolve_germany_earning_taxability_rule(db, earning_type, as_of=as_of, jurisdiction_pack_id=pack.id if pack else None)


@router.get(
    "/compliance/germany/earning-taxability-rules/{id}", response_model=GermanyEarningTaxabilityRuleResponse,
    response_model_by_alias=True, summary="Get a single Germany earning taxability rule",
)
def get_earning_taxability_rule(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_earning_taxability_rule_by_id(db, id)


@router.post(
    "/compliance/germany/earning-taxability-rules", response_model=GermanyEarningTaxabilityRuleResponse,
    response_model_by_alias=True, status_code=status.HTTP_201_CREATED,
    summary="Record a new DRAFT Germany earning taxability rule version",
)
def create_earning_taxability_rule(
    payload: GermanyEarningTaxabilityRuleCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.create_earning_taxability_rule(db, payload, actor_id=current_user.id)


@router.put(
    "/compliance/germany/earning-taxability-rules/{id}/approve", response_model=GermanyEarningTaxabilityRuleResponse,
    response_model_by_alias=True,
    summary="Record that the calling Super Admin approves this earning taxability rule",
)
def approve_earning_taxability_rule(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_earning_taxability_rule_approver(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/earning-taxability-rules/{id}/status", response_model=GermanyEarningTaxabilityRuleResponse,
    response_model_by_alias=True, summary="Advance a Germany earning taxability rule's lifecycle status",
)
def set_earning_taxability_rule_status(
    id: int,
    status_value: str = Query(..., alias="status"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_earning_taxability_rule_status(db, id, status_value, actor_id=current_user.id)


# ── Germany: Overtime/Shift-Premium Statutory Registries (Phase 8AD) ─────
# Configuration/registry only — see models.GermanyOvertimePremiumCategory /
# GermanyOvertimeGrundlohnCap and service.py's overtime-registry functions.
# Every endpoint here is Super-Admin-only, same security domain as every
# other Germany registry section above. GLOBAL statutory configuration —
# no organization_id anywhere on either table; tenant payroll operators
# have no route that can reach these functions.

@router.get(
    "/compliance/germany/overtime-premium-categories", response_model=List[GermanyOvertimePremiumCategoryResponse],
    response_model_by_alias=True, summary="List Germany overtime premium-category configuration records",
)
def list_overtime_premium_categories(
    category_code: Optional[str] = Query(None, alias="categoryCode"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_overtime_premium_categories(db, category_code=category_code)


@router.get(
    "/compliance/germany/overtime-premium-categories/resolve", response_model=Optional[GermanyOvertimePremiumCategoryResponse],
    response_model_by_alias=True, summary="Resolve the PUBLISHED premium-category record applicable on a date",
)
def resolve_overtime_premium_category(
    category_code: str = Query(..., alias="categoryCode"),
    as_of: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    as_of_resolved = as_of or date.today()
    pack = payroll_service.resolve_applicable_germany_pack(db, as_of=as_of_resolved)
    return payroll_service.resolve_germany_overtime_premium_category(db, category_code, as_of=as_of, jurisdiction_pack_id=pack.id if pack else None)


@router.get(
    "/compliance/germany/overtime-premium-categories/{id}", response_model=GermanyOvertimePremiumCategoryResponse,
    response_model_by_alias=True, summary="Get a single Germany overtime premium-category record",
)
def get_overtime_premium_category(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_overtime_premium_category_by_id(db, id)


@router.post(
    "/compliance/germany/overtime-premium-categories", response_model=GermanyOvertimePremiumCategoryResponse,
    response_model_by_alias=True, status_code=status.HTTP_201_CREATED,
    summary="Record a new DRAFT Germany overtime premium-category version",
)
def create_overtime_premium_category(
    payload: GermanyOvertimePremiumCategoryCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.create_overtime_premium_category_record(db, payload, actor_id=current_user.id)


@router.put(
    "/compliance/germany/overtime-premium-categories/{id}/approve", response_model=GermanyOvertimePremiumCategoryResponse,
    response_model_by_alias=True,
    summary="Record that the calling Super Admin approves this overtime premium-category record",
)
def approve_overtime_premium_category(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_overtime_premium_category_approver(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/overtime-premium-categories/{id}/status", response_model=GermanyOvertimePremiumCategoryResponse,
    response_model_by_alias=True, summary="Advance a Germany overtime premium-category record's lifecycle status",
)
def set_overtime_premium_category_status(
    id: int,
    status_value: str = Query(..., alias="status"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_overtime_premium_category_status(db, id, status_value, actor_id=current_user.id)


@router.get(
    "/compliance/germany/overtime-grundlohn-caps", response_model=List[GermanyOvertimeGrundlohnCapResponse],
    response_model_by_alias=True, summary="List Germany overtime Grundlohn-cap configuration records",
)
def list_overtime_grundlohn_caps(
    dimension: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_overtime_grundlohn_caps(db, dimension=dimension)


@router.get(
    "/compliance/germany/overtime-grundlohn-caps/resolve", response_model=Optional[GermanyOvertimeGrundlohnCapResponse],
    response_model_by_alias=True, summary="Resolve the PUBLISHED Grundlohn cap applicable on a date",
)
def resolve_overtime_grundlohn_cap(
    dimension: str = Query(...),
    as_of: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    as_of_resolved = as_of or date.today()
    pack = payroll_service.resolve_applicable_germany_pack(db, as_of=as_of_resolved)
    return payroll_service.resolve_germany_overtime_grundlohn_cap(db, dimension, as_of=as_of, jurisdiction_pack_id=pack.id if pack else None)


@router.get(
    "/compliance/germany/overtime-grundlohn-caps/{id}", response_model=GermanyOvertimeGrundlohnCapResponse,
    response_model_by_alias=True, summary="Get a single Germany overtime Grundlohn-cap record",
)
def get_overtime_grundlohn_cap(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_overtime_grundlohn_cap_by_id(db, id)


@router.post(
    "/compliance/germany/overtime-grundlohn-caps", response_model=GermanyOvertimeGrundlohnCapResponse,
    response_model_by_alias=True, status_code=status.HTTP_201_CREATED,
    summary="Record a new DRAFT Germany overtime Grundlohn-cap version",
)
def create_overtime_grundlohn_cap(
    payload: GermanyOvertimeGrundlohnCapCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.create_overtime_grundlohn_cap_record(db, payload, actor_id=current_user.id)


@router.put(
    "/compliance/germany/overtime-grundlohn-caps/{id}/approve", response_model=GermanyOvertimeGrundlohnCapResponse,
    response_model_by_alias=True,
    summary="Record that the calling Super Admin approves this overtime Grundlohn-cap record",
)
def approve_overtime_grundlohn_cap(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_overtime_grundlohn_cap_approver(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/overtime-grundlohn-caps/{id}/status", response_model=GermanyOvertimeGrundlohnCapResponse,
    response_model_by_alias=True, summary="Advance a Germany overtime Grundlohn-cap record's lifecycle status",
)
def set_overtime_grundlohn_cap_status(
    id: int,
    status_value: str = Query(..., alias="status"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_overtime_grundlohn_cap_status(db, id, status_value, actor_id=current_user.id)


# ── Germany: Church tax (Kirchensteuer) Land matrix (Phase 8O) ───────────
# Read-only — see service.get_church_tax_matrix's own docstring for why
# this is NOT a DRAFT/APPROVED/PUBLISHED registry like the sections above.

@router.get(
    "/compliance/germany/church-tax", summary="Read-only Germany church-tax (Kirchensteuer) Land matrix",
)
def get_church_tax_matrix(
    current_user=Depends(get_current_super_admin),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_church_tax_matrix()


# ── Germany: Church Tax Exceptions (Phase 8AM) ─────────────────────────────
# Full DRAFT/VERIFIED/APPROVED/PUBLISHED/SUPERSEDED lifecycle with
# maker-checker, source evidence, and effective dating — mirrors
# GermanyHealthFund's global (non-org-scoped) pattern.

@router.get(
    "/compliance/germany/church-tax-exceptions",
    response_model=List[GermanyChurchTaxExceptionResponse],
    summary="List Germany church-tax exceptions (sub-Land overrides)",
)
def list_germany_church_tax_exceptions(
    land_code: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    return payroll_service.list_germany_church_tax_exceptions(db, land_code=land_code)


@router.post(
    "/compliance/germany/church-tax-exceptions",
    response_model=GermanyChurchTaxExceptionResponse,
    summary="Create a new DRAFT church-tax exception version",
)
def create_germany_church_tax_exception(
    payload: GermanyChurchTaxExceptionCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    return payroll_service.create_germany_church_tax_exception_record(
        db, payload, actor_id=current_user.id
    )


@router.post(
    "/compliance/germany/church-tax-exceptions/{id}/approve",
    response_model=GermanyChurchTaxExceptionResponse,
    summary="Set approver (auto-advances VERIFIED -> APPROVED)",
)
def approve_germany_church_tax_exception(
    id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    return payroll_service.set_germany_church_tax_exception_approver(db, id, actor_id=current_user.id)


@router.put(
    "/compliance/germany/church-tax-exceptions/{id}/status",
    response_model=GermanyChurchTaxExceptionResponse,
    summary="Advance lifecycle status (DRAFT->VERIFIED->APPROVED->PUBLISHED->SUPERSEDED)",
)
def set_germany_church_tax_exception_status(
    id: int,
    status: str = Query(..., pattern="^(DRAFT|VERIFIED|APPROVED|PUBLISHED|SUPERSEDED)$"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    return payroll_service.set_germany_church_tax_exception_status(db, id, status, actor_id=current_user.id)


# ── Finance ────────────────────────────────────────────────────────────────
# Cross-org view over the existing PayrollRun/PayslipItem data — does not
# replace or duplicate an org's own Payroll module, which remains the
# system of record for its own runs.

@router.get(
    "/finance/overview", response_model=FinanceOverviewResponse,
    summary="Cross-tenant payroll money as aggregate cells (jurisdiction x month x status; k-suppressed)",
)
def finance_overview(
    country: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """ZP-PRIV B.1/B.2: no per-run rows and no single-organization filter —
    a platform principal only ever sees cells covering >= k workers and >= 2
    organizations."""
    from app.modules.super_admin import service as sa_service

    filters = {"country": country, "status": status, "start_date": start_date, "end_date": end_date}
    aggregates.guard_aggregate_request(current_user.id, filters)
    out = sa_service.finance_overview(
        db, country=country, status=status, start_date=start_date, end_date=end_date, skip=skip, limit=limit,
    )
    aggregates.guard_cohort(current_user.id, "finance", filters, out.pop("_cohort"))
    return out


@router.get("/finance/summary", response_model=FinanceSummaryResponse,
            summary="Financial totals grouped by jurisdiction (currency-safe, k-suppressed)")
def finance_summary(
    country: Optional[str] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import service as sa_service

    filters = {"country": country, "start_date": start_date, "end_date": end_date}
    aggregates.guard_aggregate_request(current_user.id, filters)
    out = sa_service.finance_summary(db, country=country, start_date=start_date, end_date=end_date)
    aggregates.guard_cohort(current_user.id, "finance", filters, out.pop("_cohort"))
    return out


@router.get(
    "/finance/by-organization",
    response_model=FinanceByOrganizationResponse,
    summary="Tenant registry with payroll activity (no per-organization money)",
)
def finance_by_organization(
    country: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import service as sa_service

    aggregates.guard_aggregate_request(
        current_user.id,
        {"country": country, "status": status, "start_date": start_date, "end_date": end_date},
    )
    return sa_service.finance_by_organization(
        db, country=country, status=status, start_date=start_date, end_date=end_date,
    )


@router.get(
    "/finance/organization-currencies",
    summary="Every organization plus its jurisdiction and any explicit currency override",
)
def list_organization_currencies(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.super_admin import service as sa_service

    return sa_service.list_organization_currencies(db)


@router.put(
    "/finance/organizations/{organization_id}/currency",
    summary="Set (or clear) an organization's explicit currency override",
)
def update_organization_currency(
    organization_id: int,
    payload: UpdateCurrencyRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import service as sa_service

    org = sa_service.update_organization_currency(db, organization_id, payload.currency)
    return {"id": org.id, "organizationName": org.organization_name, "currency": org.currency}


# ── Test organizations (the only switch that lets the test-data filler write) ──────

class TestOrgFlagRequest(BaseModel):
    __test__ = False
    isTestOrg: bool
    reason: str = Field(..., min_length=5, max_length=500)


@router.get("/organizations/test-flags", summary="Organizations currently marked as test / sandbox organizations (read only)")
def list_test_organizations(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    rows = db.query(Organization).filter(Organization.is_test_org.is_(True)).order_by(Organization.id).all()
    return [{"id": o.id, "organizationName": o.organization_name, "isTestOrg": True} for o in rows]


@router.put("/organizations/{organization_id}/test-flag",
            summary="Mark or unmark an organization as a TEST organization (audited; enables the synthetic test-data filler)")
def set_test_organization_flag(
    organization_id: int,
    payload: TestOrgFlagRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import NotFoundException
    from app.modules.payroll.service import record_tax_audit

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", organization_id)
    old = bool(org.is_test_org)
    org.is_test_org = bool(payload.isTestOrg)
    db.commit()
    record_tax_audit(db, actor_id=current_user.id, action="update", entity_type="organization_test_flag", entity_id=org.id,
                     legal_reference="TEST DATA flag", old_value={"is_test_org": old}, new_value={"is_test_org": org.is_test_org},
                     reason=payload.reason)
    return {"id": org.id, "organizationName": org.organization_name, "isTestOrg": org.is_test_org}


# ── Reports ────────────────────────────────────────────────────────────────
# "Payroll" and "Compliance" report categories reuse /finance/overview and
# /compliance/policies directly from the frontend — no separate endpoint
# is defined for them here to avoid two code paths returning the same data.

@router.get("/reports/organizations", response_model=ReportsListResponse, summary="Cross-org report: identity + employee/run counts")
def reports_organizations(
    search: Optional[str] = Query(None),
    country: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import service as sa_service

    aggregates.guard_aggregate_request(
        current_user.id, {"search": search, "country": country, "status": status},
    )
    return sa_service.reports_organizations(db, search=search, country=country, status=status, skip=skip, limit=limit)


@router.get(
    "/reports/employees", response_model=ReportsListResponse,
    summary="Cross-org workforce totals — aggregate counts by tenant, jurisdiction and status (k-suppressed, never an identity)",
)
def reports_employees(
    organization_id: Optional[int] = Query(None),
    country: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """ZP-PRIV B.1/B.2: the old cross-tenant employee listing — every name,
    employee code, department and designation on the platform, plus a
    ``?search=`` name oracle — is gone. This returns only k-suppressed
    counts, which is what an operator legitimately needs for capacity work.
    Actual worker records are reachable only through a JIT Support Access
    grant (Part D)."""
    from app.modules.super_admin import service as sa_service

    filters = {"organization_id": organization_id, "country": country, "status": status}
    aggregates.guard_aggregate_request(current_user.id, filters)
    out = sa_service.reports_employee_totals(
        db, organization_id=organization_id, country=country, status=status, skip=skip, limit=limit,
    )
    aggregates.guard_cohort(current_user.id, "workforce", filters, out.pop("_cohort"))
    return out


_REPORT_EXPORT_COLUMNS = {
    "organizations": [
        ("organizationName", "Organization"), ("organizationCode", "Code"), ("country", "Country"),
        ("jurisdictionCountry", "Jurisdiction"), ("isActive", "Active"),
        ("employeeCount", "Employees"), ("payrollRunCount", "Payroll Runs"),
    ],
    "employees": [
        ("organizationName", "Organization"), ("organizationCode", "Code"),
        ("jurisdictionCountry", "Jurisdiction"), ("status", "Status"),
        ("employmentType", "Employment Type"), ("employeeCount", "Employees"),
    ],
    # ZP-PRIV B.1: aggregate cells only (no organization, run or pay date).
    "payroll": [
        ("jurisdictionCountry", "Jurisdiction"), ("currency", "Currency"), ("period", "Period"),
        ("status", "Status"), ("runCount", "Runs"), ("organizationCount", "Organizations"),
        ("employeeCount", "Workers"), ("grossPay", "Gross Pay"), ("netPay", "Net Pay"),
        ("totalDeductions", "Deductions"), ("employerCost", "Employer Cost"),
    ],
    "compliance": [
        ("packId", "Policy"), ("jurisdictionCountry", "Country"), ("jurisdictionState", "State"),
        ("version", "Version"), ("status", "Status"), ("complianceCategory", "Category"),
        ("effectiveFrom", "Effective From"), ("effectiveTo", "Effective To"),
    ],
}


@router.get("/reports/export", summary="Export a report category as CSV")
def export_report(
    type: str = Query(..., pattern="^(organizations|employees|payroll|compliance)$"),
    organization_id: Optional[int] = Query(None),
    country: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    from app.modules.super_admin import service as sa_service

    # ZP-PRIV B.2: exports count against the same probing budget as reads.
    aggregates.guard_aggregate_request(
        current_user.id,
        {"type": type, "organization_id": organization_id, "country": country, "status": status},
    )
    if type == "organizations":
        rows = sa_service.reports_organizations(db, search=search, country=country, status=status, limit=10000)["items"]
    elif type == "employees":
        totals = sa_service.reports_employee_totals(
            db, organization_id=organization_id, country=country, status=status, limit=10000)
        aggregates.guard_cohort(
            current_user.id, "workforce",
            {"organization_id": organization_id, "country": country, "status": status},
            totals.pop("_cohort"))
        rows = totals["items"]
    elif type == "payroll":
        rows = sa_service.finance_overview(
            db, country=country, status=status,
            start_date=start_date, end_date=end_date, limit=10000,
        )["items"]
    else:  # compliance
        packs = payroll_service.list_all_jurisdiction_packs(db, country=country, status=status)
        rows = [
            {
                "packId": p.pack_id, "jurisdictionCountry": p.jurisdiction_country, "jurisdictionState": p.jurisdiction_state,
                "version": p.version, "status": p.status, "complianceCategory": p.compliance_category,
                "effectiveFrom": p.effective_from, "effectiveTo": p.effective_to,
            }
            for p in packs
        ]

    csv_bytes = sa_service.rows_to_csv_bytes(_REPORT_EXPORT_COLUMNS[type], rows)
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{type}-report.csv"'},
    )


# ── Dashboard charts ─────────────────────────────────────────────────────────

@router.get("/dashboard/charts", response_model=DashboardChartsResponse, summary="Chart data for the enhanced Super Admin dashboard")
def dashboard_charts(
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.super_admin import service as sa_service

    aggregates.guard_aggregate_request(
        current_user.id, {"start_date": start_date, "end_date": end_date},
    )
    return sa_service.dashboard_charts(db, start_date=start_date, end_date=end_date)


# ── Hong Kong (ZP-HK-ENG-001) — Super Admin compliance ──────────────────
# Tenant-independent: canonical packs, evidence and gates only. Pack
# lifecycle, rates, slabs, source artifacts and test certification use the
# shared /compliance/* endpoints above (HK gates are wired into them).
from app.modules.payroll.schemas import HKCalculationPreviewRequest  # noqa: E402


@router.get("/compliance/hong-kong/statutory-summary",
            summary="Read-only: Hong Kong packs, sources, release gates G1–G7, certification items and blockers")
def get_hong_kong_statutory_summary(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.statutory_summary(db)


@router.post(
    "/compliance/hong-kong/service-registry", response_model=SgServiceRegistryResponse,
    summary="Hong Kong registry step: AVAILABLE (refused unless G1–G7, the in-force pack, golden vectors and sourced "
            "Active templates are all in place — re-checked server-side) or PLANNED (suspension). Audited, reason required",
)
def transition_hk_service_registry(
    payload: HkServiceRegistryTransition,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    return _jurisdiction_registry_step(db, "HK", payload.availability, payload.reason, current_user.id)


@router.get("/compliance/hong-kong/report-templates/compare",
            summary="Read-only: field / component / metadata diff of two Hong Kong report templates")
def compare_hong_kong_report_templates(from_id: int = Query(..., alias="from"), to_id: int = Query(..., alias="to"),
                                       current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.compare_report_templates(db, from_id, to_id)


@router.get("/compliance/hong-kong/configuration/versions",
            summary="HK statutory versions with their state (current active / next published / future draft / past / superseded / retired)")
def hong_kong_configuration_versions(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.versions(db)


@router.get("/compliance/hong-kong/configuration/packs/{pack_row_id}",
            summary="HK statutory configuration of one pack, grouped by domain (value, unit, effective dates, source, hash, consumer)")
def hong_kong_configuration_domains(pack_row_id: int, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.domains(db, pack_row_id)


@router.get("/compliance/hong-kong/configuration/resolution",
            summary="Why is this version selected? The pack and exact-year templates HK payroll uses on a date")
def hong_kong_configuration_resolution(on: date = Query(...), current_user=Depends(get_current_super_admin),
                                       db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.explain_resolution(db, on)


@router.get("/compliance/hong-kong/configuration/earning-codes",
            summary="HK earning-code catalogue (HK-006): each code's EO / MPF / SMW / IR56B mapping, status and source")
def hong_kong_earning_codes(on: Optional[date] = Query(None), pack_row_id: Optional[int] = Query(None, alias="pack"),
                            current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.earning_code_catalogue(db, on=on, pack_row_id=pack_row_id)


@router.get("/compliance/hong-kong/configuration/compare",
            summary="Row-level diff of two HK statutory versions (rates and slabs)")
def hong_kong_configuration_compare(from_id: int = Query(..., alias="from"), to_id: int = Query(..., alias="to"),
                                    current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.compare(db, from_id, to_id)


@router.put("/compliance/hong-kong/configuration/rows/{kind}/{row_id}",
            summary="Governed edit of one HK statutory row (editable packs only; source document + reason required; audited)")
def hong_kong_configuration_update_row(kind: str, row_id: int, payload: HkConfigRowUpdate,
                                       current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.update_row(db, kind, row_id, payload.model_dump(exclude_none=True), current_user.id)


# ── New Zealand signing console (ZP-NZ-ENG-001 Phase 7a, decision Option 1) ──
# Super Admin values drive the NZ calculation only through governance: a
# governed edit / sign with a source and a reason, a distinct approver (the
# editors are refused), then activation, which still refuses while any row is
# pending or any authority table is empty.
@router.get("/compliance/new-zealand/packs", summary="New Zealand packs with their status")
def new_zealand_packs(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import nz_super_admin

    return nz_super_admin.list_packs(db)


@router.get("/compliance/new-zealand/packs/{pack_row_id}/signing-status",
            summary="What still blocks activation of a New Zealand pack (pending rows, empty tables, editors)")
def new_zealand_signing_status(pack_row_id: int, current_user=Depends(get_current_super_admin),
                               db: Session = Depends(get_db)):
    from app.modules.payroll import nz_super_admin

    return nz_super_admin.signing_status(db, pack_row_id)


@router.put("/compliance/new-zealand/configuration/rows/{kind}/{row_id}",
            summary="Governed edit / sign of one New Zealand statutory row (editable packs; source + reason; audited)")
def new_zealand_configuration_update_row(kind: str, row_id: int, payload: dict = Body(...),
                                         current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import nz_super_admin

    result = nz_super_admin.update_row(db, kind, row_id, payload, current_user.id)
    db.commit()
    return result


@router.post("/compliance/new-zealand/packs/{pack_row_id}/tables/{rule_type}/rows",
             summary="Add a row to a New Zealand authority table (editable packs; source + reason; audited)")
def new_zealand_add_table_row(pack_row_id: int, rule_type: str, payload: dict = Body(...),
                              current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import nz_super_admin

    result = nz_super_admin.add_table_row(db, pack_row_id, rule_type, payload, current_user.id)
    db.commit()
    return result


@router.delete("/compliance/new-zealand/configuration/table-rows/{row_id}",
               summary="Remove a New Zealand authority-table row (editable packs; reason; audited)")
def new_zealand_delete_table_row(row_id: int, reason: Optional[str] = Query(None),
                                 current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import nz_super_admin

    result = nz_super_admin.delete_table_row(db, row_id, {"reason": reason}, current_user.id)
    db.commit()
    return result


@router.post("/compliance/new-zealand/packs/{pack_row_id}/golden-check",
             summary="Replay a New Zealand pack's Inland Revenue examples through the engine (read-only; gate G1)")
def new_zealand_golden_check(pack_row_id: int, current_user=Depends(get_current_super_admin),
                             db: Session = Depends(get_db)):
    from app.modules.payroll import nz_super_admin

    return nz_super_admin.golden_check(db, pack_row_id)


@router.post("/compliance/new-zealand/seed-draft",
             summary="Create the Draft New Zealand pack from the specification (only while none exists; reason; audited)")
def new_zealand_seed_draft(payload: dict = Body(...), current_user=Depends(get_current_super_admin),
                           db: Session = Depends(get_db)):
    from app.modules.payroll import nz_super_admin

    result = nz_super_admin.seed_draft(db, payload, current_user.id)
    db.commit()
    return result


# ── Poland signing console (ZP-PL-ENG-001 Phase 7a; spec §12 statutory content console) ──
# Same governance as New Zealand: governed edit / sign with a source and a
# reason, a distinct approver (editors refused), activation still refused while
# any row is pending or empty. Undefined policies may be signed NOT_SUPPORTED.
@router.get("/compliance/poland/packs", summary="Poland packs with their status")
def poland_packs(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import pl_super_admin

    return pl_super_admin.list_packs(db)


@router.get("/compliance/poland/packs/{pack_row_id}/configuration",
            summary="Every canonical row of a Poland pack (scalars, PIT bands, earning classes)")
def poland_configuration(pack_row_id: int, current_user=Depends(get_current_super_admin),
                         db: Session = Depends(get_db)):
    from app.modules.payroll import pl_super_admin

    return pl_super_admin.configuration(db, pack_row_id)


@router.get("/compliance/poland/packs/{pack_row_id}/signing-status",
            summary="What still blocks activation of a Poland pack (pending, empty, editors)")
def poland_signing_status(pack_row_id: int, current_user=Depends(get_current_super_admin),
                          db: Session = Depends(get_db)):
    from app.modules.payroll import pl_super_admin

    return pl_super_admin.signing_status(db, pack_row_id)


@router.put("/compliance/poland/configuration/rows/{kind}/{row_id}",
            summary="Governed edit / sign of one Poland statutory row (editable packs; source + reason; audited)")
def poland_configuration_update_row(kind: str, row_id: int, payload: dict = Body(...),
                                    current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import pl_super_admin

    result = pl_super_admin.update_row(db, kind, row_id, payload, current_user.id)
    db.commit()
    return result


@router.post("/compliance/poland/seed-draft",
             summary="Create the Draft Poland pack from the specification (only while none exists; reason; audited)")
def poland_seed_draft(payload: dict = Body(...), current_user=Depends(get_current_super_admin),
                      db: Session = Depends(get_db)):
    from app.modules.payroll import pl_super_admin

    result = pl_super_admin.seed_draft(db, payload, current_user.id)
    db.commit()
    return result


@router.post("/compliance/poland/packs/{pack_row_id}/authority-examples",
             summary="Add an official / independent worked example to a Poland pack (reviewed source; gate G1)")
def poland_add_authority_example(pack_row_id: int, payload: dict = Body(...),
                                 current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import pl_super_admin

    result = pl_super_admin.add_golden_example(db, pack_row_id, payload, getattr(current_user, "id", None))
    db.commit()
    return result


@router.post("/compliance/poland/packs/{pack_row_id}/golden-check",
             summary="Replay a Poland pack's authority examples through the engine (read-only; gate G1)")
def poland_golden_check(pack_row_id: int, current_user=Depends(get_current_super_admin),
                        db: Session = Depends(get_db)):
    from app.modules.payroll import pl_super_admin

    return pl_super_admin.golden_check(db, pack_row_id)


# ── Malaysia (ZP-MY-ENG-001 Phase 8a): governed signing console + workbook ──
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/compliance/malaysia/packs", summary="Malaysia packs with their status")
def malaysia_packs(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    return my_super_admin.list_packs(db)


@router.get("/compliance/malaysia/packs/{pack_row_id}/configuration",
            summary="Every canonical Malaysia row: national + territorial parameters, schedules, holidays, classes")
def malaysia_configuration(pack_row_id: int, current_user=Depends(get_current_super_admin),
                           db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    return my_super_admin.configuration(db, pack_row_id)


@router.get("/compliance/malaysia/packs/{pack_row_id}/signing-status",
            summary="What still blocks activation of a Malaysia pack (gate G1)")
def malaysia_signing_status(pack_row_id: int, current_user=Depends(get_current_super_admin),
                            db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    return my_super_admin.signing_status(db, pack_row_id)


@router.put("/compliance/malaysia/configuration/rows/{kind}/{row_id}",
            summary="Governed edit / sign of one Malaysia statutory row (editable packs; source + reason; audited)")
def malaysia_configuration_update_row(kind: str, row_id: int, payload: dict = Body(...),
                                      current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    result = my_super_admin.update_row(db, kind, row_id, payload, current_user.id)
    db.commit()
    return result


@router.post("/compliance/malaysia/packs/{pack_row_id}/tables/{rule_type}",
             summary="Load a whole Malaysia table into a Draft pack (all or nothing; every row unsigned; audited)")
def malaysia_replace_table(pack_row_id: int, rule_type: str, payload: dict = Body(...),
                           current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    count = my_super_admin.replace_table(db, pack_row_id, rule_type, payload.get("rows") or [], current_user.id,
                                         payload.get("reason"))
    db.commit()
    return {"ruleType": rule_type, "rows": count}


@router.post("/compliance/malaysia/seed-draft",
             summary="Create the Draft Malaysia pack from the specification (only while none exists; reason; audited)")
def malaysia_seed_draft(payload: dict = Body(...), current_user=Depends(get_current_super_admin),
                        db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    result = my_super_admin.seed_draft(db, payload, current_user.id)
    db.commit()
    return result


@router.get("/compliance/malaysia/packs/{pack_row_id}/rollover",
            summary="What rolling this Malaysia pack into the next tax year would create (read-only)")
def malaysia_rollover_plan(pack_row_id: int, current_user=Depends(get_current_super_admin),
                           db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    return my_super_admin.rollover_plan(db, pack_row_id)


@router.post("/compliance/malaysia/packs/{pack_row_id}/rollover",
             summary="Create next year's Draft Malaysia pack from this one (every row PENDING G1; reason; audited)")
def malaysia_rollover(pack_row_id: int, payload: dict = Body(...), current_user=Depends(get_current_super_admin),
                      db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    result = my_super_admin.rollover(db, pack_row_id, payload, current_user.id)
    db.commit()
    return result


@router.post("/compliance/malaysia/packs/{pack_row_id}/authority-examples",
             summary="Add an official / independent worked example to a Malaysia pack (reviewed source; gate G1)")
def malaysia_add_authority_example(pack_row_id: int, payload: dict = Body(...),
                                   current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    result = my_super_admin.add_golden_example(db, pack_row_id, payload, getattr(current_user, "id", None))
    db.commit()
    return result


@router.post("/compliance/malaysia/packs/{pack_row_id}/golden-check",
             summary="Replay a Malaysia pack's authority examples through the engine (read-only; gate G1)")
def malaysia_golden_check(pack_row_id: int, current_user=Depends(get_current_super_admin),
                          db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    return my_super_admin.golden_check(db, pack_row_id)


@router.get("/compliance/malaysia/packs/{pack_row_id}/workbook/export",
            summary="Download the Malaysia statutory workbook template with the pack's current values")
def malaysia_workbook_export(pack_row_id: int, current_user=Depends(get_current_super_admin),
                             db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    data = my_super_admin.workbook_export(db, pack_row_id)
    return StreamingResponse(io.BytesIO(data), media_type=_XLSX,
                             headers={"Content-Disposition": f'attachment; filename="malaysia-pack-{pack_row_id}.xlsx"'})


@router.post("/compliance/malaysia/packs/{pack_row_id}/workbook/preview",
             summary="Preview a filled Malaysia workbook (CHANGED / UNCHANGED / MISSING / INVALID; nothing written)")
async def malaysia_workbook_preview(pack_row_id: int, file: UploadFile = File(...),
                                    current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    data = await file.read()
    return my_super_admin.workbook_import(db, pack_row_id, data, current_user.id, apply=False,
                                         filename=file.filename or "workbook.xlsx")


@router.post("/compliance/malaysia/packs/{pack_row_id}/workbook/apply",
             summary="Apply a filled Malaysia workbook to a Draft pack (all or nothing; rows unsigned; audited)")
async def malaysia_workbook_apply(pack_row_id: int, file: UploadFile = File(...), reason: str = Form(...),
                                  current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import my_super_admin

    data = await file.read()
    result = my_super_admin.workbook_import(db, pack_row_id, data, current_user.id, apply=True, reason=reason,
                                            filename=file.filename or "workbook.xlsx")
    db.commit()
    return result


# ── Belgium signing console (ZP-BE-ENG-001 Phase 3A; spec §14 content control) ──
# Same governance as Poland: governed edit / sign with a source and a reason,
# editors refused as approver (statutory_editors hook), activation refused while
# any row is empty, unsourced or unsigned. onss_employer rows are reference only.
@router.get("/compliance/belgium/packs", summary="Belgium packs with their status")
def belgium_packs(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin

    return be_super_admin.list_packs(db)


@router.get("/compliance/belgium/packs/{pack_row_id}/configuration",
            summary="Every canonical row of a Belgium pack, grouped by catalogue group")
def belgium_configuration(pack_row_id: int, current_user=Depends(get_current_super_admin),
                          db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin

    return be_super_admin.configuration(db, pack_row_id)


@router.get("/compliance/belgium/packs/{pack_row_id}/signing-status",
            summary="What still blocks activation of a Belgium pack (pending, empty, unsourced, editors)")
def belgium_signing_status(pack_row_id: int, current_user=Depends(get_current_super_admin),
                           db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin

    return be_super_admin.signing_status(db, pack_row_id)


@router.put("/compliance/belgium/configuration/rows/{kind}/{row_id}",
            summary="Governed edit / sign of one Belgium statutory row (editable packs; source + reason; audited)")
def belgium_configuration_update_row(kind: str, row_id: int, payload: dict = Body(...),
                                     current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin

    result = be_super_admin.update_row(db, kind, row_id, payload, current_user.id)
    db.commit()
    return result


@router.post("/compliance/belgium/report-templates/seed",
             summary="Create the Draft Belgian employee-document templates for a year (activation stays gated)")
def belgium_seed_report_templates(payload: dict = Body(...), current_user=Depends(get_current_super_admin),
                                  db: Session = Depends(get_db)):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import belgium_reports

    year = str((payload or {}).get("year") or "").strip()
    if not year.isdigit():
        raise BadRequestException("year is required (YYYY).")
    rows = belgium_reports.be_seed_report_templates(db, year, current_user.id)
    db.commit()
    return {"templates": [{"id": r.id, "key": r.template_key, "type": r.report_type, "status": r.status}
                          for r in rows]}


# ── Block K2: release-gate evidence (four-eyes; never marks a gate met by itself) ──
# ── Block K3: owner / specialist decision records (proposer != decider; superseded, never overwritten) ──
# ── Block M-ECWC: the ONSS rate table (file attested + rows signed, each four-eyes) ──────────────────────────
@router.get("/compliance/belgium/packs/{pack_row_id}/onss-rate-files", summary="Belgium ONSS rate files of a pack")
def belgium_onss_rate_files_list(pack_row_id: int, current_user=Depends(get_current_super_admin),
                                 db: Session = Depends(get_db)):
    from app.modules.payroll import belgium_onss_rates

    return belgium_onss_rates.be_onss_list_rate_files(db, pack_row_id)


@router.post("/compliance/belgium/packs/{pack_row_id}/onss-rate-files",
             summary="Register an archived quarterly ONSS rate file (every record loaded as REFERENCE)")
def belgium_onss_rate_file_register(pack_row_id: int, payload: dict = Body(...),
                                    current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import belgium_onss_rates

    row = belgium_onss_rates.be_onss_register_rate_file(db, pack_row_id, payload, current_user.id)
    db.commit()
    return belgium_onss_rates.be_onss_rate_file_view(row)


@router.post("/compliance/belgium/onss-rate-files/{file_id}/attest",
             summary="Attest the archived file is the genuine ONSS publication (not the registrar)")
def belgium_onss_rate_file_attest(file_id: int, payload: dict = Body(...),
                                  current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import belgium_onss_rates

    row = belgium_onss_rates.be_onss_attest_rate_file(db, file_id, (payload or {}).get("reason"), current_user.id)
    db.commit()
    return belgium_onss_rates.be_onss_rate_file_view(row)


@router.post("/compliance/belgium/onss-rate-files/{file_id}/mark-live",
             summary="Make the supported subset of a rate file signable (PENDING)")
def belgium_onss_rate_file_mark_live(file_id: int, payload: dict = Body(...),
                                     current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import belgium_onss_rates

    out = belgium_onss_rates.be_onss_mark_live(db, file_id, payload, current_user.id)
    db.commit()
    return out


@router.get("/compliance/belgium/onss-rate-files/{file_id}/live-rows",
            summary="The rows and combinations of a rate file in active use (PENDING / SIGNED)")
def belgium_onss_rate_file_live_rows(file_id: int, current_user=Depends(get_current_super_admin),
                                     db: Session = Depends(get_db)):
    from app.modules.payroll import belgium_onss_rates

    return belgium_onss_rates.be_onss_live_rows(db, file_id)


@router.post("/compliance/belgium/onss-rates/{rate_id}/sign",
             summary="Sign one live ONSS rate row (not the registrar, not who made it live)")
def belgium_onss_rate_sign(rate_id: int, payload: dict = Body(...), current_user=Depends(get_current_super_admin),
                           db: Session = Depends(get_db)):
    from app.modules.payroll import belgium_onss_rates

    row = belgium_onss_rates.be_onss_sign_rate(db, rate_id, (payload or {}).get("reason"), current_user.id)
    db.commit()
    return {"id": row.id, "status": row.status}


@router.post("/compliance/belgium/onss-combinations/{combination_id}/sign",
             summary="Sign one live ONSS code combination (not the registrar, not who made it live)")
def belgium_onss_combination_sign(combination_id: int, payload: dict = Body(...),
                                  current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import belgium_onss_rates

    row = belgium_onss_rates.be_onss_sign_combination(db, combination_id, (payload or {}).get("reason"),
                                                      current_user.id)
    db.commit()
    return {"id": row.id, "status": row.status}


@router.get("/compliance/belgium/packs/{pack_row_id}/onss-type-rules",
            summary="Belgium ONSS ContributionType rules of a pack")
def belgium_onss_type_rules_list(pack_row_id: int, current_user=Depends(get_current_super_admin),
                                 db: Session = Depends(get_db)):
    from app.modules.payroll import belgium_onss_rates

    return belgium_onss_rates.be_onss_list_type_rules(db, pack_row_id)


@router.post("/compliance/belgium/packs/{pack_row_id}/onss-type-rules",
             summary="Add an ONSS ContributionType rule (PENDING until another Super Admin signs it)")
def belgium_onss_type_rule_add(pack_row_id: int, payload: dict = Body(...),
                               current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import belgium_onss_rates

    rule = belgium_onss_rates.be_onss_add_type_rule(db, pack_row_id, payload, current_user.id)
    db.commit()
    return {"id": rule.id, "status": rule.status}


@router.post("/compliance/belgium/onss-type-rules/{rule_id}/sign",
             summary="Sign an ONSS ContributionType rule (not its author)")
def belgium_onss_type_rule_sign(rule_id: int, payload: dict = Body(...),
                                current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import belgium_onss_rates

    rule = belgium_onss_rates.be_onss_sign_type_rule(db, rule_id, (payload or {}).get("reason"), current_user.id)
    db.commit()
    return {"id": rule.id, "status": rule.status}


@router.post("/compliance/belgium/seed-draft",
             summary="Create the Draft Belgium pack from the catalogue (only while none exists; reason; audited)")
def belgium_seed_draft(payload: dict = Body(...), current_user=Depends(get_current_super_admin),
                       db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin

    result = be_super_admin.seed_draft(db, payload, current_user.id)
    db.commit()
    return result


@router.post("/compliance/belgium/packs/{pack_row_id}/catalogue-setup",
             summary="Set up the standard Belgian catalogue in a Draft pack that lacks it (approved spec "
                     "values, other rows empty; reason; audited)")
def belgium_catalogue_setup(pack_row_id: int, payload: dict = Body(...), current_user=Depends(get_current_super_admin),
                            db: Session = Depends(get_db)):
    from app.modules.payroll import belgium_service

    result = belgium_service.be_set_up_catalogue(db, pack_row_id, current_user.id, (payload or {}).get("reason"))
    db.commit()
    return result


@router.post("/compliance/belgium/packs/{pack_row_id}/authority-examples",
             summary="Register an official / independent worked example on a Belgium pack (reviewed source; G1)")
def belgium_add_authority_example(pack_row_id: int, payload: dict = Body(...),
                                  current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin

    result = be_super_admin.add_authority_example(db, pack_row_id, payload, getattr(current_user, "id", None))
    db.commit()
    return result


@router.post("/compliance/belgium/packs/{pack_row_id}/slab-rows/{key}",
             summary="Add a row to a Belgium band / formula / table key (editable packs; source + reason; audited)")
def belgium_add_slab_row(pack_row_id: int, key: str, payload: dict = Body(...),
                         current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin

    result = be_super_admin.add_slab_row(db, pack_row_id, key, payload, current_user.id)
    db.commit()
    return result


@router.delete("/compliance/belgium/configuration/slab-rows/{row_id}",
               summary="Retire (delete) a Belgium band / formula / table row of a Draft pack (reason; audited)")
def belgium_retire_slab_row(row_id: int, reason: Optional[str] = Query(None),
                            current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin

    result = be_super_admin.retire_slab_row(db, row_id, {"reason": reason}, current_user.id)
    db.commit()
    return result


@router.put("/compliance/belgium/joint-committees/{agreement_id}/wage-modules",
            summary="Set the wage scales / overtime override of a DRAFT Belgian Joint Committee agreement (audited)")
def belgium_set_agreement_wage_modules(agreement_id: int, payload: dict = Body(...),
                                       current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin

    result = be_super_admin.set_agreement_wage_modules(db, agreement_id, payload, current_user.id)
    db.commit()
    return result


@router.get("/compliance/belgium/joint-committees",
            summary="Belgian Joint Committee packs with committee / sub-committee parsed from the agreement code")
def belgium_joint_committees(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin

    return be_super_admin.joint_committees(db)


# ── Belgium Block C2: golden certification and release-gate readiness ───────
@router.get("/compliance/belgium/packs/{pack_row_id}/golden-check",
            summary="Replay the Belgium pack's authority examples exactly (read-only; G1)")
def belgium_golden_check(pack_row_id: int, current_user=Depends(get_current_super_admin),
                         db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin, belgium_golden

    return belgium_golden.be_golden_check(db, be_super_admin._pack(db, pack_row_id))


@router.post("/compliance/belgium/packs/{pack_row_id}/golden-certification",
             summary="Record the Belgium golden-vector certification run (the shared certification the activation reads)")
def belgium_golden_certification(pack_row_id: int, current_user=Depends(get_current_super_admin),
                                 db: Session = Depends(get_db)):
    from app.modules.payroll import be_super_admin, belgium_golden

    run, check = belgium_golden.record_be_golden_certification(db, be_super_admin._pack(db, pack_row_id),
                                                               getattr(current_user, "id", None))
    db.commit()
    return {"runId": run.id, "status": run.status, "check": check}


# ── Belgium Block D3: content intake workbook and bulk signing ──────────────
@router.get("/compliance/belgium/packs/{pack_row_id}/content-workbook",
            summary="Export the Belgium content workbook (XLSX; content only, no personal data)")
def belgium_content_workbook(pack_row_id: int, current_user=Depends(get_current_super_admin),
                             db: Session = Depends(get_db)):
    from fastapi.responses import Response

    from app.modules.payroll import be_content_workbook

    name, data = be_content_workbook.be_content_workbook_export(db, pack_row_id)
    return Response(content=data,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/compliance/belgium/content-import-template",
            summary="The CSV / JSON template for importing Belgian rate / slab rows (fake example values only)")
def belgium_content_import_template(format: str = Query("csv", pattern="^(csv|json)$"),
                                    current_user=Depends(get_current_super_admin)):
    from app.modules.payroll import be_content_workbook

    name, data, media = be_content_workbook.be_content_import_template(format)
    return Response(content=data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/compliance/belgium/packs/{pack_row_id}/content-workbook/import",
             summary="Import Belgian content (XLSX workbook, CSV or JSON) into a Draft pack (dry run by default; never signs)")
async def belgium_content_workbook_import(pack_row_id: int, file: UploadFile = File(...), reason: str = Form(...),
                                          dry_run: bool = Query(True), current_user=Depends(get_current_super_admin),
                                          db: Session = Depends(get_db)):
    from app.modules.payroll import be_content_workbook

    data = await file.read()
    out = be_content_workbook.be_content_workbook_import(db, pack_row_id, data, getattr(current_user, "id", None),
                                                         reason=reason, dry_run=dry_run, filename=file.filename)
    if out["written"]:
        db.commit()
    return out


# ── Japan: governed entry of the pack data the engine needs (ZP-JP-ENG-001) ──
# Writes land in a DRAFT pack only; approval is the platform's pack approval (a second Super Admin who made none of this
# version's edits). See payroll/japan_super_admin.py.
@router.get("/compliance/japan/packs/{pack_row_id}/progress",
            summary="Japan pack data progress per table (rows, approval, dates covered, 2027 covered)")
def japan_pack_progress(pack_row_id: int, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import japan_super_admin

    return japan_super_admin.progress(db, pack_row_id)


@router.get("/compliance/japan/tables",
            summary="The Japan authority tables that can be imported, with the exact columns the engine reads")
def japan_import_tables(current_user=Depends(get_current_super_admin)):
    from app.modules.payroll import japan_super_admin

    return [{"table": spec.rule_type, "label": spec.label, "sources": list(spec.sources), "gate": spec.gate,
             "datedByRow": spec.dated, "note": spec.note,
             "columns": [{"name": c.name, "required": c.required, "hint": c.hint} for c in spec.columns]}
            for spec in japan_super_admin.tables().values()]


@router.get("/compliance/japan/import-template",
            summary="CSV / XLSX template for one Japan table (one obviously fake example row, refused on import)")
def japan_import_template(table: str = Query(...), format: str = Query("csv", pattern="^(csv|xlsx)$"),
                          current_user=Depends(get_current_super_admin)):
    from app.modules.payroll import japan_super_admin

    name, data, media = japan_super_admin.import_template(table, format)
    return Response(content=data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/compliance/japan/packs/{pack_row_id}/tables/{table}/import",
             summary="Import one Japan authority table from CSV / XLSX into a Draft pack (dry run by default; needs a source reference)")
async def japan_import_table(pack_row_id: int, table: str, file: UploadFile = File(...), source_ref: str = Form(...),
                             source_note: str = Form(...), reason: str = Form(...),
                             source_document_id: Optional[int] = Form(None), dry_run: bool = Query(True),
                             current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import japan_super_admin

    data = await file.read()
    out = japan_super_admin.import_table(db, pack_row_id, table, data, file.filename, source_ref=source_ref,
                                         source_note=source_note, reason=reason, actor_id=getattr(current_user, "id", None),
                                         source_document_id=source_document_id, dry_run=dry_run)
    if out["written"]:
        db.commit()
    return out


@router.get("/compliance/japan/packs/{pack_row_id}/earning-classes",
            summary="Japan earning classification rows (the 25 REVIEW rows are editable; specification-decided rows are locked)")
def japan_earning_classes(pack_row_id: int, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import japan_super_admin

    return japan_super_admin.earning_classes(db, pack_row_id)


@router.put("/compliance/japan/earning-classes/{row_id}",
            summary="Set a REVIEW earning classification (INCLUDED / EXCLUDED / BONUS_PATH) with a source reference and a reason")
def japan_set_earning_class(row_id: int, payload: dict = Body(...), current_user=Depends(get_current_super_admin),
                            db: Session = Depends(get_db)):
    from app.modules.payroll import japan_super_admin

    out = japan_super_admin.set_earning_class(db, row_id, payload, getattr(current_user, "id", None))
    db.commit()
    return out


@router.get("/compliance/japan/packs/{pack_row_id}/scalars",
            summary="Japan jp_* parameters with their kind, value and the values the engine accepts")
def japan_scalars(pack_row_id: int, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import japan_super_admin

    return japan_super_admin.scalar_rows(db, pack_row_id)


@router.put("/compliance/japan/scalars/{row_id}",
            summary="Set a Japan jp_* parameter (needs a source reference and a reason; text only from the engine's vocabulary)")
def japan_set_scalar(row_id: int, payload: dict = Body(...), current_user=Depends(get_current_super_admin),
                     db: Session = Depends(get_db)):
    from app.modules.payroll import japan_super_admin

    out = japan_super_admin.set_scalar(db, row_id, payload, getattr(current_user, "id", None))
    db.commit()
    return out


# Japan TEST pack (JP-TEST-SYNTHETIC): synthetic, labelled "TEST - not statutory", visible ONLY to organizations flagged as test organizations.
# Preview first (read only), then load. Same plan builder as scripts/load_jp_test_pack.py; refuses if a non-test pack would be touched; idempotent; audited.
@router.get("/compliance/japan/test-pack",
            summary="Japan TEST pack: what is loaded and exactly what a load would write (read only dry run)")
def japan_test_pack_preview(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import japan_test_pack

    return japan_test_pack.describe_jp_test_pack(db)


class JapanTestPackLoad(BaseModel):
    reason: str = Field(..., min_length=5, max_length=500)
    confirmed: bool = False


@router.post("/compliance/japan/test-pack/load",
             summary="Load / refresh the Japan TEST pack (synthetic values; test organizations only; audited)")
def japan_test_pack_load(payload: JapanTestPackLoad, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_test_pack

    if not payload.confirmed:
        raise BadRequestException("Confirm that you have read the preview: this loads SYNTHETIC values that only test organizations can use.")
    try:
        return japan_test_pack.load_jp_test_pack_with_audit(db, getattr(current_user, "id", None), payload.reason)
    except japan_test_pack.TestPackRefused as exc:
        db.rollback()
        raise BadRequestException(f"Refused: {exc}")


@router.post("/compliance/hong-kong/configuration/earning-codes/rows/{row_id}/split",
             summary="Effective-dated change of one HK earning-code catalogue row (editable packs only; reason + source; audited)")
def hong_kong_earning_code_split(row_id: int, payload: HkCatalogueRowSplit,
                                 current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.split_catalogue_row(db, row_id, payload.model_dump(exclude_none=True), current_user.id)


@router.post("/compliance/hong-kong/configuration/packs/{pack_row_id}/new-version",
             summary="Create a Draft copy of an HK statutory pack (the change / rollback path — never an in-place edit)")
def hong_kong_configuration_new_version(pack_row_id: int, payload: HkNewVersionRequest,
                                        current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    pack = hong_kong_service.new_version(db, pack_row_id, payload.version, payload.reason, current_user.id)
    return {"id": pack.id, "packId": pack.pack_id, "version": pack.version, "status": pack.status}


@router.put(
    "/compliance/hong-kong/evidence/{id}/review", response_model=SourceArtifactResponse, response_model_by_alias=True,
    summary="Hong Kong gate / decision / production-verification evidence: record the independent review outcome "
            "(ACCEPTED, or REJECTED with notes). Maker-checker; immutable; audited",
)
def review_hk_evidence(
    id: int,
    payload: HkEvidenceReview,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import hong_kong_service

    row = hong_kong_service.review_evidence(db, id, payload.outcome, payload.notes, actor_id=current_user.id)
    return SourceArtifactResponse.model_validate(row).model_copy(update={"hasFile": bool(row.file_path)})


@router.get("/compliance/hong-kong/contribution-day-disruptions",
            summary="Black-rainstorm / No. 8+ signal days recorded for the MPF contribution-day deferral")
def hk_contribution_day_disruptions(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return {"disruptions": hong_kong_service.contribution_day_disruptions(db)}


@router.post("/compliance/hong-kong/contribution-day-disruptions",
             summary="Record a black-rainstorm / No. 8+ signal day (reason required, audited); the MPF "
                     "contribution-day deferral skips it")
def record_hk_contribution_day_disruption(payload: HkContributionDayDisruption,
                                          current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    row = hong_kong_service.record_contribution_day_disruption(
        db, payload.disruptionDate, payload.signal, payload.reason, current_user.id, payload.evidenceReference)
    return {"id": row.id, "date": row.disruption_date.isoformat(), "signal": row.signal}


# ── HK platform control records (IRD software approval / eMPF / retention / readiness) ──

@router.get("/compliance/hong-kong/ird-software-approval",
            summary="The IRD software-approval register (internal validation is never IRD approval)")
def hong_kong_ird_software_approval(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.software_approval(db)


@router.post("/compliance/hong-kong/ird-software-approval/transition",
             summary="Record an IRD software-approval step from the IRD's own documents (audited)")
def hong_kong_ird_software_approval_transition(payload: HkSoftwareApprovalTransition,
                                               current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    data = payload.model_dump(exclude_none=True)
    return hong_kong_service.transition_software_approval(db, data.pop("target"), data, current_user.id)


@router.get("/compliance/hong-kong/empf-configuration",
            summary="eMPF integration configuration versions (statuses only — never secrets)")
def hong_kong_empf_configuration(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.empf_configurations(db)


@router.post("/compliance/hong-kong/empf-configuration",
             summary="Create a DRAFT eMPF configuration version")
def hong_kong_empf_configuration_create(payload: HkEmpfConfigurationCreate,
                                        current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.create_empf_configuration(db, payload.model_dump(exclude_none=True), current_user.id)


@router.post("/compliance/hong-kong/empf-configuration/{config_id}/activate",
             summary="Activate a DRAFT eMPF configuration (a Super Admin other than its maker)")
def hong_kong_empf_configuration_activate(config_id: int, payload: HkReasonBody,
                                          current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.activate_empf_configuration(db, config_id, current_user.id, payload.reason)


@router.get("/compliance/hong-kong/retention-policies",
            summary="HK retention policy per record category (BLOCKED_UNDECIDED until D-2 / D-3)")
def hong_kong_retention_policies(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import retention_service
    from app.modules.payroll import hong_kong_service

    return retention_service.retention_policies(db, "HK")


@router.post("/compliance/hong-kong/retention-policies",
             summary="Propose a retention period for a category (refused until the owner decisions are recorded)")
def hong_kong_retention_policy_propose(payload: HkRetentionProposal,
                                       current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import retention_service
    from app.modules.payroll import hong_kong_service

    return retention_service.propose_retention_policy(db, "HK", payload.model_dump(), current_user.id)


@router.post("/compliance/hong-kong/retention-policies/{policy_id}/approve",
             summary="Approve a proposed retention period (a Super Admin other than its maker)")
def hong_kong_retention_policy_approve(policy_id: int, current_user=Depends(get_current_super_admin),
                                       db: Session = Depends(get_db)):
    from app.modules.payroll import retention_service
    from app.modules.payroll import hong_kong_service

    return retention_service.approve_retention_policy(db, "HK", policy_id, current_user.id)


@router.get("/compliance/hong-kong/monitoring",
            summary="HK operational monitoring signals (platform-wide counts only — no employee data)")
def hong_kong_monitoring(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.monitoring_signals(db)


@router.get("/compliance/hong-kong/readiness-center",
            summary="HK production readiness center — every launch requirement, re-derived from the database")
def hong_kong_readiness_center(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.readiness_center(db)


@router.post("/compliance/hong-kong/calculation-preview",
             summary="Read-only: run the production Hong Kong engine against a pack's rows (any status) — writes nothing")
def preview_hong_kong_calculation(data: HKCalculationPreviewRequest, current_user=Depends(get_current_super_admin),
                                  db: Session = Depends(get_db)):
    from app.modules.payroll import hong_kong_service

    return hong_kong_service.preview_calculation(db, data)


@router.get("/compliance/hong-kong/packs/{pack_row_id}/golden-check",
            summary="Read-only: re-run the HK golden vectors against this pack's own rows (activation evidence)")
def hong_kong_pack_golden_check(pack_row_id: int, current_user=Depends(get_current_super_admin),
                                db: Session = Depends(get_db)):
    from app.core.exceptions import NotFoundException
    from app.modules.payroll import hong_kong_service
    from app.modules.payroll.models import JurisdictionPack

    pack = db.query(JurisdictionPack).filter(JurisdictionPack.id == pack_row_id,
                                             JurisdictionPack.jurisdiction_country == "HK").first()
    if pack is None:
        raise NotFoundException("Hong Kong pack", pack_row_id)
    return {"packId": pack.pack_id, "version": pack.version, **hong_kong_service.pack_golden_check(db, pack)}


# ── Switzerland (CH spec) — Quellensteuer tariff files ──────────────────
# Governed data: an authority tariff file is imported byte-for-byte, then
# validated, approved (not by its importer) and activated (not by its
# approver). Tariff rows are never edited or deleted — there is deliberately
# no PUT / PATCH / DELETE route here; a changed tariff is a new file.

@router.post("/compliance/switzerland/qst-tariffs",
             summary="Import a canton's QST tariff file (SHA-256 identity; an identical file is refused; audited)")
async def import_switzerland_qst_tariff(
    canton: str = Form(..., description="CH-XX canton code, e.g. CH-ZH"),
    format_version: str = Form(..., alias="formatVersion"),
    effective_from: date = Form(..., alias="effectiveFrom"),
    effective_to: Optional[date] = Form(None, alias="effectiveTo"),
    tax_year: Optional[int] = Form(None, alias="taxYear"),
    publication_date: Optional[date] = Form(None, alias="publicationDate"),
    source_document_id: Optional[int] = Form(None, alias="sourceDocumentId"),
    file: UploadFile = File(..., description="The authority tariff file, unmodified"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import switzerland_service

    contents = await file.read()
    return switzerland_service.import_qst_tariff_file(db, canton, contents, {
        "format_version": format_version, "effective_from": effective_from, "effective_to": effective_to,
        "tax_year": tax_year, "publication_date": publication_date, "source_document_id": source_document_id,
    }, actor_id=current_user.id)


@router.get("/compliance/switzerland/qst-tariffs",
            summary="List QST tariff files (every status, including SUPERSEDED and REJECTED)")
def list_switzerland_qst_tariffs(canton: Optional[str] = Query(None), status_filter: Optional[str] = Query(None, alias="status"),
                                 current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.list_qst_tariff_files(db, canton=canton, status=status_filter)


@router.get("/compliance/switzerland/qst-tariffs/{tariff_file_id}",
            summary="One QST tariff file by id, any status (a superseded file stays readable for replay)")
def get_switzerland_qst_tariff(tariff_file_id: int, current_user=Depends(get_current_super_admin),
                               db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.get_qst_tariff_file(db, tariff_file_id)


@router.post("/compliance/switzerland/qst-tariffs/{tariff_file_id}/validate",
             summary="Structural validation of an IMPORTED tariff file -> VALIDATED or REJECTED (report stored; audited)")
def validate_switzerland_qst_tariff(tariff_file_id: int, current_user=Depends(get_current_super_admin),
                                    db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.validate_qst_tariff_file(db, tariff_file_id, current_user.id)


@router.post("/compliance/switzerland/qst-tariffs/{tariff_file_id}/approve",
             summary="Approve a VALIDATED tariff file (a Super Admin other than its importer; audited)")
def approve_switzerland_qst_tariff(tariff_file_id: int, reason: Optional[str] = Body(None, embed=True),
                                   current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.approve_qst_tariff_file(db, tariff_file_id, current_user.id, reason)


@router.post("/compliance/switzerland/qst-tariffs/{tariff_file_id}/activate",
             summary="Activate an APPROVED tariff file (a Super Admin other than its approver); overlapping ACTIVE "
                     "files for the canton become SUPERSEDED. Audited")
def activate_switzerland_qst_tariff(tariff_file_id: int, reason: Optional[str] = Body(None, embed=True),
                                    current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.activate_qst_tariff_file(db, tariff_file_id, current_user.id, reason)


# ── Switzerland (CH Step 5) — platform catalog: scheme definitions,
# earning classification (TaxabilityRule) and wage floors ────────────────
# Same write contract as the org CH routes: Idempotency-Key required,
# X-Correlation-ID echoed, one transaction per write (ch_write).
from app.modules.payroll.switzerland_http import ChWriteContext, ch_write, ch_write_headers  # noqa: E402
from app.modules.payroll.switzerland_schemas import (  # noqa: E402
    ChCalculationPreviewRequest, ChReasonBody, ChSchemeCreate, ChSchemeUpdate, ChTaxabilityRuleCreate,
    ChWageFloorCreate,
)


@router.get("/compliance/switzerland/schemes", summary="CH scheme catalog (organization_id NULL definitions)")
def list_switzerland_catalog_schemes(scheme_type: Optional[str] = Query(None, alias="schemeType"),
                                     status_filter: Optional[str] = Query(None, alias="status"),
                                     current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.list_schemes(db, None, scheme_type=scheme_type, status=status_filter)


@router.get("/compliance/switzerland/schemes/{scheme_id}", summary="One CH catalog scheme")
def get_switzerland_catalog_scheme(scheme_id: int, current_user=Depends(get_current_super_admin),
                                   db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.get_scheme(db, scheme_id, None)


@router.post("/compliance/switzerland/schemes", summary="Create a DRAFT CH catalog scheme version")
def create_switzerland_catalog_scheme(payload: ChSchemeCreate, ctx: ChWriteContext = Depends(ch_write_headers),
                                      current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return ch_write(db, ctx, organization_id=None, operation="scheme.create", actor_id=current_user.id,
                    request=payload.model_dump(mode="json"),
                    perform=lambda: switzerland_service.create_scheme(
                        db, None, payload, current_user.id, ctx.correlation_id))


@router.put("/compliance/switzerland/schemes/{scheme_id}", summary="Edit a DRAFT CH catalog scheme")
def update_switzerland_catalog_scheme(scheme_id: int, payload: ChSchemeUpdate,
                                      ctx: ChWriteContext = Depends(ch_write_headers),
                                      current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return ch_write(db, ctx, organization_id=None, operation=f"scheme.update:{scheme_id}", actor_id=current_user.id,
                    request=payload.model_dump(mode="json", exclude_unset=True),
                    perform=lambda: switzerland_service.update_scheme(
                        db, scheme_id, None, payload, current_user.id, ctx.correlation_id))


@router.delete("/compliance/switzerland/schemes/{scheme_id}", summary="Delete an unreferenced DRAFT CH catalog scheme")
def delete_switzerland_catalog_scheme(scheme_id: int, ctx: ChWriteContext = Depends(ch_write_headers),
                                      current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return ch_write(db, ctx, organization_id=None, operation=f"scheme.delete:{scheme_id}", actor_id=current_user.id,
                    request={}, perform=lambda: switzerland_service.delete_scheme(
                        db, scheme_id, None, current_user.id, correlation_id=ctx.correlation_id))


@router.post("/compliance/switzerland/schemes/{scheme_id}/approve",
             summary="Approve a DRAFT CH catalog scheme (a Super Admin other than its author / editors)")
def approve_switzerland_catalog_scheme(scheme_id: int, payload: Optional[ChReasonBody] = None,
                                       ctx: ChWriteContext = Depends(ch_write_headers),
                                       current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    payload = payload or ChReasonBody()
    return ch_write(db, ctx, organization_id=None, operation=f"scheme.approve:{scheme_id}", actor_id=current_user.id,
                    request=payload.model_dump(mode="json"),
                    perform=lambda: switzerland_service.approve_scheme(
                        db, scheme_id, None, current_user.id, payload.reason, ctx.correlation_id))


@router.post("/compliance/switzerland/schemes/{scheme_id}/activate",
             summary="Activate an APPROVED CH catalog scheme (a Super Admin other than its approver)")
def activate_switzerland_catalog_scheme(scheme_id: int, payload: Optional[ChReasonBody] = None,
                                        ctx: ChWriteContext = Depends(ch_write_headers),
                                        current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    payload = payload or ChReasonBody()
    return ch_write(db, ctx, organization_id=None, operation=f"scheme.activate:{scheme_id}", actor_id=current_user.id,
                    request=payload.model_dump(mode="json"),
                    perform=lambda: switzerland_service.activate_scheme(
                        db, scheme_id, None, current_user.id, payload.reason, ctx.correlation_id))


@router.get("/compliance/switzerland/taxability-rules",
            summary="CH earning classification rules (Draft and Approved; only Approved rows govern)")
def list_switzerland_taxability_rules(status_filter: Optional[str] = Query(None, alias="status"),
                                      current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.list_ch_taxability_rules(db, status=status_filter)


@router.post("/compliance/switzerland/taxability-rules/apply-standard",
             summary="Apply the standard Swiss classification in one click: every regular pay item counts toward "
                     "AHV, IV, EO, ALV, UVG, BVG, KTG and QST (existing Approved rules are kept)")
def apply_standard_switzerland_taxability(payload: Optional[ChReasonBody] = None,
                                          ctx: ChWriteContext = Depends(ch_write_headers),
                                          current_user=Depends(get_current_super_admin),
                                          db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    payload = payload or ChReasonBody()
    return ch_write(db, ctx, organization_id=None, operation="taxability_rule.apply_standard",
                    actor_id=current_user.id, request=payload.model_dump(mode="json"),
                    perform=lambda: switzerland_service.apply_standard_ch_classification(
                        db, current_user.id, payload.reason, ctx.correlation_id))


@router.post("/compliance/switzerland/taxability-rules",
             summary="Save a CH earning classification rule (governs at once; closes the previous rule for the "
                     "same scope the day before)")
def create_switzerland_taxability_rule(payload: ChTaxabilityRuleCreate,
                                       ctx: ChWriteContext = Depends(ch_write_headers),
                                       current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return ch_write(db, ctx, organization_id=None, operation="taxability_rule.create", actor_id=current_user.id,
                    request=payload.model_dump(mode="json"),
                    perform=lambda: switzerland_service.create_ch_taxability_rule(
                        db, payload, current_user.id, ctx.correlation_id))


@router.post("/compliance/switzerland/taxability-rules/{rule_id}/approve",
             summary="Approve an older Draft CH classification (any Super Admin); the previous Approved rule for "
                     "the same scope is closed the day before")
def approve_switzerland_taxability_rule(rule_id: int, payload: Optional[ChReasonBody] = None,
                                        ctx: ChWriteContext = Depends(ch_write_headers),
                                        current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    payload = payload or ChReasonBody()
    return ch_write(db, ctx, organization_id=None, operation=f"taxability_rule.approve:{rule_id}",
                    actor_id=current_user.id, request=payload.model_dump(mode="json"),
                    perform=lambda: switzerland_service.approve_ch_taxability_rule(
                        db, rule_id, current_user.id, payload.reason, ctx.correlation_id))


@router.get("/compliance/switzerland/wage-floors",
            summary="CH wage floors (canton minimums, GAV, NAV) — CollectiveAgreement rows")
def list_switzerland_wage_floors(canton: Optional[str] = Query(None), status_filter: Optional[str] = Query(None, alias="status"),
                                 current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.list_ch_wage_floors(db, canton=canton, status=status_filter)


@router.post("/compliance/switzerland/wage-floors", summary="Create a Draft CH wage floor version")
def create_switzerland_wage_floor(payload: ChWageFloorCreate, ctx: ChWriteContext = Depends(ch_write_headers),
                                  current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return ch_write(db, ctx, organization_id=None, operation="wage_floor.create", actor_id=current_user.id,
                    request=payload.model_dump(mode="json"),
                    perform=lambda: switzerland_service.create_ch_wage_floor(
                        db, payload, current_user.id, ctx.correlation_id))


@router.post("/compliance/switzerland/wage-floors/{agreement_id}/approve",
             summary="Approve a Draft CH wage floor (a Super Admin other than its author)")
def approve_switzerland_wage_floor(agreement_id: int, payload: Optional[ChReasonBody] = None,
                                   ctx: ChWriteContext = Depends(ch_write_headers),
                                   current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    payload = payload or ChReasonBody()
    return ch_write(db, ctx, organization_id=None, operation=f"wage_floor.approve:{agreement_id}",
                    actor_id=current_user.id, request=payload.model_dump(mode="json"),
                    perform=lambda: switzerland_service.approve_ch_wage_floor(
                        db, agreement_id, current_user.id, payload.reason, ctx.correlation_id))


@router.post("/compliance/switzerland/wage-floors/{agreement_id}/activate",
             summary="Activate an Approved CH wage floor (a Super Admin other than its approver; source document "
                     "required); the previous Active version is Superseded")
def activate_switzerland_wage_floor(agreement_id: int, payload: Optional[ChReasonBody] = None,
                                    ctx: ChWriteContext = Depends(ch_write_headers),
                                    current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    payload = payload or ChReasonBody()
    return ch_write(db, ctx, organization_id=None, operation=f"wage_floor.activate:{agreement_id}",
                    actor_id=current_user.id, request=payload.model_dump(mode="json"),
                    perform=lambda: switzerland_service.activate_ch_wage_floor(
                        db, agreement_id, current_user.id, payload.reason, ctx.correlation_id))


@router.get("/compliance/switzerland/readiness",
            summary="Read-only: Switzerland release gates G1-G7 plus the per-canton status (re-derived on every read)")
def get_switzerland_readiness(on: Optional[date] = Query(None), current_user=Depends(get_current_super_admin),
                              db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.get_ch_readiness(db, on)


@router.post("/compliance/switzerland/calculation-preview",
             summary="Read-only: run the production resolver + Swiss engine for one employee — writes nothing")
def preview_switzerland_calculation(data: ChCalculationPreviewRequest, current_user=Depends(get_current_super_admin),
                                    db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.preview_ch_calculation(db, data)


@router.get("/compliance/switzerland/qst-tariffs/{tariff_file_id}/affected-payslips",
            summary="Read-only: the payslips / months calculated on a QST tariff file (a tariff correction lists "
                    "them for deliberate correction — nothing is recalculated)")
def switzerland_qst_tariff_affected_payslips(tariff_file_id: int, current_user=Depends(get_current_super_admin),
                                             db: Session = Depends(get_db)):
    from app.modules.payroll import switzerland_service

    return switzerland_service.qst_tariff_affected_payslips(db, tariff_file_id)

# -- South Africa (ZP-ZA-ENG-001 Phase 5) -------------------------------------

@router.get("/compliance/south-africa/summary",
            summary="South Africa compliance summary (read-only; stays PLANNED)")
def south_africa_compliance_summary(current_user=Depends(get_current_super_admin),
                                    db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_service

    return south_africa_service.statutory_summary(db)


@router.get(
    "/compliance/pack-completeness",
    summary="Which statutory pack content is missing for a country, pack windows ending soon, AE rate-unit warnings (read only)",
)
def get_pack_completeness(
    country: str = Query(..., min_length=2, max_length=2),
    pay_date: Optional[date] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Platform content only: no organization, employee or worker data is read or returned (pack rows, pack windows)."""
    from app.modules.payroll import readiness

    return readiness.pack_completeness(db, country, pay_date)


@router.get(
    "/compliance/pack-windows",
    summary="Per-country pack windows as of a date: blocked now, successor needed, gaps, overlaps (read only)",
)
def get_pack_windows(
    as_of: Optional[date] = Query(None),
    horizon_days: int = Query(150, ge=1, le=800),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Platform content only: pack rows plus the COUNTRIES of the organizations (never an employee or worker row)."""
    from app.core.jurisdiction import COUNTRY_NAME_TO_CODE
    from app.modules.payroll import pack_windows as pw
    from app.modules.payroll.models import CompanyComplianceDetails

    on = as_of or date.today()
    raw = [r[0] for r in db.query(CompanyComplianceDetails.jurisdiction_country).distinct().all() if r[0]]
    people = {(c.upper() if len(c) == 2 else COUNTRY_NAME_TO_CODE.get(c, c)).upper() for c in raw}
    return {"asOf": on.isoformat(), "horizonDays": horizon_days, "packs": pw.pack_windows(db, on, horizon_days, people_countries=people)}


# ── Jurisdiction status: pause / re-open countries (owner decision 2026-12-29, payroll/jurisdiction_pause) ──

class JurisdictionPauseRequest(BaseModel):
    reason: str = Field(..., min_length=10, max_length=500)
    effective_from: Optional[date] = Field(None, alias="effectiveFrom")
    planned_reopen: Optional[date] = Field(None, alias="plannedReopen")

    model_config = {"populate_by_name": True}


class JurisdictionReopenRequest(BaseModel):
    reason: str = Field(..., min_length=10, max_length=500)
    golden_tests_confirmed: bool = Field(False, alias="goldenTestsConfirmed")
    pilot_confirmed: bool = Field(False, alias="pilotConfirmed")

    model_config = {"populate_by_name": True}


@router.get(
    "/compliance/jurisdiction-status",
    summary="Every payroll country: live, scheduled to pause or paused, the organisations each affects, reopening checks",
)
def get_jurisdiction_status(
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Organisation names, plan and commercial status, and per-country employee COUNTS (never an employee row)."""
    from app.modules.payroll import jurisdiction_pause

    return jurisdiction_pause.status_overview(db)


@router.post(
    "/compliance/jurisdiction-status/{country_code}/pause",
    summary="Pause a country now, or schedule its pause for a later date (notice period)",
)
def pause_jurisdiction(
    country_code: str,
    data: JurisdictionPauseRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import jurisdiction_pause

    # Returns only the change (no organisation or employee counts): the page reloads GET .../jurisdiction-status.
    return jurisdiction_pause.schedule_pause(db, country_code, data.reason, data.effective_from, data.planned_reopen,
                                             actor_id=getattr(current_user, "id", None))


@router.post(
    "/compliance/jurisdiction-status/{country_code}/reopen",
    summary="Re-open a paused country, or cancel a scheduled pause",
)
def reopen_jurisdiction(
    country_code: str,
    data: JurisdictionReopenRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import jurisdiction_pause

    if jurisdiction_pause.table_paused(country_code) and not (data.golden_tests_confirmed and data.pilot_confirmed):
        raise BadRequestException("Confirm the golden tests and the pilot customer's 2 payroll cycles before re-opening.")
    return jurisdiction_pause.reopen(db, country_code, data.reason, actor_id=getattr(current_user, "id", None))
