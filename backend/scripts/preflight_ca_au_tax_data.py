"""READ-ONLY preflight for the Canada / Australia fail-closed tax rules.

After commit 410f44a3 the payroll engine BLOCKS (instead of silently using $0):
  * Australia - an employee on a Schedule 1 scale that needs coefficient bands
    (Scale 1/2/3/5/6) when no AU_PAYG_COEFFICIENT band for that scale is in force on
    the pay date. Scale 4 (no TFN) and working-holiday-maker are flat rates and
    need no band.
  * Canada - an employee in a province/territory that withholds income tax when
    there are no MARGINAL_RATE / FORMULA brackets for that province.

For every organization with ACTIVE AU or CA employees this reports how many would
block on a given pay date, and why. It only ever SELECTs: one PostgreSQL
transaction opened with SET TRANSACTION READ ONLY, rolled back at the end.

    python scripts/preflight_ca_au_tax_data.py                       # pay date = end of this month
    python scripts/preflight_ca_au_tax_data.py --pay-date 2026-06-30 # a specific pay date
    python scripts/preflight_ca_au_tax_data.py --pay-date 2026-06-30 --pay-date 2026-07-31
    python scripts/preflight_ca_au_tax_data.py --json

The database comes from --database-url or the PAYROLL_DATABASE_URL environment
variable (the same one the app uses). It is never printed with credentials.
Exit code: 0 = nothing would block, 1 = at least one organization would block.

The check mirrors the engine's own resolution at the data level (Active tax pack
in force on the date, or - for an org not opted in to canonical packs - the org's
own cached slab rows). It does not run the calculator, so it cannot see a band
GAP inside a scale (e.g. a weekly-earnings range with no row); a clean preflight
means "a band for every scale in use is in force", not "every amount resolves".
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import sys
from collections import defaultdict
from datetime import date

CA_PROVINCES = {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"}
BRACKET_RULES = ("MARGINAL_RATE", "FORMULA")


def _au_scale(tfn, residency, medicare_exemption, tft):
    """Mirror of engine/countries/australia.py::_resolve_au_payg_scale."""
    if tfn == "NOT_PROVIDED" and residency != "WORKING_HOLIDAY_MAKER":
        return "SCALE_4"
    if residency == "WORKING_HOLIDAY_MAKER":
        return "SCALE_WHM"
    if residency == "FOREIGN_RESIDENT":
        return "SCALE_3"
    if medicare_exemption == "FULL":
        return "SCALE_5"
    if medicare_exemption == "HALF":
        return "SCALE_6"
    return "SCALE_2" if tft else "SCALE_1"


def _month_end(d: date) -> date:
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def run(url_or_engine, pay_dates: list[date]) -> dict:
    """`url_or_engine`: a PostgreSQL URL (production use) or a SQLAlchemy Engine (tests)."""
    from sqlalchemy import create_engine, text

    engine = create_engine(url_or_engine) if isinstance(url_or_engine, str) else url_or_engine
    report = {"payDates": [d.isoformat() for d in pay_dates], "organizations": [], "wouldBlock": 0}
    with engine.connect() as conn:
        sqlite = conn.dialect.name == "sqlite"
        # Nothing below can write: PostgreSQL read-only transaction (SQLite: query_only, for tests).
        conn.execute(text("PRAGMA query_only = ON") if sqlite else text("SET TRANSACTION READ ONLY"))
        try:
            employees = conn.execute(text("""
                SELECT e.organization_id, e.id, e.employee_code, e.country_code, e.work_state,
                       e.au_tfn_status, e.au_residency_status, e.au_medicare_levy_exemption,
                       e.au_tax_free_threshold_claimed
                FROM payroll_employees e
                WHERE e.status = 'Active' AND e.country_code IN ('AU', 'CA')
                ORDER BY e.organization_id, e.id""")).mappings().all()
            org_state = {r["organization_id"]: r for r in conn.execute(text("""
                SELECT c.organization_id, c.jurisdiction_state, c.active_pack_id, p.pack_type AS active_pack_type
                FROM payroll_company_compliance c
                LEFT JOIN payroll_jurisdiction_packs p ON p.id = c.active_pack_id""")).mappings().all()}
            org_names = {r["id"]: r["organization_name"] for r in conn.execute(
                text("SELECT id, organization_name FROM organizations")).mappings().all()}

            def pack_bands(country, on):
                """{(scale-or-state): row count} from Active tax packs in force on `on`."""
                rows = conn.execute(text("""
                    SELECT s.rule_type, s.filing_status, s.jurisdiction_state, count(*) AS n
                    FROM payroll_tax_slabs s
                    JOIN payroll_jurisdiction_packs p ON p.id = s.jurisdiction_pack_id
                    WHERE s.organization_id IS NULL AND p.pack_type = 'tax' AND p.status = 'Active'
                      AND s.jurisdiction_country = :c
                      AND (p.effective_from IS NULL OR p.effective_from <= :d)
                      AND (p.effective_to IS NULL OR p.effective_to >= :d)
                    GROUP BY s.rule_type, s.filing_status, s.jurisdiction_state"""), {"c": country, "d": on}).mappings().all()
                return rows

            def org_rows(org_id, country):
                return conn.execute(text("""
                    SELECT rule_type, filing_status, jurisdiction_state, count(*) AS n
                    FROM payroll_tax_slabs WHERE organization_id = :o AND jurisdiction_country = :c
                    GROUP BY rule_type, filing_status, jurisdiction_state"""), {"o": org_id, "c": country}).mappings().all()

            by_org = defaultdict(list)
            for e in employees:
                by_org[e["organization_id"]].append(e)

            for org_id, emps in by_org.items():
                st = org_state.get(org_id) or {}
                opted_in = st.get("active_pack_type") == "tax"
                entry = {"organizationId": org_id, "organization": org_names.get(org_id), "optedInToCanonicalPacks": opted_in,
                         "payDates": []}
                org_total_block = 0
                for on in pay_dates:
                    blocked = []          # {employee, reason}
                    for country in ("AU", "CA"):
                        ce = [e for e in emps if e["country_code"] == country]
                        if not ce:
                            continue
                        rows = list(pack_bands(country, on)) if opted_in else []
                        own = list(org_rows(org_id, country))
                        usable = rows if opted_in else (own or list(pack_bands(country, on)))
                        if country == "AU":
                            have = {r["filing_status"] for r in usable if r["rule_type"] == "AU_PAYG_COEFFICIENT"}
                            for e in ce:
                                scale = _au_scale(e["au_tfn_status"], e["au_residency_status"],
                                                  e["au_medicare_levy_exemption"], e["au_tax_free_threshold_claimed"])
                                if scale in ("SCALE_4", "SCALE_WHM") or scale in have:
                                    continue
                                why = (f"No Australian PAYG bands in force for {on.isoformat()}" if not have
                                       else f"no AU_PAYG_COEFFICIENT band for {scale} in force on {on.isoformat()}")
                                blocked.append({"employeeId": e["id"], "code": e["employee_code"], "country": "AU",
                                                "scale": scale, "reason": why})
                        else:
                            have = {r["jurisdiction_state"] for r in usable if r["rule_type"] in BRACKET_RULES}
                            for e in ce:
                                prov = (e["work_state"] or st.get("jurisdiction_state") or "").strip().upper()
                                if prov not in CA_PROVINCES or prov in have:
                                    continue
                                blocked.append({"employeeId": e["id"], "code": e["employee_code"], "country": "CA",
                                                "province": prov,
                                                "reason": f"no provincial income-tax brackets for {prov} in force on {on.isoformat()}"})
                    org_total_block += len(blocked)
                    entry["payDates"].append({"payDate": on.isoformat(), "activeEmployees": len(emps),
                                              "wouldBlock": len(blocked), "blocked": blocked})
                entry["wouldBlockTotal"] = org_total_block
                report["wouldBlock"] += org_total_block
                report["organizations"].append(entry)
        finally:
            conn.rollback()
            if sqlite:
                conn.execute(text("PRAGMA query_only = OFF"))
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pay-date", action="append", type=date.fromisoformat, help="YYYY-MM-DD (repeatable)")
    ap.add_argument("--database-url", default=os.environ.get("PAYROLL_DATABASE_URL"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.database_url or not args.database_url.startswith(("postgresql", "postgres")):
        print("A PostgreSQL URL is required (--database-url or PAYROLL_DATABASE_URL).", file=sys.stderr)
        return 2
    pay_dates = args.pay_date or [_month_end(date.today())]
    report = run(args.database_url, pay_dates)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Pay date(s): {', '.join(report['payDates'])}")
        if not report["organizations"]:
            print("No organization has active AU or CA employees.")
        for o in report["organizations"]:
            print(f"\n[{o['organizationId']}] {o['organization']}  (canonical packs: {'yes' if o['optedInToCanonicalPacks'] else 'no'})")
            for d in o["payDates"]:
                print(f"  {d['payDate']}: {d['wouldBlock']} of {d['activeEmployees']} active employees would block")
                for b in d["blocked"][:20]:
                    print(f"    - {b['code']} ({b['country']}{' ' + b.get('scale', b.get('province', ''))}): {b['reason']}")
                if len(d["blocked"]) > 20:
                    print(f"    ... and {len(d['blocked']) - 20} more")
        print(f"\nTotal that would block: {report['wouldBlock']}")
    return 1 if report["wouldBlock"] else 0


if __name__ == "__main__":
    sys.exit(main())
