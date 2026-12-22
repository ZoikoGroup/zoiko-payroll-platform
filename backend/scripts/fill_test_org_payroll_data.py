"""Fill a TEST organization with synthetic payroll data so payroll runs end to end today. NEVER for a real organization.

    python scripts/fill_test_org_payroll_data.py --org-id 38 --country FR                                   # dry run: prints what it would fill
    python scripts/fill_test_org_payroll_data.py --org-id 38 --country FR --apply --approver-email second.admin@example.com

Rules (enforced by app/modules/payroll/synthetic_fill.py and its tests):
  * Refuses unless the organization is marked as a TEST organization (organizations.is_test_org, set only by a Super Admin:
    PUT /api/super-admin/organizations/{id}/test-flag). It refuses every other organization, whatever else it looks like.
  * Dry run by default: it prints the plan and writes nothing. --apply needs --approver-email: an existing, active platform Super Admin
    who approves the synthetic PAS rates / draft profiles as the SECOND person (the preparer is the script, recorded as no user).
  * Writes only organization / employee level data, through the same services the screens use. Never pack / compliance data: those gaps are
    printed as "needs Zoiko compliance". Never personal identifiers: printed as "needs real data".
  * Every write is recorded in the audit trail as "TEST DATA — not for real payroll".
  * After --apply it runs the real preview read only and prints how many employees calculate and how many are still blocked.

The database is the one in PAYROLL_DATABASE_URL (the app's own settings). Exit code: 0 = ran, 1 = refused or something is still blocked after
--apply, 2 = usage.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date


def run(db, org_id: int, country: str, pay_date: date, apply: bool, approver_email: str | None, out=print,
        confirm_org_name: str | None = None) -> int:
    from app.modules.payroll import synthetic_fill as sf

    try:
        approver = sf.resolve_approver(db, approver_email) if approver_email else None
        if apply and approver is None:
            out("--apply needs --approver-email (an active platform Super Admin who approves as the second person).")
            return 2
        plan = sf.plan_fill(db, org_id, country, pay_date, approver.id if approver else None)
    except sf.FillRefused as exc:
        out(f"REFUSED: {exc}")
        return 1
    out(f"{'APPLYING' if apply else 'DRY RUN (nothing is written)'}: {country} test data for organization {org_id}, pay date {pay_date}")
    for i, step in enumerate(plan.steps, 1):
        out(f"  {i:>3}. [{step.kind}] {step.description}")
    if not plan.steps:
        out("  (nothing this tool can fill)")
    for line in plan.needs_compliance:
        out(f"  needs Zoiko compliance (skipped, never written here): {line}")
    for line in plan.needs_manual:
        out(f"  needs real data (skipped): {line}")
    if not apply:
        out("Re-run with --apply and --approver-email to write this.")
        return 0
    try:
        result = sf.apply_fill(db, org_id, country, pay_date, approver.id, confirm_name=confirm_org_name)
    except sf.FillRefused as exc:
        out(f"REFUSED: {exc}")
        return 1
    out(f"Wrote {len(result['done'])} item(s); each is in the audit trail as '{sf.TEST_DATA_REASON}'.")
    counts = sf.preview_counts_for_test_org(db, org_id, country, pay_date)
    out(f"Preview (read only): {counts['calculated']} calculated, {counts['blocked']} blocked, of {counts['total']}.")
    for reason, n in counts["reasons"].items():
        out(f"  blocked x{n}: {reason}")
    return 1 if counts["blocked"] else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--org-id", type=int, required=True)
    ap.add_argument("--country", required=True, help="FR, AE, MX, NZ or JP")
    ap.add_argument("--pay-date", type=date.fromisoformat, default=date.today(), help="YYYY-MM-DD; its month is the period (default today)")
    ap.add_argument("--apply", action="store_true", help="write the data (default is a dry run)")
    ap.add_argument("--confirm-org-name", help="the organization's exact name; required with --apply")
    ap.add_argument("--approver-email", help="an active platform Super Admin who approves as the second person")
    args = ap.parse_args(argv)
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        return run(db, args.org_id, args.country, args.pay_date, args.apply, args.approver_email,
                   confirm_org_name=args.confirm_org_name)
    finally:
        db.close()


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.exit(main())
