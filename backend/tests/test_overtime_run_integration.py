"""Overtime in the run preview: policy-driven, approval-gated, never double counted, blocked without a rate. Lazy app.* imports (conftest).
Attendance gate is off here (these tests are about overtime, not coverage)."""
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

PS, PE = date(2026, 1, 1), date(2026, 1, 31)


def _employee(db, org, code="O1", country="IN", ctc="600000"):
    from app.modules.payroll.models import PayrollEmployee
    e = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code=country, ctc=D(ctc), compliance_fields={}, status="Active")
    db.add(e); db.commit(); db.refresh(e)
    return e


def _attend(db, org, emp, days_hours):
    from app.modules.payroll.models import PayrollAttendanceRecord
    for d, h in days_hours:
        db.add(PayrollAttendanceRecord(organization_id=org.id, employee_id=emp.id, date=d, status="present", hours=str(h)))
    db.commit()


def _policy(db, org, **rule):
    from app.modules.payroll.policy.schemas import PayrollPolicyUpdate
    from app.modules.payroll.policy.service import get_active_policy, update_policy
    p = get_active_policy(db, org.id)
    update_policy(db, p.id, PayrollPolicyUpdate(overtimeRule=rule), org.id)


def _preview(db, org, emp, country="IN"):
    from app.modules.payroll import service
    res = service.preview_payroll_run(db, org.id, [emp.id], country, PS, PE)
    row = (res.get("employees") or res.get("rows") or res.get("items") or [res])[0] if isinstance(res, dict) else res[0]
    return row


def _ot(row):
    for k in ("overtime", "overtimePay"):
        if k in row:
            return D(str(row[k]))
    raise AssertionError(f"no overtime key in {sorted(row)[:40]}")


DAYS = [(date(2026, 1, 5), 10), (date(2026, 1, 6), 8), (date(2026, 1, 7), 9)]     # 3 h over an 8 h day


def test_disabled_pays_nothing(db, organization):
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=False, overtimeBasis="daily", overtimeMultiplier="2")
    assert _ot(_preview(db, organization, e)) == 0


def test_enabled_without_rate_pays_nothing_and_never_assumes(db, organization):
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0)
    assert _ot(_preview(db, organization, e)) == 0


def test_enabled_no_approval_pays_with_policy_rate(db, organization):
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeBasis="daily", overtimeMultiplier="2")
    row = _preview(db, organization, e)
    gross_no_ot = None
    ot = _ot(row)
    assert ot > 0
    # 3 h x (monthly gross 50000 / 173.33) x 2
    assert ot == (D(3) * D("50000") / D("173.33") * 2).quantize(D("0.01"))


def test_approval_required_pays_only_approved(db, organization):
    from app.modules.payroll.policy.models import PayrollOvertimeApproval
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=True, minimumOvertimeMinutes=0, overtimeBasis="daily", overtimeMultiplier="2")
    assert _ot(_preview(db, organization, e)) == 0                                   # pending
    db.add(PayrollOvertimeApproval(organization_id=organization.id, employee_id=e.id, unit="day", unit_key=date(2026, 1, 5), status="approved", approved_minutes=120))
    db.commit()
    assert _ot(_preview(db, organization, e)) == (D(2) * D("50000") / D("173.33") * 2).quantize(D("0.01"))


def test_below_minimum_not_paid(db, organization):
    e = _employee(db, organization); _attend(db, organization, e, [(date(2026, 1, 5), 8.25)])
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=30, overtimeBasis="daily", overtimeMultiplier="2")
    assert _ot(_preview(db, organization, e)) == 0


def test_country_managed_engine_is_never_double_counted(db, organization):
    from app.modules.payroll.overtime_service import policy_overtime
    e = _employee(db, organization, country="HK"); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=False, overtimeBasis="daily", overtimeMultiplier="2")
    amount, facts = policy_overtime(db, organization.id, e, "HK", {}, PS, PE, D("50000"))
    assert amount == 0 and facts == {}


def test_list_and_decide_overtime_roundtrip(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=True, minimumOvertimeMinutes=0, overtimeBasis="daily", overtimeMultiplier="2")
    listing = S.list_overtime(db, organization.id, PS, PE)
    assert [(i["key"], i["overtimeMinutes"], i["status"]) for i in listing["items"]] == [("2026-01-05", 120, "pending"), ("2026-01-07", 60, "pending")]
    S.decide_overtime(db, organization.id, 7, [{"employeeId": e.id, "unit": "day", "key": "2026-01-05", "action": "approve", "overtimeMinutes": 120},
                                                {"employeeId": e.id, "unit": "day", "key": "2026-01-07", "action": "reject"}], "ok")
    after = {i["key"]: (i["status"], i["approvedMinutes"]) for i in S.list_overtime(db, organization.id, PS, PE)["items"]}
    assert after == {"2026-01-05": ("approved", 120), "2026-01-07": ("rejected", 0)}


def test_list_reports_blocked_country_when_no_rate(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True)
    out = S.list_overtime(db, organization.id, PS, PE)
    assert out["items"] == [] and out["blocked"] and "Overtime rule not configured for IN" in out["blocked"][0]["reason"]


def test_readiness_row_when_enabled_without_rate(db, organization):
    from app.modules.payroll.readiness import REQUIREMENTS, Ctx
    req = next(r for r in REQUIREMENTS if r.key == "fr.org.overtime_rule")
    assert req.severity == "warning" and "FR" == req.country
    _policy(db, organization, enabled=False)
    ctx = Ctx(db=db, org_id=organization.id, country="FR", period_start=PS, period_end=PE, pay_date=PE)
    assert req.check(ctx) is None                                  # switched off: nothing to say
    _policy(db, organization, enabled=True)
    ctx = Ctx(db=db, org_id=organization.id, country="FR", period_start=PS, period_end=PE, pay_date=PE)
    assert "Overtime rule not configured for FR" in req.check(ctx)
    assert not any(r.key.startswith(("hk.", "sg.", "de.", "jp.")) and r.key.endswith("org.overtime_rule") for r in REQUIREMENTS)


def test_payslip_label_names_hours_rate_and_multiplier():
    from app.modules.payroll.overtime_service import overtime_line_label
    facts = {"hourlyRate": "23.0764", "lines": [{"band": 1, "hours": "4.00", "multiplier": "1.25", "amount": "115.38"}]}
    assert overtime_line_label(facts) == "Overtime — 4 h × 23.08 × 1.25"
    assert overtime_line_label(None) == "Overtime"
