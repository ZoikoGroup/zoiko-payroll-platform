"""Load the Japan TEST pack (JP-TEST-SYNTHETIC) so a TEST organization can run Japan payroll end to end. NEVER statutory.

    python -m scripts.load_jp_test_pack            # dry run: prints exactly what would be written, writes nothing
    python -m scripts.load_jp_test_pack --apply    # writes / refreshes the test pack

The plan builder and loader live in app/modules/payroll/japan_test_pack.py (also used by the Super Admin action, for a deployed backend).
Dry run by default; the database is the one in PAYROLL_DATABASE_URL, so point it at what you intend before --apply.
"""
from __future__ import annotations

import argparse
import os
import sys

from app.modules.payroll.japan_test_pack import (  # noqa: F401  (re-exported: tests and callers import them from here)
    TEST, TestPackRefused, apply_jp_test_pack_plan, build_jp_test_pack_plan, summarise_jp_test_pack_plan)


def run(db, apply: bool, out=print) -> int:
    plan = build_jp_test_pack_plan()
    out(f"{'APPLYING' if apply else 'DRY RUN (nothing is written)'}: Japan TEST pack JP-TEST-SYNTHETIC v1.0, Active, is_test_pack=true, 2026-01-01..2027-12-31")
    out("Every synthetic value is labelled 'TEST - not statutory'. Visible only to organizations flagged as test organizations.")
    for line in summarise_jp_test_pack_plan(plan):
        out("  " + line)
    if db is not None:
        from app.modules.payroll.models import JurisdictionPack

        existing = db.query(JurisdictionPack).filter(JurisdictionPack.pack_id == "JP-TEST-SYNTHETIC", JurisdictionPack.version == "1.0").first()
        out("  database: " + ("no test pack yet: it would be created" if existing is None else
                              f"test pack id {existing.id} exists (is_test_pack={existing.is_test_pack}): it would be refreshed" if existing.is_test_pack
                              else "A NON-TEST pack with this id exists: the script would REFUSE"))
    if not apply:
        out("Re-run with --apply to write this.")
        return 0
    try:
        result = apply_jp_test_pack_plan(db, plan)
    except TestPackRefused as exc:
        out(f"REFUSED: {exc}")
        return 1
    db.commit()
    out(f"Wrote pack id {result['packId']} ({'created' if result['created'] else 'refreshed'}): {result['scalars']} scalar rows, {result['slabs']} table rows.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write the pack (default is a dry run)")
    args = ap.parse_args(argv)
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        return run(db, args.apply)
    finally:
        db.close()


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.exit(main())
