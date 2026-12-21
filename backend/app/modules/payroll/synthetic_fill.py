"""Synthetic TEST data for a test organization, so payroll can run end to end today (France first; AE, MX, NZ, JP employee facts).

Hard rules, all enforced here and by tests:
  * It refuses any organization that is not explicitly marked as a test organization (organizations.is_test_org, set only by a Super Admin).
  * It writes ONLY organization and employee level data through the same services the screens use (so their validation and audit run):
    establishment, rate period, employee facts, PAS rates (stored AWAITING approval, then approved by a SECOND, given Super Admin).
  * It never writes pack / compliance data: a missing pack item is listed as "needs Zoiko compliance" and skipped.
  * Nothing is invented as a statutory value without a label: every synthetic value is marked TEST (evidence text, DGFiP reference, audit
    reason "TEST DATA - not for real payroll"). Personal identifiers (NIR, Emirates ID, IRD number ...) are never generated: they are listed
    as "needs real data".
  * `plan_fill()` reads only. `apply_fill()` writes and records every write in the audit trail.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

TEST_DATA_REASON = "TEST DATA — not for real payroll"
TEST_AT_MP_RATE = Decimal("1.00")                 # a clearly synthetic AT/MP rate (percent) for a TEST rate period only
FULL_TIME_MONTHLY_HOURS = "151.67"                # 35 h x 52 / 12, the full-time monthly hours; used only where hours are asked for


class FillRefused(Exception):
    """The filler will not run (not a test organization, bad approver, unsupported country)."""


@dataclass
class Step:
    kind: str                                      # establishment | rate_period | employee_facts | pas_rate | pas_approval | profile_approval
    description: str
    run: Optional[Callable[[], dict]] = None


@dataclass
class Plan:
    country: str
    steps: List[Step] = field(default_factory=list)
    needs_compliance: List[str] = field(default_factory=list)       # pack content: only Zoiko compliance can supply it
    needs_manual: List[str] = field(default_factory=list)           # identifiers / facts this tool never invents


# ── guards ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def real_activity(db: Session, org_id: int) -> List[str]:
    """What proves an organization is (or was) real: an approved / paid payroll run, a paid invoice, or a paying
    subscription / contract. Any of these makes the filler refuse, whatever the test flag says."""
    from app.modules.billing import plan_resolver, status_definitions
    from app.modules.billing.models import BillingInvoice
    from app.modules.payroll.models import PayrollRun, PayrollStatus

    found: List[str] = []
    real_statuses = [PayrollStatus.APPROVED.value, PayrollStatus.AUTHORIZED.value, PayrollStatus.PAID.value,
                     PayrollStatus.CLOSED.value]
    n_runs = db.query(PayrollRun).filter(PayrollRun.organization_id == org_id, PayrollRun.status.in_(real_statuses)).count()
    if n_runs:
        found.append(f"{n_runs} approved / paid payroll run(s)")
    n_paid = db.query(BillingInvoice).filter(BillingInvoice.organization_id == org_id,
                                             BillingInvoice.status.in_(("PAID", "PARTIALLY_REFUNDED"))).count()
    if n_paid:
        found.append(f"{n_paid} paid invoice(s)")
    state = plan_resolver.resolve_commercial_state(db, org_id) or {}
    segment = status_definitions.segment_for(
        state.get("status") or "NONE", is_contract=state.get("billing_authority") == "ENTERPRISE_ORDER_FORM",
        monthly_price=(state.get("effective_plan") or {}).get("monthly_price"))
    if segment in (status_definitions.SEGMENT_PAYING, status_definitions.SEGMENT_CONTRACT):
        found.append(f"a {segment} subscription")
    return found


def assert_test_org(db: Session, org_id: int, *, write: bool = False, confirm_name: Optional[str] = None):
    """The one gate every test-data filler passes. Refuses an organization that is not flagged is_test_org, and (even
    when flagged) one with any real activity. A WRITE also needs the organization's exact name typed as confirmation."""
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == org_id).first()
    if org is None:
        raise FillRefused(f"Organization {org_id} does not exist.")
    if not getattr(org, "is_test_org", False):
        raise FillRefused(
            f"Organization {org_id} ({org.organization_name}) is NOT marked as a test organization, so no test data is written. "
            "A Super Admin can mark it: PUT /api/super-admin/organizations/{id}/test-flag.")
    real = real_activity(db, org_id)
    if real:
        raise FillRefused(
            f"Organization {org_id} ({org.organization_name}) is flagged as a test organization but has real activity ({'; '.join(real)}), "
            "so no test data is written.")
    if write and (confirm_name or "").strip() != (org.organization_name or "").strip():
        raise FillRefused(
            f"To write test data, type the organization's exact name ({org.organization_name!r}) as confirmation.")
    return org


