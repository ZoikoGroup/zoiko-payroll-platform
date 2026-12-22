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
    # India default base = Basic (no DA component): basic is 50% of the 50000 monthly gross; 3 h x (25000 x 12 / (40 x 52)) x 2
    assert ot == (D(3) * D(25000) * 12 / (D(40) * 52) * 2).quantize(D("0.01")) == D("865.38")


def test_approval_required_pays_only_approved(db, organization):
    from app.modules.payroll.policy.models import PayrollOvertimeApproval
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=True, minimumOvertimeMinutes=0, overtimeBasis="daily", overtimeMultiplier="2")
    assert _ot(_preview(db, organization, e)) == 0                                   # pending
    db.add(PayrollOvertimeApproval(organization_id=organization.id, employee_id=e.id, unit="day", unit_key=date(2026, 1, 5), status="approved", approved_minutes=120))
    db.commit()
    assert _ot(_preview(db, organization, e)) == (D(2) * D(25000) * 12 / (D(40) * 52) * 2).quantize(D("0.01"))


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


# ── ZA / AE / SA, base, premium days, week carry-over ───────────────────────

def _row(**kw):
    from types import SimpleNamespace
    return SimpleNamespace(**{"flat_amount": None, "total": None, "employee_rate_pct": None, **kw})


ZA_ROWS = {"za_bcea_overtime_multiplier": _row(flat_amount=D("1.5")), "za_bcea_sunday_multiplier": _row(flat_amount=D("2.0")),
           "za_bcea_public_holiday_multiplier": _row(flat_amount=D("2.0"))}
AE_ROWS = {"ae_ot_ordinary": _row(employee_rate_pct=D("0.25")), "ae_ot_rest_day": _row(employee_rate_pct=D("0.50")),
           "ae_ot_hours_per_day": _row(flat_amount=D("8")), "ae_eos_day_divisor": _row(flat_amount=D("30"))}


def test_za_reads_its_own_bcea_keys_not_a_typed_in_rate(db, organization):
    from app.modules.payroll import overtime_service as S
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeBasis="daily")
    rule = S.rule_for(db, organization.id, "ZA", ZA_ROWS)
    assert rule["configured"] and rule["tier1Multiplier"] == D("1.5") and rule["sundayMultiplier"] == D("2.0") and rule["publicHolidayMultiplier"] == D("2.0")
    assert rule["source"].startswith("pack:ot_tier1_multiplier")


def test_za_sunday_is_one_premium_unit_and_not_counted_again_as_daily_excess(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization, country="ZA", ctc="600000")
    _attend(db, organization, e, [(date(2026, 1, 4), 6), (date(2026, 1, 5), 10)])        # Sun 6 h, Mon 10 h
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeBasis="daily")
    amount, facts = S.policy_overtime(db, organization.id, e, "ZA", ZA_ROWS, PS, PE, D("50000"), basic=D("50000"))
    hourly = D(50000) * 12 / (D(40) * 52)
    assert facts["overtimeBase"] == "gross" and {u["key"]: u.get("premium") for u in facts["units"]} == {"2026-01-04": "rest_day", "2026-01-05": None}
    assert amount == (D(6) * hourly * 2 + D(2) * hourly * D("1.5")).quantize(D("0.01"))


def test_za_bcea_check_does_not_fight_the_generic_amount():
    """The ZA engine only checks paid overtime against hours it is given as 'overtime'; za_hours never reports any, so the generic amount is
    never double counted nor flagged underpaid."""
    from app.modules.payroll.engine.jurisdictions.south_africa import labour
    out = labour.validate_za_labour(hours={"ordinary": "160", "sunday": "6"}, ordinary_pay="50000", annual_remuneration="600000", overtime_paid="1000",
                                    rate_map={})
    assert not any(f["code"] == "ZA_BCEA_PREMIUM_UNDERPAID" for f in out["findings"])


def test_ae_reads_ae_ot_keys_and_pays_on_basic_only(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization, country="AE", ctc="240000")
    _attend(db, organization, e, [(date(2026, 1, 5), 10)])                              # Monday: 2 h over the 8 h day
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeBase="gross")   # engine's Basic wins
    amount, facts = S.policy_overtime(db, organization.id, e, "AE", AE_ROWS, PS, PE, D("20000"), basic=D("10000"))
    assert facts["overtimeBase"] == "basic" and facts["divisor"] == "240.0000" and facts["basis"] == "daily"
    assert amount == (D(2) * D(10000) / D(240) * D("1.25")).quantize(D("0.01"))


