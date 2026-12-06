"""2026-12-06 bugs from the zoiko italy / zoiko new zealand run screens:

1. Bulk edit and the fill-in sheet save through bulk_update_employees, which never created the statutory profile from the declared
   facts (create / update / import do), so after a bulk fill payroll still said "no Italian statutory profile".
2. A readiness card whose reason (the engine's own words) names no field opened Bulk edit with no field and offered no fill-in sheet.
3. NZ readiness still listed the main PAYE method table as missing although the engine now uses the documented annualisation.
Synthetic data only."""
from datetime import date
from decimal import Decimal as D

import pytest

from app.modules.payroll import readiness_tasks, service
from app.modules.payroll.models import EmployeeStatutoryProfile, PayrollEmployee
from app.modules.payroll.readiness import payroll_readiness
from app.modules.payroll.schemas import BulkEmployeeItem, BulkEmployeeRequest

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))
IT_FACTS = {"it_worker_class": "OPERAIO", "it_contract_type": "INDETERMINATO", "it_tfr_destination": "AZIENDA",
            "it_tax_domicile_region": "03", "it_tax_domicile_comune": "F205"}


@pytest.fixture(autouse=True)
def _activity_log_goes_to_the_test_database(monkeypatch, db):
    """bulk_update_employees logs through app.database.SessionLocal (backend/.env); keep it on the test database."""
    import app.database as database
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False))


def _employee(db, org, country, facts, code):
    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code=country,
                          status="Active", ctc=D("36000"), date_of_joining=date(2025, 1, 6), date_of_birth=date(1990, 3, 3),
                          compliance_fields=dict(facts))
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _profiles(db, emp):
    return db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == emp.id).count()


def test_bulk_edit_creates_the_italian_profile(db, organization):
    emp = _employee(db, organization, "IT", {"codice_fiscale": "RSSMRA85M01H501Q"}, "IT-B1")
    assert _profiles(db, emp) == 0

    out = service.bulk_update_employees(
        db, BulkEmployeeRequest(employees=[BulkEmployeeItem(id=emp.id, name=emp.name, complianceFields=IT_FACTS)]),
        organization.id, actor_id=1)

    assert out["updated"] == 1 and not out["failed"]
    assert _profiles(db, emp) == 1


def test_bulk_edit_reports_a_refused_profile_but_keeps_the_saved_facts(db, organization):
    emp = _employee(db, organization, "SE", {"swedish_id_number": "19900303-1234"}, "SE-B1")

    out = service.bulk_update_employees(
        db, BulkEmployeeRequest(employees=[BulkEmployeeItem(
            id=emp.id, name=emp.name, complianceFields={"se_tax_status": "A_TAX", "se_income_role": "MAIN_INCOME"})]),
        organization.id, actor_id=1)

    assert any("statutory profile was not created" in f["reason"] and "se_tax_table" in f["reason"] for f in out["failed"])
    db.refresh(emp)
    assert emp.compliance_fields.get("se_tax_status") == "A_TAX"
    assert _profiles(db, emp) == 0


def _tasks(db, org, country, emp):
    return payroll_readiness(db, org.id, country, PERIOD, employee_ids=[emp.id])["tasks"]


def test_the_italian_profile_card_offers_every_profile_field_and_a_fill_in_sheet(db, organization):
    emp = _employee(db, organization, "IT", {"codice_fiscale": "RSSMRA85M01H501Q"}, "IT-B2")

    task = next(t for t in _tasks(db, organization, "IT", emp) if t["key"] == "it.employee.statutory_profile")

    assert {"it_worker_class", "it_contract_type", "it_tfr_destination", "it_tax_domicile_comune"} <= set(task["fields"])
    assert {a["kind"] for a in task["actions"]} >= {"bulk_edit", "fill_sheet"}
    assert set(task["employees"][0]["fields"]) == set(task["fields"])


def test_the_irish_prsi_card_offers_the_prsi_field(db, organization):
    emp = _employee(db, organization, "IE", {"ppsn": "1234567T"}, "IE-B1")

    task = next(t for t in _tasks(db, organization, "IE", emp) if t["key"] == "ie.employee.prsi_class")

    assert task["fields"] == ["prsi_class"]
    assert any(a["kind"] == "fill_sheet" for a in task["actions"])


def test_a_reason_that_names_its_fields_still_uses_them():
    f = {"reason": "cadre is required for FR employees", "level": "employee", "country": "FR",
         "fix": {"kind": "employee_form", "field": "cadre"}}
    assert readiness_tasks.fields_for_finding(f) == ["cadre"]


def test_nz_readiness_no_longer_lists_the_main_paye_method_table():
    from app.modules.payroll.engine.countries.new_zealand_content import NZ_EMPTY_TABLES
    from app.modules.payroll.readiness import _empty_tables_check

    class _Ctx:
        def memo(self, key, fn):
            return fn()

    import app.modules.payroll.readiness as r
    pack = object()
    original_pack, original_rows = r._active_tax_pack, r._pack_rows
    try:
        r._active_tax_pack = lambda ctx: pack
        r._pack_rows = lambda ctx, model, p: []
        reason = _empty_tables_check("NZ", NZ_EMPTY_TABLES, "new-zealand")(_Ctx())
    finally:
        r._active_tax_pack, r._pack_rows = original_pack, original_rows
    assert "paye_main_method" not in reason and "paye_secondary_rates" in reason
