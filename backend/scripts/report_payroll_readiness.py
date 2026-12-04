"""READ-ONLY payroll readiness report: what stops payroll from running, per organization / employee / pack.

For every selected organization and country this answers, BEFORE anyone presses Calculate:
  * employees   - which Active employees would be blocked, with the engine's own code and message (the real preview
                  calculation is run, so this can never disagree with Payroll Runs);
  * excluded    - Active employees the run silently leaves out (Date of Joining after the period start);
                  non-Active employees (they are never in a run);
  * organization- country setup the organization has not filled in (company compliance record, SIRET etc. where the
                  engine reads them);
  * packs       - the jurisdiction packs for the country: status, effective window, whether one is Active for the pay date.

Nothing is written: ONE PostgreSQL transaction opened with SET TRANSACTION READ ONLY and rolled back at the end (SQLite:
PRAGMA query_only, used by the tests). Do NOT point it at production unless you are the person authorised to read it;
it never prints the database URL.

    python scripts/report_payroll_readiness.py --org-id 12 --country FR --pay-date 2026-11-30
    python scripts/report_payroll_readiness.py --country AE --pay-date 2026-11-30          # every org with AE employees
    python scripts/report_payroll_readiness.py --org-id 12 --country MX --pay-date 2026-11-30 --json

The database comes from --database-url or PAYROLL_DATABASE_URL. Exit code: 0 = nothing blocks, 1 = something blocks, 2 = usage.
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import sys
from datetime import date

_ORG_SETUP_COLUMNS = None  # the company-compliance columns are read generically, see _org_setup()


def _month_bounds(d: date):
    return date(d.year, d.month, 1), date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def _packs(conn, text, country: str, on: date) -> list[dict]:
    rows = conn.execute(text("""
        SELECT id, pack_id, pack_type, version, status, jurisdiction_state, effective_from, effective_to
        FROM payroll_jurisdiction_packs WHERE jurisdiction_country = :c ORDER BY pack_type, id"""), {"c": country}).mappings().all()
    out = []
    for r in rows:
        in_force = r["status"] == "Active" and (r["effective_from"] is None or str(r["effective_from"])[:10] <= on.isoformat()) \
            and (r["effective_to"] is None or str(r["effective_to"])[:10] >= on.isoformat())
        out.append({"pack": f"{r['pack_id']} v{r['version']}", "type": r["pack_type"], "state": r["jurisdiction_state"],
                    "status": r["status"], "effectiveFrom": str(r["effective_from"] or ""), "effectiveTo": str(r["effective_to"] or ""),
                    "activeOnPayDate": in_force})
    return out


def _pack_findings(packs: list[dict], country: str, on: date) -> list[str]:
    msgs = []
    if not packs:
        msgs.append(f"No jurisdiction pack exists for {country}: Zoiko must create and activate one from an official source.")
    for t in sorted({p["type"] for p in packs}):
        of_type = [p for p in packs if p["type"] == t]
        if not any(p["activeOnPayDate"] for p in of_type):
            statuses = ", ".join(sorted({p["status"] for p in of_type}))
            msgs.append(f"{country} {t} pack: none is Active on {on.isoformat()} (statuses present: {statuses}). "
                        "Zoiko Super Admin must complete, approve and activate it; the organization cannot.")
    return msgs


def _org_setup(conn, text, org_id: int, country: str) -> dict:
    """The organization's company-compliance record, as column -> 'filled' / 'EMPTY' (never the values: nothing sensitive is printed)."""
    try:
        row = conn.execute(text("SELECT * FROM payroll_company_compliance WHERE organization_id = :o"), {"o": org_id}).mappings().first()
    except Exception:
        return {"_error": "company compliance table unavailable"}
    if row is None:
        return {"_record": "MISSING - the organization has no company compliance record"}
    skip = {"id", "organization_id", "created_at", "updated_at"}
    return {k: ("filled" if v not in (None, "", [], {}) else "EMPTY") for k, v in row.items() if k not in skip}