def resolve_approver(db: Session, email: str):
    """The second person who approves the synthetic PAS rates / draft profiles: an existing, active Super Admin."""
    from app.modules.auth.models import User

    # Platform accounts only (organization_id NULL): an email may also have
    # organization rows when multi-organization sign-in is on.
    # The platform account is preferred; any other account of that email is
    # still found so the refusal below can say why it does not qualify.
    user = None
    for candidates in (db.query(User).filter(User.organization_id.is_(None)), db.query(User)):
        user = (candidates.filter(User.email == (email or "").strip().lower()).first()
                or candidates.filter(User.email == (email or "").strip()).first())
        if user is not None:
            break
    if user is None or not user.is_active:
        raise FillRefused(f"No active user with email {email!r}.")
    role = getattr(user.role, "value", user.role)
    if str(role) != "super_admin" or user.organization_id is not None:
        raise FillRefused(f"{email} is not a platform Super Admin: the approver must be one.")
    return user


# ── helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def luhn_complete(prefix: str) -> str:
    from app.modules.payroll.france_identifiers import luhn_valid

    for d in "0123456789":
        if luhn_valid(prefix + d):
            return d
    raise ValueError("unreachable")


def test_siret(org_id: int) -> str:
    """A syntactically valid but SYNTHETIC SIRET (SIREN starts with 9; deterministic per organization). 14 digits, Luhn-valid."""
    siren8 = "9" + f"{org_id % 10 ** 7:07d}"
    siren = siren8 + luhn_complete(siren8)
    nic4 = "0001"
    return siren + nic4 + luhn_complete(siren + nic4)


def _audit(db: Session, entity_type: str, entity_id: int, detail: dict) -> None:
    from app.modules.payroll.service import record_tax_audit

    record_tax_audit(db, actor_id=None, action="test_data_fill", entity_type=entity_type, entity_id=int(entity_id or 0),
                     legal_reference="TEST DATA", new_value={**detail, "marker": TEST_DATA_REASON}, reason=TEST_DATA_REASON)


def _readiness(db: Session, org_id: int, country: str, period: Tuple[date, date], pay_date: date) -> dict:
    from app.modules.payroll import readiness

    return readiness.payroll_readiness(db, org_id, country, period, pay_date=pay_date)


def _employees_with(out: dict, key: str) -> List[dict]:
    return [f for f in out.get("employees", []) if f["key"] == key]


def _fields(reason: str) -> List[str]:
    from app.modules.payroll.readiness_tasks import fields_in_reason

    return fields_in_reason(reason)


def _set_facts(db: Session, org_id: int, emp_id: int, facts: Dict[str, str]) -> dict:
    from app.modules.payroll import service
    from app.modules.payroll.schemas import EmployeeUpdate

    service.update_employee(db, emp_id, EmployeeUpdate.model_validate({"complianceFields": facts}), org_id, actor_id=None)
    _audit(db, "employee_test_facts", emp_id, {"facts": facts})
    return {"employeeId": emp_id, "facts": facts}


