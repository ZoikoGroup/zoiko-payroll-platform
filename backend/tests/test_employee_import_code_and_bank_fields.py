"""
tests/test_employee_import_code_and_bank_fields.py
--------------------------------------------------
Employee bulk import / Add employee:

  * Employee ID: the company's own ID is kept as typed; a blank one is
    generated. IDs are compared case-insensitively; generated codes skip
    every code already in use (in the org or as an own ID in the same file).
  * Account holder name and bank branch: stored, returned by the API and
    classified as bank fields (hidden without bank access).
"""

import pytest
from fastapi import HTTPException

from app.core.authz.fields import FIELD_BANK, field_class_of
from app.modules.payroll import service
from app.modules.payroll.models import PayrollEmployee
from app.modules.payroll.schemas import BulkEmployeeRequest, EmployeeCreate, EmployeeResponse


@pytest.fixture()
def no_advisory_lock(db, monkeypatch):
    """generate_employee_code takes a PostgreSQL advisory lock; SQLite skips it."""
    original = db.execute

    def execute(statement, *args, **kwargs):
        if "pg_advisory" in str(statement):
            return None
        return original(statement, *args, **kwargs)

    monkeypatch.setattr(db, "execute", execute)
    return db


def _row(name, email, **kw):
    return {"name": name, "email": email, "countryCode": "IN", **kw}


def _add(db, organization, code, email):
    db.add(PayrollEmployee(organization_id=organization.id, employee_code=code, name=code,
                           email=email, country_code="IN"))
    db.commit()


# ── Employee ID in the bulk import ──────────────────────────────────────────

def test_own_employee_id_is_kept_and_blank_is_generated(db, organization, no_advisory_lock):
    result = service.bulk_create_employees(db, BulkEmployeeRequest(employees=[
        _row("Own Code", "own@example.com", employeeCode=" EMP-001 "),
        _row("No Code", "none@example.com"),
        _row("Blank Code", "blank@example.com", employeeCode=""),
    ]), organization.id)
    assert result["failed"] == []
    codes = [e.employee_code for e in result["employees"]]
    assert codes[0] == "EMP-001"                                  # trimmed, as typed
    assert codes[1] == "TESTORGE00001" and codes[2] == "TESTORGE00002"


def test_numeric_employee_id_cell_is_read_as_text(db, organization, no_advisory_lock):
    result = service.bulk_create_employees(db, BulkEmployeeRequest(employees=[
        _row("Numeric", "num@example.com", employeeCode=1001)]), organization.id)
    assert result["employees"][0].employee_code == "1001"


def test_generated_codes_skip_own_ids_in_the_same_file_and_existing_codes(db, organization, no_advisory_lock):
    _add(db, organization, "TESTORGE00002", "existing@example.com")   # count says next is 00002
    result = service.bulk_create_employees(db, BulkEmployeeRequest(employees=[
        _row("Generated A", "a@example.com"),
        _row("Own Looks Generated", "b@example.com", employeeCode="testorge00003"),
        _row("Generated C", "c@example.com"),
    ]), organization.id)
    assert result["failed"] == []
    codes = [e.employee_code for e in result["employees"]]
    # 00002 exists, 00003 is row 2's own ID (any case) -> generated rows get 00004 and 00005
    assert codes == ["TESTORGE00004", "testorge00003", "TESTORGE00005"]


def test_own_id_already_in_the_org_fails_only_that_row(db, organization, no_advisory_lock):
    _add(db, organization, "Z001", "z@example.com")
    result = service.bulk_create_employees(db, BulkEmployeeRequest(employees=[
        _row("Clash", "clash@example.com", employeeCode="z001"),
        _row("Fine", "fine@example.com", employeeCode="Z002"),
    ]), organization.id)
    assert result["created"] == 1 and result["employees"][0].employee_code == "Z002"
    (failure,) = result["failed"]
    assert failure["row"]["name"] == "Clash" and "already exists" in failure["reason"]


