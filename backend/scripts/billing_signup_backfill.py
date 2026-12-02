"""
scripts/billing_signup_backfill.py
------------------------------------
Billing overhaul P3.6: record the sign-up intent of organizations created
before it was stored (migration b6d41e9a2c73), dry-run first, reversible.

What it may change - ONLY columns that are NULL today:
    organizations.signup_path / signup_plan_code / signup_billing_cycle /
                  signup_currency / signup_at
    billing_subscriptions.scheduled_plan_version_id
It NEVER changes a subscription's status, plan_version_id (the effective plan,
so decision D1 holds), periods, classification, invoices, entitlements or
anything on Stripe.

Classification (from the subscription and billing audit events):
    enterprise order form                      -> enterprise_order_form
    TRIALING + Stripe sub, no earlier free-trial event
                                               -> paid_immediately  (paid_but_trialing)
    TRIALING + Stripe sub, free trial came first -> trial
    TRIALING, no Stripe sub                    -> trial (scheduled = intended plan)
    ACTIVE / PAST_DUE + Stripe sub             -> paid_immediately, or trial if a
                                                  free-trial event exists
    ACTIVE, no Stripe sub, TRIAL_CONVERTED     -> trial
    anything else                              -> left NULL, reported "unclassified"

Usage (from backend/):
    python -m scripts.billing_signup_backfill                       # dry run (default)
    python -m scripts.billing_signup_backfill --apply --confirm-host <db host>
    python -m scripts.billing_signup_backfill --revert <run-file.json>
    --out <dir>   reports + run files (default backend/var/billing_backfill/)

Every mode prints the database it is connected to first. --apply refuses
unless --confirm-host equals that host. The run file (every before/after
value) is written BEFORE the change is committed, and the whole apply is one
transaction. --revert restores only values that still hold what the run
wrote; anything edited since is skipped and reported.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Optional

BACKEND = Path(__file__).resolve().parent.parent
DEFAULT_OUT = BACKEND / "var" / "billing_backfill"

PATH_TRIAL = "trial"
PATH_PAID = "paid_immediately"
PATH_ENTERPRISE = "enterprise_order_form"

EVENT_TRIAL = "TRIAL_SUBSCRIPTION_CREATED"
EVENT_CHECKOUT = "SELF_SERVICE_CHECKOUT_COMPLETED"
EVENT_ORDER_FORM = "ENTERPRISE_ORDER_FORM_RECORDED"
EVENT_CONVERTED = "TRIAL_CONVERTED"
SIGNUP_EVENTS = (EVENT_TRIAL, EVENT_CHECKOUT, EVENT_ORDER_FORM, EVENT_CONVERTED)

ORG_COLUMNS = ("signup_path", "signup_plan_code", "signup_billing_cycle", "signup_currency", "signup_at")


# ── Reading ──────────────────────────────────────────────────────────────

def _iso(value) -> Optional[str]:
    return value.isoformat() if isinstance(value, datetime) else value


def collect(db) -> dict:
    """Everything the classification needs, in a fixed number of queries."""
    from app.modules.billing.models import (
        BillingCommercialAuditEvent,
        BillingPlan,
        BillingPlanVersion,
        BillingSubscription,
        EnterpriseOrderForm,
    )
    from app.modules.billing import plan_catalog
    from app.modules.organizations.models import Organization

    plan_code_by_version = {
        v.id: p.code
        for v, p in db.query(BillingPlanVersion, BillingPlan).join(BillingPlan, BillingPlan.id == BillingPlanVersion.plan_id)
    }
    published = {}
    for (code,) in db.query(BillingPlan.code).all():
        version = plan_catalog.get_published_plan_version(db, code)
        if version is not None:
            published[code] = version.id

    events: dict[int, dict] = {}
    for ev in (db.query(BillingCommercialAuditEvent)
               .filter(BillingCommercialAuditEvent.event_type.in_(SIGNUP_EVENTS))
               .order_by(BillingCommercialAuditEvent.created_at.asc(), BillingCommercialAuditEvent.id.asc())):
        if ev.organization_id is None:
            continue
        bucket = events.setdefault(ev.organization_id, {})
        first = bucket.setdefault(ev.event_type, {"first_at": ev.created_at, "payload": ev.payload or {}})
        first["last_payload"] = ev.payload or {}

    return {
        "orgs": db.query(Organization).order_by(Organization.id).all(),
        "subs": {s.organization_id: s for s in db.query(BillingSubscription).all()},
        "order_form_orgs": {o for (o,) in db.query(EnterpriseOrderForm.organization_id).all()},
        "plan_code_by_version": plan_code_by_version,
        "published_version_by_code": published,
        "events": events,
    }


def classify(org, sub, *, has_order_form: bool, events: dict, plan_code_by_version: dict,
             published_version_by_code: dict) -> dict:
    """Pure: which values this org SHOULD have. Never looks at the current
    signup_* values - build_plan decides what may be filled."""
    trial_ev = events.get(EVENT_TRIAL)
    checkout_ev = events.get(EVENT_CHECKOUT)
    stored_code = plan_code_by_version.get(sub.plan_version_id) if sub is not None else None
    result = {"path": None, "plan_code": None, "scheduled_version_id": None,
              "rule": "unclassified", "paid_but_trialing": False}
    status = sub.status if sub is not None else None
    has_stripe = bool(sub is not None and sub.stripe_subscription_id)
    trial_first = bool(trial_ev and (not checkout_ev or trial_ev["first_at"] <= checkout_ev["first_at"]))

    if has_order_form or (sub is not None and sub.billing_authority == "ENTERPRISE_ORDER_FORM"):
        result.update(path=PATH_ENTERPRISE, plan_code="ENTERPRISE", rule="enterprise_order_form")
    elif status == "TRIALING" and has_stripe:
        if trial_first:
            result.update(path=PATH_TRIAL, plan_code=stored_code, rule="trial_then_card")
        else:
            result.update(path=PATH_PAID, plan_code=stored_code, rule="paid_but_trialing", paid_but_trialing=True)
        result["scheduled_version_id"] = sub.plan_version_id
    elif status == "TRIALING":
        intended = (trial_ev or {}).get("last_payload", {}).get("intended_plan_code") if trial_ev else None
        intended = (intended or "").upper() or None
        result.update(path=PATH_TRIAL, plan_code=intended, rule="free_trial_no_card")
        scheduled = published_version_by_code.get(intended) if intended else None
        if scheduled is not None and scheduled != sub.plan_version_id:
            result["scheduled_version_id"] = scheduled
    elif status in ("ACTIVE", "PAST_DUE") and has_stripe:
        result.update(path=PATH_TRIAL if trial_ev else PATH_PAID, plan_code=stored_code,
                      rule="stripe_paying_after_trial" if trial_ev else "stripe_paying")
    elif status == "ACTIVE" and EVENT_CONVERTED in events:
        result.update(path=PATH_TRIAL, plan_code=stored_code, rule="trial_converted_by_super_admin")

    if result["path"]:
        times = [e["first_at"] for k, e in events.items() if k in (EVENT_TRIAL, EVENT_CHECKOUT, EVENT_ORDER_FORM)]
        result["signup_at"] = min(times) if times else org.created_at
        self_service = result["path"] != PATH_ENTERPRISE
        result["billing_cycle"] = "MONTHLY" if self_service else None
        result["currency"] = "USD" if self_service else None
    return result


def build_plan(data: dict) -> dict:
    """Per-org classification and the exact list of NULL columns to fill."""
    orgs_out, changes = [], []
    for org in data["orgs"]:
        sub = data["subs"].get(org.id)
        c = classify(org, sub, has_order_form=org.id in data["order_form_orgs"], events=data["events"].get(org.id, {}),
                     plan_code_by_version=data["plan_code_by_version"],
                     published_version_by_code=data["published_version_by_code"])
        wanted = {
            "signup_path": c["path"],
            "signup_plan_code": c["plan_code"],
            "signup_billing_cycle": c.get("billing_cycle"),
            "signup_currency": c.get("currency"),
            "signup_at": c.get("signup_at"),
        }
        org_changes = []
        if c["path"]:
            for column in ORG_COLUMNS:
                if getattr(org, column) is None and wanted[column] is not None:
                    org_changes.append({"table": "organizations", "row_id": org.id, "column": column,
                                        "before": None, "after": _iso(wanted[column])})
            if (sub is not None and c["scheduled_version_id"] is not None
                    and sub.scheduled_plan_version_id is None):
                org_changes.append({"table": "billing_subscriptions", "row_id": sub.id,
                                    "column": "scheduled_plan_version_id",
                                    "before": None, "after": c["scheduled_version_id"]})
        changes.extend(org_changes)
        orgs_out.append({
            "organization_id": org.id,
            "organization_code": org.organization_code,
            "organization_name": org.organization_name,
            "subscription_status": sub.status if sub is not None else "NONE",
            "stored_plan": data["plan_code_by_version"].get(sub.plan_version_id) if sub is not None else None,
            "has_stripe_subscription": bool(sub is not None and sub.stripe_subscription_id),
            "current_period_end": _iso(sub.current_period_end) if sub is not None else None,
            "signup_path_now": org.signup_path,
            "inferred_signup_path": c["path"],
            "rule": c["rule"],
            "paid_but_trialing": c["paid_but_trialing"],
            "changes": len(org_changes),
        })
    return {"organizations": orgs_out, "changes": changes}


def read_only_facts(db) -> dict:
    """The owner's open questions, answered from this database (read-only)."""
    from sqlalchemy import func

    from app.modules.billing import plan_catalog
    from app.modules.billing.models import BillingPlan, BillingPriceCatalogItem
    from app.modules.organizations.models import Organization

    currencies: dict[str, set] = {}
    for item in db.query(BillingPriceCatalogItem).filter(BillingPriceCatalogItem.status == "PUBLISHED"):
        currencies.setdefault(item.component_type, set()).add((item.currency or "").upper())
    dup_names = [
        name for (name, n) in db.query(func.lower(func.trim(Organization.organization_name)), func.count(Organization.id))
        .group_by(func.lower(func.trim(Organization.organization_name))).all() if n > 1
    ]
    duplicates = [
        {"organization_id": o.id, "organization_code": o.organization_code, "organization_name": o.organization_name,
         "email": o.email, "created_at": _iso(o.created_at)}
        for o in db.query(Organization).order_by(Organization.organization_name, Organization.id)
        if (o.organization_name or "").strip().lower() in dup_names
    ]
    return {
        "core_published": plan_catalog.get_published_plan_version(db, "CORE") is not None,
        "plans": [p.code for p in db.query(BillingPlan).order_by(BillingPlan.id)],
        "catalog_currencies": {k: sorted(v) for k, v in sorted(currencies.items())},
        "duplicate_names": duplicates,
    }