# ── France ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _plan_france(db: Session, org_id: int, period: Tuple[date, date], pay_date: date, out: dict, approver_id: Optional[int]) -> Plan:
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollEmployee
    from app.modules.payroll.schemas import FranceEstablishmentRatePackUpsert, FranceEstablishmentUpsert, FrancePASRateUpsert

    plan = Plan("FR")
    active_fr = organization_scoped(db, PayrollEmployee, org_id).filter(PayrollEmployee.country_code == "FR", PayrollEmployee.status == "Active").count()
    # 1. company setup: an establishment, then a rate period for it
    if any(f["key"] == "fr.org.establishment_rates" for f in out.get("org", [])):
        establishments = [e for e in service.list_france_establishments(db, org_id) if e.is_active]
        if not establishments:
            siret = test_siret(org_id)

            def make_est(siret=siret):
                row = service.upsert_france_establishment(db, org_id, FranceEstablishmentUpsert(siret=siret, name="TEST establishment"), actor_id=None)
                _audit(db, "france_establishment", row.id, {"siret": siret})
                return {"establishmentId": row.id, "siret": siret}
            plan.steps.append(Step("establishment", f"Register a TEST establishment (SIRET {siret}, synthetic, Luhn-valid)", make_est))
        fnal = "UNDER_50" if active_fr < 50 else "OVER_50"
        cfp = "UNDER_11" if active_fr < 11 else "OVER_11"

        def make_rate(fnal=fnal, cfp=cfp):
            ests = [e for e in service.list_france_establishments(db, org_id) if e.is_active]
            made = []
            for est in ests:
                if any(p.siret == est.siret and p.effective_from <= pay_date and (p.effective_to is None or p.effective_to >= pay_date)
                       for p in service.list_france_establishment_rate_packs(db, org_id)):
                    continue
                row = service.upsert_france_establishment_rate_pack(db, org_id, FranceEstablishmentRatePackUpsert(
                    establishmentId=est.id, effectiveFrom=period[0], atMpRatePct=TEST_AT_MP_RATE, atMpEvidence=TEST_DATA_REASON,
                    atMpSource=TEST_DATA_REASON, vmThresholdApplies=False, fnalClass=fnal, cfpClass=cfp, effectif=active_fr), actor_id=None)
                _audit(db, "france_rate_pack", row.id, {"siret": est.siret, "atMpRatePct": str(TEST_AT_MP_RATE), "fnalClass": fnal, "cfpClass": cfp})
                made.append(row.id)
            return {"ratePackIds": made}
        plan.steps.append(Step("rate_period", f"Add a TEST rate period from {period[0]}: AT/MP {TEST_AT_MP_RATE}% (synthetic), FNAL {fnal}, "
                                              f"CFP {cfp} from the headcount ({active_fr})", make_rate))
    # 2. employee facts: cadre / short contract / apprentice = NO, hours = full time where hours are asked for
    for f in _employees_with(out, "fr.employee.facts"):
        wanted = _fields(f["reason"])
        facts = {k: "NO" for k in ("cadre", "short_contract", "apprentice") if k in wanted}
        if "working_hours" in wanted:
            facts["working_hours"] = FULL_TIME_MONTHLY_HOURS
        if facts:
            plan.steps.append(Step("employee_facts", f"{f['employeeName']}: {', '.join(f'{k}={v}' for k, v in facts.items())}",
                                   lambda e=f["employeeId"], x=facts: _set_facts(db, org_id, e, x)))
    # 3. PAS: a 0% personalised TEST rate per employee, stored awaiting approval, then approved by the second Super Admin
    for f in _employees_with(out, "fr.employee.pas_rate"):
        emp_id, name = f["employeeId"], f["employeeName"]

        def make_pas(emp_id=emp_id):
            row = service.ingest_france_pas_rate(db, org_id, FrancePASRateUpsert(
                employeeId=emp_id, rateType="PERSONALIZED", ratePct=Decimal("0"), dgfipRateId=f"TEST-{emp_id}", crmReference="TEST-CRM",
                receivedDate=period[0] - timedelta(days=5), effectiveFrom=period[0]), actor_id=None, require_approval=True)
            _audit(db, "france_pas_rate", row.id, {"employeeId": emp_id, "ratePct": "0", "ref": f"TEST-{emp_id}"})
            if approver_id is not None:
                service.approve_france_pas_rate(db, org_id, row.id, approver_id)
            return {"employeeId": emp_id, "rateId": row.id, "approved": approver_id is not None}
        plan.steps.append(Step("pas_rate", f"{name}: 0% personalised PAS rate marked TEST, approved by the second Super Admin", make_pas))
    # what this tool never supplies
    for f in out.get("employees", []):
        if f["key"] == "fr.employee.compliance_fields":
            plan.needs_manual.append(f"{f['employeeName']}: {f['reason']} (identifiers are never generated)")
    return plan


# ── AE / NZ / JP / MX: employee facts through the declared-profile mechanism ─────────────────────────────────────────────────

