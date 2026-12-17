"""Read-only diagnostics for the QA 2026-12-15 follow-ups. Nothing here writes.

* Super Admin (platform data only): country mismatch, plan changes before the pay-first fix.
* Payslip deduction checks are ORGANIZATION-scoped (the org's own admin/payroll users, through the payroll router):
  payslips are worker data, which the privacy architecture keeps away from Super Admin (test_no_worker_route_allows_super_admin).
  They carry amounts and ids only: no employee name or identifier."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundException

# Fix 2ab75651 ("plan upgrade on an active subscription is paid first"), 2026-12-16 11:09 IST.
DEFAULT_PLAN_FIX_CUTOVER = datetime(2026, 12, 16, 5, 39, 0)

# Every employee-side field the engine sums into total_deductions (attendance/LOP first). Mirrors the payslip
# register's own list (payroll/service.py); country snapshot totals (PL/MY/IE/FR/...) are not separate columns.
LISTED_BEFORE_FIX = ("pf", "esi", "professional_tax", "tds", "social_security", "medicare", "ni_employee",
                     "employee_pension", "study_loan_deduction", "postgrad_loan_deduction", "church_tax", "cpp2",
                     "state_disability_insurance", "state_program_deductions")
ADDED_BY_FIX = ("attendance_deduction", "employee_lwf")


def _d(value) -> Decimal:
    return Decimal(str(value or 0))


def _f(value) -> float:
    return float(round(_d(value), 2))


def payslip_breakdown(item) -> dict:
    listed = {name: _f(getattr(item, name, 0)) for name in LISTED_BEFORE_FIX if _d(getattr(item, name, 0)) != 0}
    added = {name: _f(getattr(item, name, 0)) for name in ADDED_BY_FIX if _d(getattr(item, name, 0)) != 0}
    total = _d(item.total_deductions)
    listed_sum = sum((_d(getattr(item, n, 0)) for n in LISTED_BEFORE_FIX), Decimal("0"))
    added_sum = sum((_d(getattr(item, n, 0)) for n in ADDED_BY_FIX), Decimal("0"))
    return {
        "payslipId": item.id, "organizationId": item.organization_id, "payrollRunId": item.payroll_run_id,
        "country": item.country_code, "status": str(getattr(item.status, "value", item.status)),
        "grossPay": _f(item.gross_pay), "totalDeductions": _f(total), "netPay": _f(item.net_pay),
        "unpaidLeaveDays": item.unpaid_leave_days,
        "componentsListedBeforeFix": listed, "componentsAddedByFix": added,
        "hiddenBeforeFix": _f(total - listed_sum),              # what the old payslip screen did not explain
        "explainedByLopAndLwf": _f(added_sum),
        "stillUnexplained": _f(total - listed_sum - added_sum),  # 0 => LOP and/or LWF is the whole gap
        "fullyExplainedNow": abs(total - listed_sum - added_sum) <= Decimal("0.01"),
        "note": ("Country snapshot lines (e.g. PL/MY/IE/FR/JP) are not separate columns, so a non-zero 'still unexplained' "
                 "for those countries is expected; the payslip screen shows it as 'Other deductions' only when the "
                 "server-sent snapshot lines do not cover it."),
    }


def payslip_by_id(db: Session, payslip_id: int, organization_id: int) -> dict:
    from app.modules.payroll.models import PayslipItem

    item = db.query(PayslipItem).filter(PayslipItem.id == payslip_id, PayslipItem.organization_id == organization_id).first()
    if item is None:
        raise NotFoundException("Payslip", payslip_id)
    return payslip_breakdown(item)


def payslips_with_lop_or_lwf(db: Session, *, organization_id: int, limit: int = 200) -> dict:
    from sqlalchemy import func, or_

    from app.modules.payroll.models import PayslipItem

    cond = or_(func.coalesce(PayslipItem.attendance_deduction, 0) > 0, func.coalesce(PayslipItem.employee_lwf, 0) > 0)
    base = db.query(PayslipItem).filter(cond, PayslipItem.organization_id == organization_id)
    total = base.count()
    rows = base.order_by(PayslipItem.id.desc()).limit(max(1, min(limit, 500))).all()
    per_org = {}
    for r in base.with_entities(PayslipItem.organization_id, func.count(PayslipItem.id),
                                func.sum(func.coalesce(PayslipItem.attendance_deduction, 0)),
                                func.sum(func.coalesce(PayslipItem.employee_lwf, 0))).group_by(PayslipItem.organization_id).all():
        per_org[r[0]] = {"organizationId": r[0], "payslips": r[1], "lopTotal": _f(r[2]), "lwfTotal": _f(r[3])}
    return {"totalAffected": total, "shown": len(rows), "byOrganization": sorted(per_org.values(), key=lambda x: -x["payslips"]),
            "payslips": [payslip_breakdown(r) for r in rows]}


def country_mismatch_orgs(db: Session) -> dict:
    """Organizations whose registered country no longer resolves to the country their jurisdiction set-up was built for
    (the primary entitled country). A self-service country change left no audit record, so this is the best available
    signal for Bug 44; each row needs a human look."""
    from app.core.jurisdiction import get_jurisdiction_code
    from app.modules.billing.models import OrganizationJurisdiction
    from app.modules.organizations.models import Organization

    primaries = {}
    for oj in db.query(OrganizationJurisdiction).filter(OrganizationJurisdiction.status == "ACTIVE").all():
        entry = primaries.setdefault(oj.organization_id, {"primary": None, "all": []})
        entry["all"].append(oj.country_code)
        if oj.is_primary:
            entry["primary"] = oj.country_code
    out = []
    for org in db.query(Organization).order_by(Organization.id).all():
        entry = primaries.get(org.id)
        if not entry or not entry["primary"]:
            continue
        code = get_jurisdiction_code(org.country) if org.country else None
        if (code or "").upper() != entry["primary"].upper():
            out.append({"organizationId": org.id, "organizationCode": org.organization_code, "organizationName": org.organization_name,
                        "registeredCountry": org.country, "registeredCountryCode": code, "currency": org.currency,
                        "primaryEntitledCountry": entry["primary"], "entitledCountries": sorted(entry["all"])})
    return {"count": len(out), "organizations": out,
            "note": "Self-service country changes were never audited; these are organizations whose country and entitled country disagree."}


def plan_changes_before_fix(db: Session, cutover: Optional[datetime] = None) -> dict:
    """Self-service plan changes made before the pay-first fix. For each, the org's invoices issued after the change are
    listed so someone can confirm the price difference was actually billed (cross-check in Stripe with the subscription id)."""
    from app.modules.billing.models import BillingCommercialAuditEvent, BillingInvoice, BillingPlan, BillingPlanVersion
    from app.modules.organizations.models import Organization

    cutover = cutover or DEFAULT_PLAN_FIX_CUTOVER
    events = (db.query(BillingCommercialAuditEvent)
              .filter(BillingCommercialAuditEvent.event_type == "SELF_SERVICE_PLAN_CHANGED",
                      BillingCommercialAuditEvent.created_at < cutover)
              .order_by(BillingCommercialAuditEvent.created_at).all())

    def plan_name(version_id):
        if not version_id:
            return None
        row = (db.query(BillingPlan.name, BillingPlanVersion.version).join(BillingPlanVersion, BillingPlanVersion.plan_id == BillingPlan.id)
               .filter(BillingPlanVersion.id == version_id).first())
        return f"{row[0]} v{row[1]}" if row else None

    out = []
    for e in events:
        p = e.payload or {}
        if p.get("scheduled_only"):
            continue                                  # a trial's scheduled plan: nothing was applied or owed yet
        org = db.query(Organization).filter(Organization.id == e.organization_id).first()
        invoices = (db.query(BillingInvoice).filter(BillingInvoice.organization_id == e.organization_id,
                                                    BillingInvoice.issued_at >= e.created_at)
                    .order_by(BillingInvoice.issued_at).limit(3).all())
        out.append({
            "organizationId": e.organization_id, "organizationName": getattr(org, "organization_name", None),
            "changedAt": e.created_at.isoformat(), "fromPlan": plan_name(p.get("from_plan_version_id")),
            "toPlan": plan_name(p.get("to_plan_version_id")), "stripeSubscriptionId": p.get("stripe_subscription_id"),
            "invoicesAfterChange": [{"id": i.id, "stripeInvoiceId": i.stripe_invoice_id, "status": i.status,
                                     "total": _f(i.total), "currency": i.currency, "issuedAt": i.issued_at.isoformat() if i.issued_at else None}
                                    for i in invoices],
            "needsReview": not any(i.status == "PAID" for i in invoices),
        })
    return {"cutover": cutover.isoformat(), "count": len(out), "changes": out,
            "note": "Before the fix the price difference was prorated onto the next invoice instead of charged at once. "
                    "'needsReview' = no paid invoice has been issued since the change."}