def test_ae_rest_day_uses_weekly_off_day(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization, country="AE")
    _attend(db, organization, e, [(date(2026, 1, 10), 5)])                              # Saturday = default weekly off
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0)
    amount, facts = S.policy_overtime(db, organization.id, e, "AE", AE_ROWS, PS, PE, D("20000"), basic=D("10000"))
    assert [u.get("premium") for u in facts["units"]] == ["rest_day"]
    assert amount == (D(5) * D(10000) / D(240) * D("1.5")).quantize(D("0.01"))


def test_saudi_engine_owns_overtime_so_generic_path_pays_nothing(db, organization):
    from app.modules.payroll import overtime_service as S
    from app.modules.payroll.overtime import COUNTRY_MANAGED
    e = _employee(db, organization, country="SA"); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=False, overtimeBasis="daily", overtimeMultiplier="2")
    assert "SA" in COUNTRY_MANAGED and S.policy_overtime(db, organization.id, e, "SA", {}, PS, PE, D("50000")) == (D("0"), {})


def test_real_pack_rows_use_flat_amount_not_total():
    from app.modules.payroll import overtime as O
    from types import SimpleNamespace as N
    rows = {"fr_fulltime_monthly_hours": N(flat_amount=D("151.67"), total="ceilings"), "ot_tier1_multiplier": N(flat_amount=D("1.25"), total="x"),
            "ot_weekly_threshold_hours": N(flat_amount=D("35"), total="x")}
    r = O.resolve_rule("FR", rows, N(overtime_basis=None, overtime_multiplier=None), 420, 5)
    assert r["configured"] and r["divisor"] == D("151.67") and r["tier1Multiplier"] == D("1.25")


def test_overtime_base_choices_and_defaults(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization); _attend(db, organization, e, [(date(2026, 1, 5), 10)])
    args = (db, organization.id, e, "IN", {}, PS, PE, D("50000"))
    items = [{"key": "da", "label": "Dearness Allowance", "amount": D("5000")}, {"key": "transport", "label": "Transport", "amount": D("2000")}]
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeBasis="daily", overtimeMultiplier="2")
    _, f = S.policy_overtime(*args, basic=D("25000"), allowance_items=items)
    assert (f["overtimeBase"], f["monthlyBase"]) == ("basic", "25000")                  # India default; the policy has no DA component
    _policy(db, organization, overtimeBase="gross")
    assert S.policy_overtime(*args, basic=D("25000"), allowance_items=items)[1]["monthlyBase"] == "50000"
    _policy(db, organization, overtimeBase="basic_da")
    _, f = S.policy_overtime(*args, basic=D("25000"), allowance_items=items)
    assert (f["overtimeBase"], f["monthlyBase"]) == ("basic_da", "30000")               # basic + DA only, not Transport


def test_india_default_is_basic_plus_da_when_pay_structure_has_da(db, organization):
    from app.modules.payroll import overtime_service as S
    from app.modules.payroll.policy.models import PolicyAllowanceComponent
    from app.modules.payroll.policy.service import get_active_policy
    p = get_active_policy(db, organization.id)
    db.add(PolicyAllowanceComponent(policy_id=p.id, key="da", label="Dearness Allowance", pct=D("10")))
    db.commit()
    e = _employee(db, organization); _attend(db, organization, e, [(date(2026, 1, 5), 10)])
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeBasis="daily", overtimeMultiplier="2")
    _, f = S.policy_overtime(db, organization.id, e, "IN", {}, PS, PE, D("50000"), basic=D("25000"),
                             allowance_items=[{"key": "da", "label": "Dearness Allowance", "amount": D("5000")}])
    assert (f["overtimeBase"], f["monthlyBase"]) == ("basic_da", "30000")


def _locked_run(db, org, emp, status, period, paid_units=None, code="R-1"):
    from app.modules.payroll.models import PayrollRun, PayslipItem
    run = PayrollRun(organization_id=org.id, run_code=code, period_label=code, period_start=period[0], period_end=period[1], pay_date=period[1], status=status)
    db.add(run); db.flush()
    snap = {"overtime_calculation": {"paidUnits": paid_units}} if paid_units is not None else None
    db.add(PayslipItem(payroll_run_id=run.id, employee_id=emp.id, organization_id=org.id, employee_name=emp.name, tax_rule_snapshot=snap))
    db.commit()
    return run