def _categorical_values(country: str, emp, wanted: List[str]) -> Dict[str, str]:
    """TEST values for categorical employee facts, taken from the engines' own allowed lists (never a free-typed statutory number)."""
    out: Dict[str, str] = {}
    if country == "AE":
        pick = {"nationality_category": "EXPATRIATE", "work_pattern": "FULL_TIME", "eos_regime": "TRADITIONAL"}
        out = {k: v for k, v in pick.items() if k in wanted}
        if "nationality_category" in out:                 # an expatriate is only valid together with its end-of-service regime and work pattern
            out.setdefault("eos_regime", "TRADITIONAL")
            out.setdefault("work_pattern", "FULL_TIME")
    elif country == "NZ":
        from app.modules.payroll.engine.countries import new_zealand_content as c

        if "nz_tax_code" in wanted and "M" in c.SUPPORTED_TAX_CODES:
            out["nz_tax_code"] = "M"
        if "nz_tax_code_source" in wanted:
            out["nz_tax_code_source"] = sorted(c.TAX_CODE_SOURCES)[0]
        if "nz_pay_frequency" in wanted:
            out["nz_pay_frequency"] = "MONTHLY"
    elif country == "JP":
        pick = {"jp_declaration_class": "PRIMARY", "jp_residency_status": "RESIDENT", "jp_dependants_count": "0",
                "jp_health_eligible": "YES", "jp_pension_eligible": "YES"}
        out = {k: v for k, v in pick.items() if k in wanted}
    elif country == "MX":
        from app.modules.payroll.engine.countries import mexico_content as c

        if "mx_daily_salary" in wanted and getattr(emp, "ctc", None):
            out["mx_daily_salary"] = str((Decimal(str(emp.ctc)) / Decimal("365")).quantize(Decimal("0.01")))
        if "mx_seniority_date" in wanted:
            out["mx_seniority_date"] = (emp.date_of_joining or date(2026, 1, 1)).isoformat()
        if "mx_work_state" in wanted:
            out["mx_work_state"] = "CDMX"
        if "mx_pay_frequency_code" in wanted:
            mapped = sorted(c.MX_PAY_FREQUENCY_ISR_PERIOD)
            out["mx_pay_frequency_code"] = "05" if "05" in mapped else (mapped[0] if mapped else "")
        if "mx_salary_type" in wanted:
            out["mx_salary_type"] = "FIXED"
    return {k: v for k, v in out.items() if v}


def _declared_fields(country: str) -> List[str]:
    from app.modules.payroll import declared_profiles

    return [d.key for d in declared_profiles.declared_fields(country)]


def _plan_facts_only(db: Session, org_id: int, country: str, out: dict, approver_id: Optional[int]) -> Plan:
    from app.modules.payroll.models import PayrollEmployee

    plan = Plan(country)
    wanted_by_emp: Dict[int, set] = {}
    names: Dict[int, str] = {}
    for f in out.get("employees", []):
        names[f["employeeId"]] = f["employeeName"]
        wanted_by_emp.setdefault(f["employeeId"], set()).update(_fields(f["reason"]))
    # An employee with no profile at all (NZ / JP / MX) lacks every declared fact: offer all of them.
    declared = set(_declared_fields(country))
    for f in out.get("employees", []):
        if f["key"].endswith(("tax_profile", "worker_tax_profile", "statutory_profile")):
            wanted_by_emp.setdefault(f["employeeId"], set()).update(declared)
    for emp_id, wanted in wanted_by_emp.items():
        emp = db.get(PayrollEmployee, emp_id)
        facts = _categorical_values(country, emp, sorted(wanted))
        if facts:
            plan.steps.append(Step("employee_facts", f"{names[emp_id]}: {', '.join(f'{k}={v}' for k, v in facts.items())}",
                                   lambda e=emp_id, x=facts: _set_facts(db, org_id, e, x)))
    if country in ("NZ", "JP") and approver_id is not None:
        plan.steps.append(Step("profile_approval", f"Approve the DRAFT {country} profiles created above, as the second Super Admin",
                               lambda: _approve_drafts(db, org_id, country, approver_id)))
    for f in out.get("org", []):
        plan.needs_manual.append(f"{f['label']}: {f['reason']} (organization setup screen; not filled by this tool)")
    for f in out.get("employees", []):
        if "compliance_fields" in f["key"] or f["key"].endswith("opening_balance"):
            plan.needs_manual.append(f"{f['employeeName']}: {f['reason']}")
    return plan


