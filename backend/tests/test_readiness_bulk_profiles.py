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
    assert "paye_main_method" not in reason and "paye_secondary_rates" not in reason   # IRD code standard (2026-12-12)
    assert "cs_variation_codes" in reason


# ── 2026-12-07: bulk edit corrects an existing profile with a new version ────

def test_bulk_edit_with_changed_facts_adds_a_new_profile_version(db, organization):
    from app.modules.payroll.service import resolve_employee_statutory_profile

    emp = _employee(db, organization, "IT", {"codice_fiscale": "RSSMRA85M01H501Q", **IT_FACTS,
                                             "it_tax_domicile_region": "12", "it_tax_domicile_comune": "H501"}, "IT-V1")
    from app.modules.payroll import declared_profiles
    declared_profiles.apply_declared_profiles(db, emp, None)
    first = db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == emp.id).one()
    first.it_cigs_applies = True                                         # a panel-only field that must carry over
    db.commit()

    out = service.bulk_update_employees(
        db, BulkEmployeeRequest(employees=[BulkEmployeeItem(id=emp.id, name=emp.name, complianceFields={
            "it_tax_domicile_region": "03", "it_tax_domicile_comune": "F205"})]), organization.id, actor_id=1)

    assert not out["failed"], out["failed"]
    versions = (db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == emp.id)
                .order_by(EmployeeStatutoryProfile.effective_from).all())
    assert len(versions) == 2
    old, new = versions
    month_start = date.today().replace(day=1)
    assert new.effective_from == max(month_start, old.effective_from + __import__("datetime").timedelta(days=1))
    assert old.effective_to is not None and old.effective_to < new.effective_from
    assert (new.it_tax_domicile_region, new.it_tax_domicile_comune) == ("03", "F205")
    assert new.it_worker_class == "OPERAIO" and new.it_cigs_applies is True          # carried over
    assert (old.it_tax_domicile_region, old.it_tax_domicile_comune) == ("12", "H501")  # history kept
    on = new.effective_from
    assert resolve_employee_statutory_profile(db, emp.id, organization.id, as_of=on).id == new.id


def test_bulk_edit_with_the_same_facts_changes_nothing(db, organization):
    emp = _employee(db, organization, "IT", {"codice_fiscale": "RSSMRA85M01H501Q", **IT_FACTS}, "IT-V2")
    from app.modules.payroll import declared_profiles
    declared_profiles.apply_declared_profiles(db, emp, None)

    service.bulk_update_employees(
        db, BulkEmployeeRequest(employees=[BulkEmployeeItem(id=emp.id, name=emp.name, complianceFields=IT_FACTS)]),
        organization.id, actor_id=1)

    assert _profiles(db, emp) == 1


# ── 2026-12-07: the surtax tax-domicile card (the run said REG_12, readiness said nothing) ────

def _surtax_tasks(db, org, emp, slabs, monkeypatch):
    import app.modules.payroll.readiness as r
    real = r._engine_state

    def state(ctx):
        st = dict(real(ctx))
        st["slabs"] = slabs
        return st
    monkeypatch.setattr(r, "_engine_state", state)
    return [t for t in _tasks(db, org, "IT", emp) if t["key"] == "it.employee.tax_domicile"]


def _surtax_slab(rule, table):
    from types import SimpleNamespace
    return SimpleNamespace(rule_type=rule, tax_table_number=table, min_amount=D("0"))


def test_a_domicile_without_surtax_content_is_a_readiness_card(db, organization, monkeypatch):
    from app.modules.payroll import declared_profiles
    emp = _employee(db, organization, "IT", {"codice_fiscale": "RSSMRA85M01H501Q", **IT_FACTS,
                                             "it_tax_domicile_region": "12", "it_tax_domicile_comune": "H501"}, "IT-D1")
    declared_profiles.apply_declared_profiles(db, emp, None)
    slabs = [_surtax_slab("IT_ADDREG", "REG_03"), _surtax_slab("IT_ADDCOM", "COM_F205")]

    tasks = _surtax_tasks(db, organization, emp, slabs, monkeypatch)

    assert len(tasks) == 1

    assert "no surtax content configured for tax domicile REG_12" in str(tasks[0])
    assert "it_tax_domicile_region" in tasks[0]["fields"]
    assert any(a["kind"] == "fill_sheet" for a in tasks[0]["actions"])