def run(url_or_engine, country: str, pay_date: date, org_id: int | None = None) -> dict:
    """`url_or_engine`: a PostgreSQL URL (production use) or a SQLAlchemy Engine (tests)."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    engine = create_engine(url_or_engine) if isinstance(url_or_engine, str) else url_or_engine
    start, end = _month_bounds(pay_date)
    country = country.upper()
    report = {"country": country, "payDate": pay_date.isoformat(), "period": [start.isoformat(), end.isoformat()],
              "organizations": [], "blocking": 0}
    with engine.connect() as conn:
        sqlite = conn.dialect.name == "sqlite"
        conn.execute(text("PRAGMA query_only = ON") if sqlite else text("SET TRANSACTION READ ONLY"))
        try:
            packs = _packs(conn, text, country, pay_date)
            pack_msgs = _pack_findings(packs, country, pay_date)
            report["packs"], report["packFindings"] = packs, pack_msgs
            org_filter = "AND e.organization_id = :o" if org_id is not None else ""
            params = {"c": country, **({"o": org_id} if org_id is not None else {})}
            orgs = [r[0] for r in conn.execute(text(
                f"SELECT DISTINCT e.organization_id FROM payroll_employees e WHERE e.country_code = :c {org_filter} ORDER BY 1"), params)]
            names = {r["id"]: r["organization_name"] for r in conn.execute(text("SELECT id, organization_name FROM organizations")).mappings()}
            from app.modules.payroll import service
            from app.modules.payroll.models import PayrollEmployee

            # A Session bound to the read-only connection: the preview only reads, and the outer rollback discards everything.
            db = Session(bind=conn, autoflush=False)
            for oid in orgs:
                emps = db.query(PayrollEmployee).filter(PayrollEmployee.organization_id == oid,
                                                        PayrollEmployee.country_code == country).order_by(PayrollEmployee.id).all()
                active = [e for e in emps if e.status == "Active"]
                item = {"organizationId": oid, "organization": names.get(oid, ""), "employees": len(emps), "active": len(active),
                        "notActive": [{"id": e.id, "code": e.employee_code, "status": e.status} for e in emps if e.status != "Active"],
                        "excludedLateJoiners": [{"id": e.id, "code": e.employee_code, "dateOfJoining": str(e.date_of_joining)}
                                                for e in active if e.date_of_joining and e.date_of_joining > start],
                        "orgSetup": _org_setup(conn, text, oid, country), "blocked": [], "calculated": 0, "runError": None}
                if country == "SG":
                    # Group B Part 4: the employment class is a required fact; count the existing SG employees (Active or not) without it.
                    item["sgEmploymentClassMissing"] = [{"id": e.id, "code": e.employee_code, "status": e.status}
                                                       for e in emps if not (e.compliance_fields or {}).get("employment_class")]
                included = [e.id for e in active if not (e.date_of_joining and e.date_of_joining > start)]
                if included:
                    try:
                        preview = service.preview_payroll_run(db, oid, included, country, start, end, pay_date=pay_date)
                        for row in preview.get("employees", []):
                            if row.get("blocked"):
                                item["blocked"].append({"employeeId": row.get("employeeId"), "name": row.get("employeeName"),
                                                        "code": row.get("blockedReasonCode"), "reason": row.get("blockedReasonMessage")})
                            else:
                                item["calculated"] += 1
                    except Exception as exc:                       # a whole-run refusal (e.g. Mexico gate / HTTPException)
                        item["runError"] = f"{type(exc).__name__}: {getattr(exc, 'detail', None) or getattr(exc, 'message', None) or exc}"
                report["blocking"] += len(item["blocked"]) + (1 if item["runError"] else 0)
                report["organizations"].append(item)
            report["blocking"] += len(pack_msgs) if orgs else 0
        finally:
            conn.rollback()
            if sqlite:
                conn.execute(text("PRAGMA query_only = OFF"))
    return report


def _print(report: dict) -> None:
    print(f"Payroll readiness - {report['country']}, pay date {report['payDate']} (period {report['period'][0]} .. {report['period'][1]})")
    print("\nPacks:")
    for p in report["packs"] or []:
        print(f"  {p['type']:<10} {p['pack']:<34} {p['status']:<10} {p['effectiveFrom']} .. {p['effectiveTo']}"
              f"{'  <- in force' if p['activeOnPayDate'] else ''}")
    for m in report["packFindings"]:
        print(f"  MISSING: {m}")
    if not report["organizations"]:
        print(f"\nNo organization has {report['country']} employees.")
    for o in report["organizations"]:
        print(f"\n[{o['organizationId']}] {o['organization']}: {o['employees']} employees, {o['active']} Active, "
              f"{o['calculated']} calculate, {len(o['blocked'])} blocked")
        if o["runError"]:
            print(f"  RUN REFUSED: {o['runError']}")
        for e in o["notActive"]:
            print(f"  not in any run (status {e['status']}): {e['code']}")
        for e in o["excludedLateJoiners"]:
            print(f"  left out of this period (joins {e['dateOfJoining']}): {e['code']}")
        if "sgEmploymentClassMissing" in o:
            miss = o["sgEmploymentClassMissing"]
            active_miss = [m for m in miss if m["status"] == "Active"]
            print(f"  Singapore employment class not recorded: {len(miss)} employee(s), {len(active_miss)} Active "
                  f"(each blocks the Singapore run until recorded)")
            for m in miss:
                print(f"    {m['code']} (id {m['id']}, {m['status']})")
        empty = [k for k, v in o["orgSetup"].items() if v == "EMPTY" or k.startswith("_")]
        if empty:
            print(f"  organization setup not filled: {', '.join(empty)}")
        for b in o["blocked"]:
            print(f"  BLOCKED {b['name']} (id {b['employeeId']}) [{b['code']}]: {b['reason']}")
    print(f"\nTotal blocking items: {report['blocking']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--org-id", type=int, help="one organization (default: every organization with employees in the country)")
    ap.add_argument("--country", required=True, help="ISO-2 country code, e.g. FR, AE, MX, NZ, JP")
    ap.add_argument("--pay-date", type=date.fromisoformat, default=date.today(), help="YYYY-MM-DD; its calendar month is the period")
    ap.add_argument("--database-url", default=os.environ.get("PAYROLL_DATABASE_URL"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.database_url or not args.database_url.startswith(("postgresql", "postgres")):
        print("A PostgreSQL URL is required (--database-url or PAYROLL_DATABASE_URL).", file=sys.stderr)
        return 2
    report = run(args.database_url, args.country, args.pay_date, args.org_id)
    print(json.dumps(report, indent=2, default=str)) if args.json else _print(report)
    return 1 if report["blocking"] else 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.exit(main())
