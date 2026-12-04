"""
scripts/policy_salary_split_backfill.py
---------------------------------------
Move existing payroll policies from the old default salary split
(Basic 40% / HRA 20% / Special Allowance 40%) to the new default
(Basic 50% / HRA 20% / Special Allowance 30%), dry-run first, reversible.

What it may change - ONLY payroll_policies.basic_pct (40 -> 50), and only on a
policy that:
  * still has basic_pct == 40 AND hra_pct == 20 (an organization that chose
    any other split is never touched);
  * is not governed by an Active compliance pack that LOCKS basic_pct or
    hra_pct (allowOverride false) - the pack decides those;
  * keeps Basic + HRA + its named allowance percentages at or below 100%.
HRA stays 20. Nothing else is changed: no employee, no payslip, no run.
The new split applies from each organization's NEXT payroll calculation, and
only to employees without their own explicit Basic / HRA amounts. Approved
payslips never change. For India, a higher Basic raises PF (12% of Basic)
and anything else computed on Basic.

Usage (from backend/):
    python -m scripts.policy_salary_split_backfill                       # dry run (default)
    python -m scripts.policy_salary_split_backfill --apply --confirm-host <db host>
    python -m scripts.policy_salary_split_backfill --revert <run-file.json>
    --out <dir>   reports + run files (default backend/var/policy_split_backfill/)

Every mode prints the database it is connected to first. --apply refuses
unless --confirm-host equals that host. The run file (every before/after
value) is written BEFORE the change is committed, and the whole apply is one
transaction. --revert restores only policies that still hold what the run
wrote; anything edited since is skipped and reported.
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Optional

BACKEND = Path(__file__).resolve().parent.parent
DEFAULT_OUT = BACKEND / "var" / "policy_split_backfill"

OLD_BASIC, OLD_HRA = Decimal("40"), Decimal("20")
NEW_BASIC = Decimal("50")


def _locked(locks: dict, field: str) -> bool:
    node = (locks or {}).get(field)
    return isinstance(node, dict) and node.get("allowOverride", True) is False


def build_plan(db) -> dict:
    """Read-only: which policies would change, and why the others are skipped."""
    from app.modules.organizations.models import Organization
    from app.modules.payroll.policy.models import PayrollPolicy, PolicyAllowanceComponent
    from app.modules.payroll.policy.service import _resolve_policy_lock

    names = dict(db.query(Organization.id, Organization.organization_name).all())
    alloc_pct: dict[int, Decimal] = {}
    for policy_id, pct in db.query(PolicyAllowanceComponent.policy_id, PolicyAllowanceComponent.pct).all():
        if pct is not None:
            alloc_pct[policy_id] = alloc_pct.get(policy_id, Decimal("0")) + Decimal(pct)

    changes, skipped = [], []
    for p in db.query(PayrollPolicy).order_by(PayrollPolicy.organization_id, PayrollPolicy.id).all():
        row = {"policy_id": p.id, "organization_id": p.organization_id,
               "organization_name": names.get(p.organization_id), "policy_name": p.name,
               "basic_pct": str(p.basic_pct), "hra_pct": str(p.hra_pct)}
        if Decimal(p.basic_pct or 0) != OLD_BASIC or Decimal(p.hra_pct or 0) != OLD_HRA:
            continue  # not on the old default: the organization chose its own split
        locks = _resolve_policy_lock(db, p.organization_id)
        if _locked(locks, "basic_pct") or _locked(locks, "hra_pct"):
            skipped.append({**row, "reason": "basic/HRA locked by the organization's compliance pack"})
            continue
        total = NEW_BASIC + OLD_HRA + alloc_pct.get(p.id, Decimal("0"))
        if total > 100:
            skipped.append({**row, "reason": f"Basic 50 + HRA 20 + allowances would be {total}% of gross"})
            continue
        changes.append({**row, "before": str(OLD_BASIC), "after": str(NEW_BASIC)})
    return {"changes": changes, "skipped": skipped}


def write_reports(plan: dict, out: Path, stamp: str) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    paths = {"json": out / f"dry-run-{stamp}.json", "csv": out / f"dry-run-{stamp}.csv"}
    paths["json"].write_text(json.dumps(plan, indent=2), encoding="utf-8")
    with paths["csv"].open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["action", "organization_id", "organization_name", "policy_id", "policy_name",
                    "basic_pct", "hra_pct", "new_basic_pct", "reason"])
        for c in plan["changes"]:
            w.writerow(["change", c["organization_id"], c["organization_name"], c["policy_id"], c["policy_name"],
                        c["basic_pct"], c["hra_pct"], c["after"], ""])
        for s in plan["skipped"]:
            w.writerow(["skip", s["organization_id"], s["organization_name"], s["policy_id"], s["policy_name"],
                        s["basic_pct"], s["hra_pct"], "", s["reason"]])
    return paths


def write_run_file(path: Path, run: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(run, indent=2), encoding="utf-8")


def apply_plan(db, plan: dict, run_path: Path, *, database: str) -> dict:
    """basic_pct 40 -> 50 in ONE transaction. The run file is written
    (status "pending") before the commit, then marked "applied". A policy no
    longer on 40/20 by now is skipped, never overwritten."""
    from app.modules.payroll.policy.models import PayrollPolicy

    run = {"database": database, "created_at": datetime.utcnow().isoformat(), "status": "pending",
           "changes": [dict(c) for c in plan["changes"]]}
    write_run_file(run_path, run)
    applied = 0
    for change in run["changes"]:
        policy = db.query(PayrollPolicy).filter(PayrollPolicy.id == change["policy_id"]).first()
        if policy is None or Decimal(policy.basic_pct) != OLD_BASIC or Decimal(policy.hra_pct) != OLD_HRA:
            change["result"] = "skipped_changed_since_dry_run"
            continue
        policy.basic_pct = NEW_BASIC
        change["result"] = "applied"
        applied += 1
    write_run_file(run_path, run)
    db.commit()
    run["status"] = "applied"
    write_run_file(run_path, run)
    return {"applied": applied, "run_file": str(run_path)}


def revert_run(db, run: dict) -> dict:
    """Undo one run: back to 40 only where basic_pct still holds the 50 the
    run wrote. One transaction."""
    from app.modules.payroll.policy.models import PayrollPolicy

    reverted, skipped = 0, []
    for change in run.get("changes", []):
        if change.get("result") != "applied":
            continue
        policy = db.query(PayrollPolicy).filter(PayrollPolicy.id == change["policy_id"]).first()
        if policy is None or Decimal(policy.basic_pct) != Decimal(change["after"]):
            skipped.append({"policy_id": change["policy_id"],
                            "current": str(policy.basic_pct) if policy else None, "after": change["after"]})
            continue
        policy.basic_pct = Decimal(change["before"])
        reverted += 1
    db.commit()
    return {"reverted": reverted, "skipped": skipped}


def check_host(connected_host: str, confirm_host: Optional[str]) -> None:
    if not confirm_host or confirm_host != connected_host:
        raise SystemExit(
            f"Refusing to apply: connected to '{connected_host}'. Pass --confirm-host {connected_host} "
            "after reviewing the dry-run report."
        )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Move payroll policies from 40/20 to 50/20 (dry-run by default).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="change basic_pct 40 -> 50 (needs --confirm-host)")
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
            print(f"Reverted {result['reverted']} policy(ies); skipped {len(result['skipped'])} edited since the run.")
            return 0
        if args.apply:
            check_host(connected, args.confirm_host)
        plan = build_plan(db)
        paths = write_reports(plan, out, stamp)
        print(f"\nWould change {len(plan['changes'])} policy(ies) from Basic 40 / HRA 20 to Basic 50 / HRA 20; "
              f"skipped {len(plan['skipped'])}.")
        for s in plan["skipped"]:
            print(f"  skip org {s['organization_id']} ({s['organization_name']}): {s['reason']}")
        print(f"Report: {paths['csv']}")
        if not args.apply:
            print("\nDry run only - nothing was changed. Re-run with --apply --confirm-host <host> to apply.")
            return 0
        result = apply_plan(db, plan, out / f"run-{stamp}.json", database=connected)
        print(f"\nApplied to {result['applied']} policy(ies). Run file (for --revert): {result['run_file']}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
