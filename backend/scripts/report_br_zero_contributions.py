"""READ-ONLY report: Brazil payslips where INSS or FGTS is ZERO while gross pay is positive.

Why: the Brazil engine reads INSS / FGTS / CPP from a sourced code catalog and blocks (BR_CONTENT_YEAR_UNAVAILABLE / BR_MISSING_INPUT)
when a value is missing, so a zero should never be persisted. This lists any that exist anyway (older code, manual edits, imports) so
they can be reviewed. It covers EVERY Brazil payslip: all employees (including inactive), all runs, all periods. Blocked (FAILED) rows
are skipped because they carry no figures by design; they are counted separately.

Nothing is written or changed: ONE PostgreSQL transaction opened with SET TRANSACTION READ ONLY and rolled back at the end (SQLite:
PRAGMA query_only, used by the tests). The database URL is never printed.

    python scripts/report_br_zero_contributions.py                  # text summary + rows
    python scripts/report_br_zero_contributions.py --json
    python scripts/report_br_zero_contributions.py --org-id 12

The database comes from --database-url or PAYROLL_DATABASE_URL. Exit code: 0 = none found, 1 = zero contributions found, 2 = usage.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

_QUERY = """
SELECT p.id AS payslip_id, p.organization_id, p.employee_id, p.employee_name, p.payroll_run_id, r.period_label, r.period_start,
       r.pay_date, r.status AS run_status, e.status AS employee_status, p.status AS payslip_status,
       p.gross_pay, p.br_inss_employee, p.br_fgts_deposit
FROM payslip_items p
JOIN payroll_runs r ON r.id = p.payroll_run_id
LEFT JOIN payroll_employees e ON e.id = p.employee_id
WHERE p.country_code = 'BR' {org}
ORDER BY p.organization_id, r.period_start, p.id
"""


def run(url_or_engine, org_id: int | None = None) -> dict:
    """`url_or_engine`: a PostgreSQL URL (production use) or a SQLAlchemy Engine (tests)."""
    from sqlalchemy import create_engine, text

    engine = create_engine(url_or_engine) if isinstance(url_or_engine, str) else url_or_engine
    report = {"payslips": 0, "blockedSkipped": 0, "zeroInss": 0, "zeroFgts": 0, "rows": []}
    with engine.connect() as conn:
        sqlite = conn.dialect.name == "sqlite"
        conn.execute(text("PRAGMA query_only = ON") if sqlite else text("SET TRANSACTION READ ONLY"))
        try:
            params = {"o": org_id} if org_id is not None else {}
            sql = _QUERY.format(org="AND p.organization_id = :o" if org_id is not None else "")
            for r in conn.execute(text(sql), params).mappings():
                report["payslips"] += 1
                if str(r["payslip_status"]).upper() == "FAILED":
                    report["blockedSkipped"] += 1
                    continue
                gross = float(r["gross_pay"] or 0)
                inss, fgts = float(r["br_inss_employee"] or 0), float(r["br_fgts_deposit"] or 0)
                zero_inss, zero_fgts = inss == 0, fgts == 0
                if gross > 0 and (zero_inss or zero_fgts):
                    report["zeroInss"] += int(zero_inss)
                    report["zeroFgts"] += int(zero_fgts)
                    report["rows"].append({
                        "payslipId": r["payslip_id"], "organizationId": r["organization_id"], "employeeId": r["employee_id"],
                        "employee": r["employee_name"], "employeeStatus": r["employee_status"], "runId": r["payroll_run_id"],
                        "period": r["period_label"], "runStatus": r["run_status"], "gross": f"{gross:.2f}",
                        "inss": f"{inss:.2f}", "fgts": f"{fgts:.2f}",
                        "zero": [n for n, z in (("INSS", zero_inss), ("FGTS", zero_fgts)) if z]})
        finally:
            conn.rollback()
            if sqlite:
                conn.execute(text("PRAGMA query_only = OFF"))
    return report


def _print(report: dict) -> None:
    print(f"Brazil payslips scanned: {report['payslips']} (blocked / FAILED rows skipped: {report['blockedSkipped']})")
    print(f"With gross > 0 and INSS = 0: {report['zeroInss']}; with FGTS = 0: {report['zeroFgts']}")
    for r in report["rows"]:
        print(f"  payslip {r['payslipId']} org {r['organizationId']} employee {r['employeeId']} ({r['employeeStatus']}) run {r['runId']} "
              f"{r['period']} [{r['runStatus']}] gross {r['gross']} INSS {r['inss']} FGTS {r['fgts']} -> zero: {', '.join(r['zero'])}")
    if not report["rows"]:
        print("None found.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--org-id", type=int, help="one organization (default: every organization)")
    ap.add_argument("--database-url", default=os.environ.get("PAYROLL_DATABASE_URL"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.database_url or not args.database_url.startswith(("postgresql", "postgres")):
        print("A PostgreSQL URL is required (--database-url or PAYROLL_DATABASE_URL).", file=sys.stderr)
        return 2
    report = run(args.database_url, args.org_id)
    print(json.dumps(report, indent=2, default=str)) if args.json else _print(report)
    return 1 if report["rows"] else 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.exit(main())
