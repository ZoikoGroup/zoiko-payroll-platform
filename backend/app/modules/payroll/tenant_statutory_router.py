"""
modules/payroll/tenant_statutory_router.py
------------------------------------------
Tenant-run employer statutory configuration and filings (ZP-PRIV decision 3).

These operations used to be Super Admin endpoints that took an
``organizationId`` query parameter and read or wrote one tenant's employer
data: France employer identity / effectif / SIRET establishments / AT-MP rate
packs / go-live, Germany accident-insurance profiles, Saudi GOSI employer
registrations and liability payment, Netherlands employer premium
decisions, US employer tax profiles (SUI), employer collective-agreement
assignments and statutory filing records.

A platform principal holds no tenant permission (ZP-PRIV A05), so they now
live here. The organization is ALWAYS the authenticated user's own — never a
URL, body or query value — and every object addressed by id is checked to
belong to it (404 otherwise, the same body as "does not exist"). The service
functions are unchanged; their maker-checker rules still apply between two
different tenant users. Super Admin keeps the platform catalog (agreement
definitions, statutory packs) and readiness status only.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.dependencies import _role_value, get_current_payroll_operator, get_current_user, get_organization_id
from app.core.exceptions import BadRequestException, NotFoundException
from app.database import get_db
from app.modules.payroll.schemas import (
    FrancePASRateUpsert,
    CollectiveAgreementResponse,
    CollectiveAgreementStatusUpdate,
    CollectiveAgreementUpsert,
    EmployerFranceProfileResponse,
    EmployerFranceProfileUpsert,
    EmployerTaxProfileResponse,
    EmployerTaxProfileUpsert,
    FranceEffectifCorrection,
    FranceEffectifRecord,
    FranceEstablishmentRatePackResponse,
    FranceEstablishmentRatePackUpdate,
    FranceEstablishmentRatePackUpsert,
    FranceEstablishmentResponse,
    FranceEstablishmentUpsert,
    FranceGoLiveRequest,
    FranceRatePackClose,
    GermanyAccidentInsuranceProfileCreate,
    GermanyAccidentInsuranceProfileResponse,
    SaEmployerProfileCreateRequest,
    SaEmployerProfileResponse,
    SaGosiLiabilityPaidRequest,
    SaGosiLiabilityResponse,
    StatutoryFilingResponse,
    StatutoryFilingUpsert,
)

router = APIRouter(tags=["Payroll — Employer statutory configuration (tenant-run)"])


def _own(row, organization_id: int, resource: str):
    """The object must exist AND belong to the caller's organization; both
    failures are the same 404 so another tenant's ids reveal nothing."""
    if row is None or getattr(row, "organization_id", None) != organization_id:
        raise NotFoundException(resource)
    return row


def _france_org(organization_id: int = Depends(get_organization_id), db: Session = Depends(get_db)) -> int:
    from app.modules.payroll import service as payroll_service

    payroll_service.require_france_organization(db, organization_id)
    return organization_id


# ── France employer identity, effectif, establishments, rate packs ─────────

@router.get("/france/employer-profile", response_model=Optional[EmployerFranceProfileResponse],
            response_model_by_alias=True, summary="Your France employer profile (null until it is set up)")
def get_france_employer_profile(organization_id: int = Depends(_france_org), db: Session = Depends(get_db)):
    from app.modules.payroll import service as payroll_service

    try:
        return payroll_service.get_employer_france_profile(db, organization_id)
    except NotFoundException:
        return None          # "not set up yet" is a normal state of the screen, not an error (it used to log a 404 on every visit)


@router.put("/france/employer-profile", response_model=EmployerFranceProfileResponse,
            response_model_by_alias=True, summary="Create or update your France employer profile")