FEB = (date(2026, 2, 1), date(2026, 2, 28))


def test_week_owned_by_an_approved_run_is_paid_in_the_next_open_run_once(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization)
    _attend(db, organization, e, [(date(2026, 1, 30), 10)])                              # 2 h over, inside the January run
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeBasis="daily", overtimeMultiplier="2")
    _locked_run(db, organization, e, "Approved", (PS, PE), paid_units=[])                # January run closed WITHOUT paying it
    amount, facts = S.policy_overtime(db, organization.id, e, "IN", {}, *FEB, D("50000"), basic=D("25000"))
    assert facts["carriedIn"] == ["day:2026-01-30"] and amount == (D(2) * D(25000) * 12 / (D(40) * 52) * 2).quantize(D("0.01"))


def test_carried_overtime_is_never_paid_twice(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization)
    _attend(db, organization, e, [(date(2026, 1, 30), 10)])
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeBasis="daily", overtimeMultiplier="2")
    _locked_run(db, organization, e, "Paid", (PS, PE), paid_units=["day:2026-01-30"], code="R-1")      # January already paid it
    assert S.policy_overtime(db, organization.id, e, "IN", {}, *FEB, D("50000"), basic=D("25000")) == (D("0"), {})
    # a second run (still open) that carried it does not get it again either
    _locked_run(db, organization, e, "Review", FEB, paid_units=["day:2026-01-30"], code="R-2")
    assert S.policy_overtime(db, organization.id, e, "IN", {}, date(2026, 3, 1), date(2026, 3, 31), D("50000"), basic=D("25000")) == (D("0"), {})


def test_open_owning_run_keeps_its_own_overtime(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization)
    _attend(db, organization, e, [(date(2026, 1, 30), 10)])
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeBasis="daily", overtimeMultiplier="2")
    _locked_run(db, organization, e, "Review", (PS, PE), paid_units=None)                # January still open: it will pay its own
    assert S.policy_overtime(db, organization.id, e, "IN", {}, *FEB, D("50000"), basic=D("25000")) == (D("0"), {})


def test_overtime_from_a_period_with_no_run_is_carried_with_its_period_label(db, organization):
    """Oct run paid, November had NO run, December run is next: November's overtime is paid in December, labelled 'Nov 2026'."""
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization)
    _attend(db, organization, e, [(date(2026, 11, 12), 12), (date(2026, 12, 8), 9)])     # Nov 4 h over, Dec 1 h over
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeBasis="daily", overtimeMultiplier="2")
    _locked_run(db, organization, e, "Paid", (date(2026, 10, 1), date(2026, 10, 31)), paid_units=[], code="R-OCT")
    amount, facts = S.policy_overtime(db, organization.id, e, "IN", {}, date(2026, 12, 1), date(2026, 12, 31), D("50000"), basic=D("25000"))
    hourly = D(25000) * 12 / (D(40) * 52)
    assert facts["carriedIn"] == ["day:2026-11-12"]
    assert amount == (D(5) * hourly * 2).quantize(D("0.01"))
    label = S.overtime_line_label(facts)
    assert label.startswith("Overtime — 1 h × 144.23 × 2") and "Overtime — Nov 2026 — 4 h × 144.23 × 2" in label


def test_no_run_carry_never_back_pays_before_payroll_started_and_never_twice(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization)
    _attend(db, organization, e, [(date(2026, 9, 10), 12)])                              # before this employee was ever paid
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeBasis="daily", overtimeMultiplier="2")
    _locked_run(db, organization, e, "Paid", (date(2026, 10, 1), date(2026, 10, 31)), paid_units=[], code="R-OCT")
    assert S.policy_overtime(db, organization.id, e, "IN", {}, date(2026, 12, 1), date(2026, 12, 31), D("50000"), basic=D("25000")) == (D("0"), {})
    _attend(db, organization, e, [(date(2026, 11, 12), 12)])
    _locked_run(db, organization, e, "Paid", (date(2026, 12, 1), date(2026, 12, 31)), paid_units=["day:2026-11-12"], code="R-DEC")
    assert S.policy_overtime(db, organization.id, e, "IN", {}, date(2027, 1, 1), date(2027, 1, 31), D("50000"), basic=D("25000")) == (D("0"), {})