def test_same_own_id_twice_in_a_file_fails_the_second_row(db, organization, no_advisory_lock):
    result = service.bulk_create_employees(db, BulkEmployeeRequest(employees=[
        _row("First", "first@example.com", employeeCode="E7"),
        _row("Second", "second@example.com", employeeCode="e7"),
    ]), organization.id)
    assert result["created"] == 1
    assert "another row in this file" in result["failed"][0]["reason"]


@pytest.mark.parametrize("bad", ["X" * 21, "EMP 001", "#12", "-12"])
def test_invalid_own_id_fails_the_row(db, organization, no_advisory_lock, bad):
    result = service.bulk_create_employees(db, BulkEmployeeRequest(employees=[
        _row("Bad", "bad@example.com", employeeCode=bad)]), organization.id)
    assert result["created"] == 0 and "Employee ID" in result["failed"][0]["reason"]


# ── Employee ID in Add employee ─────────────────────────────────────────────

def _create(db, organization, **kw):
    data = {"name": "Asha Rao", "email": "asha@example.com", "country_code": "IN"}
    data.update(kw)
    return service.create_employee(db, EmployeeCreate(**data), organization.id)


def test_add_employee_keeps_own_id_and_refuses_a_case_insensitive_duplicate(db, organization, no_advisory_lock):
    assert _create(db, organization, employee_code=" Z-10 ").employee_code == "Z-10"
    with pytest.raises(HTTPException) as exc:
        _create(db, organization, employee_code="z-10", email="other@example.com")
    assert exc.value.status_code == 409


def test_add_employee_refuses_an_invalid_id(db, organization, no_advisory_lock):
    with pytest.raises(HTTPException) as exc:
        _create(db, organization, employee_code="has space")
    assert exc.value.status_code == 400


def test_generated_code_skips_a_code_already_taken(db, organization, no_advisory_lock):
    _add(db, organization, "TESTORGE00001", "one@example.com")
    _add(db, organization, "testorge00002", "two@example.com")   # someone's own ID, other case
    # The count starts at 00002 (PostgreSQL LIKE is case-sensitive) or 00003 (SQLite):
    # either way 00002 is taken in another case, so the first free code is 00003.
    assert _create(db, organization).employee_code == "TESTORGE00003"


# ── Account holder name + bank branch ──────────────────────────────────────

def test_bulk_import_stores_holder_name_and_branch(db, organization, no_advisory_lock):
    result = service.bulk_create_employees(db, BulkEmployeeRequest(employees=[
        _row("Asha Rao", "asha@example.com", accountHolderName="ASHA RAO", bankBranch="HDFC Bank, MG Road"),
    ]), organization.id)
    emp = result["employees"][0]
    assert emp.bank_account_holder_name == "ASHA RAO" and emp.bank_branch == "HDFC Bank, MG Road"
    out = EmployeeResponse.model_validate(emp, from_attributes=True).model_dump(by_alias=True)
    assert out["accountHolderName"] == "ASHA RAO" and out["bankBranch"] == "HDFC Bank, MG Road"


def test_add_and_bulk_update_carry_holder_name_and_branch(db, organization, no_advisory_lock):
    emp = _create(db, organization, accountHolderName="Asha R", bankBranch="Indiranagar")
    assert emp.bank_account_holder_name == "Asha R" and emp.bank_branch == "Indiranagar"
    result = service.bulk_update_employees(db, BulkEmployeeRequest(employees=[
        {"id": emp.id, "bankBranch": "Koramangala"}]), organization.id)
    assert result["failed"] == [] and result["employees"][0].bank_branch == "Koramangala"


def test_holder_name_and_branch_are_bank_fields():
    for key in ("bank_account_holder_name", "bank_branch", "accountHolderName", "bankBranch"):
        assert field_class_of(key) == FIELD_BANK, key
