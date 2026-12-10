"""Employee import template completeness: a Germany employee imported with ONLY the template's columns has nothing left missing for payroll
(health-insurance status + children are template columns now); a Japan employee imported with the template's facts is reported as
"waiting for a second approver", not as missing data. Lazy app.* imports."""
from datetime import date

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))


def _import(db, organization, country, fields):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import BulkEmployeeRequest

    db.connection().connection.dbapi_connection.create_function("pg_advisory_xact_lock", 1, lambda k: 1)
    row = {"name": "Template Worker", "email": f"tw-{country}@example.com", "countryCode": country, "ctc": "600000",
           "dateOfJoining": "2025-01-06", "designation": "Analyst", "complianceFields": fields}
    res = service.bulk_create_employees(db, BulkEmployeeRequest(employees=[row]), organization.id)
    assert res["created"] == 1 and not res["failed"], res["failed"]
    return res["employees"][0]


def _findings(db, organization, country, emp):
    from app.modules.payroll import readiness

    out = readiness.payroll_readiness(db, organization.id, country, PERIOD, pay_date=PERIOD[1])
    return [f for f in out["employees"] if f.get("employeeId") == emp.id]


def test_germany_template_columns_leave_nothing_missing(db, organization):
    emp = _import(db, organization, "DE", {"steuer_id": "12345678901", "rv_nummer": "12345678A123", "steuerklasse": "I", "krankenkasse": "AOK",
                                           "health_insurance_status": "PUBLIC", "children_count": "0", "iban": "DE89370400440532013000"})
    assert _findings(db, organization, "DE", emp) == []


def test_japan_template_facts_show_waiting_for_approval_not_missing_data(db, organization):
    emp = _import(db, organization, "JP", {"jp_residency_status": "RESIDENT", "jp_declaration_class": "PRIMARY", "jp_dependants_count": "0",
                                           "jp_health_eligible": "YES", "jp_pension_eligible": "YES"})
    (finding,) = _findings(db, organization, "JP", emp)
    assert "waits for approval" in finding["reason"] and "Org Admin can approve it" in finding["reason"]


def test_japan_without_any_facts_is_still_plainly_missing(db, organization):
    emp = _import(db, organization, "JP", {})
    (finding,) = _findings(db, organization, "JP", emp)
    assert "no Japan worker tax profile is in force" in finding["reason"]
