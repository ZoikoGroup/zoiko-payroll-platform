"""READ-ONLY: list France PAS rows whose date MAY have had day and month swapped. It changes nothing.

Why: the old date input showed mm/dd/yyyy, and 12/01/2026 typed for 1 December was stored as 2026-01-12. A date can be swapped only when
its day is 1 to 12 and differs from its month. For each such row (effective_from or received_date) the report asks one question: is the
swapped date close to when the row was ENTERED (created_at, within 60 days) while the stored date is not? If yes the row is listed as
SUSPECT with both readings. This is a heuristic: it finds likely cases, it cannot prove one. A person must check the DGFiP return, then
correct the rate through the normal "Corrects an earlier rate" path. Nothing here edits a row.

Only ids, status and dates are printed (no rate %, no employee name: PAS data is personal tax data). The database comes from
--database-url or PAYROLL_DATABASE_URL and is never printed. ONE PostgreSQL transaction opened with SET TRANSACTION READ ONLY, rolled back.

    python -m scripts.report_pas_date_swaps
    python -m scripts.report_pas_date_swaps --org-id 38 --json

Exit code: 0 = nothing suspect, 1 = at least one suspect row, 2 = usage.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime

NEAR_DAYS = 60                      # "near the entry date": the same 60-day window the rate rules use between receipt and start


def swapped(d: date):
    """The date with day and month exchanged, or None when that is not possible (day > 12) or changes nothing (day == month)."""
    if d is None or d.day > 12 or d.day == d.month:
        return None
    return date(d.year, d.day, d.month)


def _as_date(v):
    return v.date() if isinstance(v, datetime) else v


def suspect_swaps(rows) -> list:
    """rows: dicts with id, organization_id, employee_id, status, effective_from, received_date, created_at. -> one entry per suspect field."""
    out = []
    for r in rows:
        created = _as_date(r.get("created_at"))
        if created is None:
            continue
        for field in ("effective_from", "received_date"):
            stored = r.get(field)
            alt = swapped(stored)
            if alt is None:
                continue
            if abs((alt - created).days) <= NEAR_DAYS and abs((stored - created).days) > NEAR_DAYS:
                out.append({"id": r["id"], "organizationId": r["organization_id"], "employeeId": r["employee_id"], "status": r["status"],
                            "field": field, "stored": stored.isoformat(), "ifSwapped": alt.isoformat(), "entered": created.isoformat()})
    return out


def run(url_or_engine, org_id: int | None = None) -> dict:
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    engine = create_engine(url_or_engine) if isinstance(url_or_engine, str) else url_or_engine
    with Session(engine) as db:
        try:
            if engine.dialect.name == "postgresql":
                db.execute(text("SET TRANSACTION READ ONLY"))
            else:
                db.execute(text("PRAGMA query_only = ON"))
            sql = ("SELECT id, organization_id, employee_id, status, effective_from, received_date, created_at FROM payroll_fr_pas_rates"
                   + (" WHERE organization_id = :o" if org_id is not None else "") + " ORDER BY id")
            rows = [dict(r._mapping) for r in db.execute(text(sql), {"o": org_id} if org_id is not None else {})]
            for r in rows:                              # SQLite hands back strings; PostgreSQL hands back dates
                for k in ("effective_from", "received_date"):
                    if isinstance(r[k], str):
                        r[k] = date.fromisoformat(r[k][:10])
                if isinstance(r["created_at"], str):
                    r["created_at"] = datetime.fromisoformat(r["created_at"])
        finally:
            db.rollback()
    suspects = suspect_swaps(rows)
    return {"rowsChecked": len(rows), "suspects": suspects}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--database-url", default=os.environ.get("PAYROLL_DATABASE_URL"))
    ap.add_argument("--org-id", type=int)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.database_url or not args.database_url.startswith(("postgresql", "postgres")):
        print("A PostgreSQL URL is required (--database-url or PAYROLL_DATABASE_URL).", file=sys.stderr)
        return 2
    report = run(args.database_url, args.org_id)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"{report['rowsChecked']} PAS row(s) checked, {len(report['suspects'])} suspect date(s). Read only: nothing was changed.")
        for s in report["suspects"]:
            print(f"  rate #{s['id']} (org {s['organizationId']}, employee {s['employeeId']}, {s['status']}): {s['field']} stored {s['stored']}, "
                  f"would be {s['ifSwapped']} if day and month were swapped; entered {s['entered']}")
        if report["suspects"]:
            print("Check each against the DGFiP return; correct through 'Corrects an earlier rate'. This list is a heuristic, not proof.")
    return 1 if report["suspects"] else 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.exit(main())