# ── Writing ──────────────────────────────────────────────────────────────

def _row(db, change):
    from app.modules.billing.models import BillingSubscription
    from app.modules.organizations.models import Organization

    model = Organization if change["table"] == "organizations" else BillingSubscription
    return db.query(model).filter(model.id == change["row_id"]).first()


def _db_value(column, value):
    if column == "signup_at" and isinstance(value, str):
        return datetime.fromisoformat(value)
    return value


def write_run_file(path: Path, run: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(run, indent=2, default=str), encoding="utf-8")


def apply_plan(db, plan: dict, run_path: Path, *, database: str) -> dict:
    """Fill the planned NULL columns in ONE transaction. The run file is
    written (status "pending") before the commit, then marked "applied".
    A column that is no longer NULL is skipped, never overwritten."""
    run = {"database": database, "created_at": datetime.utcnow().isoformat(), "status": "pending",
           "changes": plan["changes"]}
    write_run_file(run_path, run)
    applied = skipped = 0
    try:
        for change in plan["changes"]:
            row = _row(db, change)
            if row is None or getattr(row, change["column"]) is not None:
                change["result"] = "skipped_not_null"
                skipped += 1
                continue
            setattr(row, change["column"], _db_value(change["column"], change["after"]))
            change["result"] = "applied"
            applied += 1
        write_run_file(run_path, run)          # exact record of what is about to be committed
        db.commit()
    except Exception:
        db.rollback()
        run["status"] = "rolled_back"
        write_run_file(run_path, run)
        raise
    run["status"] = "applied"
    run["applied"], run["skipped"] = applied, skipped
    write_run_file(run_path, run)
    return run


