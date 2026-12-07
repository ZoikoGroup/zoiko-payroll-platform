"""Leave writes may only name employees of the caller's own organization.

Before this guard, POST /leave-requests and POST /leaves/bulk stored rows
for any employee id, including one belonging to another tenant.
"""
from datetime import date
from decimal import Decimal

import pytest

MON = date(2026, 9, 7)
FRI = date(2026, 9, 11)


@pytest.fixture()
def stub_codes(monkeypatch):
    """Business-code generation takes a Postgres advisory lock SQLite lacks."""
    import app.core.code_generation as code_generation

    counter = {"n": 0}

    def _fake_code(db, organization_id, prefix, table, code_column, date_format=None, seq_width=3):
        counter["n"] += 1
        return f"TEST{prefix}{counter['n']:05d}"

    monkeypatch.setattr(code_generation, "generate_business_code", _fake_code)


@pytest.fixture()
def other_org(db):
    from app.modules.organizations.models import Organization

    org = Organization(organization_name="Other Org", organization_code="OTHERORG")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _employee(db, org, code):
    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code="IN",
                          ctc=Decimal("520000"), compliance_fields={})
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _request(db, org_id, employee_id):
    from app.modules.payroll.schemas import PayrollLeaveRequestCreate
    from app.modules.payroll.service import create_payroll_leave_request

    return create_payroll_leave_request(
        db, PayrollLeaveRequestCreate(employeeId=employee_id, leaveType="unpaid", startDate=MON, endDate=FRI), org_id)


def _bulk(db, org_id, employee_ids):
    from app.modules.payroll.schemas import BulkLeaveRequest, LeaveAllocationCreate
    from app.modules.payroll.service import bulk_save_leaves

    return bulk_save_leaves(db, BulkLeaveRequest(records=[
        LeaveAllocationCreate(employeeId=i, leaveBalances={"paid": {"total": 20, "used": 0}}) for i in employee_ids
    ]), org_id)


def test_leave_request_for_own_employee_is_saved(db, organization, stub_codes):
    emp = _employee(db, organization, "OWN1")
    saved = _request(db, organization.id, emp.id)
    assert saved["employeeId"] == emp.id


def test_leave_request_for_another_orgs_employee_is_refused(db, organization, other_org, stub_codes):
    from app.core.exceptions import NotFoundException
    from app.modules.payroll.models import PayrollLeaveRequest

    foreign = _employee(db, other_org, "FOREIGN1")
    with pytest.raises(NotFoundException):
        _request(db, organization.id, foreign.id)
    assert db.query(PayrollLeaveRequest).count() == 0


def test_leave_request_for_unknown_employee_is_refused(db, organization, stub_codes):
    from app.core.exceptions import NotFoundException

    with pytest.raises(NotFoundException):
        _request(db, organization.id, 999999)


def test_bulk_allocation_with_a_foreign_employee_saves_nothing(db, organization, other_org):
    from app.core.exceptions import NotFoundException
    from app.modules.payroll.models import PayrollLeaveAllocation

    own = _employee(db, organization, "OWN1")
    foreign = _employee(db, other_org, "FOREIGN1")
    with pytest.raises(NotFoundException):
        _bulk(db, organization.id, [own.id, foreign.id])
    assert db.query(PayrollLeaveAllocation).count() == 0


def test_bulk_allocation_for_own_employees_is_saved(db, organization):
    own = _employee(db, organization, "OWN1")
    saved = _bulk(db, organization.id, [own.id])
    assert [r["employeeId"] for r in saved] == [own.id]
