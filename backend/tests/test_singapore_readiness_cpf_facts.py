"""2026-12-09: Singapore readiness listed only the employment class while the run blocked every employee without a
date of birth / CPF residency / work pass (production: 1 task shown, 10 employees blocked)."""
from datetime import date
from decimal import Decimal

from app.modules.payroll import readiness
from app.modules.payroll.models import PayrollEmployee

PERIOD = (date(2026, 12, 1), date(2026, 12, 31))


def _emp(db, org, code, **kw):
    e = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Worker {code}", country_code="SG",
                        ctc=Decimal("72000"), status="Active", date_of_joining=date(2025, 1, 1), **kw)
    db.add(e)
    db.commit()
    db.refresh(e)
    return e


def _cpf_findings(db, org, emp):
    out = readiness.payroll_readiness(db, org.id, "SG", PERIOD, employee_ids=[emp.id], pay_date=PERIOD[1])
    return [f for f in out["employees"] if f["key"] == "sg.employee.cpf_facts"]


def test_missing_date_of_birth_and_residency_are_listed_before_the_run(db, organization):
    emp = _emp(db, organization, "SG-1", compliance_fields={"employment_class": "STANDARD"})
    [finding] = _cpf_findings(db, organization, emp)
    assert finding["severity"] == "warning"           # skip-and-continue (2026-12-13): listed, payroll uses defaults
    assert "date of birth is required for the CPF age band" in finding["reason"]
    assert "citizenship/SPR/foreign status is required" in finding["reason"]


def test_a_complete_citizen_has_no_cpf_finding(db, organization):
    emp = _emp(db, organization, "SG-2", date_of_birth=date(1990, 5, 1), sgp_cpf_residency_status="SC",
               sgp_work_pass_type="NONE",
               compliance_fields={"employment_class": "STANDARD", "nric_fin": "S1234567D"})  # privacy-scan: allow
    assert _cpf_findings(db, organization, emp) == []


def test_a_citizen_without_nric_is_listed(db, organization):
    emp = _emp(db, organization, "SG-3", date_of_birth=date(1990, 5, 1), sgp_cpf_residency_status="SC",
               sgp_work_pass_type="NONE", compliance_fields={"employment_class": "STANDARD"})
    [finding] = _cpf_findings(db, organization, emp)
    assert "NRIC is required" in finding["reason"]