def revert_run(db, run: dict) -> dict:
    """Undo one run: restore `before` only where the column still holds the
    value the run wrote. One transaction."""
    reverted, skipped = 0, []
    for change in run.get("changes", []):
        if change.get("result") != "applied":
            continue
        row = _row(db, change)
        current = getattr(row, change["column"]) if row is not None else None
        if row is None or _iso(current) != change["after"]:
            skipped.append({**change, "current": _iso(current)})
            continue
        setattr(row, change["column"], _db_value(change["column"], change["before"]))
        reverted += 1
    db.commit()
    return {"reverted": reverted, "skipped": skipped}


def write_reports(plan: dict, facts: dict, out: Path, stamp: str) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    report_path = out / f"report-{stamp}.json"
    report_path.write_text(json.dumps({"plan": plan, "facts": facts}, indent=2, default=str), encoding="utf-8")
    counts = Counter(
        (o["inferred_signup_path"] or "unclassified", o["subscription_status"], o["stored_plan"] or "-",
         "yes" if o["has_stripe_subscription"] else "no")
        for o in plan["organizations"]
    )
    summary_path = out / f"summary-{stamp}.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["inferred_signup_path", "subscription_status", "stored_plan", "has_stripe_subscription", "organizations"])
        for key, n in sorted(counts.items()):
            writer.writerow([*key, n])
    return {"report": report_path, "summary": summary_path, "counts": counts}


