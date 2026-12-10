"""Germany, 2026-12-10: 'Steuerklasse (DE)' entered on the general employee form / import / bulk edit / API was stored only as the
compliance field `steuerklasse`, so no EmployeeStatutoryProfile existed and the employee stayed 'Missing payroll data' and blocked
('No effective EmployeeStatutoryProfile'). The class on file now creates the first profile (de_tax_class) through every path.
Synthetic data only."""
from datetime import date
from decimal import Decimal as D

import pytest

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))
FACTS = {"steuer_id": "12345678901", "rv_nummer": "12345678A123", "steuerklasse": "iii",
         "krankenkasse": "Test Kasse", "iban": "DE00000000000000000001"}
KEY = "de.employee.statutory_profile"


@pytest.fixture(autouse=True)
def _activity_log_goes_to_the_test_database(monkeypatch, db):
    import app.database as database
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False))
    # employee-code generation takes a PostgreSQL advisory lock; a no-op on the SQLite test database
    db.connection().connection.dbapi_connection.create_function("pg_advisory_xact_lock", 1, lambda key: 1)


def _profiles(db, emp):
    from app.modules.payroll.models import EmployeeStatutoryProfile as P

    return db.query(P).filter(P.employee_id == emp.id).order_by(P.effective_from, P.id).all()


def _blocked_on_profile(db, org, emp):
    from app.modules.payroll.readiness import payroll_readiness

    out = payroll_readiness(db, org.id, "DE", PERIOD, employee_ids=[emp.id])
    return any(f["key"] == KEY and f["employeeId"] == emp.id for f in out["employees"])


def _legacy_employee(db, org, facts, code="DE-L1", joining=date(2025, 1, 6)):
    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code="DE", status="Active",
                          ctc=D("48000"), date_of_joining=joining, date_of_birth=date(1990, 3, 3), compliance_fields=dict(facts))
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def test_before_the_fix_shape_class_on_file_but_no_profile_blocks(db, organization):
    emp = _legacy_employee(db, organization, FACTS)
    assert _profiles(db, emp) == [] and _blocked_on_profile(db, organization, emp)


def test_add_employee_creates_the_profile_and_clears_the_block(db, organization):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import EmployeeCreate

    emp = service.create_employee(db, EmployeeCreate.model_validate(
        {"employee_code": "DE-A1", "name": "Anna Test", "countryCode": "DE", "dateOfJoining": "2025-01-06", "dateOfBirth": "1990-03-03",
         "ctc": "48000", "complianceFields": FACTS}), organization.id)

    [p] = _profiles(db, emp)
    assert (p.country_code, p.de_tax_class, p.effective_from) == ("DE", "III", date(2025, 1, 6))
    assert not _blocked_on_profile(db, organization, emp)


def test_direct_api_update_creates_the_profile_for_an_employee_with_the_class_on_file(db, organization):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import EmployeeUpdate

    emp = _legacy_employee(db, organization, FACTS, "DE-U1")
    service.update_employee(db, emp.id, EmployeeUpdate.model_validate({"complianceFields": {**FACTS, "krankenkasse": "Other"}}),
                            organization.id, actor_id=1)

    [p] = _profiles(db, emp)
    assert p.de_tax_class == "III"
    assert not _blocked_on_profile(db, organization, emp)


def test_bulk_edit_creates_the_profile(db, organization):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import BulkEmployeeItem, BulkEmployeeRequest

    emp = _legacy_employee(db, organization, {k: v for k, v in FACTS.items() if k != "steuerklasse"}, "DE-B1")
    out = service.bulk_update_employees(
        db, BulkEmployeeRequest(employees=[BulkEmployeeItem(id=emp.id, name=emp.name, complianceFields={"steuerklasse": "V"})]),
        organization.id, actor_id=1)

    assert out["updated"] == 1 and not out["failed"]
    assert [p.de_tax_class for p in _profiles(db, emp)] == ["V"]
    assert not _blocked_on_profile(db, organization, emp)


def test_bulk_import_creates_the_profile(db, organization):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import BulkEmployeeItem, BulkEmployeeRequest

    out = service.bulk_create_employees(
        db, BulkEmployeeRequest(countryCode="DE", employees=[BulkEmployeeItem(
            name="Bert Test", email="bert.test@example.com", dateOfJoining="2025-02-03", dateOfBirth="1988-05-05", ctc="52000",
            complianceFields={**FACTS, "steuer_id": "98765432109", "iban": "DE00000000000000000002", "steuerklasse": "I"})]),
        organization.id, actor_id=1)

    assert not out["failed"], out["failed"]
    from app.modules.payroll.models import PayrollEmployee

    emp = db.query(PayrollEmployee).filter(PayrollEmployee.organization_id == organization.id, PayrollEmployee.country_code == "DE").one()
    assert [p.de_tax_class for p in _profiles(db, emp)] == ["I"]
    assert not _blocked_on_profile(db, organization, emp)


def test_an_existing_profile_is_never_rewritten_from_the_form(db, organization):
    """The profile is effective-dated ELStAM history; a stale form value must not replace it."""
    from app.modules.payroll import declared_profiles

    emp = _legacy_employee(db, organization, {**FACTS, "steuerklasse": "I"}, "DE-K1")
    assert declared_profiles.apply_declared_profiles(db, emp, None) == ["DE statutory profile"]
    emp.compliance_fields = {**FACTS, "steuerklasse": "VI"}
    assert declared_profiles.apply_declared_profiles(db, emp, None) == []
    assert [p.de_tax_class for p in _profiles(db, emp)] == ["I"]


def test_no_class_on_file_creates_nothing_and_nothing_is_defaulted(db, organization):
    from app.modules.payroll import declared_profiles

    emp = _legacy_employee(db, organization, {k: v for k, v in FACTS.items() if k != "steuerklasse"}, "DE-N1")
    assert declared_profiles.apply_declared_profiles(db, emp, None) == []
    assert _profiles(db, emp) == [] and _blocked_on_profile(db, organization, emp)