def upsert_france_employer_profile(
    payload: EmployerFranceProfileUpsert = Body(...),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_employer_france_profile(db, organization_id, payload, actor_id=current_user.id)


@router.post("/france/effectif", response_model=EmployerFranceProfileResponse,
             response_model_by_alias=True, summary="Record your governed annual France effectif")
def record_france_effectif(
    payload: FranceEffectifRecord = Body(...),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.record_france_effectif(db, organization_id, payload, actor_id=current_user.id)


@router.post("/france/effectif/corrections", response_model=EmployerFranceProfileResponse,
             response_model_by_alias=True, summary="Correct a recorded France effectif year")
def correct_france_effectif(
    payload: FranceEffectifCorrection = Body(...),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.correct_france_effectif(db, organization_id, payload, actor_id=current_user.id)


def _require_valid_siret(siret) -> None:
    from app.modules.payroll.france_identifiers import siret_problem

    problem = siret_problem(siret)
    if problem:
        raise BadRequestException(problem)


@router.get("/france/establishments", response_model=List[FranceEstablishmentResponse],
            response_model_by_alias=True, summary="Your France establishments (SIRET registry)")
def list_france_establishments(organization_id: int = Depends(_france_org), db: Session = Depends(get_db)):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_france_establishments(db, organization_id)


@router.post("/france/establishments", response_model=FranceEstablishmentResponse,
             response_model_by_alias=True, summary="Register a France establishment (SIRET)")
def create_france_establishment(
    payload: FranceEstablishmentUpsert = Body(...),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    _require_valid_siret(payload.siret)
    return payroll_service.upsert_france_establishment(db, organization_id, payload, actor_id=current_user.id)


@router.put("/france/establishments/{establishment_id}", response_model=FranceEstablishmentResponse,
            response_model_by_alias=True, summary="Update or deactivate a France establishment")
def update_france_establishment(
    establishment_id: int,
    payload: FranceEstablishmentUpsert = Body(...),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    _require_valid_siret(payload.siret)
    return payroll_service.upsert_france_establishment(
        db, organization_id, payload, establishment_id=establishment_id, actor_id=current_user.id)


@router.get("/france/establishment-rate-packs", response_model=List[FranceEstablishmentRatePackResponse],
            response_model_by_alias=True, summary="Your France establishment AT/MP rate packs")
def list_france_establishment_rate_packs(
    siret: Optional[str] = Query(None),
    organization_id: int = Depends(_france_org),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_france_establishment_rate_packs(db, organization_id, siret=siret)


@router.put("/france/establishment-rate-packs", response_model=FranceEstablishmentRatePackResponse,
            response_model_by_alias=True, summary="Append a France establishment rate-pack period")
def upsert_france_establishment_rate_pack(
    payload: FranceEstablishmentRatePackUpsert = Body(...),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    if getattr(payload, "siret", None):
        _require_valid_siret(payload.siret)
    return payroll_service.upsert_france_establishment_rate_pack(db, organization_id, payload, actor_id=current_user.id)


@router.patch("/france/establishment-rate-packs/{pack_id}", response_model=FranceEstablishmentRatePackResponse,
              response_model_by_alias=True, summary="Edit a France rate-pack period that has not started")
def update_france_establishment_rate_pack(
    pack_id: int,
    payload: FranceEstablishmentRatePackUpdate = Body(...),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.update_france_establishment_rate_pack(
        db, organization_id, pack_id, payload, actor_id=current_user.id)


@router.post("/france/establishment-rate-packs/{pack_id}/close", response_model=FranceEstablishmentRatePackResponse,
             response_model_by_alias=True, summary="Close an open France rate-pack period")
def close_france_establishment_rate_pack(
    pack_id: int,
    payload: FranceRatePackClose = Body(...),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.close_france_establishment_rate_pack(
        db, organization_id, pack_id, payload, actor_id=current_user.id)


# ── France PAS rates: entered and approved by the organization's Org Admin / Payroll Admin (ZP-PRIV: personal tax data). The approver may
# be the person who entered the rate, with a confirmation; the mode (SELF_APPROVED | SECOND_USER) is recorded and audited. ──

@router.get("/france/pas-rates", summary="Your France PAS rates (including those awaiting approval)")
def list_france_pas_rates(
    employee_id: Optional[int] = Query(None),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.schemas import FrancePASRateResponse

    rows = payroll_service.list_france_pas_rates(db, organization_id, employee_id=employee_id)
    return [FrancePASRateResponse.model_validate(r).model_dump(by_alias=True, mode="json") | {"createdById": r.created_by_id}
            for r in rows]


@router.post("/france/pas-rates", summary="Enter a France PAS rate from the DGFiP rate return / CRM; it waits for an Org Admin / Payroll Admin approval")
def enter_france_pas_rate(
    payload: FrancePASRateUpsert = Body(...),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.schemas import FrancePASRateResponse

    row = payroll_service.ingest_france_pas_rate(db, organization_id, payload, actor_id=current_user.id, require_approval=True)
    return FrancePASRateResponse.model_validate(row).model_dump(by_alias=True, mode="json") | {
        "warnings": payroll_service.france_pas_rate_warnings(db, payload)}


@router.post("/france/pas-rates/import", summary="Enter several France PAS rates at once; each row is validated on its own (dry_run=true: validate only)")
def import_france_pas_rates(
    rows: List[FrancePASRateUpsert] = Body(...),
    dry_run: bool = Query(False),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    """Row by row: a refused row is reported with its row number and exact reason and never blocks the others. Every accepted row
    waits for approval, exactly like a single entry. Each accepted row carries any non-blocking warnings."""
    from app.modules.payroll import service as payroll_service

    accepted, refused, seen = [], [], set()
    for n, row in enumerate(rows, start=1):
        key = (row.employeeId, row.effectiveFrom)
        if key in seen:
            refused.append({"row": n, "employeeId": row.employeeId,
                            "reason": f"Employee {row.employeeId} appears twice in the file with the same start date {row.effectiveFrom}."})
            continue
        seen.add(key)
        try:
            if dry_run:
                payroll_service.ingest_france_pas_rate(db, organization_id, row, actor_id=current_user.id,
                                                       require_approval=True, validate_only=True)
                accepted.append({"row": n, "id": None, "warnings": payroll_service.france_pas_rate_warnings(db, row)})
            else:
                accepted.append({"row": n, "warnings": payroll_service.france_pas_rate_warnings(db, row), "id": payroll_service.ingest_france_pas_rate(
                    db, organization_id, row, actor_id=current_user.id, require_approval=True).id})
        except (BadRequestException, NotFoundException) as exc:
            db.rollback()
            refused.append({"row": n, "employeeId": row.employeeId, "reason": str(getattr(exc, "detail", exc))})
    return {"dryRun": dry_run, "accepted": accepted, "refused": refused}


@router.post("/france/pas-rates/{rate_id}/decision", summary="An Org Admin / Payroll Admin approves or rejects an entered France PAS rate (own entries need the confirmation)")
def decide_france_pas_rate(
    rate_id: int,
    decision: str = Body(..., embed=True),
    reason: Optional[str] = Body(None, embed=True),
    confirmed: bool = Body(False, embed=True),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.schemas import FrancePASRateResponse

    row = payroll_service.approve_france_pas_rate(db, organization_id, rate_id, current_user.id, decision=decision, reason=reason,
                                                 confirmed=confirmed)
    return FrancePASRateResponse.model_validate(row).model_dump(by_alias=True, mode="json")



@router.get("/france/readiness", summary="Your France go-live readiness checks")
def get_france_readiness(
    for_period: Optional[date] = Query(None),
    organization_id: int = Depends(_france_org),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.get_france_readiness(db, organization_id, for_period=for_period)


@router.post("/france/go-live", summary="Mark your France payroll LIVE (only when every readiness check passes)")
def set_france_live(
    payload: FranceGoLiveRequest = Body(default_factory=FranceGoLiveRequest),
    organization_id: int = Depends(_france_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.set_france_live(db, organization_id, payload, actor_id=current_user.id)


# ── Germany accident-insurance profiles (employer/carrier specific) ────────

def _germany_profile(db: Session, record_id: int, organization_id: int):
    from app.modules.payroll.models import GermanyAccidentInsuranceProfile

    row = db.query(GermanyAccidentInsuranceProfile).filter(GermanyAccidentInsuranceProfile.id == record_id).first()
    return _own(row, organization_id, "Accident insurance profile")


@router.get("/germany/accident-insurance-profiles", response_model=List[GermanyAccidentInsuranceProfileResponse],
            response_model_by_alias=True, summary="Your Germany accident-insurance profiles")
def list_germany_accident_insurance_profiles(
    organization_id: int = Depends(get_organization_id), db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_germany_accident_insurance_profiles(db, organization_id=organization_id)


@router.get("/germany/accident-insurance-profiles/{id}", response_model=GermanyAccidentInsuranceProfileResponse,
            response_model_by_alias=True, summary="One of your Germany accident-insurance profiles")
def get_germany_accident_insurance_profile(
    id: int, organization_id: int = Depends(get_organization_id), db: Session = Depends(get_db),
):
    return _germany_profile(db, id, organization_id)


@router.post("/germany/accident-insurance-profiles", response_model=GermanyAccidentInsuranceProfileResponse,
             response_model_by_alias=True, status_code=status.HTTP_201_CREATED,
             summary="Record a new DRAFT accident-insurance profile version")
def create_germany_accident_insurance_profile(
    payload: GermanyAccidentInsuranceProfileCreate,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    payload = payload.model_copy(update={"organization_id": organization_id})
    return payroll_service.create_germany_accident_insurance_profile_record(db, payload, actor_id=current_user.id)


@router.put("/germany/accident-insurance-profiles/{id}/approve", response_model=GermanyAccidentInsuranceProfileResponse,
            response_model_by_alias=True, summary="Approve an accident-insurance profile (a second user)")
def approve_germany_accident_insurance_profile(
    id: int,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    _germany_profile(db, id, organization_id)
    return payroll_service.set_germany_accident_insurance_profile_approver(db, id, actor_id=current_user.id)


@router.put("/germany/accident-insurance-profiles/{id}/status", response_model=GermanyAccidentInsuranceProfileResponse,
            response_model_by_alias=True, summary="Advance an accident-insurance profile's lifecycle status")
def set_germany_accident_insurance_profile_status(
    id: int,
    status_value: str = Query(..., alias="status"),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    _germany_profile(db, id, organization_id)
    return payroll_service.set_germany_accident_insurance_profile_status(db, id, status_value, actor_id=current_user.id)


# ── Saudi Arabia employer GOSI registration + liability payment ────────────

@router.get("/saudi-arabia/employer-profiles", response_model=list[SaEmployerProfileResponse],
            response_model_by_alias=True, summary="Your effective-dated GOSI employer registrations")
def list_sa_employer_profiles(organization_id: int = Depends(get_organization_id), db: Session = Depends(get_db)):
    from app.modules.payroll import saudi_arabia_service

    return saudi_arabia_service.list_sa_employer_profiles(db, organization_id)


@router.post("/saudi-arabia/employer-profiles", response_model=SaEmployerProfileResponse,
             response_model_by_alias=True, summary="Record a new GOSI employer registration version")
def create_sa_employer_profile(
    data: SaEmployerProfileCreateRequest,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service

    return saudi_arabia_service.create_sa_employer_profile(db, organization_id, data, current_user.id)


@router.post("/saudi-arabia/employer-profiles/{profile_id}/approve", response_model=SaEmployerProfileResponse,
             response_model_by_alias=True, summary="Approve a DRAFT GOSI employer profile")
def approve_sa_employer_profile(
    profile_id: int,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service

    return saudi_arabia_service.approve_sa_employer_profile(db, organization_id, profile_id, current_user.id)


@router.post("/saudi-arabia/gosi-liabilities/{liability_id}/paid", response_model=SaGosiLiabilityResponse,
             response_model_by_alias=True, summary="Mark one of your DRAFT GOSI liabilities paid")
def mark_sa_gosi_liability_paid(
    liability_id: int,
    data: SaGosiLiabilityPaidRequest,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import saudi_arabia_service

    return saudi_arabia_service.mark_sa_gosi_liability_paid(
        db, organization_id, liability_id, data.paymentReference, current_user.id)


# ── Netherlands employer premium decisions (Aof / Whk) ─────────────────────

def _premium_row(row) -> Dict[str, Any]:
    # Same serialisation as the (retired) Super Admin NL endpoint.
    from app.modules.payroll.netherlands_router import _PREMIUM_FIELDS, _row

    return _row(row, _PREMIUM_FIELDS)


def _opt_dec(value) -> Optional[Decimal]:
    return None if value in (None, "") else Decimal(str(value))


@router.get("/netherlands/premium-decisions", summary="Your employer premium decisions")
def list_nl_premium_decisions(organization_id: int = Depends(get_organization_id), db: Session = Depends(get_db)):
    from app.modules.payroll.models import PayrollNlEmployerPremiumDecision as M

    rows = (db.query(M).filter(M.organization_id == organization_id)
            .order_by(M.tax_year.desc(), M.effective_from.desc()).all())
    return [_premium_row(r) for r in rows]


@router.post("/netherlands/premium-decisions", summary="Record a DRAFT premium decision with its evidence")
def create_nl_premium_decision(
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import netherlands_service as nl

    try:
        row = nl.create_premium_decision(
            db, organization_id=organization_id, tax_year=int(payload["tax_year"]),
            aof_size_class=payload["aof_size_class"], aof_basis_year=int(payload["aof_basis_year"]),
            aof_basis_premium_wage=Decimal(str(payload["aof_basis_premium_wage"])),
            decision_reference=payload["decision_reference"],
            decision_date=date.fromisoformat(payload["decision_date"]),
            effective_from=date.fromisoformat(payload["effective_from"]), actor_id=current_user.id,
            whk_wga_pct=_opt_dec(payload.get("whk_wga_pct")),
            whk_zw_flex_pct=_opt_dec(payload.get("whk_zw_flex_pct")),
            whk_wga_employee_recoverable_pct=_opt_dec(payload.get("whk_wga_employee_recoverable_pct")),
            sector_code=payload.get("sector_code") or None,
            evidence_artifact_id=payload.get("evidence_artifact_id"))
    except (KeyError, ValueError) as exc:
        raise BadRequestException(f"invalid premium decision: {exc}")
    db.commit()
    db.refresh(row)
    return _premium_row(row)


@router.put("/netherlands/premium-decisions/{decision_id}/activate",
            summary="Activate a premium decision (four-eyes; supersedes the active one)")
def activate_nl_premium_decision(
    decision_id: int,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import netherlands_service as nl

    row = nl.activate_premium_decision(db, decision_id, organization_id, actor_id=current_user.id)
    db.commit()
    db.refresh(row)
    return _premium_row(row)


# ── US employer tax profiles (SUI and similar) ──────────────────────────────

@router.get("/compliance/employer-tax-profiles", response_model=List[EmployerTaxProfileResponse],
            response_model_by_alias=True, summary="Your employer-specific tax profiles (SUI and similar)")
def list_employer_tax_profiles(
    jurisdictionId: Optional[str] = Query(None),
    organization_id: int = Depends(get_organization_id),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_employer_tax_profiles(db, organization_id=organization_id,
                                                      jurisdiction_id=jurisdictionId)


@router.put("/compliance/employer-tax-profiles", response_model=EmployerTaxProfileResponse,
            response_model_by_alias=True, summary="Create or update one of your employer tax profiles")
def upsert_employer_tax_profile(
    payload: EmployerTaxProfileUpsert,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.models import EmployerTaxProfile

    if getattr(payload, "id", None):
        _own(db.query(EmployerTaxProfile).filter(EmployerTaxProfile.id == payload.id).first(),
             organization_id, "Employer tax profile")
    payload = payload.model_copy(update={"organizationId": organization_id})
    return payroll_service.upsert_employer_tax_profile(db, payload, actor_id=current_user.id)


@router.delete("/compliance/employer-tax-profiles/{id}", summary="Delete one of your employer tax profiles")
def delete_employer_tax_profile(
    id: int,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.models import EmployerTaxProfile

    _own(db.query(EmployerTaxProfile).filter(EmployerTaxProfile.id == id).first(),
         organization_id, "Employer tax profile")
    payroll_service.delete_employer_tax_profile(db, id, actor_id=current_user.id)
    return {"message": "Employer tax profile deleted."}


# ── Employer collective-agreement assignments ───────────────────────────────

@router.get("/compliance/collective-agreements", response_model=List[CollectiveAgreementResponse],
            response_model_by_alias=True,
            summary="Collective-agreement definitions plus your organization's own assignments")
def list_collective_agreements(
    country: str = Query("SE"),
    organization_id: int = Depends(get_organization_id),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_collective_agreements(db, country, organization_id)


@router.post("/compliance/collective-agreements", response_model=CollectiveAgreementResponse,
             response_model_by_alias=True, summary="Create or edit your Draft collective-agreement assignment")
def upsert_collective_agreement(
    data: CollectiveAgreementUpsert,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.models import CollectiveAgreement

    if data.id:
        _own(db.query(CollectiveAgreement).filter(CollectiveAgreement.id == data.id).first(),
             organization_id, "Collective agreement")
    data = data.model_copy(update={"organizationId": organization_id})
    return payroll_service.upsert_collective_agreement(db, data, actor_id=current_user.id)


@router.post("/compliance/collective-agreements/{agreement_id}/status", response_model=CollectiveAgreementResponse,
             response_model_by_alias=True, summary="Move your collective-agreement assignment through its lifecycle")
def set_collective_agreement_status(
    agreement_id: int,
    data: CollectiveAgreementStatusUpdate,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.models import CollectiveAgreement

    _own(db.query(CollectiveAgreement).filter(CollectiveAgreement.id == agreement_id).first(),
         organization_id, "Collective agreement")
    return payroll_service.set_collective_agreement_status(
        db, agreement_id, data.status, actor_id=current_user.id, reason=data.reason)


# ── Statutory filing records (Filings & Remittances) ────────────────────────

@router.get("/filings/records", response_model=List[StatutoryFilingResponse], response_model_by_alias=True,
            summary="Your statutory filing records, most recently updated first")
def list_statutory_filing_records(organization_id: int = Depends(get_organization_id), db: Session = Depends(get_db)):
    from app.modules.payroll import service as payroll_service

    return payroll_service.list_statutory_filings(db, organization_id)


@router.put("/filings/records", response_model=StatutoryFilingResponse, response_model_by_alias=True,
            summary="Record or update one of your statutory filing statuses")
def upsert_statutory_filing_record(
    payload: StatutoryFilingUpsert,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    return payroll_service.upsert_statutory_filing(db, organization_id, payload, actor_id=current_user.id)


@router.delete("/filings/records/{filing_id}", summary="Delete one of your statutory filing records")
def delete_statutory_filing_record(
    filing_id: int,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import service as payroll_service

    payroll_service.delete_statutory_filing(db, filing_id, actor_id=current_user.id,
                                            organization_id=organization_id)
    return {"success": True, "message": "Filing record deleted."}


# ── Netherlands: the organization's own earning-classification overrides and
# pension schemes (the platform catalog stays with Super Admin) ─────────────

@router.get("/netherlands/earning-classifications",
            summary="Earning classifications: platform catalog + your organization's overrides")
def list_nl_earning_classifications(organization_id: int = Depends(get_organization_id),
                                    db: Session = Depends(get_db)):
    from sqlalchemy import or_

    from app.modules.payroll.models import PayrollNlEarningClassification as M
    from app.modules.payroll.netherlands_router import _CLASS_FIELDS, _row

    q = db.query(M).filter(or_(M.organization_id.is_(None), M.organization_id == organization_id))
    return [_row(r, _CLASS_FIELDS) for r in q.order_by(M.earning_code, M.effective_from.desc()).all()]


@router.post("/netherlands/earning-classifications",
             summary="Record your organization's override of an earning classification")
def create_nl_earning_classification(
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import netherlands_service as nl
    from app.modules.payroll.netherlands_router import _CLASS_FIELDS, _row

    try:
        row = nl.create_earning_classification(
            db, organization_id=organization_id, earning_code=payload["earning_code"].strip(),
            effective_from=date.fromisoformat(payload["effective_from"]),
            remuneration_type=payload["remuneration_type"], wage_tax=bool(payload["wage_tax"]),
            employee_insurance_wage=bool(payload["employee_insurance_wage"]), zvw_wage=bool(payload["zvw_wage"]),
            pensionable=bool(payload["pensionable"]), wkr_treatment=payload["wkr_treatment"],
            vacation_allowance_basis=bool(payload["vacation_allowance_basis"]),
            minimum_wage_reckonable=bool(payload["minimum_wage_reckonable"]),
            evidence_policy=payload.get("evidence_policy") or "NONE")
    except (KeyError, ValueError, AttributeError) as exc:
        raise BadRequestException(f"invalid earning classification: {exc}")
    db.commit()
    db.refresh(row)
    return _row(row, _CLASS_FIELDS)


@router.post("/netherlands/pension-schemes", summary="Record your organization's own pension scheme")
def create_nl_pension_scheme(
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import netherlands_service as nl
    from app.modules.payroll.netherlands_router import _PENSION_FIELDS, _row

    try:
        row = nl.create_pension_scheme(
            db, organization_id=organization_id, fund_name=payload["fund_name"],
            scheme_code=payload["scheme_code"], effective_from=date.fromisoformat(payload["effective_from"]),
            basis_rule=payload["basis_rule"], employee_pct=Decimal(str(payload["employee_pct"])),
            employer_pct=Decimal(str(payload["employer_pct"])),
            franchise_amount=Decimal(str(payload.get("franchise_amount") or "0")),
            max_pensionable_salary=_opt_dec(payload.get("max_pensionable_salary")),
            mandatory_sector=bool(payload.get("mandatory_sector")),
            collective_agreement_id=payload.get("collective_agreement_id") or None,
            evidence_artifact_id=payload.get("evidence_artifact_id") or None)
    except (KeyError, ValueError) as exc:
        raise BadRequestException(f"invalid pension scheme: {exc}")
    db.commit()
    db.refresh(row)
    return _row(row, _PENSION_FIELDS)


# ── Netherlands 30% facility (expat) decisions - per employee, tenant-run ──

@router.get("/netherlands/expat-decisions", summary="Your 30% facility decisions")
def list_nl_expat_decisions(organization_id: int = Depends(get_organization_id),
                            current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    from app.core.authz.principal import principal_from_user
    from app.core.authz.scopes import tenant_scoped
    from app.modules.payroll.models import PayrollEmployee, PayrollNlExpatDecision as M
    from app.modules.payroll.netherlands_router import _EXPAT_FIELDS, _row

    names = {e.id: e.name for e in tenant_scoped(db, PayrollEmployee, principal_from_user(current_user))}
    return [{**_row(r, _EXPAT_FIELDS), "employee_name": names.get(r.employee_id)}
            for r in db.query(M).filter(M.organization_id == organization_id).order_by(M.granted_from.desc()).all()]


@router.post("/netherlands/expat-decisions", summary="Record a decision (PENDING until verified against the document)")
def create_nl_expat_decision(
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import netherlands_service as nl
    from app.modules.payroll.netherlands_router import _EXPAT_FIELDS, _row

    try:
        row = nl.record_expat_decision(
            db, organization_id=organization_id, employee_id=int(payload["employee_id"]),
            decision_reference=payload["decision_reference"],
            decision_date=date.fromisoformat(payload["decision_date"]),
            granted_from=date.fromisoformat(payload["granted_from"]),
            granted_to=date.fromisoformat(payload["granted_to"]) if payload.get("granted_to") else None,
            method=payload["method"], threshold_category=payload["threshold_category"],
            allowance_pct=Decimal(str(payload["allowance_pct"])), actor_id=current_user.id,
            evidence_artifact_id=payload.get("evidence_artifact_id") or None)
    except (KeyError, ValueError) as exc:
        raise BadRequestException(f"invalid expat decision: {exc}")
    db.commit()
    db.refresh(row)
    return _row(row, _EXPAT_FIELDS)


@router.put("/netherlands/expat-decisions/{decision_id}/{action}", summary="verify / revoke a decision")
def transition_nl_expat_decision(
    decision_id: int,
    action: str,
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import netherlands_service as nl
    from app.modules.payroll.netherlands_router import _EXPAT_FIELDS, _row

    if action == "verify":
        row = nl.verify_expat_decision(db, decision_id, organization_id, actor_id=current_user.id)
    elif action == "revoke":
        row = nl.revoke_expat_decision(db, decision_id, organization_id, actor_id=current_user.id)
    else:
        raise BadRequestException("action must be verify or revoke")
    db.commit()
    db.refresh(row)
    return _row(row, _EXPAT_FIELDS)


# ── Switzerland: read-only calculation preview for one of YOUR employees ───

@router.post("/switzerland/calculation-preview",
             summary="Read-only: production resolver + Swiss engine for one of your employees (writes nothing)")
def preview_ch_calculation_for_tenant(
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import switzerland_service
    from app.modules.payroll.switzerland_schemas import ChCalculationPreviewRequest

    # The organization is always the caller's own; the employee must be one
    # of its workers (the data-layer scope makes any other id invisible).
    data = ChCalculationPreviewRequest(**{**payload, "organizationId": organization_id})
    return switzerland_service.preview_ch_calculation(db, data)

# -- South Africa (ZP-ZA-ENG-001 Phase 5) -------------------------------------

def _za_org(organization_id: int = Depends(get_organization_id)) -> int:
    # No dormancy switch since the gate removal (owner decision 2026-11-25).
    return organization_id


def _za_row(row, fields):
    return {name: getattr(row, name, None) for name in fields}


_ZA_REGISTRATION_FIELDS = (
    "id", "organization_id", "effective_from", "effective_to", "paye_reference",
    "uif_reference", "sdl_reference", "coida_reference", "sdl_liable",
    "sdl_exemption_reason", "eti_registered", "sector_code", "bargaining_council",
    "evidence_ref", "source_document_id", "status", "created_by_id",
    "approved_by_id", "approved_at", "previous_version_id", "approval_mode", "approval_confirmed", "za_journal_accounts",
)

_ZA_DIRECTIVE_FIELDS = (
    "id", "organization_id", "employee_id", "directive_number", "directive_type",
    "rate_pct", "amount", "tax_year", "issue_date", "effective_from", "effective_to",
    "instruction", "evidence_artifact_id", "evidence_sha256", "status",
    "created_by_id", "approved_by_id", "approved_at", "approval_mode", "approval_confirmed", "applied_payslip_item_id",
)

_ZA_ETI_FIELDS = (
    "id", "organization_id", "employee_id", "claim_month", "qualifying_month_no",
    "paid_hours", "remuneration", "normalised_remuneration", "eti_amount",
    "content_hash", "status", "payroll_run_id", "payslip_item_id", "reverses_id",
    "created_by_id",
)


@router.get("/south-africa/employer-registrations",
            summary="Your South Africa employer registrations")
def list_za_employer_registrations(organization_id: int = Depends(_za_org),
                                   db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_service as za

    return [_za_row(r, _ZA_REGISTRATION_FIELDS)
            for r in za.list_za_employer_registrations(db, organization_id)]


@router.post("/south-africa/employer-registrations",
             summary="Record a DRAFT South Africa employer registration")
def create_za_employer_registration(
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_service as za

    row = za.create_za_employer_registration(db, organization_id, payload,
                                             actor_id=current_user.id)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_REGISTRATION_FIELDS)


@router.post("/south-africa/employer-registrations/{registration_id}/approve",
             summary="Approve a DRAFT South Africa employer registration (four-eyes)")
def approve_za_employer_registration(
    registration_id: int,
    confirmed: bool = Body(False, embed=True),
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_service as za

    row = za.approve_za_employer_registration(db, registration_id,
                                              approver_id=current_user.id,
                                              organization_id=organization_id,
                                              actor_role=_role_value(current_user), confirmed=confirmed)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_REGISTRATION_FIELDS)


def _za_test_data(fn, *args):
    from app.core.exceptions import ForbiddenException
    from app.modules.payroll import synthetic_fill

    try:
        return fn(*args)
    except synthetic_fill.FillRefused as exc:
        raise ForbiddenException(str(exc))


@router.get("/south-africa/test-data/plan",
            summary="TEST organization only: the default South Africa statutory profiles the test-data filler would create (read only)")
def za_test_data_plan(organization_id: int = Depends(_za_org), current_user=Depends(get_current_payroll_operator),
                      db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_test_data

    return _za_test_data(south_africa_test_data.za_test_data_plan, db, organization_id)


@router.post("/south-africa/test-data/profiles",
             summary="TEST organization only: record a default TEST statutory profile for every active ZA employee without one (audited)")
def za_test_data_create(confirm_org_name: str = Query("", description="Type the organization's exact name to confirm"),
                        organization_id: int = Depends(_za_org), current_user=Depends(get_current_payroll_operator),
                        db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_test_data

    return _za_test_data(south_africa_test_data.create_za_test_profiles, db, organization_id,
                         getattr(current_user, "id", None), confirm_org_name)


@router.post("/south-africa/employees/normalise-basic",
             summary="List (dry run, default) or apply: record the whole salary as Basic for ZA employees that carry an invented HRA/special-allowance split (audited)")
def za_normalise_basic(apply: bool = Body(False, embed=True), organization_id: int = Depends(_za_org),
                       current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_service as za

    result = za.normalise_za_basic(db, organization_id, getattr(current_user, "id", None), apply=apply)
    db.commit()
    return result


@router.get("/south-africa/employees/{employee_id}/directives",
            summary="A South Africa employee's tax directives")
def list_za_directives(employee_id: int, organization_id: int = Depends(_za_org),
                       db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_service as za

    return [_za_row(r, _ZA_DIRECTIVE_FIELDS)
            for r in za.list_za_directives(db, organization_id, employee_id)]


@router.post("/south-africa/employees/{employee_id}/directives",
             summary="Capture a SARS tax directive with evidence")
def capture_za_directive(
    employee_id: int,
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_service as za

    row = za.capture_za_directive(
        db, organization_id=organization_id, employee_id=employee_id,
        directive_number=payload.get("directiveNumber") or payload.get("directive_number"),
        directive_type=payload.get("directiveType") or payload.get("directive_type"),
        tax_year=payload.get("taxYear") or payload.get("tax_year"),
        issue_date=payload.get("issueDate") or payload.get("issue_date"),
        effective_from=payload.get("effectiveFrom") or payload.get("effective_from"),
        effective_to=payload.get("effectiveTo") or payload.get("effective_to"),
        rate_pct=payload.get("ratePct") if "ratePct" in payload else payload.get("rate_pct"),
        amount=payload.get("amount"),
        instruction=payload.get("instruction"),
        evidence_artifact_id=(payload.get("evidenceArtifactId")
                              if "evidenceArtifactId" in payload
                              else payload.get("evidence_artifact_id")),
        evidence_sha256=payload.get("evidenceSha256") or payload.get("evidence_sha256"),
        actor_id=current_user.id)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_DIRECTIVE_FIELDS)


@router.post("/south-africa/directives/{directive_id}/approve",
             summary="Approve a CAPTURED tax directive (four-eyes)")
def approve_za_directive(
    directive_id: int,
    confirmed: bool = Body(False, embed=True),
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_service as za

    row = za.approve_za_directive(db, directive_id, approver_id=current_user.id,
                                  organization_id=organization_id,
                                  actor_role=_role_value(current_user), confirmed=confirmed)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_DIRECTIVE_FIELDS)


@router.post("/south-africa/directives/{directive_id}/revoke",
             summary="Revoke a tax directive (status change; evidence retained)")
def revoke_za_directive(
    directive_id: int,
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_service as za

    row = za.revoke_za_directive(db, directive_id, actor_id=current_user.id,
                                 organization_id=organization_id)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_DIRECTIVE_FIELDS)


@router.get("/south-africa/eti-ledger", summary="Read-only South Africa ETI ledger")
def list_za_eti_ledger(employee_id: Optional[int] = Query(default=None),
                       organization_id: int = Depends(_za_org),
                       db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_service as za

    return [_za_row(r, _ZA_ETI_FIELDS)
            for r in za.list_za_eti_ledger(db, organization_id, employee_id)]


# -- South Africa SARS filing and reconciliation (ZP-ZA-ENG-001 Phase 8) -------
# Export-and-evidence only (ZA-002): builders read committed payroll; artefacts
# are versioned, four-eyes approved and never overwritten (ZA-019/ZA-020).

_ZA_ARTIFACT_FIELDS = (
    "id", "organization_id", "artifact_type", "period_key", "version", "brs_version",
    "payload_sha256", "validation_status", "validation_errors", "submission_channel",
    "status", "receipt_ref", "external_response", "source_run_ids", "supersedes_id",
    "created_by_id", "approved_by_id", "approved_at", "submitted_at",
)

_ZA_PAYMENT_FIELDS = (
    "id", "organization_id", "period_key", "paid_on", "amount", "payment_reference",
    "allocation", "evidence_ref", "status", "reverses_id", "created_by_id",
)

_ZA_VARIANCE_FIELDS = (
    "id", "organization_id", "reconciliation_period", "month_key", "measure", "amount",
    "reason", "evidence_ref", "status", "created_by_id", "approved_by_id", "approved_at",
)


def _za_artifact_row(row, with_payload: bool = False):
    out = _za_row(row, _ZA_ARTIFACT_FIELDS)
    if with_payload:
        out["payload"] = row.payload
    return out


@router.get("/south-africa/emp201/{period_key}", summary="Preview the South Africa EMP201 for a month")
def preview_za_emp201(period_key: str, organization_id: int = Depends(_za_org), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    return filing.build_za_emp201(db, organization_id, period_key)


@router.post("/south-africa/emp201/{period_key}", summary="Record the South Africa EMP201 declaration for a month")
def record_za_emp201(period_key: str, organization_id: int = Depends(_za_org),
                     current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    payload = filing.build_za_emp201(db, organization_id, period_key)
    row = filing.record_za_artifact(db, organization_id, "EMP201", period_key, payload, actor_id=current_user.id)
    db.commit()
    db.refresh(row)
    return _za_artifact_row(row, with_payload=True)


@router.get("/south-africa/reconciliation/{period}", summary="South Africa EMP501 balancing report")
def preview_za_reconciliation(period: str, organization_id: int = Depends(_za_org), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    return filing.build_za_reconciliation(db, organization_id, period)


@router.post("/south-africa/reconciliation/{period}", summary="Record the South Africa EMP501 (only when READY)")
def record_za_reconciliation(period: str, organization_id: int = Depends(_za_org),
                             current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    report = filing.build_za_reconciliation(db, organization_id, period)
    if report["status"] != "READY":
        raise BadRequestException(f"South Africa: the {period} reconciliation is not balanced: {report['issues']}")
    kind = "EMP501_INTERIM" if period.endswith("INTERIM") else "EMP501_ANNUAL"
    row = filing.record_za_artifact(db, organization_id, kind, period, report, actor_id=current_user.id)
    db.commit()
    db.refresh(row)
    return _za_artifact_row(row, with_payload=True)


@router.get("/south-africa/reconciliation/{period}/variances", summary="EMP501 variances for a period")
def list_za_variances(period: str, organization_id: int = Depends(_za_org), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    return [_za_row(r, _ZA_VARIANCE_FIELDS) for r in filing.list_za_variances(db, organization_id, period)]


@router.post("/south-africa/reconciliation/{period}/variances", summary="Propose an explained EMP501 variance")
def propose_za_variance(period: str, payload: Dict[str, Any] = Body(...),
                        organization_id: int = Depends(_za_org),
                        current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    row = filing.propose_za_variance(
        db, organization_id, reconciliation_period=period,
        month_key=payload.get("monthKey") or payload.get("month_key"),
        measure=payload.get("measure"), amount=payload.get("amount"), reason=payload.get("reason"),
        evidence_ref=payload.get("evidenceRef") or payload.get("evidence_ref"), actor_id=current_user.id)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_VARIANCE_FIELDS)


@router.post("/south-africa/variances/{variance_id}/approve", summary="Approve an EMP501 variance (four-eyes)")
def approve_za_variance(variance_id: int, organization_id: int = Depends(_za_org),
                        current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    row = filing.approve_za_variance(db, organization_id, variance_id, approver_id=current_user.id)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_VARIANCE_FIELDS)


@router.get("/south-africa/certificates/{period}", summary="Canonical IRP5 / IT3(a) certificates and BRS status")
def preview_za_certificates(period: str, organization_id: int = Depends(_za_org), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    certificates = filing.build_za_certificates(db, organization_id, period)
    return {"period": period, "certificates": certificates, "brs": filing.map_to_brs(certificates)}


@router.get("/south-africa/artifacts", summary="Your South Africa SARS artefacts (all versions)")
def list_za_artifacts(artifact_type: Optional[str] = Query(default=None),
                      organization_id: int = Depends(_za_org), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    return [_za_artifact_row(r) for r in filing.list_za_artifacts(db, organization_id, artifact_type)]


@router.post("/south-africa/artifacts/{artifact_id}/approve", summary="Approve a SARS artefact (four-eyes)")
def approve_za_artifact(artifact_id: int, organization_id: int = Depends(_za_org),
                        current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    row = filing.approve_za_artifact(db, organization_id, artifact_id, approver_id=current_user.id)
    db.commit()
    db.refresh(row)
    return _za_artifact_row(row)


@router.post("/south-africa/artifacts/{artifact_id}/submit", summary="Record an operator submission to SARS")
def submit_za_artifact(artifact_id: int, payload: Dict[str, Any] = Body(...),
                       organization_id: int = Depends(_za_org),
                       current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    row = filing.record_za_submission(db, organization_id, artifact_id, payload.get("channel"))
    db.commit()
    db.refresh(row)
    return _za_artifact_row(row)


@router.post("/south-africa/artifacts/{artifact_id}/receipt", summary="Record the SARS acceptance or rejection")
def receipt_za_artifact(artifact_id: int, payload: Dict[str, Any] = Body(...),
                        organization_id: int = Depends(_za_org),
                        current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    row = filing.record_za_receipt(
        db, organization_id, artifact_id, accepted=bool(payload.get("accepted")),
        receipt_ref=payload.get("receiptRef") or payload.get("receipt_ref"),
        raw_response=payload.get("rawResponse") or payload.get("raw_response"))
    db.commit()
    db.refresh(row)
    return _za_artifact_row(row)


@router.get("/south-africa/sars-payments", summary="Your South Africa SARS payments")
def list_za_sars_payments(organization_id: int = Depends(_za_org), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    return [_za_row(r, _ZA_PAYMENT_FIELDS) for r in filing.list_za_sars_payments(db, organization_id)]


@router.post("/south-africa/sars-payments", summary="Record a payment made to SARS")
def record_za_sars_payment(payload: Dict[str, Any] = Body(...), organization_id: int = Depends(_za_org),
                           current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    row = filing.record_za_sars_payment(
        db, organization_id, period_key=payload.get("periodKey") or payload.get("period_key"),
        paid_on=payload.get("paidOn") or payload.get("paid_on"), amount=payload.get("amount"),
        payment_reference=payload.get("paymentReference") or payload.get("payment_reference"),
        allocation=payload.get("allocation") or {},
        evidence_ref=payload.get("evidenceRef") or payload.get("evidence_ref"), actor_id=current_user.id)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_PAYMENT_FIELDS)


@router.post("/south-africa/sars-payments/{payment_id}/reverse", summary="Reverse a recorded SARS payment")
def reverse_za_sars_payment(payment_id: int, organization_id: int = Depends(_za_org),
                            current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    row = filing.reverse_za_sars_payment(db, organization_id, payment_id, actor_id=current_user.id)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_PAYMENT_FIELDS)


@router.get("/south-africa/coida-evidence/{assessment_year}", summary="COIDA return-of-earnings evidence")
def za_coida_evidence(assessment_year: str, organization_id: int = Depends(_za_org), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_filing as filing

    return filing.build_za_coida_evidence(db, organization_id, assessment_year)


# -- South Africa (ZP-ZA-ENG-001 Phase 9): exceptions, overrides, deductions,
#    corrections, journal ---------------------------------------------------

_ZA_OVERRIDE_FIELDS = (
    "id", "organization_id", "employee_id", "payroll_run_id", "payslip_item_id", "field",
    "before_value", "after_value", "reason_code", "reason", "evidence_ref", "status",
    "expires_on", "approved_by_id", "approved_at", "created_by_id", "created_at",
)

_ZA_DEDUCTION_ORDER_FIELDS = (
    "id", "employee_id", "jurisdiction", "order_type", "za_authority_type", "za_evidence_ref",
    "court_reference", "start_date", "end_date", "priority", "fixed_deduction_amount", "status",
)


@router.get("/south-africa/runs/{run_id}/exceptions",
            summary="South Africa four-eyes exceptions for a run (ZA-016)")
def za_run_exceptions(run_id: int, organization_id: int = Depends(_za_org), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_lifecycle as lifecycle

    return lifecycle.list_za_run_exceptions(db, organization_id, run_id)


@router.post("/south-africa/runs/{run_id}/exceptions/approve",
             summary="Approve one South Africa run exception (second person)")
def approve_za_run_exception(
    run_id: int,
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_lifecycle as lifecycle

    out = lifecycle.approve_za_run_exception(db, organization_id, run_id, key=payload.get("key"),
                                             approver_id=current_user.id, note=payload.get("note"))
    db.commit()
    return out


@router.get("/south-africa/runs/{run_id}/overrides", summary="South Africa result overrides for a run")
def list_za_overrides(run_id: int, organization_id: int = Depends(_za_org), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_lifecycle as lifecycle

    return [_za_row(r, _ZA_OVERRIDE_FIELDS) for r in lifecycle.list_za_overrides(db, organization_id, run_id)]


@router.post("/south-africa/runs/{run_id}/overrides", summary="Propose a South Africa result override (ZA-017)")
def propose_za_override(
    run_id: int,
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_lifecycle as lifecycle

    row = lifecycle.propose_za_override(db, organization_id, run_id, payload, current_user.id)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_OVERRIDE_FIELDS)


@router.post("/south-africa/overrides/{override_id}/approve",
             summary="Approve a South Africa result override (four-eyes)")
def approve_za_override(
    override_id: int,
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_lifecycle as lifecycle

    row = lifecycle.approve_za_override(db, organization_id, override_id, current_user.id)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_OVERRIDE_FIELDS)


@router.post("/south-africa/overrides/{override_id}/withdraw", summary="Withdraw a South Africa result override")
def withdraw_za_override(
    override_id: int,
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_lifecycle as lifecycle

    row = lifecycle.withdraw_za_override(db, organization_id, override_id, current_user.id)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_OVERRIDE_FIELDS)


@router.get("/south-africa/employees/{employee_id}/deduction-orders",
            summary="A South Africa employee's non-statutory deductions")
def list_za_deduction_orders(employee_id: int, organization_id: int = Depends(_za_org),
                             db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_lifecycle as lifecycle

    return [_za_row(r, _ZA_DEDUCTION_ORDER_FIELDS)
            for r in lifecycle.list_za_deduction_orders(db, organization_id, employee_id)]


@router.post("/south-africa/employees/{employee_id}/deduction-orders",
             summary="Record a South Africa deduction with its authority and evidence (ZA-013)")
def record_za_deduction_order(
    employee_id: int,
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_lifecycle as lifecycle

    row = lifecycle.record_za_deduction_order(db, organization_id, employee_id, payload, current_user.id)
    db.commit()
    db.refresh(row)
    return _za_row(row, _ZA_DEDUCTION_ORDER_FIELDS)


@router.post("/south-africa/payslips/{payslip_id}/corrections",
             summary="Correct a committed South Africa payslip (linked delta, original unchanged)")
def create_za_correction(
    payslip_id: int,
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_lifecycle as lifecycle

    return lifecycle.create_za_correction(db, organization_id, payslip_id, payload.get("reason"),
                                          payload.get("changes") or {}, current_user.id)


@router.get("/south-africa/runs/{run_id}/journal", summary="South Africa payroll journal for a run (balanced or blocked)")
def za_run_journal(run_id: int, organization_id: int = Depends(_za_org), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_journal as journal

    return journal.build_za_journal(db, organization_id, run_id)


# -- South Africa (ZP-ZA-ENG-001 Phase 10): G6 parallel payroll cycles ---------
# Four-eyes (importer != acceptor, explainer != acceptor) is enforced in
# south_africa_parallel; nothing here changes a payslip.

@router.get("/south-africa/parallel-imports", summary="South Africa parallel-cycle imports (G6)")
def list_za_parallel_imports(run_id: Optional[int] = Query(None), organization_id: int = Depends(_za_org),
                             current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_parallel as parallel

    return parallel.list_za_parallel_imports(db, organization_id, run_id)


@router.post("/south-africa/parallel-imports",
             summary="Import an incumbent payroll's results for a committed ZA run and compare (G6)")
def create_za_parallel_import(
    payload: Dict[str, Any] = Body(...),
    organization_id: int = Depends(_za_org),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    from app.modules.payroll import south_africa_parallel as parallel

    out = parallel.import_za_parallel(db, organization_id, payload, current_user.id)
    db.commit()
    return out


@router.get("/south-africa/parallel-imports/{import_id}", summary="A South Africa parallel cycle and its differences")
def get_za_parallel_import(import_id: int, organization_id: int = Depends(_za_org),
                           current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_parallel as parallel

    return parallel.za_parallel_summary(db, organization_id, import_id)


@router.post("/south-africa/parallel-imports/{import_id}/accept",
             summary="Accept a clean South Africa parallel cycle (second person)")
def accept_za_parallel_import(import_id: int, organization_id: int = Depends(_za_org),
                              current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_parallel as parallel

    out = parallel.accept_za_parallel_import(db, organization_id, import_id, current_user.id)
    db.commit()
    return out


@router.post("/south-africa/parallel-imports/{import_id}/withdraw", summary="Withdraw an open parallel cycle")
def withdraw_za_parallel_import(import_id: int, organization_id: int = Depends(_za_org),
                                current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_parallel as parallel

    out = parallel.withdraw_za_parallel_import(db, organization_id, import_id, current_user.id)
    db.commit()
    return out


@router.post("/south-africa/parallel-differences/{diff_id}/explain", summary="Explain a parallel-cycle difference")
def explain_za_parallel_difference(diff_id: int, payload: Dict[str, Any] = Body(...),
                                   organization_id: int = Depends(_za_org),
                                   current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_parallel as parallel

    out = parallel.explain_za_parallel_difference(db, organization_id, diff_id, payload.get("reason"), current_user.id)
    db.commit()
    return out


@router.post("/south-africa/parallel-differences/{diff_id}/accept",
             summary="Accept an explained parallel-cycle difference (second person)")
def accept_za_parallel_difference(diff_id: int, organization_id: int = Depends(_za_org),
                                  current_user=Depends(get_current_payroll_operator), db: Session = Depends(get_db)):
    from app.modules.payroll import south_africa_parallel as parallel

    out = parallel.accept_za_parallel_difference(db, organization_id, diff_id, current_user.id)
    db.commit()
    return out


# ── Payroll readiness (what is missing before Calculate) ────────────────────

@router.get("/readiness", summary="What is missing before payroll can run for a country and period (read only)")
def get_payroll_readiness(
    country: str = Query(..., min_length=2, max_length=2),
    period_start: date = Query(...),
    period_end: date = Query(...),
    pay_date: Optional[date] = Query(None),
    employee_ids: Optional[List[int]] = Query(None),
    organization_id: int = Depends(get_organization_id),
    current_user=Depends(get_current_payroll_operator),
    db: Session = Depends(get_db),
):
    """Your own organization only (never a URL value). Reports missing employee facts, organization setup and Zoiko pack content,
    each with where it is fixed; also the employees the run would leave out and why. Nothing is written."""
    from app.modules.payroll import readiness

    if period_end < period_start:
        raise BadRequestException("Pay period end date cannot be before the start date.")
    return readiness.payroll_readiness(db, organization_id, country, (period_start, period_end),
                                       employee_ids=employee_ids, pay_date=pay_date)
