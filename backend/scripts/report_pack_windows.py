"""READ-ONLY pack windows / year-end report, per country, as of a date.

For every country: is an Active statutory pack covering the date, when does it end, and is the next one ready? Statuses (most urgent
first): BLOCKED NOW, NO PACK, OVERLAP, SUCCESSOR NEEDED, GAP, ACTIVATE SUCCESSOR, CHECK SUCCESSOR DATES, NO END DATE, OK. The logic is
app/modules/payroll/pack_windows.py, the same function the Super Admin "Pack completeness" panel uses.

Nothing is written: ONE PostgreSQL transaction opened with SET TRANSACTION READ ONLY and rolled back at the end (SQLite: PRAGMA
query_only, used by the tests). The database URL is never printed. Countries that have ACTIVE EMPLOYEES are read as a list of country
codes only (no employee rows are returned or printed).

    python scripts/report_pack_windows.py --as-of 2026-12-04
    python scripts/report_pack_windows.py --as-of 2026-12-04 --csv > pack_windows.csv
    python scripts/report_pack_windows.py --as-of 2026-12-04 --horizon-days 200 --json

The database comes from --database-url or PAYROLL_DATABASE_URL. Exit code: 0 = nothing needs action, 1 = at least one country needs
action (anything other than OK / NO END DATE), 2 = usage.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
from datetime import date

_CSV_COLUMNS = ["country", "countryName", "status", "label", "daysUntilBlock", "neededBy", "currentPack", "currentFrom", "currentTo",
                "successorPack", "successorStatus", "successorFrom", "engineGated", "message"]
_NO_ACTION = {"OK", "NO_END_DATE"}


def run(url_or_engine, as_of: date, horizon_days: int | None = None) -> dict:
    """`url_or_engine`: a PostgreSQL URL (production use) or a SQLAlchemy Engine (tests)."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    from app.modules.payroll import pack_windows as pw

    engine = create_engine(url_or_engine) if isinstance(url_or_engine, str) else url_or_engine
    horizon = pw.DEFAULT_HORIZON_DAYS if horizon_days is None else horizon_days
    with engine.connect() as conn:
        sqlite = conn.dialect.name == "sqlite"
        conn.execute(text("PRAGMA query_only = ON") if sqlite else text("SET TRANSACTION READ ONLY"))
        try:
            people = [r[0] for r in conn.execute(text(
                "SELECT DISTINCT country_code FROM payroll_employees WHERE status = 'Active' AND country_code IS NOT NULL"))]
            db = Session(bind=conn, autoflush=False)
            rows = pw.pack_windows(db, as_of, horizon, people_countries=people)
        finally:
            conn.rollback()
            if sqlite:
                conn.execute(text("PRAGMA query_only = OFF"))
    return {"asOf": as_of.isoformat(), "horizonDays": horizon, "countries": rows,
            "needAction": sum(1 for r in rows if r["status"] not in _NO_ACTION)}


def _print(report: dict) -> None:
    print(f"Pack windows as of {report['asOf']} (successor needed when a pack ends within {report['horizonDays']} days)\n")
    for r in report["countries"]:
        days = "" if r["daysUntilBlock"] is None else f"  [{r['daysUntilBlock']} days to block]" if r["daysUntilBlock"] else "  [blocked]"
        print(f"{r['country']:<3} {r['label']:<22}{days}")
        print(f"      {r['message']}")
    print(f"\n{report['needAction']} countr{'y needs' if report['needAction'] == 1 else 'ies need'} action.")


def _csv(report: dict) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=_CSV_COLUMNS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in report["countries"]:
        w.writerow(r)
    return buf.getvalue()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--as-of", type=date.fromisoformat, default=date.today(), help="YYYY-MM-DD (default today)")
    ap.add_argument("--horizon-days", type=int, default=None, help="flag a pack ending within this many days (default 150)")
    ap.add_argument("--database-url", default=os.environ.get("PAYROLL_DATABASE_URL"))
    ap.add_argument("--csv", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.database_url or not args.database_url.startswith(("postgresql", "postgres")):
        print("A PostgreSQL URL is required (--database-url or PAYROLL_DATABASE_URL).", file=sys.stderr)
        return 2
    report = run(args.database_url, args.as_of, args.horizon_days)
    if args.csv:
        sys.stdout.write(_csv(report))
    elif args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        _print(report)
    return 1 if report["needAction"] else 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.exit(main())
