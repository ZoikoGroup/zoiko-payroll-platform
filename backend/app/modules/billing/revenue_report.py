"""
modules/billing/revenue_report.py
-----------------------------------
Super Admin > Zoiko Commercial > Revenue & Collections: what customers pay
Zoiko for their subscriptions. Never merged with Funding & Payments (customer
payroll money) - two different ledgers.

Definitions (shown on the page, enforced here):

  Billing currency   The currency an organization is actually billed in: the
                     currency of its subscription price (catalog / Stripe),
                     never its payroll currency. Unpriced orgs have none.
  MRR                Paying (ACTIVE) subscriptions only: their monthly
                     catalog price, per currency. An Enterprise order form
                     counts with its contract fee as a monthly amount (annual
                     / 12, quarterly / 3, a one-time fee spread over the
                     term). Never summed across currencies.
  Trial pipeline     Organizations in a free trial (in trial or grace): the
                     monthly price of the plan they are scheduled to move to
                     (billing/plan_resolver.py), per currency. Not revenue.
  Pending payment    Paid sign-ups whose first payment has not succeeded
                     (INCOMPLETE). Not revenue, not a trial.
  Collected /        Invoices issued in the selected period, per invoice
  Outstanding        currency. Collected = PAID (+ partially refunded);
                     outstanding = OPEN / PAST_DUE / OVERDUE / FAILED.
  Churn              Subscriptions cancelled in the period (Stripe
                     cancellation events) / (paying + cancelled).

Everything is read in a handful of batched queries; the plan resolver is used
per organization only for the (few) pre-charge rows, so the page stays fast.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.time_utils import utc_iso_z as _z
from app.modules.billing import plan_resolver, status_definitions
from app.modules.billing.models import (
    BillingAuthority,
    BillingCommercialAuditEvent,
    BillingDunningState,
    BillingInvoice,
    BillingPlan,
    BillingPlanVersion,
    BillingPriceCatalogItem,
    BillingSubscription,
    BillingSubscriptionItem,
    EnterpriseOrderForm,
    SubscriptionStatus,
)
from app.modules.billing.trial_lifecycle import (
    TRIAL_STAGE_CLOSED,
    TRIAL_STAGE_GRACE_READONLY,
    resolve_trial_stage,
)

PAID_STATUSES = {"PAID", "PARTIALLY_REFUNDED"}


def refunded_net(inv) -> Decimal:
    """The part of what was refunded that came out of revenue (refunds are split pro rata between net and tax)."""
    total, refunded = Decimal(inv.total or 0), Decimal(getattr(inv, "amount_refunded", 0) or 0)
    if total <= 0 or refunded <= 0:
        return Decimal("0")
    net = total - Decimal(inv.tax_amount or 0)
    return (refunded * net / total).quantize(Decimal("0.01"))
OUTSTANDING_STATUSES = {"OPEN", "PAST_DUE", "OVERDUE", "FAILED"}
NOT_BILLED_STATUSES = {"VOID", "DRAFT"}
KNOWN_INVOICE_STATUSES = (
    PAID_STATUSES | OUTSTANDING_STATUSES | NOT_BILLED_STATUSES
    | {"REFUNDED", "UNCOLLECTIBLE", "DISPUTED", "DISPUTE_WON", "DISPUTE_LOST"}
)
UNASSIGNED_COUNTRY = "Unassigned"

ROUTE_STRIPE = "stripe"
ROUTE_MANUAL = "manual"
ROUTE_ORDER_FORM = "order_form"


def period_bounds(period: str, start_date: Optional[date], end_date: Optional[date],
                  today: Optional[date] = None) -> tuple[date, date]:
    """[start, end) for the selected period."""
    today = today or date.today()
    month_start = today.replace(day=1)
    if period == "this_month":
        return month_start, (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    if period == "last_month":
        return (month_start - timedelta(days=1)).replace(day=1), month_start
    if period == "quarter":
        q = ((today.month - 1) // 3) * 3 + 1
        start = date(today.year, q, 1)
        end = date(today.year + 1, 1, 1) if q == 10 else date(today.year, q + 3, 1)
        return start, end
    if period == "custom":
        if not start_date or not end_date or start_date > end_date:
            raise HTTPException(status_code=400, detail="custom period requires valid start_date and end_date")
        return start_date, end_date + timedelta(days=1)
    raise HTTPException(status_code=400, detail="period must be this_month, last_month, quarter, or custom")


def _add(bucket: dict, currency: Optional[str], amount) -> None:
    if not currency:
        return
    bucket[currency] = bucket.get(currency, Decimal("0")) + Decimal(amount or 0)


def _money_rows(bucket: dict, **extra_by_currency) -> list[dict]:
    rows = []
    for cur in sorted(bucket):
        row = {"currency": cur, "total": str(bucket[cur])}
        for key, per_currency in extra_by_currency.items():
            row[key] = per_currency.get(cur, 0)
        rows.append(row)
    return rows


def _price_for_plan(items_by_plan: dict, plan_code: Optional[str], preferred: Optional[str]) -> tuple[Optional[str], Optional[Decimal]]:
    """(currency, monthly amount) from a plan's PUBLISHED catalog items: the
    org's preferred currency when the plan is priced in it, else the plan's
    only currency, else USD. The catalog denomination is never relabelled."""
    items = items_by_plan.get(plan_code or "", [])
    by_currency: dict[str, Decimal] = {}
    for item in items:
        _add(by_currency, (item.currency or "").upper(), item.unit_amount)
    if not by_currency:
        return None, None
    for choice in (preferred, None if len(by_currency) != 1 else next(iter(by_currency)), "USD"):
        if choice and choice in by_currency:
            return choice, by_currency[choice]
    cur = sorted(by_currency)[0]
    return cur, by_currency[cur]


def build_revenue_report(
    db: Session,
    period: str = "this_month",
    jurisdiction: Optional[str] = None,
    plan: Optional[str] = None,
    currency: Optional[str] = None,
    status: Optional[str] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    organization_id: Optional[int] = None,
    include_test: bool = False,
) -> dict:
    from app.modules.organizations.models import Organization

    period_start, period_end = period_bounds(period, start_date, end_date)
    start_dt = datetime.combine(period_start, datetime.min.time())
    end_dt = datetime.combine(period_end, datetime.min.time())
    now = datetime.utcnow()
    currency = currency.upper() if currency else None
    plan = plan.upper() if plan else None
    status = status.upper() if status else None

    # ── Batched reads ────────────────────────────────────────────────────
    # A3: organizations a Super Admin flagged is_test_org stay out of every KPI, count and list unless asked for.
    org_query = db.query(Organization)
    if not include_test:
        org_query = org_query.filter(Organization.is_test_org.is_(False))
    orgs = org_query.order_by(Organization.organization_name.asc()).all()
    subs = {s.organization_id: s for s in db.query(BillingSubscription).all()}
    order_form_by_org = {f.organization_id: f for f in db.query(EnterpriseOrderForm)
                         .filter(EnterpriseOrderForm.acceptance_status == "ACCEPTED").all()}   # drafts/sent are not revenue
    order_form_orgs = set(order_form_by_org)
    plan_by_version = {
        v.id: (p.code, p.name)
        for v, p in db.query(BillingPlanVersion, BillingPlan).join(BillingPlan, BillingPlan.id == BillingPlanVersion.plan_id)
    }
    items_by_plan: dict[str, list] = {}
    for item in (db.query(BillingPriceCatalogItem)
                 .filter(BillingPriceCatalogItem.status == "PUBLISHED")
                 .order_by(BillingPriceCatalogItem.id)):
        items_by_plan.setdefault(item.component_type, []).append(item)
    sub_items: dict[int, list] = {}
    for sub_item, price in (db.query(BillingSubscriptionItem, BillingPriceCatalogItem)
                            .join(BillingPriceCatalogItem,
                                  BillingPriceCatalogItem.id == BillingSubscriptionItem.unit_price_catalog_ref)):
        sub_items.setdefault(sub_item.subscription_id, []).append((price, sub_item.quantity or 0))
    from app.modules.billing import card_status
    cards = card_status.load_all(db)       # the real default card per org, synced from Stripe by webhooks
    all_invoices = db.query(BillingInvoice).all()
    invoices_by_org: dict[int, list] = {}
    for inv in all_invoices:
        invoices_by_org.setdefault(inv.organization_id, []).append(inv)
    cancelled_orgs_in_period = {
        o for (o,) in db.query(BillingCommercialAuditEvent.organization_id)
        .filter(BillingCommercialAuditEvent.event_type == "SUBSCRIPTION_CANCELLED",
                BillingCommercialAuditEvent.created_at >= start_dt,
                BillingCommercialAuditEvent.created_at < end_dt)
        if o is not None
    }

    def in_period(inv) -> bool:
        return inv.issued_at is not None and start_dt <= inv.issued_at < end_dt

    # ── Per organization ─────────────────────────────────────────────────
    mrr: dict[str, Decimal] = {}
    mrr_subs: dict[str, int] = {}
    pipeline: dict[str, Decimal] = {}
    pipeline_trials: dict[str, int] = {}
    pending: dict[str, Decimal] = {}
    plan_buckets: dict[str, dict] = {}
    country_rows: dict[tuple, dict] = {}
    paying_rows, pre_charge_rows = [], []
    counts = {"paying": 0, "free_plan": 0, "contracts": 0, "contracts_without_price": 0,
              "trials": 0, "trials_ended": 0, "trials_with_card": 0, "trials_unpriced": 0,
              "pending_payment": 0, "unpriced_paying": 0, "negotiated": 0}
    mrr_paying: dict[str, Decimal] = {}
    mrr_contract: dict[str, Decimal] = {}
    included_orgs: dict[int, object] = {}
    org_billing_currency: dict[int, Optional[str]] = {}

    for org in orgs:
        if organization_id is not None and org.id != organization_id:
            continue
        if jurisdiction and org.country != jurisdiction:
            continue
        sub = subs.get(org.id)
        is_enterprise = org.id in order_form_orgs or (
            sub is not None and sub.billing_authority == BillingAuthority.ENTERPRISE_ORDER_FORM.value
        )
        effective_code, effective_name = plan_by_version.get(sub.plan_version_id, (None, None)) if sub else (None, None)
        if is_enterprise:
            effective_code, effective_name = "ENTERPRISE", "Enterprise order form"
        route = None
        if sub is not None or is_enterprise:
            route = ROUTE_ORDER_FORM if is_enterprise else (ROUTE_STRIPE if sub.stripe_subscription_id else ROUTE_MANUAL)
        preferred = (org.signup_currency or org.currency or "").upper() or None

        state = None
        sub_status = sub.status if sub is not None else None
        stage = resolve_trial_stage(sub) if sub is not None else None
        pre_charge = sub_status in (SubscriptionStatus.TRIALING.value, SubscriptionStatus.INCOMPLETE.value)
        if pre_charge and not is_enterprise:
            state = plan_resolver.resolve_commercial_state(db, org.id, org=org)
        has_stripe_sub = bool(sub is not None and sub.stripe_subscription_id)
        card_kind = "contract" if is_enterprise else ("trial" if pre_charge else "paying")
        card = card_status.describe(cards.get(org.id), kind=card_kind, has_stripe_subscription=has_stripe_sub)
        if state is not None:
            # A real card (or a Stripe subscription whose card has not been read yet) - not only "has a Stripe subscription".
            state["has_payment_method"] = card["state"] in ("card", "expired", "unsynced")
        scheduled = (state or {}).get("scheduled_plan")
        scheduled_code = scheduled.get("code") if scheduled else None

        # Plan filter: the plan the org is on, or (before the first charge)
        # the plan it is scheduled to move to.
        if plan and plan not in {effective_code, scheduled_code}:
            continue

        # Billing currency and monthly amount.
        monthly: dict[str, Decimal] = {}
        if sub is not None and not is_enterprise and sub_status == SubscriptionStatus.ACTIVE.value:
            for price, qty in sub_items.get(sub.id, []):
                _add(monthly, (price.currency or "").upper(), Decimal(price.unit_amount or 0) * qty)
            if not monthly:
                cur, amount = _price_for_plan(items_by_plan, effective_code, preferred)
                _add(monthly, cur, amount)
        elif is_enterprise and order_form_by_org.get(org.id) is not None and (
                sub is None or sub_status == SubscriptionStatus.ACTIVE.value):
            from app.modules.billing.enterprise_order_form import contract_terms

            form = order_form_by_org[org.id]
            terms = contract_terms(form.negotiated_price_terms, form.term_start, form.term_end)
            if terms["monthly"] is not None:
                _add(monthly, terms["currency"], terms["monthly"])
        billing_currency = sorted(monthly)[0] if monthly else None
        scheduled_cur, scheduled_amount = (None, None)
        if scheduled:
            scheduled_cur = (scheduled.get("currency") or "").upper() or None
            scheduled_amount = scheduled.get("monthly_price")
            billing_currency = billing_currency or scheduled_cur
        org_invoices = invoices_by_org.get(org.id, [])
        if billing_currency is None and org_invoices:
            latest = max(org_invoices, key=lambda i: i.issued_at or datetime.min)
            billing_currency = (latest.currency or "").upper() or None
        if currency and billing_currency != currency and not any(
            (i.currency or "").upper() == currency for i in org_invoices
        ):
            continue
        included_orgs[org.id] = org
        org_billing_currency[org.id] = billing_currency

        # B4: the per-organization counts use exactly the rules of the invoice list below (same status / currency
        # filters), so "Invoices (period / all)" and "Collected" always add up to what that list shows.
        def _listed(inv, _cur=billing_currency) -> bool:
            inv_cur = (inv.currency or _cur or "").upper() or None
            return (not currency or inv_cur == currency) and (not status or inv.status == status)

        org_invoices = [i for i in org_invoices if _listed(i)]
        period_invoices = [i for i in org_invoices if in_period(i)]
        collected: dict[str, Decimal] = {}
        for inv in period_invoices:
            if inv.status in PAID_STATUSES:
                _add(collected, (inv.currency or "").upper(),
                     Decimal(inv.total or 0) - Decimal(inv.tax_amount or 0) - refunded_net(inv))   # H3: net of tax; refunds come off
        last_invoice = max((i.issued_at for i in org_invoices if i.issued_at), default=None)

        country_key = (org.country or UNASSIGNED_COUNTRY, billing_currency)
        crow = country_rows.setdefault(country_key, {
            "organization_ids": set(), "paying": 0, "in_trial": 0, "mrr": Decimal("0"),
            "billed": Decimal("0"), "paid": Decimal("0"), "outstanding": Decimal("0"),
        })
        crow["organization_ids"].add(org.id)

        # B1: the segment comes from the one definition shared with Subscriptions & Billing.
        total_monthly = sum(monthly.values(), Decimal("0"))
        segment = status_definitions.segment_for(
            status_definitions.resolved_status(sub_status, stage) if sub is not None else ("ACTIVE" if is_enterprise else "NONE"),
            is_contract=is_enterprise, monthly_price=total_monthly)
        if segment in (status_definitions.SEGMENT_PAYING, status_definitions.SEGMENT_FREE_PLAN,
                       status_definitions.SEGMENT_CONTRACT):
            if segment == status_definitions.SEGMENT_PAYING:
                counts["paying"] += 1
                crow["paying"] += 1
            elif segment == status_definitions.SEGMENT_FREE_PLAN:
                counts["free_plan"] += 1
            else:
                counts["contracts"] += 1
                crow["paying"] += 1
                if total_monthly <= 0:
                    counts["contracts_without_price"] += 1
            pbucket = plan_buckets.setdefault(effective_code or "UNKNOWN", {
                "plan_name": effective_name or effective_code or "Unknown plan",
                "subscriptions": 0, "mrr": {}, "negotiated": is_enterprise,
            })
            pbucket["subscriptions"] += 1
            if is_enterprise:
                counts["negotiated"] += 1
            for cur, amount in monthly.items():
                if amount <= 0:
                    continue                                   # a $0 plan is not revenue and not "paying"
                _add(mrr, cur, amount)
                _add(mrr_contract if is_enterprise else mrr_paying, cur, amount)
                mrr_subs[cur] = mrr_subs.get(cur, 0) + 1
                _add(pbucket["mrr"], cur, amount)
                if cur == billing_currency:
                    crow["mrr"] += amount
            renewal_overdue = status_definitions.renewal_overdue(
                "ACTIVE", period_end=sub.current_period_end if sub is not None else None,
                cancel_requested=bool(sub is not None and sub.cancel_requested_at), is_contract=is_enterprise, now=now)
            paying_rows.append({
                "segment": segment,
                "organization_id": org.id,
                "organization_name": org.organization_name,
                "organization_code": org.organization_code,
                "is_test_org": bool(org.is_test_org),
                "jurisdiction": org.country,
                "plan_code": effective_code,
                "plan_name": effective_name,
                "billing_route": route,
                "monthly_amounts": _money_rows(monthly),
                "negotiated": is_enterprise,
                "billing_currency": billing_currency,
                "current_period_end": _z(sub.current_period_end) if sub is not None else None,
                "renewal_overdue": renewal_overdue,
                # A free plan charges nothing, so a missing card is not a problem there (neutral, like a trial).
                "card": card if segment != status_definitions.SEGMENT_FREE_PLAN else card_status.describe(
                    cards.get(org.id), kind="trial", has_stripe_subscription=has_stripe_sub),
                "invoices_in_period": len(period_invoices),
                "invoices_total": len(org_invoices),
                "last_invoice_at": _z(last_invoice),
                "collected_in_period": _money_rows(collected),
            })
        elif pre_charge and state is not None:
            # B1/B6: "In trial" (still running) and "Trial ended" (grace / closed) are separate everywhere.
            in_pipeline = sub_status == SubscriptionStatus.TRIALING.value and segment == status_definitions.SEGMENT_IN_TRIAL
            if sub_status == SubscriptionStatus.TRIALING.value:
                if segment == status_definitions.SEGMENT_IN_TRIAL:
                    counts["trials"] += 1
                    crow["in_trial"] += 1
                else:
                    counts["trials_ended"] += 1
                if state["has_payment_method"]:
                    counts["trials_with_card"] += 1
                if in_pipeline:
                    if scheduled_cur and scheduled_amount is not None and Decimal(str(scheduled_amount)) > 0:
                        _add(pipeline, scheduled_cur, scheduled_amount)
                        pipeline_trials[scheduled_cur] = pipeline_trials.get(scheduled_cur, 0) + 1
                    else:
                        counts["trials_unpriced"] += 1
            else:
                counts["pending_payment"] += 1
                if scheduled_cur and scheduled_amount is not None:
                    _add(pending, scheduled_cur, scheduled_amount)
            effective = state["effective_plan"] or {}
            pre_charge_rows.append({
                "organization_id": org.id,
                "organization_name": org.organization_name,
                "organization_code": org.organization_code,
                "is_test_org": bool(org.is_test_org),
                "jurisdiction": org.country,
                "segment": segment,
                "plan_wording": status_definitions.plan_wording(
                    segment=segment, effective_name=(state["effective_plan"] or {}).get("name"),
                    chosen_name=scheduled.get("name") if scheduled else None),
                "status": state["status"],          # TRIALING / GRACE / TRIAL_CLOSED / INCOMPLETE
                "effective_plan_code": effective.get("code"),
                "effective_plan_name": effective.get("name"),
                "scheduled_plan_code": scheduled_code,
                "scheduled_plan_name": scheduled.get("name") if scheduled else None,
                "scheduled_plan_inferred": state["scheduled_plan_inferred"],
                "scheduled_price": str(scheduled_amount) if scheduled_amount is not None else None,
                "currency": scheduled_cur,
                "trial_end": state["trial_end"],
                "next_charge_date": state["next_charge_date"],
                "has_payment_method": state["has_payment_method"],
                "card": card,
                "revenue": "0",
                "in_pipeline": in_pipeline,
            })

    # ── Invoices in the period ───────────────────────────────────────────
    invoice_list = []
    totals: dict[str, dict] = {}
    paid_counts: dict[str, int] = {}
    for inv in all_invoices:
        org = included_orgs.get(inv.organization_id)
        if org is None or not in_period(inv):
            continue
        inv_currency = (inv.currency or org_billing_currency.get(org.id) or "").upper() or None
        if currency and inv_currency != currency:
            continue
        if status and inv.status != status:
            continue
        invoice_list.append({
            "invoice_id": inv.id,
            "organization_id": org.id,
            "organization_name": org.organization_name,
            "organization_code": org.organization_code,
            "is_test_org": bool(org.is_test_org),
            "jurisdiction": org.country,
            "status": inv.status,
            "total": str(inv.total) if inv.total is not None else None,
            "tax_amount": str(inv.tax_amount) if inv.tax_amount is not None else None,
            "currency": inv_currency,
            "issued_at": _z(inv.issued_at),
            "stripe_invoice_id": inv.stripe_invoice_id,
            "number": inv.number,
            "due_date": inv.due_date.isoformat() if inv.due_date else None,
            "paid_at": _z(inv.paid_at),
            "amount_refunded": str(inv.amount_refunded or 0),
        })
        if inv.status in NOT_BILLED_STATUSES or not inv_currency:
            continue
        t = totals.setdefault(inv_currency, {"billed": Decimal("0"), "paid": Decimal("0"), "outstanding": Decimal("0"),
                                             "overdue": Decimal("0"), "tax_billed": Decimal("0"), "tax_collected": Decimal("0"),
                                             "refunded": Decimal("0")})
        crow = country_rows.setdefault((org.country or UNASSIGNED_COUNTRY, inv_currency), {
            "organization_ids": set(), "paying": 0, "in_trial": 0, "mrr": Decimal("0"),
            "billed": Decimal("0"), "paid": Decimal("0"), "outstanding": Decimal("0"),
        })
        crow["organization_ids"].add(org.id)
        # H3: revenue is NET of tax; the tax is a liability to the tax authority, shown on its own line.
        tax_part = Decimal(inv.tax_amount or 0)
        amount = Decimal(inv.total or 0) - tax_part
        t["tax_billed"] += tax_part
        if inv.status in PAID_STATUSES:
            t["tax_collected"] += tax_part
        t["billed"] += amount
        crow["billed"] += amount
        t["refunded"] += refunded_net(inv)               # shown on its own line, and already taken off Collected below
        if inv.status in PAID_STATUSES:
            amount = amount - refunded_net(inv)
            t["paid"] += amount
            crow["paid"] += amount
            paid_counts[inv_currency] = paid_counts.get(inv_currency, 0) + 1
        elif inv.status in OUTSTANDING_STATUSES:
            t["outstanding"] += amount
            crow["outstanding"] += amount
            # Overdue = outstanding AND past its due date (an invoice with no due date counts only when its status says so).
            if (inv.due_date < date.today()) if inv.due_date else inv.status in ("PAST_DUE", "OVERDUE"):
                t["overdue"] += amount
    invoice_list.sort(key=lambda i: i["issued_at"] or datetime.min, reverse=True)

    # ── Past due (PAST_DUE subscriptions, with or without a dunning row) ─
    past_due = [
        row for row in past_due_organizations(db)
        if row["organization_id"] in included_orgs
        and (not status or status == "PAST_DUE" or row["invoice_status"] == status)
    ]

    paying = counts["paying"]
    active_total = counts["paying"] + counts["free_plan"] + counts["contracts"]
    cancelled = len(cancelled_orgs_in_period & set(included_orgs))
    churn_base = paying + cancelled
    revenue_by_plan = [
        {
            "plan_code": code,
            "plan_name": b["plan_name"],
            "subscriptions": b["subscriptions"],
            "share_pct": round(b["subscriptions"] / active_total * 100, 2) if active_total else 0,
            "mrr_by_currency": _money_rows(b["mrr"]),
            **({"negotiated": True} if b["negotiated"] else {}),
        }
        for code, b in sorted(plan_buckets.items())
    ]
    # B5: one row per country and billing currency. Organizations with no billing currency are NOT a second
    # "United States" row: they are a sub-line on the country's main row (or their own row when nothing else exists).
    merged: dict[tuple, dict] = {}
    no_currency: dict[str, dict] = {}
    for (country, cur), b in country_rows.items():
        (merged if cur else no_currency)[(country, cur) if cur else country] = b
    for country, b in no_currency.items():
        homes = [k for k in merged if k[0] == country]
        if not homes:
            merged[(country, None)] = b
            continue
        home = max(homes, key=lambda k: len(merged[k]["organization_ids"]))
        merged[home].setdefault("no_currency_ids", set()).update(b["organization_ids"])
    revenue_by_jurisdiction = [
        {
            "jurisdiction": country,
            "currency": cur,
            "organizations": len(b["organization_ids"]),
            "paying": b["paying"],
            "in_trial": b["in_trial"],
            "mrr": str(b["mrr"]),
            "billed": str(b["billed"]),
            "paid": str(b["paid"]),
            "outstanding": str(b["outstanding"]),
            "no_billing_currency_orgs": len(b.get("no_currency_ids", set()) - b["organization_ids"]) if cur else 0,
        }
        for (country, cur), b in sorted(merged.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))
    ]
    catalog_currencies = {(i.currency or "").upper() for items in items_by_plan.values() for i in items if i.currency}
    mrr_rows = _money_rows(mrr, subscriptions=mrr_subs, invoices=paid_counts)

    return {
        # Kept for older consumers: only when exactly one currency exists.
        "mrr_this_month": mrr_rows[0]["total"] if len(mrr_rows) == 1 else None,
        "mrr_by_currency": mrr_rows,
        "mrr_paying_by_currency": _money_rows(mrr_paying),
        "mrr_contract_by_currency": _money_rows(mrr_contract),
        # B1: the same segment counts Subscriptions & Billing shows (billing/status_definitions.py).
        "segment_counts": {
            "paying": counts["paying"], "free_plan": counts["free_plan"], "contract": counts["contracts"],
            "in_trial": counts["trials"], "trial_ended": counts["trials_ended"],
        },
        "contracts_without_price": counts["contracts_without_price"],
        "trial_pipeline": {
            "by_currency": _money_rows(pipeline, trials=pipeline_trials),
            "how": "Trials still running that have chosen a priced plan: the monthly price of that plan. "
                   "Trials with no plan chosen, and trials that have ended, are not counted. Not revenue.",
            "trials": counts["trials"],
            "with_card": counts["trials_with_card"],
            "unpriced": counts["trials_unpriced"],
        },
        "pending_payment": {"count": counts["pending_payment"], "by_currency": _money_rows(pending)},
        "invoice_totals_by_currency": [
            {"currency": cur, **{k: str(v) for k, v in t.items()}} for cur, t in sorted(totals.items())
        ],
        "revenue_by_jurisdiction": revenue_by_jurisdiction,
        "revenue_by_plan": revenue_by_plan,
        "paying_subscriptions": paying_rows,
        "trials": pre_charge_rows,
        "period": period,
        "period_start": period_start.isoformat(),
        "period_end": (period_end - timedelta(days=1)).isoformat(),
        "unpriced_active_subscriptions": counts["free_plan"] + counts["negotiated"],
        "unpriced_paying_subscriptions": counts["free_plan"],
        "free_plan_subscriptions": counts["free_plan"],
        "trial_ended_subscriptions": counts["trials_ended"],
        "negotiated_subscriptions": counts["negotiated"],
        "paid_invoices_this_month": sum(paid_counts.values()),
        "paid_invoices_in_period": sum(paid_counts.values()),
        # Old meaning kept: every active subscription (paying + free plan + order-form contracts).
        "active_subscriptions": active_total,
        # New: strictly paying (MRR above 0, order-form contracts excluded). The B1 cards use this.
        "paying_subscription_count": paying,
        "trialing_subscriptions": counts["trials"],
        "pending_payment_subscriptions": counts["pending_payment"],
        "cancelled_this_month": cancelled,
        "cancelled_in_period": cancelled,
        "churn_pct": round(cancelled / churn_base * 100, 2) if churn_base else 0.0,
        "past_due": past_due,
        "invoices": invoice_list,
        "filter_options": {
            "jurisdictions": sorted({o.country for o in orgs if o.country}),
            "organizations": [{"id": o.id, "name": o.organization_name} for o in orgs],
            "currencies": sorted(
                {c for c in org_billing_currency.values() if c}
                | {(i.currency or "").upper() for i in all_invoices if i.currency}
                | catalog_currencies
            ),
            "plans": sorted({code for code, _ in plan_by_version.values() if code} | ({"ENTERPRISE"} if order_form_orgs else set())),
            "invoice_statuses": sorted(KNOWN_INVOICE_STATUSES | {i.status for i in all_invoices if i.status}),
        },
    }


def past_due_organizations(db: Session) -> list[dict]:
    """Organizations whose subscription is PAST_DUE, with their dunning state
    when one exists. A dunning row alone is not evidence of being past due
    (rows survive recovery/cancellation for history), and a PAST_DUE
    subscription without one (status set by customer.subscription.updated
    before the first invoice.payment_failed) is still past due."""
    from app.modules.organizations.models import Organization

    rows = (
        db.query(BillingSubscription, Organization, BillingDunningState)
        .join(Organization, Organization.id == BillingSubscription.organization_id)
        .outerjoin(BillingDunningState, BillingDunningState.organization_id == Organization.id)
        .filter(BillingSubscription.status == SubscriptionStatus.PAST_DUE.value)
        .order_by(Organization.organization_name.asc())
        .all()
    )
    org_ids = [org.id for _, org, _ in rows]
    open_invoices = (
        db.query(BillingInvoice)
        .filter(BillingInvoice.organization_id.in_(org_ids),
                BillingInvoice.status.in_(tuple(OUTSTANDING_STATUSES)))
        .order_by(BillingInvoice.issued_at.desc())
        .all()
    ) if org_ids else []
    invoice_by_org: dict[int, BillingInvoice] = {}
    for inv in open_invoices:
        invoice_by_org.setdefault(inv.organization_id, inv)

    now = datetime.utcnow()
    out = []
    for sub, org, state in rows:
        ref = plan_resolver.plan_ref(db, sub.plan_version_id) if sub.plan_version_id else None
        invoice = invoice_by_org.get(org.id)
        out.append({
            "organization_id": org.id,
            "organization_name": org.organization_name,
            "organization_code": org.organization_code,
            "jurisdiction": org.country,
            # The subscription price currency, not the payroll currency.
            "billing_currency": (ref or {}).get("currency"),
            "plan_code": (ref or {}).get("code"),
            "plan_name": (ref or {}).get("name"),
            "invoice_id": invoice.id if invoice else None,
            "amount_due": str(invoice.total) if invoice else None,
            "invoice_currency": invoice.currency.upper() if invoice and invoice.currency else None,
            "invoice_status": invoice.status if invoice else None,
            "due_date": None,
            "dunning_stage": state.stage if state is not None else None,
            "dunning_entered_at": _z(state.entered_at) if state is not None else None,
            "days_in_stage": max(0, (now - state.entered_at).days) if state is not None else None,
            "in_flight_run_guard": bool(state.in_flight_run_guard) if state is not None else False,
        })
    return out