def _approve_drafts(db: Session, org_id: int, country: str, approver_id: int) -> dict:
    approved = []
    if country == "NZ":
        from app.modules.payroll import new_zealand_service as nz
        from app.modules.payroll.models import PayrollNzEmployeeTaxProfile as T, PayrollNzKiwiSaverElection as K

        for model, fn in ((T, nz.approve_nz_tax_profile), (K, nz.approve_nz_kiwisaver_election)):
            for row in db.query(model).filter(model.organization_id == org_id, model.status == "DRAFT").all():
                fn(db, org_id, row.id, approver_id)
                approved.append((model.__name__, row.id))
    else:
        from app.modules.payroll import japan_service as jp
        from app.modules.payroll.models import PayrollJpSocialInsuranceEnrollment as E, PayrollJpWorkerTaxProfile as P

        for model, fn in ((P, jp.approve_worker_tax_profile), (E, jp.approve_social_insurance_enrollment)):
            for row in db.query(model).filter(model.organization_id == org_id, model.status == "DRAFT").all():
                fn(db, org_id, row.id, approver_id)
                approved.append((model.__name__, row.id))
    for kind, rid in approved:
        _audit(db, "test_profile_approval", rid, {"kind": kind, "approvedBy": approver_id})
    return {"approved": approved}


# ── public API ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

def plan_fill(db: Session, org_id: int, country: str, pay_date: date, approver_id: Optional[int] = None) -> Plan:
    """What would be filled. READ ONLY (nothing is written). Refuses a non-test organization."""
    country = (country or "").upper()
    assert_test_org(db, org_id)
    if country not in ("FR", "AE", "MX", "NZ", "JP"):
        raise FillRefused(f"No test-data filler for {country}: supported countries are FR, AE, MX, NZ, JP.")
    period = (pay_date.replace(day=1), pay_date)
    out = _readiness(db, org_id, country, period, pay_date)
    p = _plan_france(db, org_id, period, pay_date, out, approver_id) if country == "FR" else _plan_facts_only(db, org_id, country, out, approver_id)
    p.needs_compliance = [f"{f['label']}: {f['reason']}" for f in out.get("pack", [])]
    return p


def apply_fill(db: Session, org_id: int, country: str, pay_date: date, approver_id: int, confirm_name: Optional[str] = None) -> dict:
    """Write the planned TEST data, step by step (each write is audited). The plan is rebuilt between the company setup and the employee
    steps, because readiness changes once the establishment exists."""
    country = country.upper()
    assert_test_org(db, org_id, write=True, confirm_name=confirm_name)
    done: List[dict] = []
    p = plan_fill(db, org_id, country, pay_date, approver_id)
    for step in [s for s in p.steps if s.kind in ("establishment", "rate_period")]:
        done.append({"kind": step.kind, "description": step.description, **(step.run() or {})})
    p2 = plan_fill(db, org_id, country, pay_date, approver_id) if done else p
    for step in [s for s in p2.steps if s.kind not in ("establishment", "rate_period")]:
        done.append({"kind": step.kind, "description": step.description, **(step.run() or {})})
    _audit(db, "test_data_fill_run", org_id, {"country": country, "writes": len(done), "approverId": approver_id})
    return {"done": done, "needsCompliance": p2.needs_compliance, "needsManual": p2.needs_manual}


def preview_counts_for_test_org(db: Session, org_id: int, country: str, pay_date: date) -> dict:
    """The real preview, read only: how many employees calculate and how many stay blocked (and why)."""
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollEmployee

    ids = [e.id for e in organization_scoped(db, PayrollEmployee, org_id).filter(PayrollEmployee.country_code == country,
                                                                                PayrollEmployee.status == "Active").all()]
    if not ids:
        return {"total": 0, "calculated": 0, "blocked": 0, "reasons": {}}
    try:
        out = service.preview_payroll_run(db, org_id, ids, country, pay_date.replace(day=1), pay_date, pay_date=pay_date)
    except Exception as exc:                                               # a country-level gap refuses the whole preview
        return {"total": len(ids), "calculated": 0, "blocked": len(ids), "reasons": {"RUN_REFUSED": str(getattr(exc, "reason", None) or exc)}}
    rows = out.get("employees", [])
    reasons: Dict[str, int] = {}
    for r in rows:
        if r.get("blocked"):
            key = f"{r.get('blockedReasonCode')}: {r.get('blockedReasonMessage')}"
            reasons[key] = reasons.get(key, 0) + 1
    blocked = sum(1 for r in rows if r.get("blocked"))
    return {"total": len(rows), "calculated": len(rows) - blocked, "blocked": blocked, "reasons": reasons, "totals": out.get("totals")}