# ── CLI ──────────────────────────────────────────────────────────────────

def check_host(connected_host: str, confirm_host: Optional[str]) -> None:
    if not confirm_host or confirm_host != connected_host:
        raise SystemExit(
            f"Refusing to apply: connected to '{connected_host}'. Pass --confirm-host {connected_host} "
            "after reviewing the dry-run report."
        )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Backfill billing sign-up intent (dry-run by default).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="fill the NULL columns (needs --confirm-host)")
    mode.add_argument("--revert", metavar="RUN_FILE", help="undo a previous --apply run")
    parser.add_argument("--confirm-host", help="must equal the connected database host")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    from app.database import SessionLocal, engine

    connected = engine.url.host or engine.url.database or "unknown"
    print(f"Connected database: driver={engine.url.drivername} host={engine.url.host} database={engine.url.database}")

    out = Path(args.out)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    db = SessionLocal()
    try:
        if args.revert:
            result = revert_run(db, json.loads(Path(args.revert).read_text(encoding="utf-8")))
            print(f"Reverted {result['reverted']} value(s); skipped {len(result['skipped'])} edited since the run.")
            for s in result["skipped"]:
                print(f"  skipped {s['table']}#{s['row_id']}.{s['column']}: now {s['current']!r}, run wrote {s['after']!r}")
            return 0

        if args.apply:
            check_host(connected, args.confirm_host)

        plan = build_plan(collect(db))
        facts = read_only_facts(db)
        paths = write_reports(plan, facts, out, stamp)

        print("\nInferred sign-up path x status x stored plan x Stripe subscription:")
        for key, n in sorted(paths["counts"].items()):
            print(f"  {key[0]:<22} {key[1]:<11} {key[2]:<13} stripe={key[3]:<3}  {n}")
        mismatch = [o for o in plan["organizations"] if o["paid_but_trialing"]]
        print(f"\nPaid at sign-up but stored as a trial: {len(mismatch)}")
        for o in mismatch:
            print(f"  org {o['organization_id']} {o['organization_code']} {o['organization_name']!r} "
                  f"plan={o['stored_plan']} period_end={o['current_period_end']}")
        print(f"\nCORE published: {facts['core_published']}")
        print(f"Catalog currencies: {facts['catalog_currencies']}")
        print(f"Organizations sharing a name: {len(facts['duplicate_names'])}")
        for d in facts["duplicate_names"]:
            print(f"  {d['organization_id']} {d['organization_code']} {d['organization_name']!r} {d['email']} {d['created_at']}")
        print(f"\nColumns to fill: {len(plan['changes'])}")
        print(f"Report: {paths['report']}\nSummary: {paths['summary']}")

        if not args.apply:
            db.rollback()
            print("\nDry run: nothing was changed.")
            return 0
        run_path = out / f"run-{stamp}.json"
        run = apply_plan(db, plan, run_path, database=connected)
        print(f"\nApplied {run['applied']} value(s), skipped {run['skipped']}. Revert with: --revert {run_path}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
