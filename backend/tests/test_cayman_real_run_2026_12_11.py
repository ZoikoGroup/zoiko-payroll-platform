"""Cayman Islands real payroll run, end to end (2026-12-11).

Production showed Cayman runs listed with 0 employees / $0 (one of them Approved): the preview said "Ready" for 5 employees,
then "Approve & Continue" left an empty run behind. These tests drive the same path the button does (create_payroll_run with
payslips) for an org whose home country is Cayman, and pin that an empty run can never be approved, authorized or paid.
Synthetic data only. Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from decimal import Decimal

import pytest

START, END, PAY = date(2026, 11, 1), date(2026, 11, 30), date(2026, 11, 30)
# Monthly gross 5,000 / 7,000 / 3,750 / 4,000 / 3,166.67 (the screenshot's run).
CTCS = [Decimal("60000"), Decimal("84000"), Decimal("45000"), Decimal("48000"), Decimal("38000")]


@pytest.fixture(autouse=True)
def _sqlite_and_no_attendance_gate(db, organization):
    from app.modules.payroll import service

    raw = db.connection().connection.dbapi_connection
    if hasattr(raw, "create_function"):                       # SQLite: the business-code generator's Postgres advisory lock
        raw.create_function("pg_advisory_xact_lock", 1, lambda key: 1)
    orig = service.enforce_attendance_readiness
    service.enforce_attendance_readiness = lambda *a, **k: None
    yield
    service.enforce_attendance_readiness = orig


@pytest.fixture()
def ky_org(db, organization):
    organization.country = "KY"
    db.commit()
    return organization


def _employees(db, org_id):
    from app.modules.payroll.models import PayrollEmployee

    out = []
    for i, ctc in enumerate(CTCS, 1):
        e = PayrollEmployee(organization_id=org_id, employee_code=f"KY{i}", name=f"Synthetic KY {i}", country_code="KY",
                            ctc=ctc, status="Active", compliance_fields={})
        db.add(e)
        out.append(e)
    db.commit()
    return out


def _create(employee_ids, **kw):
    from app.modules.payroll.schemas import PayrollRunCreate

    base = dict(periodStart=START, periodEnd=END, payDate=PAY, periodLabel="Nov 1-30, 2026", employeeIds=employee_ids)
    base.update(kw)
    return PayrollRunCreate(**base)


def test_cayman_run_creates_one_payslip_per_employee_with_pension_and_no_tax(db, ky_org):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayslipItem

    emps = _employees(db, ky_org.id)
    run = service.create_payroll_run(db, None, _create([e.id for e in emps]), ky_org.id)
    items = {i.employee_id: i for i in db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id)}
    assert len(items) == 5
    assert run.employee_count == 5
    first = items[emps[0].id]
    assert not str(first.status).upper().endswith("FAILED"), first.notes
    assert first.gross_pay == Decimal("5000.00")
    assert first.employee_pension == Decimal("250.00") and first.employer_pension == Decimal("250.00")
    assert (first.tds or 0) == 0
    assert first.net_pay == Decimal("4750.00")
    assert run.total_gross == Decimal("22916.67")


def test_a_run_with_no_payslips_cannot_be_approved_authorized_or_paid(db, ky_org):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun

    run = PayrollRun(organization_id=ky_org.id, period_label="Aug 1-31, 2026", period_start=date(2026, 8, 1),
                     period_end=date(2026, 8, 31), pay_date=date(2026, 8, 31), status="Draft")
    db.add(run)
    db.commit()
    with pytest.raises(Exception) as exc:
        for _ in range(4):
            service.advance_payroll_run_status(db, run.id, None, ky_org.id)
    assert "no employees" in str(getattr(exc.value, "detail", exc.value)).lower()
    db.refresh(run)
    assert str(getattr(run.status, "value", run.status)) in ("Draft", "Review")


def test_nobody_payable_refuses_the_run_instead_of_saving_an_empty_one(db, ky_org):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun

    emps = _employees(db, ky_org.id)
    for e in emps:
        e.date_of_joining = date(2026, 12, 1)                     # all join after the November period starts
    db.commit()
    with pytest.raises(Exception) as exc:
        service.create_payroll_run(db, None, _create([e.id for e in emps]), ky_org.id)
    assert "no payroll run was created" in str(getattr(exc.value, "detail", exc.value)).lower()
    assert db.query(PayrollRun).count() == 0


def test_generation_failure_removes_the_new_empty_run(db, ky_org, monkeypatch):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun

    emps = _employees(db, ky_org.id)

    def boom(*a, **k):
        raise RuntimeError("synthetic generation failure")

    monkeypatch.setattr(service, "generate_payslips_for_run", boom)
    with pytest.raises(RuntimeError):
        service.create_payroll_run(db, None, _create([e.id for e in emps]), ky_org.id)
    assert db.query(PayrollRun).count() == 0                        # no orphan 0-employee Draft run


def test_a_run_with_payslips_still_advances(db, ky_org):
    from app.modules.payroll import service

    emps = _employees(db, ky_org.id)
    run = service.create_payroll_run(db, None, _create([e.id for e in emps]), ky_org.id)
    run = service.advance_payroll_run_status(db, run.id, None, ky_org.id)
    assert str(getattr(run.status, "value", run.status)) != "Draft"


def test_an_empty_approved_or_authorized_run_can_be_deleted_but_not_a_paid_one(db, ky_org):
    """2026-12-28: four empty Cayman runs (0 employees, $0.00) saved before the guard and then approved / authorized could never be
    removed ("Only Draft or Review runs can be deleted"). A run with no payslips may now be deleted before Paid / Closed."""
    from fastapi import HTTPException

    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun

    runs = {}
    for month, status in ((9, "Approved"), (10, "Authorized"), (11, "Paid")):
        r = PayrollRun(organization_id=ky_org.id, period_label=f"2026-{month}", period_start=date(2026, month, 1),
                       period_end=date(2026, month, 28), pay_date=date(2026, month, 28), status=status)
        db.add(r)
        runs[status] = r
    db.commit()
    ids = {k: r.id for k, r in runs.items()}
    service.delete_payroll_run(db, ids["Approved"], ky_org.id)
    service.delete_payroll_run(db, ids["Authorized"], ky_org.id)
    with pytest.raises(HTTPException) as exc:
        service.delete_payroll_run(db, ids["Paid"], ky_org.id)
    assert exc.value.status_code == 409
    remaining = {r.id for r in db.query(PayrollRun).filter(PayrollRun.organization_id == ky_org.id)}
    assert remaining == {ids["Paid"]}


def test_a_run_with_payslips_keeps_the_draft_or_review_delete_rule(db, ky_org):
    from fastapi import HTTPException

    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun

    emps = _employees(db, ky_org.id)
    run = service.create_payroll_run(db, None, _create([e.id for e in emps]), ky_org.id)
    db.query(PayrollRun).filter(PayrollRun.id == run.id).update({"status": "Approved"})
    db.commit()
    with pytest.raises(HTTPException) as exc:
        service.delete_payroll_run(db, run.id, ky_org.id)
    assert exc.value.status_code == 409 and "Only Draft or Review" in str(exc.value.detail)


# ── 2026-12-29: run payroll for any employee on any day, never twice for the same period ──

def _approve(db, run):
    from app.modules.payroll.models import PayrollStatus

    run.status = PayrollStatus.APPROVED
    db.commit()


def test_five_employees_paid_on_different_days_each_exactly_once(db, ky_org):
    """5 employees: A today; the run is approved; B + C another day -> a second run; D while it is still Draft -> added to it;
    E after both are approved -> a third run. Each employee has one payslip for November."""
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service
    from app.modules.payroll.models import PayslipItem

    a, b, c, d, e = _employees(db, ky_org.id)
    r1 = service.create_payroll_run(db, None, _create([a.id]), ky_org.id)
    _approve(db, r1)
    r2 = service.create_payroll_run(db, None, _create([b.id, c.id]), ky_org.id)
    assert r2.id != r1.id and r2.period_label == "Nov 1-30, 2026 (2)"
    assert service.create_payroll_run(db, None, _create([d.id]), ky_org.id).id == r2.id       # open run of the period: extended
    _approve(db, r2)
    r3 = service.create_payroll_run(db, None, _create([e.id]), ky_org.id)
    assert r3.period_label == "Nov 1-30, 2026 (3)"
    paid = {}
    for item in db.query(PayslipItem).all():
        paid.setdefault(item.employee_id, []).append(item.payroll_run_id)
    assert paid == {a.id: [r1.id], b.id: [r2.id], c.id: [r2.id], d.id: [r2.id], e.id: [r3.id]}

    with pytest.raises(BadRequestException) as err:                                          # A again: refused by name
        service.create_payroll_run(db, None, _create([a.id]), ky_org.id)
    assert "already generated for Synthetic KY 1" in str(err.value.detail) and f"ID {r1.id}" in str(err.value.detail)
    with pytest.raises(BadRequestException) as err:                                          # "all employees": nobody left
        service.create_payroll_run(db, None, _create(None), ky_org.id)
    assert "every active employee" in str(err.value.detail)


def test_all_employees_after_a_partial_run_pays_only_the_rest(db, ky_org):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayslipItem

    emps = _employees(db, ky_org.id)
    r1 = service.create_payroll_run(db, None, _create([emps[0].id]), ky_org.id)
    _approve(db, r1)
    r2 = service.create_payroll_run(db, None, _create(None), ky_org.id)
    assert sorted(i.employee_id for i in db.query(PayslipItem).filter(PayslipItem.payroll_run_id == r2.id)) == sorted(
        e.id for e in emps[1:])


def test_the_preview_marks_an_already_generated_employee(db, ky_org):
    from app.modules.payroll import service

    emps = _employees(db, ky_org.id)
    r1 = service.create_payroll_run(db, None, _create([emps[0].id]), ky_org.id)
    rows = {r["employeeId"]: r for r in service.preview_payroll_run(
        db, ky_org.id, [emps[0].id, emps[1].id], "KY", START, END, pay_date=PAY, mark_already_generated=True)["employees"]}
    assert not service.preview_payroll_run(db, ky_org.id, [emps[0].id], "KY", START, END,      # internal callers still calculate
                                           pay_date=PAY)["employees"][0].get("alreadyGenerated")
    assert rows[emps[0].id]["alreadyGenerated"] and rows[emps[0].id]["alreadyGeneratedRunId"] == r1.id
    assert rows[emps[0].id]["blockedReasonCode"] == "PAYROLL_ALREADY_GENERATED"
    assert not rows[emps[1].id].get("alreadyGenerated") and not rows[emps[1].id].get("blocked")


# ── Mid-period joiners (2026-12-29): paid from the joining date, the days before it unpaid (calendar-exact); the payslip shows
# the earned earnings, LOP for real absences only and Working Days = the days employed. ──

def _joiner(db, org_id, joined, ctc=Decimal("60000"), code="KYJ"):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"Synthetic joiner {code}", country_code="KY",
                        ctc=ctc, status="Active", compliance_fields={}, date_of_joining=joined)
    db.add(e)
    db.commit()
    return e


def _payslip_view(db, run, employee):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayslipItem

    item = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id, PayslipItem.employee_id == employee.id).one()
    return item, service._serialize_payslip(item, run, country="KY")


def _lines(view):
    return (Decimal(str(view["basicPay"])) + Decimal(str(view["hra"])) + Decimal(str(view["specialAllowance"]))
            + sum((Decimal(str(a["amount"])) for a in view["allowanceItems"]), Decimal("0")))


def test_a_mid_month_joiner_is_paid_from_the_joining_date(db, ky_org):
    """June-style month of 30 days, joins on the 17th: 16 days unpaid, paid 14/30 of 5,000 = 2,333.33. No joining line."""
    from app.modules.payroll import service

    emp = _joiner(db, ky_org.id, date(2026, 11, 17))
    run = service.create_payroll_run(db, None, _create([emp.id]), ky_org.id)
    item, view = _payslip_view(db, run, emp)
    assert not str(item.status).upper().endswith("FAILED"), item.notes
    # 16 days x the day rate 166.67 (rounded first, as for every unpaid day): within 0.10 of the exact 5,000 x 14/30.
    assert abs(item.attendance_deduction - Decimal("2666.67")) <= Decimal("0.10")
    assert abs(Decimal(str(view["salary"])) - Decimal("2333.33")) <= Decimal("0.10")
    assert Decimal(str(view["salary"])) == _lines(view)                         # earned earnings, lines add up exactly
    assert Decimal(str(view["attendanceDeduction"])) == 0 and view["unpaidLeaveDays"] == 0
    assert view["totalWorkingDays"] == 14 and view["payableDays"] == 14
    assert Decimal(str(view["netPay"])) == item.net_pay                         # net pay unchanged by the view
    assert Decimal(str(view["salary"])) - Decimal(str(view["totalDeductions"])) == item.net_pay
    joining = item.tax_rule_snapshot["joining"]
    assert joining["joiningDate"] == "2026-11-17" and joining["daysBefore"] == 16 and joining["employedDays"] == 14


def test_a_joiner_in_a_31_day_month_is_paid_by_calendar_days(db, ky_org):
    from app.modules.payroll import service

    emp = _joiner(db, ky_org.id, date(2026, 10, 17))
    run = service.create_payroll_run(db, None, _create([emp.id], periodStart=date(2026, 10, 1), periodEnd=date(2026, 10, 31),
                                                       payDate=date(2026, 10, 31), periodLabel="Oct 1-31, 2026"), ky_org.id)
    item, view = _payslip_view(db, run, emp)
    assert abs(Decimal(str(view["salary"])) - Decimal("2419.35")) <= Decimal("0.10")        # 5,000 x 15/31
    assert view["totalWorkingDays"] == 15 and view["payableDays"] == 15 and view["unpaidLeaveDays"] == 0


def test_a_joiner_with_absences_shows_only_the_real_lop(db, ky_org):
    """Joins 17th, absent 18th + 19th; a stray absent row before joining is not deducted."""
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollAttendanceRecord

    emp = _joiner(db, ky_org.id, date(2026, 11, 17))
    for d in (date(2026, 11, 5), date(2026, 11, 18), date(2026, 11, 19)):
        db.add(PayrollAttendanceRecord(organization_id=ky_org.id, employee_id=emp.id, date=d, status="absent"))
    db.commit()
    run = service.create_payroll_run(db, None, _create([emp.id]), ky_org.id)
    item, view = _payslip_view(db, run, emp)
    assert view["unpaidLeaveDays"] == 2 and view["totalWorkingDays"] == 14 and view["payableDays"] == 12
    assert abs(Decimal(str(view["attendanceDeduction"])) - Decimal("333.33")) <= Decimal("0.10")
    assert abs(Decimal(str(view["salary"])) - Decimal("2333.33")) <= Decimal("0.10")
    assert Decimal(str(view["salary"])) == _lines(view)


def test_a_joiner_on_the_last_day_is_paid_one_day(db, ky_org):
    from app.modules.payroll import service

    emp = _joiner(db, ky_org.id, date(2026, 11, 30))
    run = service.create_payroll_run(db, None, _create([emp.id]), ky_org.id)
    _item, view = _payslip_view(db, run, emp)
    assert abs(Decimal(str(view["salary"])) - Decimal("166.67")) <= Decimal("0.10")
    assert view["totalWorkingDays"] == 1 and view["payableDays"] == 1


def test_an_employee_joining_after_the_period_end_is_left_out_with_the_reason(db, ky_org):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    staff = _employees(db, ky_org.id)[0]
    late = _joiner(db, ky_org.id, date(2026, 12, 5))
    keep, left_out = service._run_candidates(db, ky_org.id, {staff.id, late.id}, START, END)
    assert [e.id for e in keep] == [staff.id]
    assert left_out[0]["kind"] == "JOINS_AFTER_PERIOD_END" and "2026-12-05" in left_out[0]["reason"]
    with pytest.raises(BadRequestException):
        service.create_payroll_run(db, None, _create([late.id]), ky_org.id)


def test_the_preview_shows_a_joiner_as_the_payslip_will(db, ky_org):
    from app.modules.payroll import service

    emp = _joiner(db, ky_org.id, date(2026, 11, 17))
    row = service.preview_payroll_run(db, ky_org.id, [emp.id], "KY", START, END, pay_date=PAY)["employees"][0]
    run = service.create_payroll_run(db, None, _create([emp.id]), ky_org.id)
    item, view = _payslip_view(db, run, emp)
    assert row["joining"]["employedDays"] == 14
    assert Decimal(str(row["monthlyGross"])).quantize(Decimal("0.01")) == Decimal(str(view["salary"]))
    assert Decimal(str(row["monthlyNet"])).quantize(Decimal("0.01")) == item.net_pay
    assert row["unpaidLeaveDays"] == 0 and row["attendanceDeduction"] == 0
    assert row["totalWorkingDays"] == 14 and row["payableDays"] == 14


def test_the_pay_register_shows_a_joiner_as_the_payslip(db, ky_org):
    from app.modules.payroll import service

    emp = _joiner(db, ky_org.id, date(2026, 11, 17))
    run = service.create_payroll_run(db, None, _create([emp.id]), ky_org.id)
    item, view = _payslip_view(db, run, emp)
    shown = service._joining_item_view(item)
    assert shown.gross_pay == Decimal(str(view["salary"])) and shown.attendance_deduction == 0
    assert shown.payable_days == 14 and shown.total_working_days == 14
    assert shown.net_pay == item.net_pay and shown.employee_name == item.employee_name
    assert service._joining_item_view(shown) is shown
    pdf = service._render_register_pdf(db, run, [item], "KY", "KYD", ky_org.id)
    assert pdf[:4] == b"%PDF"


def test_singapore_and_hong_kong_keep_their_own_joiner_rules():
    from types import SimpleNamespace
    from app.modules.payroll import service

    emp = SimpleNamespace(date_of_joining=date(2026, 11, 17))
    assert service._pre_joining_unpaid(emp, START, END, "SG") is None
    assert service._pre_joining_unpaid(emp, START, END, "HK") is None
    assert service._pre_joining_unpaid(emp, START, END, "IN")["unpaidDays"] == Decimal("16.000000")
    assert service._pre_joining_unpaid(SimpleNamespace(date_of_joining=START), START, END, "IN") is None     # joined on day 1
