"""
scripts/jp_profile_diagnosis.py
--------------------------------
READ-ONLY. For one Japan organisation and one pay date, sorts every Active Japan employee into the reason their worker tax
profile does or does not resolve, so you know who needs what before touching any data. Nothing is written or committed.

  COVERED               a version whose effective range contains the pay date exists (ACTIVE, or SUPERSEDED by a later one that
                        starts after the pay date) -> payroll uses it; nothing to do
  AMBIGUOUS             more than one version covers the pay date -> a genuine data problem, fix by hand
  STARTS_AFTER_PAY_DATE approved version(s) exist but all start after the pay date -> the profile import will NOT help
                        (it only adds a later-dated version); needs a decision on an earlier effective date
  DRAFT_ONLY            only unapproved DRAFT version(s) cover or follow the date -> approve the draft
  NO_PROFILE            no worker tax profile at all -> the Compliance page "Worker tax profiles: import" is the right tool
  Also flagged on any row: DUPLICATE_SAME_DATE (two live ACTIVE/DRAFT versions sharing one effective date).

Usage:
    python -m scripts.jp_profile_diagnosis --org 12 --pay-date 2026-12-01
"""
import argparse
import sys
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def classify(db, org_id: int, pay_date: date) -> list:
    from app.modules.payroll.models import PayrollEmployee, PayrollJpWorkerTaxProfile as P

    employees = (db.query(PayrollEmployee).filter(PayrollEmployee.organization_id == org_id, PayrollEmployee.country_code == "JP",
                                                  PayrollEmployee.status == "Active").order_by(PayrollEmployee.id).all())
    out = []
    for e in employees:
        rows = db.query(P).filter(P.organization_id == org_id, P.employee_id == e.id).order_by(P.effective_from, P.id).all()
        covering = [r for r in rows if r.status in ("ACTIVE", "SUPERSEDED") and r.effective_from <= pay_date
                    and (r.effective_to is None or r.effective_to >= pay_date)]
        approved = [r for r in rows if r.status in ("ACTIVE", "SUPERSEDED")]
        drafts = [r for r in rows if r.status == "DRAFT"]
        if len(covering) > 1:
            state = "AMBIGUOUS"
        elif covering:
            state = "COVERED"
        elif approved:
            state = "STARTS_AFTER_PAY_DATE"
        elif drafts:
            state = "DRAFT_ONLY"
        else:
            state = "NO_PROFILE"
        live = Counter(r.effective_from for r in rows if r.status in ("ACTIVE", "DRAFT"))
        out.append({"employee_id": e.id, "code": e.employee_code, "state": state,
                    "duplicate_same_date": sorted(d.isoformat() for d, n in live.items() if n > 1),
                    "versions": [f"{r.status} {r.effective_from}->{r.effective_to or 'open'}" for r in rows]})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--org", type=int, required=True)
    ap.add_argument("--pay-date", required=True, help="YYYY-MM-DD")
    args = ap.parse_args()
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        rows = classify(db, args.org, date.fromisoformat(args.pay_date))
    finally:
        db.rollback()
        db.close()
    print(Counter(r["state"] for r in rows))
    for r in rows:
        flag = f"  DUPLICATE_SAME_DATE {r['duplicate_same_date']}" if r["duplicate_same_date"] else ""
        print(f"{r['code']:<14} {r['state']:<22}{flag}  | " + "; ".join(r["versions"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
