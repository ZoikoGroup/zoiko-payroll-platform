"""Audited remap for ZA employees saved with an invented Basic/HRA split (their remainder is OTHER_EARNINGS, REVIEW for PAYE). Lazy app.* imports."""
from decimal import Decimal as D

from tests.test_south_africa_registration_to_payroll_http import _register, http  # noqa: F401


def test_dry_run_lists_apply_fixes_audits_and_is_idempotent(http, db):
    from app.modules.payroll.models import PayrollEmployee

    headers, user = _register(http, db, "South Africa", "norm@muster-pty.example")
    r = http.post("/api/payroll/employees", headers=headers, json={
        "employee_code": "ZA-N1", "name": "Lerato Mokoena", "email": "lerato@muster-pty.example", "countryCode": "ZA",
        "dateOfJoining": "2025-01-06", "dateOfBirth": "1990-03-03", "ctc": "600000", "basic": "300000", "hra": "120000",
        "complianceFields": {"national_id": "8001015009087", "tax_number": "1234567890"}})
    assert r.status_code == 200, r.text
    emp_id = r.json()["id"]
    emp = db.query(PayrollEmployee).filter(PayrollEmployee.id == emp_id).one()
    emp.basic, emp.hra = 300000, 120000          # the legacy invented split, regardless of what create now does
    db.commit()

    dry = http.post("/api/payroll/south-africa/employees/normalise-basic", headers=headers, json={})
    assert dry.status_code == 200, dry.text
    body = dry.json()
    assert body["applied"] is False and body["count"] == 1
    assert D(body["employees"][0]["monthly_other_earnings_removed"]) == D("25000.00")
    db.expire_all()
    assert D(str(db.query(PayrollEmployee).get(emp_id).basic)) == D("300000")        # dry run changed nothing

    done = http.post("/api/payroll/south-africa/employees/normalise-basic", headers=headers, json={"apply": True})
    assert done.status_code == 200 and done.json()["applied"] is True
    db.expire_all()
    e = db.query(PayrollEmployee).get(emp_id)
    assert D(str(e.basic)) == D("600000") and not e.hra and D(str(e.ctc)) == D("600000")

    from app.modules.payroll.models import TaxConfigurationAudit as TaxAuditLog
    assert db.query(TaxAuditLog).filter(TaxAuditLog.action == "za_basic_normalised", TaxAuditLog.entity_id == emp_id).count() == 1
    again = http.post("/api/payroll/south-africa/employees/normalise-basic", headers=headers, json={"apply": True})
    assert again.json()["count"] == 0
