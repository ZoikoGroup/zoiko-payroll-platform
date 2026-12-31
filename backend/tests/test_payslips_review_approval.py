"""
tests/test_payslips_review_approval.py
--------------------------------------
Payslips module, phase 3: review & approval on the payroll-run workflow.

  * every forward step writes a PayrollRunStatusEvent in the same commit;
  * Review -> Draft ("return") needs a reason of >= 10 characters, works only
    from Review, and is recorded with its reason;
  * the status history is ordered and organisation-scoped;
  * a payslip's comparison with the employee's previous payslip matches lines
    by stable code and uses stored figures only;
  * migration f6a9c4a63f0d is additive and idempotent both ways.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.core.exceptions import BadRequestException
from app.modules.organizations.models import Organization
from app.modules.payroll import service
from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayrollRunStatusEvent, PayslipItem

D = Decimal


def _org(db, code):
    org = Organization(organization_name=f"Org {code}", organization_code=code, country="IN")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _run(db, org, code, status, pay_date):
    run = PayrollRun(organization_id=org.id, run_code=code, period_label=pay_date.strftime("%B %Y"),
                     pay_date=pay_date, period_start=pay_date.replace(day=1), period_end=pay_date, status=status)
    db.add(run)
    db.flush()
    return run


def _slip(db, org, run, emp, *, basic="50000", hra="20000", special="10000", tds="5000", pf="1800", status="Pending"):
    gross = D(basic) + D(hra) + D(special)
    ded = D(tds) + D(pf)
    item = PayslipItem(organization_id=org.id, payroll_run_id=run.id, employee_id=emp.id, employee_name=emp.name,
                       country_code="IN", basic_salary=D(basic), hra=D(hra), special_allowance=D(special),
                       gross_pay=gross, tds=D(tds), pf=D(pf), total_deductions=ded, net_pay=gross - ded, status=status)
    db.add(item)
    db.flush()
    return item


def _employee(db, org, code="E1"):
    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code="IN",
                          ctc=D("960000"))
    db.add(emp)
    db.flush()
    return emp


@pytest.fixture()
def world(db):
    org = _org(db, "PSR1")
    emp = _employee(db, org)
    run = _run(db, org, "R-1", "Draft", date(2026, 6, 30))
    _slip(db, org, run, emp)
    db.commit()
    return org, emp, run


def _events(db, run):
    return (db.query(PayrollRunStatusEvent).filter(PayrollRunStatusEvent.payroll_run_id == run.id)
            .order_by(PayrollRunStatusEvent.id).all())


# ── events and return ────────────────────────────────────────────────────────

def test_every_advance_is_recorded(db, world):
    org, _emp, run = world
    service.advance_payroll_run_status(db, run.id, None, org.id)        # Draft -> Review
    service.advance_payroll_run_status(db, run.id, None, org.id)        # Review -> Approved
    events = _events(db, run)
    assert [(e.from_status, e.to_status, e.action) for e in events] == [
        ("Draft", "Review", "advance"), ("Review", "Approved", "advance")]


def test_a_second_submit_with_the_old_status_does_not_move_the_run_again(db, world):
    """Double click / second tab: the second request still says "Draft" and is refused (409 RUN_STATUS_CHANGED);
    the run moved one step only. Without expectedStatus the run still moves one step (other callers unchanged)."""
    org, _emp, run = world
    out = service.advance_payroll_run_status(db, run.id, None, org.id, expected_status="Draft")
    assert str(getattr(out.status, "value", out.status)) == "Review"
    with pytest.raises(HTTPException) as exc:
        service.advance_payroll_run_status(db, run.id, None, org.id, expected_status="Draft")
    assert exc.value.status_code == 409
    assert getattr(exc.value, "error_code", None) == "RUN_STATUS_CHANGED"
    assert "already Review" in exc.value.detail
    db.refresh(run)
    assert str(getattr(run.status, "value", run.status)) == "Review"
    assert [(e.from_status, e.to_status) for e in _events(db, run)] == [("Draft", "Review")]
    service.advance_payroll_run_status(db, run.id, None, org.id, expected_status="review")     # case-insensitive
    service.advance_payroll_run_status(db, run.id, None, org.id)                               # no expectedStatus: as before
    db.refresh(run)
    assert str(getattr(run.status, "value", run.status)) == "Authorized"


def test_return_needs_a_reason_and_is_recorded(db, world):
    org, _emp, run = world
    service.advance_payroll_run_status(db, run.id, None, org.id)        # -> Review
    with pytest.raises(BadRequestException):
        service.return_payroll_run_to_draft(db, run.id, None, org.id, "too short")
    out = service.return_payroll_run_to_draft(db, run.id, None, org.id, "  HRA for two employees is wrong  ")
    assert str(getattr(out.status, "value", out.status)) == "Draft"
    last = _events(db, run)[-1]
    assert (last.from_status, last.to_status, last.action) == ("Review", "Draft", "return")
    assert last.reason == "HRA for two employees is wrong"


@pytest.mark.parametrize("advances", [0, 2, 3])                          # Draft, Approved, Authorized
def test_return_only_from_review(db, world, advances):
    org, _emp, run = world
    for _ in range(advances):
        service.advance_payroll_run_status(db, run.id, None, org.id)
    with pytest.raises(HTTPException) as exc:
        service.return_payroll_run_to_draft(db, run.id, None, org.id, "A long enough reason")
    assert exc.value.status_code == 409


def test_history_is_ordered_and_org_scoped(db, world):
    org, _emp, run = world
    other = _org(db, "PSR2")
    service.advance_payroll_run_status(db, run.id, None, org.id)
    service.return_payroll_run_to_draft(db, run.id, None, org.id, "Attendance was missing")
    service.advance_payroll_run_status(db, run.id, None, org.id)
    history = service.payroll_run_status_history(db, run.id, org.id)
    assert [(h["fromStatus"], h["toStatus"], h["action"]) for h in history] == [
        ("Draft", "Review", "advance"), ("Review", "Draft", "return"), ("Draft", "Review", "advance")]
    assert history[1]["reason"] == "Attendance was missing"
    with pytest.raises(Exception):
        service.payroll_run_status_history(db, run.id, other.id)


# ── comparison ───────────────────────────────────────────────────────────────

def test_comparison_with_previous_payslip(db, world):
    org, emp, run = world
    prev_run = _run(db, org, "R-0", "Paid", date(2026, 5, 31))
    _slip(db, org, prev_run, emp, special="8000", tds="4500", status="Paid")
    failed_run = _run(db, org, "R-F", "Draft", date(2026, 6, 15))
    _slip(db, org, failed_run, emp, special="99999", status="Failed")     # never the "previous"
    db.commit()
    current = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id).one()
    out = service.payslip_comparison(db, current.id, org.id)
    assert out["previous"]["payDate"] == date(2026, 5, 31)
    assert out["difference"] == {"gross": 2000.0, "totalDeductions": 500.0, "netPay": 1500.0}
    lines = {(l["kind"], l["code"]): l for l in out["lines"]}
    assert lines[("earning", "special")]["difference"] == 2000.0
    assert lines[("earning", "basic")]["difference"] == 0.0
    assert lines[("deduction", "tds")]["previous"] == 4500.0 and lines[("deduction", "tds")]["current"] == 5000.0


def test_comparison_without_previous_and_other_org(db, world):
    org, _emp, run = world
    other = _org(db, "PSR3")
    current = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id).one()
    out = service.payslip_comparison(db, current.id, org.id)
    assert out["previous"] is None and out["lines"] == []
    with pytest.raises(Exception):
        service.payslip_comparison(db, current.id, other.id)


# ── migration ────────────────────────────────────────────────────────────────

def test_migration_creates_and_drops_the_table_idempotently():
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "f6a9c4a63f0d_payroll_run_status_events.py"
    spec = importlib.util.spec_from_file_location("run_status_events_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "9ffb5ff78e85"

    engine = sa.create_engine("sqlite://")
    with engine.connect() as connection:
        connection.begin()
        for table in ("organizations", "payroll_runs", "users"):
            connection.execute(sa.text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
        module.op = Operations(MigrationContext.configure(connection))
        module.upgrade()
        module.upgrade()
        cols = {c["name"] for c in sa.inspect(connection).get_columns("payroll_run_status_events")}
        assert {"organization_id", "payroll_run_id", "from_status", "to_status", "action", "reason", "actor_id",
                "created_at"} <= cols
        module.downgrade()
        module.downgrade()
        assert "payroll_run_status_events" not in sa.inspect(connection).get_table_names()
