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

The same result is available in the app: Compliance page > Japan > Worker tax profiles > "Check profiles for a pay date".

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
    from app.modules.payroll.japan_service import diagnose_worker_tax_profiles

    return diagnose_worker_tax_profiles(db, org_id, pay_date)["employees"]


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