def test_a_domicile_with_surtax_content_has_no_card(db, organization, monkeypatch):
    from app.modules.payroll import declared_profiles
    emp = _employee(db, organization, "IT", {"codice_fiscale": "RSSMRA85M01H501Q", **IT_FACTS}, "IT-D2")
    declared_profiles.apply_declared_profiles(db, emp, None)
    slabs = [_surtax_slab("IT_ADDREG", "REG_03"), _surtax_slab("IT_ADDCOM", "COM_F205")]

    assert _surtax_tasks(db, organization, emp, slabs, monkeypatch) == []


def test_the_card_uses_the_engines_words():
    """Parity: the readiness text is the engine's block text for the same domicile."""
    import inspect
    from app.modules.payroll.engine.countries import italy
    from app.modules.payroll import readiness
    engine_src = inspect.getsource(italy._local_liability).replace('"\n', "").replace(' "', "")
    card_src = inspect.getsource(readiness._it_tax_domicile).replace('"\n', "").replace(' "', "")
    for words in ("no surtax content configured for tax domicile", "national rate is never substituted (IT-012/IT-013)"):
        assert words in " ".join(engine_src.split()) and words in " ".join(card_src.split())


# ── 2026-12-07: the generic identifiers card names the fields behind format / choice / check-digit errors ────

@pytest.mark.parametrize("facts, expected", [
    ({"ppsn": "12AB"}, {"ppsn"}),                                            # custom format text
    ({"ppsn": "1234567T", "prsi_class": "B"}, {"prsi_class"}),               # "must be one of"
    ({"ppsn": "1234567T", "iban": "IE00AIBK93115212345678"}, {"iban"}),      # mod-97 check digits
])
def test_the_irish_identifiers_card_names_the_field_to_fix(db, organization, facts, expected):
    emp = _employee(db, organization, "IE", facts, "IE-F1")

    task = next(t for t in _tasks(db, organization, "IE", emp) if t["key"] == "ie.employee.compliance_fields")

    assert expected <= set(task["fields"]), task
    assert any(a["kind"] == "bulk_edit" and a["fields"] for a in task["actions"])


def test_a_message_naming_no_rule_still_names_no_field():
    f = {"key": "ie.employee.compliance_fields", "country": "IE", "level": "employee", "reason": "something else entirely",
         "fix": {"kind": "employee_form"}}
    assert readiness_tasks.fields_for_finding(f) == []


# ── 2026-12-07: importing Italian employees with their facts (each row runs in a SAVEPOINT) ────

def test_import_with_italian_facts_creates_employee_and_profile(db, organization, monkeypatch):
    original = db.execute

    def no_lock(statement, *args, **kwargs):
        if "pg_advisory_xact_lock" in str(statement):
            return None
        return original(statement, *args, **kwargs)
    monkeypatch.setattr(db, "execute", no_lock)

    rows = [{"name": f"Imp {i}", "email": f"imp{i}@example.com", "countryCode": "IT", "ctc": 36000,
             "dateOfJoining": "2025-01-06", "complianceFields": {"codice_fiscale": cf, **IT_FACTS}}
            for i, cf in ((1, "RSSMRA85M01H501Q"), (2, "VRDLGU80A01F205T"))]
    out = service.bulk_create_employees(db, BulkEmployeeRequest(employees=rows), organization.id, actor_id=1)

    assert out["failed"] == [], out["failed"]
    assert len(out["employees"]) == 2
    for emp in out["employees"]:
        assert _profiles(db, emp) == 1
