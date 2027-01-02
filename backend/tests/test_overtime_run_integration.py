"""Overtime in the run preview: policy-driven, approval-gated, never double counted, blocked without a rate. Lazy app.* imports (conftest).
Attendance gate is off here (these tests are about overtime, not coverage)."""
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

PS, PE = date(2026, 1, 1), date(2026, 1, 31)


def _employee(db, org, code="O1", country="IN", ctc="600000", **fields):
    from app.modules.payroll.models import PayrollEmployee
    e = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code=country, ctc=D(ctc), compliance_fields={},
                        status="Active", **fields)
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
RATE = {"INR": "250"}                                                                # the organisation's own overtime pay per hour


def test_disabled_pays_nothing(db, organization):
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=False, overtimeHourlyRates=RATE)
    row = _preview(db, organization, e)
    assert _ot(row) == 0
    # Bug 48: the run review says why the 3 h beyond the standard day are not paid, and where to switch overtime on.
    assert row["overtimeNote"].startswith("3 h worked beyond the standard day is not paid: overtime is switched off")


def test_enabled_without_rate_pays_nothing_and_never_assumes(db, organization):
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0)
    row = _preview(db, organization, e)
    assert _ot(row) == 0
    assert row["overtimeNote"].startswith("3 h of overtime is not paid: no overtime rate per hour is set in INR")


def test_enabled_no_approval_pays_with_policy_rate(db, organization):
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE)
    row = _preview(db, organization, e)
    assert _ot(row) == D("750.00")                                                  # 3 h x 250; salary, Basic and DA play no part
    assert row["overtimeLabel"] == "Overtime — 3 h × 250.00 (income tax only)"
    assert row["overtimeNote"] is None


def test_approval_required_pays_only_approved(db, organization):
    from app.modules.payroll.policy.models import PayrollOvertimeApproval
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=True, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE)
    row = _preview(db, organization, e)
    assert _ot(row) == 0                                                              # pending
    assert row["overtimeNote"].startswith("3 h of overtime is waiting for approval and is not paid yet")
    assert "Attendance → Summary → Review overtime" in row["overtimeNote"]                # the real screen that approves it
    db.add(PayrollOvertimeApproval(organization_id=organization.id, employee_id=e.id, unit="day", unit_key=date(2026, 1, 5), status="approved", approved_minutes=120))
    db.commit()
    row = _preview(db, organization, e)
    assert _ot(row) == D("500.00")                                                    # 2 approved h x 250; the 7 Jan hour stays pending
    assert row["overtimeNote"].startswith("1 h more overtime is waiting for approval")
    db.add(PayrollOvertimeApproval(organization_id=organization.id, employee_id=e.id, unit="day", unit_key=date(2026, 1, 7), status="rejected", approved_minutes=0))
    db.commit()
    row = _preview(db, organization, e)
    assert _ot(row) == D("500.00") and row["overtimeNote"] is None                   # rejected: never paid, not "waiting"


def test_below_minimum_not_paid(db, organization):
    e = _employee(db, organization); _attend(db, organization, e, [(date(2026, 1, 5), 8.25)])
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=30, overtimeHourlyRates=RATE)
    assert _ot(_preview(db, organization, e)) == 0


def test_country_managed_engine_is_never_double_counted(db, organization):
    from app.modules.payroll.overtime_service import policy_overtime
    e = _employee(db, organization, country="HK"); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=False, overtimeHourlyRates=RATE)
    amount, facts = policy_overtime(db, organization.id, e, "HK", {}, PS, PE, D("50000"))
    assert amount == 0 and facts == {}


def test_list_and_decide_overtime_roundtrip(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=True, approvalRequired=True, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE)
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
    assert out["items"] == [] and out["blocked"] and "Overtime hourly rate not set for INR" in out["blocked"][0]["reason"]


def test_readiness_row_when_enabled_without_rate(db, organization):
    from app.modules.payroll.readiness import REQUIREMENTS, Ctx
    req = next(r for r in REQUIREMENTS if r.key == "fr.org.overtime_rule")
    assert req.severity == "warning" and "FR" == req.country
    _policy(db, organization, enabled=False)
    ctx = Ctx(db=db, org_id=organization.id, country="FR", period_start=PS, period_end=PE, pay_date=PE)
    assert req.check(ctx) is None                                  # switched off: nothing to say
    _policy(db, organization, enabled=True)
    ctx = Ctx(db=db, org_id=organization.id, country="FR", period_start=PS, period_end=PE, pay_date=PE)
    assert "Overtime hourly rate not set for EUR" in req.check(ctx)
    _policy(db, organization, overtimeHourlyRates={"EUR": "18.50"})
    ctx = Ctx(db=db, org_id=organization.id, country="FR", period_start=PS, period_end=PE, pay_date=PE)
    assert req.check(ctx) is None
    assert not any(r.key.startswith(("hk.", "sg.", "de.", "jp.")) and r.key.endswith("org.overtime_rule") for r in REQUIREMENTS)


def test_payslip_label_names_hours_rate_and_multiplier():
    from app.modules.payroll.overtime_service import overtime_line_label
    facts = {"hourlyRate": "23.0764", "lines": [{"band": 1, "hours": "4.00", "multiplier": "1.25", "amount": "115.38"}]}
    assert overtime_line_label(facts) == "Overtime — 4 h × 23.08 × 1.25"
    assert overtime_line_label(None) == "Overtime"
    flat = {"mode": "organisation_rate", "currency": "INR", "hourlyRate": "250.5000",
            "lines": [{"band": 1, "hours": "5.00", "multiplier": "1", "amount": "1252.50"}]}
    assert overtime_line_label(flat) == "Overtime — 5 h × 250.50"
    yen = {"mode": "organisation_rate", "currency": "JPY", "hourlyRate": "1500.0000", "lines": [{"band": 1, "hours": "2.00", "multiplier": "1", "amount": "3000"}]}
    assert overtime_line_label(yen) == "Overtime — 2 h × 1500"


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
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0)
    rule = S.rule_for(db, organization.id, "ZA", ZA_ROWS)
    assert rule["configured"] and rule["tier1Multiplier"] == D("1.5") and rule["sundayMultiplier"] == D("2.0") and rule["publicHolidayMultiplier"] == D("2.0")
    assert rule["source"].startswith("pack:ot_tier1_multiplier")


def test_za_sunday_is_one_premium_unit_and_not_counted_again_as_daily_excess(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization, country="ZA", ctc="600000")
    _attend(db, organization, e, [(date(2026, 1, 4), 6), (date(2026, 1, 5), 10)])        # Sun 6 h, Mon 10 h
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0)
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
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0)   # the law's Basic wage, whatever the policy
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
    _policy(db, organization, enabled=True, approvalRequired=False, overtimeHourlyRates=RATE)
    assert "SA" in COUNTRY_MANAGED and S.policy_overtime(db, organization.id, e, "SA", {}, PS, PE, D("50000")) == (D("0"), {})


def test_real_pack_rows_use_flat_amount_not_total():
    from app.modules.payroll import overtime as O
    from types import SimpleNamespace as N
    rows = {"fr_fulltime_monthly_hours": N(flat_amount=D("151.67"), total="ceilings"), "ot_tier1_multiplier": N(flat_amount=D("1.25"), total="x"),
            "ot_weekly_threshold_hours": N(flat_amount=D("35"), total="x")}
    r = O.resolve_rule("FR", rows, N(overtime_hourly_rates={"EUR": "20"}), 420, 5, currency="EUR")   # a legal multiplier wins
    assert r["configured"] and r["mode"] == "statutory" and r["divisor"] == D("151.67") and r["tier1Multiplier"] == D("1.25")
    assert r["hourlyRate"] is None


def test_organisation_rate_ignores_salary_basic_and_da(db, organization):
    """The organisation-defined rate replaces the Basic / Basic + DA / gross overtime base: the amount is the same whatever the pay."""
    from app.modules.payroll import overtime_service as S
    from app.modules.payroll.policy.models import PolicyAllowanceComponent
    from app.modules.payroll.policy.service import get_active_policy
    db.add(PolicyAllowanceComponent(policy_id=get_active_policy(db, organization.id).id, key="da", label="Dearness Allowance", pct=D("10")))
    db.commit()
    e = _employee(db, organization); _attend(db, organization, e, [(date(2026, 1, 5), 13)])          # 5 h over the 8 h day
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE)
    items = [{"key": "da", "label": "Dearness Allowance", "amount": D("5000")}]
    for gross, basic in ((D("50000"), D("25000")), (D("200000"), D("90000"))):
        amount, f = S.policy_overtime(db, organization.id, e, "IN", {}, PS, PE, gross, basic=basic, allowance_items=items)
        assert amount == D("1250.00") and f["hourlyRate"] == "250.0000" and f["rateSource"] == "organisation" and f["currency"] == "INR"
        assert "overtimeBase" not in f and "divisor" not in f and f["paidUnits"] == ["day:2026-01-05"]


def test_policy_saves_and_returns_hourly_rates_and_refuses_bad_input(db, organization):
    from pydantic import ValidationError
    from app.modules.payroll.policy.schemas import OvertimeRuleResponse, PayrollPolicyUpdate
    from app.modules.payroll.policy.service import get_active_policy
    _policy(db, organization, enabled=True, overtimeHourlyRates={"inr": "250.5", "GBP": "12"})
    rule = get_active_policy(db, organization.id).overtime_rule
    assert rule.overtime_hourly_rates == {"INR": "250.50", "GBP": "12.00"}
    out = OvertimeRuleResponse.model_validate(rule).model_dump(by_alias=True)
    assert out["overtimeHourlyRates"] == {"INR": "250.50", "GBP": "12.00"} and "overtimeMultiplier" not in out and "overtimeBasis" not in out
    _policy(db, organization, overtimeHourlyRates={"INR": "300"})                    # the whole map is replaced
    assert get_active_policy(db, organization.id).overtime_rule.overtime_hourly_rates == {"INR": "300.00"}
    _policy(db, organization, overtimeHourlyRates={})                                # cleared: overtime unpaid again
    assert not get_active_policy(db, organization.id).overtime_rule.overtime_hourly_rates
    for bad in ({"INR": "-5"}, {"INR": "2.555"}, {"JPY": "1.5"}, {"XX1": "5"}):
        with pytest.raises(ValidationError):
            PayrollPolicyUpdate(overtimeRule={"overtimeHourlyRates": bad})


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
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE)
    _locked_run(db, organization, e, "Approved", (PS, PE), paid_units=[])                # January run closed WITHOUT paying it
    amount, facts = S.policy_overtime(db, organization.id, e, "IN", {}, *FEB, D("50000"), basic=D("25000"))
    assert facts["carriedIn"] == ["day:2026-01-30"] and amount == D("500.00")


def test_carried_overtime_is_never_paid_twice(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization)
    _attend(db, organization, e, [(date(2026, 1, 30), 10)])
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE)
    _locked_run(db, organization, e, "Paid", (PS, PE), paid_units=["day:2026-01-30"], code="R-1")      # January already paid it
    assert S.policy_overtime(db, organization.id, e, "IN", {}, *FEB, D("50000"), basic=D("25000")) == (D("0"), {})
    # a second run (still open) that carried it does not get it again either
    _locked_run(db, organization, e, "Review", FEB, paid_units=["day:2026-01-30"], code="R-2")
    assert S.policy_overtime(db, organization.id, e, "IN", {}, date(2026, 3, 1), date(2026, 3, 31), D("50000"), basic=D("25000")) == (D("0"), {})


def test_open_owning_run_keeps_its_own_overtime(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization)
    _attend(db, organization, e, [(date(2026, 1, 30), 10)])
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE)
    _locked_run(db, organization, e, "Review", (PS, PE), paid_units=None)                # January still open: it will pay its own
    assert S.policy_overtime(db, organization.id, e, "IN", {}, *FEB, D("50000"), basic=D("25000")) == (D("0"), {})


def test_overtime_from_a_period_with_no_run_is_carried_with_its_period_label(db, organization):
    """Oct run paid, November had NO run, December run is next: November's overtime is paid in December, labelled 'Nov 2026'."""
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization)
    _attend(db, organization, e, [(date(2026, 11, 12), 12), (date(2026, 12, 8), 9)])     # Nov 4 h over, Dec 1 h over
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE)
    _locked_run(db, organization, e, "Paid", (date(2026, 10, 1), date(2026, 10, 31)), paid_units=[], code="R-OCT")
    amount, facts = S.policy_overtime(db, organization.id, e, "IN", {}, date(2026, 12, 1), date(2026, 12, 31), D("50000"), basic=D("25000"))
    assert facts["carriedIn"] == ["day:2026-11-12"]
    assert amount == D("1250.00")                                                    # (4 + 1) h x 250
    label = S.overtime_line_label(facts)
    assert label == "Overtime — 1 h × 250.00; Overtime — Nov 2026 — 4 h × 250.00"


def test_no_run_carry_never_back_pays_before_payroll_started_and_never_twice(db, organization):
    from app.modules.payroll import overtime_service as S
    e = _employee(db, organization)
    _attend(db, organization, e, [(date(2026, 9, 10), 12)])                              # before this employee was ever paid
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE)
    _locked_run(db, organization, e, "Paid", (date(2026, 10, 1), date(2026, 10, 31)), paid_units=[], code="R-OCT")
    assert S.policy_overtime(db, organization.id, e, "IN", {}, date(2026, 12, 1), date(2026, 12, 31), D("50000"), basic=D("25000")) == (D("0"), {})
    _attend(db, organization, e, [(date(2026, 11, 12), 12)])
    _locked_run(db, organization, e, "Paid", (date(2026, 12, 1), date(2026, 12, 31)), paid_units=["day:2026-11-12"], code="R-DEC")
    assert S.policy_overtime(db, organization.id, e, "IN", {}, date(2027, 1, 1), date(2027, 1, 31), D("50000"), basic=D("25000")) == (D("0"), {})


# ── Overtime counts for income tax only (or nothing): statutory contributions never include it ──

def _approve(db, org, emp, day, minutes):
    from app.modules.payroll.policy.models import PayrollOvertimeApproval
    db.add(PayrollOvertimeApproval(organization_id=org.id, employee_id=emp.id, unit="day", unit_key=day, status="approved", approved_minutes=minutes))
    db.commit()


def test_india_overtime_1250_counts_for_tds_only(db, organization):
    """Spec example: 250 / h x 5 approved h = 1,250. Gross rises by exactly 1,250; PF / ESI / PT, the per-day rate and the unpaid-leave
    deduction are what they are without overtime; only TDS rises (India's own TDS on the month's pay: here 20% slab + 4% cess = 260)."""
    e = _employee(db, organization, ctc="1800000"); _attend(db, organization, e, [(date(2026, 1, 5), 13)])
    _policy(db, organization, enabled=False, overtimeHourlyRates=RATE)
    base = _preview(db, organization, e)
    _policy(db, organization, enabled=True, approvalRequired=True, minimumOvertimeMinutes=30)
    pending = _preview(db, organization, e)
    assert _ot(pending) == 0 and pending["monthlyTax"] == base["monthlyTax"] and pending["monthlyGross"] == base["monthlyGross"]
    _approve(db, organization, e, date(2026, 1, 5), 300)
    paid = _preview(db, organization, e)
    assert _ot(paid) == D("1250.00") and paid["overtimeLabel"] == "Overtime — 5 h × 250.00 (income tax only)"
    assert D(str(paid["monthlyGross"])) - D(str(base["monthlyGross"])) == D("1250")
    for k in ("monthlyContributions", "perDaySalary", "attendanceDeduction"):
        assert paid[k] == base[k], k
    extra_tax = D(str(paid["monthlyTax"])) - D(str(base["monthlyTax"]))
    assert extra_tax == D("260.00")
    assert D(str(paid["monthlyNet"])) - D(str(base["monthlyNet"])) == D("1250") - extra_tax
    assert paid["overtimeCalculation"]["tax"]["applied"] == "INCOME_TAX_ONLY"
    assert paid["overtimeCalculation"]["tax"]["overtimeIncomeTax"] == "260.00"
    assert _preview(db, organization, e)["monthlyTax"] == paid["monthlyTax"]          # recalculating gives the same, never twice


def test_india_overtime_not_taxed_changes_no_deduction(db, organization):
    """Switch off: TDS and every contribution are exactly as without overtime; net pay rises by the full 1,250."""
    e = _employee(db, organization, ctc="1800000"); _attend(db, organization, e, [(date(2026, 1, 5), 13)])
    _policy(db, organization, enabled=False, overtimeHourlyRates=RATE, overtimeIncomeTax=False)
    base = _preview(db, organization, e)
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=30)
    paid = _preview(db, organization, e)
    assert _ot(paid) == D("1250.00") and paid["overtimeLabel"] == "Overtime — 5 h × 250.00 (not taxed)"
    for k in ("monthlyTax", "monthlyContributions", "perDaySalary", "attendanceDeduction"):
        assert paid[k] == base[k], k
    assert D(str(paid["monthlyNet"])) - D(str(base["monthlyNet"])) == D("1250")


def test_overtime_policy_facts_are_never_reused_after_a_change_on_the_same_session(db, organization):
    """CI flake (PR #247): the per-session cache was keyed by id(rate_map); a freed dict's address came back and the second preview read
    'overtime off' from the first. The key is now the pack values, and the cache is cleared by a policy save and at each preview / run."""
    from app.modules.payroll.overtime_service import _policy_context
    from app.modules.payroll.policy.service import get_active_policy
    e = _employee(db, organization); _attend(db, organization, e, DAYS)
    _policy(db, organization, enabled=False, overtimeHourlyRates=RATE)
    assert _ot(_preview(db, organization, e)) == 0
    assert _policy_context(db, organization.id, "IN", {})["enabled"] is False            # a cached "off" entry is left on the session
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0)
    assert "_overtime_ctx" not in db.info                                                  # the policy save cleared it
    assert _ot(_preview(db, organization, e)) == D("750.00")
    # A change that bypasses update_policy (direct row edit) is still seen: the preview starts from an empty cache.
    assert _policy_context(db, organization.id, "IN", {})["enabled"] is True
    get_active_policy(db, organization.id).overtime_rule.enabled = False; db.commit()
    assert _ot(_preview(db, organization, e)) == 0
    # Same pack values -> same key, whatever the dict object.
    assert _policy_context(db, organization.id, "IN", {"a": "1"}) is _policy_context(db, organization.id, "IN", {"a": "1"})


def test_india_esi_employee_keeps_esi_on_regular_wage(db, organization):
    """An ESI-covered wage (18,000 / month): overtime moves neither ESI coverage nor the ESI amount nor PT, with the switch on."""
    e = _employee(db, organization, ctc="216000"); _attend(db, organization, e, [(date(2026, 1, 5), 16)])
    _policy(db, organization, enabled=False, overtimeHourlyRates={"INR": "500"})
    base = _preview(db, organization, e)
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0)
    paid = _preview(db, organization, e)
    assert _ot(paid) == D("4000.00")                                                # 8 h x 500, gross 22,000 would be above the ESI limit
    assert paid["monthlyContributions"] == base["monthlyContributions"]
    assert D(str(paid["monthlyNet"])) - D(str(base["monthlyNet"])) == D("4000") - (D(str(paid["monthlyTax"])) - D(str(base["monthlyTax"])))


class _FakeStrategy:
    """Income tax = 10% of gross, a contribution = 5% of gross: enough to see which calculation each figure came from."""
    def calculate(self, ctx):
        from app.modules.payroll.engine.base import PayrollResult
        tax, contribution = ctx.gross * D("0.10"), ctx.gross * D("0.05")
        return PayrollResult(gross=ctx.gross, basic=ctx.basic, overtime=ctx.overtime, tds=tax, annual_tax=tax * 12, social_security=contribution,
                             total_deductions=tax + contribution, net_pay=ctx.gross - tax - contribution)


def _ctx(country, mode, overtime=D("100")):
    from app.modules.payroll.engine.base import PayrollContext
    return PayrollContext(country=country, gross=D("1000") + overtime, basic=D("1000"), overtime=overtime, overtime_tax_mode=mode)


@pytest.mark.parametrize("country", ["IN", "UK", "GB", "US", "CA", "AU"])
def test_combine_income_tax_only_takes_only_income_tax_from_the_overtime_calculation(country):
    from app.modules.payroll.engine.resolver import _calculate_with_overtime_treatment
    r = _calculate_with_overtime_treatment(_FakeStrategy(), _ctx(country, "INCOME_TAX_ONLY"))
    assert r.gross == D("1100") and r.overtime == D("100")
    assert r.social_security == D("50.00")                                          # contribution on the regular 1,000 only
    assert r.tds == D("110.00") and r.annual_tax == D("1320.00")                    # income tax on the full 1,100
    assert r.total_deductions == D("160.00") and r.net_pay == D("940.00")           # 1,100 - 110 - 50
    assert r.overtime_tax == {"mode": "INCOME_TAX_ONLY", "overtime": "100", "incomeTaxWithoutOvertime": "100.00",
                              "incomeTaxWithOvertime": "110.00", "overtimeIncomeTax": "10.00", "applied": "INCOME_TAX_ONLY"}


@pytest.mark.parametrize("country", ["IN", "US", "TT", "SE"])
def test_combine_not_taxed_adds_overtime_after_every_deduction(country):
    from app.modules.payroll.engine.resolver import _calculate_with_overtime_treatment
    r = _calculate_with_overtime_treatment(_FakeStrategy(), _ctx(country, "NOT_TAXED"))
    assert (r.gross, r.tds, r.social_security, r.total_deductions, r.net_pay) == (D("1100"), D("100.00"), D("50.00"), D("150.00"), D("950.00"))
    assert r.overtime_tax["applied"] == "NOT_TAXED" and r.overtime_tax["overtimeIncomeTax"] == "0"


def test_combine_leaves_other_cases_as_ordinary_pay():
    """No mode (manual items, country overtime engines) or no overtime: one plain calculation, overtime counted like any pay. Any other
    country (here Trinidad and a code with no calculator of its own) takes its income tax from `tds`."""
    from app.modules.payroll.engine.resolver import _calculate_with_overtime_treatment
    plain = _calculate_with_overtime_treatment(_FakeStrategy(), _ctx("IN", None))
    assert (plain.tds, plain.social_security, plain.overtime_tax) == (D("110.00"), D("55.00"), None)
    none = _calculate_with_overtime_treatment(_FakeStrategy(), _ctx("IN", "INCOME_TAX_ONLY", overtime=D("0")))
    assert none.overtime_tax is None and none.tds == D("100.00")
    for country in ("TT", "ZZ"):
        r = _calculate_with_overtime_treatment(_FakeStrategy(), _ctx(country, "INCOME_TAX_ONLY"))
        assert (r.social_security, r.tds, r.net_pay) == (D("50.00"), D("110.00"), D("940.00")) and r.overtime_tax["applied"] == "INCOME_TAX_ONLY"


def test_every_income_tax_field_named_exists_on_the_result():
    from app.modules.payroll.engine import resolver as R
    from app.modules.payroll.engine.base import PayrollResult
    have = set(PayrollResult.__dataclass_fields__)
    for country, spec in {**R.OVERTIME_INCOME_TAX_FIELDS, "*": R._DEFAULT_INCOME_TAX}.items():
        amount = spec["amount"]
        names = [amount] if isinstance(amount, str) else [amount[0]] + ([amount[1][1:]] if amount[1].startswith("-") else [])
        names += [*spec.get("copy", ()), *spec.get("totals", ()), *spec.get("records", {})]
        assert set(names) <= have, (country, set(names) - have)


class _TotalsStrategy:
    """Sweden / Switzerland / Italy shape: income tax inside a combined employee total, sometimes inside a result record."""
    def calculate(self, ctx):
        from app.modules.payroll.engine.base import PayrollResult
        tax, contribution = ctx.gross * D("0.30"), ctx.gross * D("0.07")
        total = tax + contribution
        return PayrollResult(gross=ctx.gross, basic=ctx.basic, overtime=ctx.overtime, total_deductions=total, net_pay=ctx.gross - total,
                             se_preliminary_tax=tax, se_employee_total=total,
                             ch_employee_total=total, ch_result={"ch_qst_total": tax, "ch_employee_total": total, "ch_ahv_employee": contribution},
                             it_irpef=tax + D("5"), it_irpef_refund=D("5"), it_employee_total=total,
                             it_ytd_after={"it_irpef": [ctx.gross, tax], "it_inps_base": [ctx.gross, D("0")]})


@pytest.mark.parametrize("country", ["SE", "CH", "IT"])
def test_combine_moves_income_tax_inside_combined_totals(country):
    from app.modules.payroll.engine.resolver import _calculate_with_overtime_treatment
    r = _calculate_with_overtime_treatment(_TotalsStrategy(), _ctx(country, "INCOME_TAX_ONLY"))
    # regular 1,000: tax 300 + contribution 70; overtime 100 adds 30 of tax only
    assert r.overtime_tax["overtimeIncomeTax"] == "30.00" and r.total_deductions == D("400.00") and r.net_pay == D("700.00")
    total = {"SE": r.se_employee_total, "CH": r.ch_employee_total, "IT": r.it_employee_total}[country]
    assert total == D("400.00")
    if country == "SE":
        assert r.se_preliminary_tax == D("330.00")
    if country == "CH":
        assert r.ch_result == {"ch_qst_total": D("330.00"), "ch_employee_total": D("400.00"), "ch_ahv_employee": D("70.00")}
    if country == "IT":
        assert r.it_irpef == D("335.00") and r.it_ytd_after == {"it_irpef": [D("1100"), D("330.00")], "it_inps_base": [D("1000"), D("0")]}


def test_policy_saves_the_income_tax_switch(db, organization):
    from app.modules.payroll.policy.schemas import PayrollPolicyResponse
    from app.modules.payroll.policy.service import get_active_policy
    out = lambda: PayrollPolicyResponse.model_validate(get_active_policy(db, organization.id)).model_dump(by_alias=True)["overtimeRule"]
    assert out()["overtimeIncomeTax"] is True                                        # default: income tax only
    _policy(db, organization, overtimeIncomeTax=False)
    assert out()["overtimeIncomeTax"] is False
    _policy(db, organization, enabled=True)                                          # another field: the switch is kept
    assert out()["overtimeIncomeTax"] is False


def test_policy_lists_the_currencies_the_overtime_rate_is_entered_in(db, organization, monkeypatch):
    """One row per payroll currency of the org's policy-path countries; a country whose engine owns overtime is left out, and a country
    whose pack sets a legal multiplier is listed as following the law."""
    from app.modules.billing.models import OrganizationJurisdiction
    from app.modules.payroll import overtime_service
    from app.modules.payroll.policy.schemas import PayrollPolicyResponse
    from app.modules.payroll.policy.service import get_active_policy, overtime_rate_currencies
    for code in ("UK", "HK", "ZA"):
        db.add(OrganizationJurisdiction(organization_id=organization.id, country_code=code, status="ACTIVE"))
    db.commit()
    monkeypatch.setattr(overtime_service, "_pack_rate_map", lambda db, c, on: ZA_ROWS if c == "ZA" else {})
    rows = {r["currency"]: r for r in overtime_rate_currencies(db, organization.id, "IN")}
    assert rows["INR"] == {"currency": "INR", "countries": ["IN"], "lawCountries": []}
    assert rows["GBP"]["countries"] == ["UK"] and rows["ZAR"] == {"currency": "ZAR", "countries": [], "lawCountries": ["ZA"]}
    assert "HKD" not in rows
    out = PayrollPolicyResponse.model_validate(get_active_policy(db, organization.id)).model_dump(by_alias=True)
    assert {r["currency"] for r in out["overtimeRateCurrencies"]} >= {"GBP", "ZAR"}         # + the test org's own country
    assert out["overtimeRule"]["overtimeHourlyRates"] == {}


@pytest.mark.parametrize("country,currency", [("UK", "GBP"), ("US", "USD"), ("CA", "CAD"), ("AU", "AUD"), ("FR", "EUR")])
def test_real_engines_take_overtime_into_income_tax_only(db, organization, country, currency, request):
    """The real UK / US / Canada / Australia calculations: NI, Social Security + Medicare, CPP + EI and so on are exactly as without
    overtime; only income tax rises, and net pay rises by the overtime less that tax. Switch off: income tax does not move either."""
    # A realistic employee for each country: Canada (and the US) calculate by province / state, so one is always set (CI shard 3 once
    # saw 0 overtime for a Canada employee with none, which never reproduced locally).
    where = {"CA": {"work_state": "ON", "pay_frequency": "Monthly"}, "US": {"work_state": "TX", "pay_frequency": "Monthly"}}.get(country, {})
    if country == "CA":
        request.getfixturevalue("ca_zero_provincial_brackets")      # the test DB has no provincial tables; federal tax still moves
    e = _employee(db, organization, ctc="60000", country=country, **where); _attend(db, organization, e, [(date(2026, 1, 5), 13)])
    _policy(db, organization, enabled=False, overtimeHourlyRates={currency: "20"})
    base = _preview(db, organization, e, country)
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeHourlyRates={currency: "20"})
    paid = _preview(db, organization, e, country)
    # On failure, show why: the overtime working (status, rate, units) and any warnings, not just "0 != 100".
    why = {k: paid.get(k) for k in ("overtimeCalculation", "overtimeLabel", "warnings", "blocked", "blockedReasonCode", "blockedReasonMessage")}
    assert _ot(paid) == D("100.00"), why
    assert paid["monthlyContributions"] == base["monthlyContributions"]
    extra_tax = D(str(paid["monthlyTax"])) - D(str(base["monthlyTax"]))
    assert extra_tax > 0 and D(str(paid["overtimeCalculation"]["tax"]["overtimeIncomeTax"])) == extra_tax
    assert D(str(paid["monthlyNet"])) - D(str(base["monthlyNet"])) == D("100") - extra_tax
    _policy(db, organization, overtimeIncomeTax=False)
    untaxed = _preview(db, organization, e, country)
    assert untaxed["monthlyTax"] == base["monthlyTax"] and untaxed["monthlyContributions"] == base["monthlyContributions"]
    assert D(str(untaxed["monthlyNet"])) - D(str(base["monthlyNet"])) == D("100")


def test_run_payslip_matches_preview_and_freezes_the_tax_treatment(db, organization):
    """The payslip a run saves (gross, TDS, net, the overtime line) is the preview's, and its overtime facts record what was applied."""
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun
    from app.modules.payroll.overtime_service import overtime_line_label
    e = _employee(db, organization, ctc="1800000"); _attend(db, organization, e, [(date(2026, 1, 5), 13)])
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=30, overtimeHourlyRates=RATE)
    row = _preview(db, organization, e)
    run = PayrollRun(organization_id=organization.id, run_code="OT-1", period_label="Jan 2026", period_start=PS, period_end=PE, pay_date=PE, status="Draft")
    db.add(run); db.commit()
    values = service._compute_payslip_values(db, run, e, *service._resolve_effective_rate_inputs(
        db, organization.id, "IN", PE, service._org_uses_canonical_tax_pack(db, organization.id))[:2], "IN")
    assert D(str(values["overtime"])) == D("1250.00")
    assert D(str(values["gross_pay"])) == D(str(row["monthlyGross"])) and D(str(values["net_pay"])) == D(str(row["monthlyNet"]))
    facts = values["tax_rule_snapshot"]["overtime_calculation"]
    assert facts["tax"]["applied"] == "INCOME_TAX_ONLY" and facts["tax"]["overtimeIncomeTax"] == "260.00"
    assert overtime_line_label(facts) == "Overtime — 5 h × 250.00 (income tax only)"


# ── Reports: income-tax reports see the pay income tax saw; contribution reports never see policy overtime ──

def _slip(applied=None, gross="51250", overtime="1250", **kw):
    from types import SimpleNamespace
    snap = {"overtime_calculation": {"tax": {"applied": applied, "overtime": overtime}}} if applied else None
    return SimpleNamespace(gross_pay=D(gross), overtime=D(overtime), tax_rule_snapshot=snap, **kw)


def test_report_pay_helpers_follow_the_frozen_treatment():
    from app.modules.payroll.overtime_service import contribution_pay, income_tax_pay
    assert (income_tax_pay(_slip("INCOME_TAX_ONLY")), contribution_pay(_slip("INCOME_TAX_ONLY"))) == (D("51250"), D("50000"))
    assert (income_tax_pay(_slip("NOT_TAXED")), contribution_pay(_slip("NOT_TAXED"))) == (D("50000"), D("50000"))
    # before the treatment existed, manual items, overtime counted as ordinary pay: gross everywhere
    for item in (_slip(None), _slip("ORDINARY_PAY")):
        assert income_tax_pay(item) == contribution_pay(item) == D("51250")


def test_canada_t4_income_box_leaves_out_untaxed_overtime():
    from app.modules.payroll.ca_reports import _income_tax_money
    assert _income_tax_money([_slip("NOT_TAXED"), _slip("INCOME_TAX_ONLY")]) == 101250.0


def test_trinidad_rows_split_paye_wages_and_nis_earnings(db, organization):
    from app.modules.payroll import service
    e = _employee(db, organization, country="TT")
    slip = _slip("INCOME_TAX_ONLY", employee_id=e.id, employee_name=e.name, tds=D("0"), professional_tax=D("0"),
                 social_security=D("0"), employer_social_security=D("0"))
    row = service._tt_employee_rows(db, [slip])[0]
    assert row["salaryWages"] == 51250.0 and row["contributionPay"] == 50000.0


def test_part_timer_overtime_follows_the_threshold_setting(db, organization):
    """Attendance phase 2: a Part Time employee (4 h category) working 6 h gets no overtime by default (8 h standard day) and 2 h when
    the policy says overtime starts after each category's expected hours. The setting is saved, audited and validated."""
    import pytest
    from pydantic import ValidationError
    from app.modules.payroll.policy.schemas import OvertimeRuleUpdate
    from app.modules.payroll.policy.service import get_active_policy
    p = get_active_policy(db, organization.id)
    pt = next((c for c in p.employee_categories if c.category == "part_time"), None)
    if pt is None:
        pytest.skip("no Part Time category on the default policy")
    pt.expected_hours = 4; db.commit()
    e = _employee(db, organization, employment_type="part_time"); _attend(db, organization, e, [(date(2026, 1, 5), 6)])
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE)
    assert get_active_policy(db, organization.id).overtime_rule.threshold_source == "standard_day"
    assert _ot(_preview(db, organization, e)) == 0
    _policy(db, organization, thresholdSource="category_hours")
    assert get_active_policy(db, organization.id).overtime_rule.threshold_source == "category_hours"
    assert _ot(_preview(db, organization, e)) == D("500.00")                       # 2 h x 250
    with pytest.raises(ValidationError):
        OvertimeRuleUpdate(thresholdSource="weekly")


# ── Short days review (attendance phase 3) ──

def _minimum(db, org, category="full_time", hours=4, required=None):
    from app.modules.payroll.policy.schemas import PayrollPolicyUpdate
    from app.modules.payroll.policy.service import get_active_policy, update_policy
    p = get_active_policy(db, org.id)
    next(c for c in p.employee_categories if c.category == category).minimum_hours = hours
    db.commit()
    if required is not None:
        update_policy(db, p.id, PayrollPolicyUpdate(shortDayChoiceRequired=required), org.id)
    db.info.pop("_short_day_policy", None)


def test_hours_worked_decide_the_day_and_an_admin_override_wins(db, organization):
    """Half-day rule (2026-12-31), Full Time 8 h / minimum 4 h / 10 min grace: 8 h = full day, 6 h = half a day unpaid, 3 h (under the
    minimum) = a whole day unpaid, all automatic. An admin override wins (full / half / unpaid); clearing it brings the rule back;
    raising the hours to a full day ends the deduction."""
    import pytest
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import short_days as S
    from app.modules.payroll.models import PayrollAttendanceRecord
    _minimum(db, organization)
    e = _employee(db, organization)
    _attend(db, organization, e, [(date(2026, 1, 5), 3), (date(2026, 1, 6), 8), (date(2026, 1, 7), 6)])
    listed = S.list_short_days(db, organization.id, PS, PE)
    assert [(i["date"], i["workedMinutes"], i["result"], i["unpaidDays"], i["choice"]) for i in listed["items"]] == [
        ("2026-01-05", 180, "below_minimum", 1.0, None), ("2026-01-07", 360, "half", 0.5, None)]
    assert listed["pending"] == 0 and listed["choiceRequired"] is False
    assert listed["items"][0]["rule"] == "Full day: 8 h or more (10 min grace) · Half day: 4 h to under 8 h · Under 4 h: absent"
    row = _preview(db, organization, e)
    assert row["unpaidLeaveDays"] == D("1.5")
    assert row["shortDaysNote"] == "Deducted from hours worked: 1 half day and 1 day below the half-day hours."
    for choice, unpaid in (("full", D("0.5")), ("half", 1), ("unpaid", D("1.5")), (None, D("1.5"))):
        S.decide_short_days(db, organization.id, None, [{"employeeId": e.id, "date": "2026-01-05", "choice": choice}], "left early")
        assert _preview(db, organization, e)["unpaidLeaveDays"] == unpaid, choice
    S.decide_short_days(db, organization.id, None, [{"employeeId": e.id, "date": "2026-01-05", "choice": "full"}])
    assert "1 changed by an admin" in _preview(db, organization, e)["shortDaysNote"]
    db.query(PayrollAttendanceRecord).filter_by(employee_id=e.id, date=date(2026, 1, 5)).one().hours = "8"; db.commit()
    assert _preview(db, organization, e)["unpaidLeaveDays"] == D("0.5")
    assert [i["date"] for i in S.list_short_days(db, organization.id, PS, PE)["items"]] == ["2026-01-07"]
    with pytest.raises(BadRequestException):
        S.decide_short_days(db, organization.id, None, [{"employeeId": e.id, "date": "2026-01-05", "choice": "quarter"}])


def test_missing_clock_time_is_incomplete_until_decided(db, organization):
    """Bug 2 (2027-01-01): a present day with only a check-in (or only a check-out) and no hours is Incomplete: not paid or deducted by
    itself, listed in Day overrides as waiting for a decision, and deducted as the admin decides (or by the rule once the time is
    entered). Both times, hours typed in, or plain "present" are never incomplete; today's open clock-in is not incomplete yet."""
    from app.modules.payroll import attendance_calc as calc
    from app.modules.payroll import short_days as S
    from app.modules.payroll.models import PayrollAttendanceRecord
    e = _employee(db, organization)
    for d, cin, cout in ((date(2026, 1, 7), "09:00", None), (date(2026, 1, 8), None, "18:00"), (date(2026, 1, 9), None, None)):
        db.add(PayrollAttendanceRecord(organization_id=organization.id, employee_id=e.id, date=d, status="present", check_in=cin, check_out=cout))
    db.commit()
    listed = S.list_short_days(db, organization.id, PS, PE)
    assert [(i["date"], i["result"], i["missingClock"], i["unpaidDays"]) for i in listed["items"]] == [
        ("2026-01-07", "incomplete", "check_out", 0.0), ("2026-01-08", "incomplete", "check_in", 0.0)]
    assert listed["incomplete"] == 2 and listed["choiceRequired"] is True
    row = _preview(db, organization, e)
    assert row["unpaidLeaveDays"] == 0
    assert row["shortDaysNote"] == "2 days with a missing clock time not deducted: decide them in Attendance > Day overrides."
    S.decide_short_days(db, organization.id, None, [{"employeeId": e.id, "date": "2026-01-07", "choice": "half"},
                                                    {"employeeId": e.id, "date": "2026-01-08", "choice": "unpaid"}], "no check-out")
    assert _preview(db, organization, e)["unpaidLeaveDays"] == D("1.5")
    assert S.list_short_days(db, organization.id, PS, PE)["incomplete"] == 0
    S.decide_short_days(db, organization.id, None, [{"employeeId": e.id, "date": "2026-01-07", "choice": None},
                                                    {"employeeId": e.id, "date": "2026-01-08", "choice": None}])
    db.query(PayrollAttendanceRecord).filter_by(employee_id=e.id, date=date(2026, 1, 7)).one().hours = "5"; db.commit()
    assert [(i["date"], i["result"]) for i in S.list_short_days(db, organization.id, PS, PE)["items"]] == [
        ("2026-01-07", "half"), ("2026-01-08", "incomplete")]
    rec = lambda **kw: PayrollAttendanceRecord(status="present", **kw)
    assert calc.missing_clock(rec(check_in="09:00", check_out="17:00")) is None
    assert calc.missing_clock(rec(check_in="09:00", hours="8")) is None
    assert calc.missing_clock(rec()) is None
    assert calc.missing_clock(PayrollAttendanceRecord(status="absent", check_in="09:00")) is None
    day = date(2026, 1, 7)
    assert calc.day_cell(rec(check_in="09:00"), day, today=date(2026, 1, 20))["code"] == "IN"
    assert calc.day_cell(rec(check_in="09:00"), day, today=day)["code"] == "P", "today's open clock-in is not incomplete yet"


def test_half_day_tick_and_off_days_follow_the_rule(db, organization):
    """The admin's Half day tick is half a day unpaid whatever the hours; a short day worked on a weekly off is never deducted."""
    from app.modules.payroll import short_days as S
    from app.modules.payroll.models import PayrollAttendanceRecord
    e = _employee(db, organization)
    _attend(db, organization, e, [(date(2026, 1, 5), 9), (date(2026, 1, 10), 2)])          # Mon 9 h, Sat 2 h
    db.query(PayrollAttendanceRecord).filter_by(employee_id=e.id, date=date(2026, 1, 5)).one().is_half_day = True; db.commit()
    # The Saturday is holiday / off-day work (Bug 3): never deducted, so not in Day overrides.
    assert [(i["date"], i["result"]) for i in S.list_short_days(db, organization.id, PS, PE)["items"]] == [("2026-01-05", "half")]
    assert _preview(db, organization, e)["unpaidLeaveDays"] == D("0.5")


def _save_day(db, org, emp, day, hours, off_day_pay=None):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import BulkAttendanceRequest
    rec = {"employeeId": emp.id, "date": day.isoformat(), "status": "present", "hours": str(hours)}
    if off_day_pay is not None:
        rec["offDayPay"] = off_day_pay
    return service.bulk_save_attendance(db, BulkAttendanceRequest(records=[rec]), org.id)


def test_holiday_work_marked_ot_is_paid_as_a_full_or_half_day(db, organization):
    """Bug 3 refactor (2027-01-01): work on a weekly off (Sat 10 Jan) or public holiday is Normal by default (nothing extra, and its hours
    are never hourly overtime, daily or weekly). Marked OT - Full day in bulk attendance it earns one day's salary (monthly gross / 30),
    OT - Half day half of that, on its own payslip line; never hours x the hourly rate."""
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollAttendanceRecord
    e = _employee(db, organization)                                            # 600000 a year = 50000 a month, 1666.67 a day
    _attend(db, organization, e, [(date(2026, 1, d), 8) for d in range(5, 10)])   # Mon-Fri 8 h = a full 40 h week
    _policy(db, organization, enabled=True, approvalRequired=False, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE,
            weeklyOvertimeEnabled=True)
    _save_day(db, organization, e, date(2026, 1, 10), 10)                      # Sat 10 h, not marked
    row = _preview(db, organization, e)
    assert _ot(row) == 0 and row["unpaidLeaveDays"] == 0, "off-day hours are never hourly overtime"
    assert "Holiday / weekly-off work: 1 day: 1 normal working day." in row["shortDaysNote"]

    _save_day(db, organization, e, date(2026, 1, 10), 10, "ot_full")
    assert db.query(PayrollAttendanceRecord).filter_by(employee_id=e.id, date=date(2026, 1, 10)).one().off_day_pay == "ot_full"
    row = _preview(db, organization, e)
    assert _ot(row) == D("1666.67")
    assert row["overtimeCalculation"]["offDayOt"]["days"] == "1"
    assert "Holiday / weekly-off OT (1 day × 1666.67)" in row["overtimeLabel"]
    assert "Holiday / weekly-off work: 1 day: 1 OT full day = 1,666.67." in row["shortDaysNote"]

    _save_day(db, organization, e, date(2026, 1, 10), 10, "ot_half")
    _save_day(db, organization, e, date(2026, 1, 11), 5, "ot_full")             # Sun 5 h, full day as chosen by the admin
    row = _preview(db, organization, e)
    assert _ot(row) == D("2500.00")                                            # 1.5 days x 50000 / 30
    assert "2 days: 1 OT full day, 1 OT half day = 2,500.00" in row["shortDaysNote"]
    earnings, _deductions = service.payslip_line_items_coded({"basicPay": 1, "hra": 0, "specialAllowance": 0, "overtime": 2500.0,
                                                              "overtimeCalculation": row["overtimeCalculation"]}, "IN")
    assert [(code, label, amount) for code, label, amount in earnings if "overtime" in code] == [
        ("off_day_overtime", "Holiday / weekly-off OT (1.5 days × 1666.67)", 2500.0)]

    _save_day(db, organization, e, date(2026, 1, 9), 8, "ot_full")             # a working day: saved as normal
    assert db.query(PayrollAttendanceRecord).filter_by(employee_id=e.id, date=date(2026, 1, 9)).one().off_day_pay == "normal"


def test_holiday_work_ot_needs_overtime_on_and_is_locked_out_where_law_sets_the_rate(db, organization):
    """OT - Full / Half day is refused while overtime is off in the Policy, and for ZA / AE (legal holiday rate); with overtime off
    nothing extra is paid even for a day saved earlier as OT. Full / Half / Unpaid overrides are refused for such a day."""
    import pytest
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import short_days as S
    e = _employee(db, organization)
    _policy(db, organization, enabled=False, overtimeHourlyRates=RATE)
    with pytest.raises(BadRequestException, match="Turn on overtime in Policy"):
        _save_day(db, organization, e, date(2026, 1, 10), 8, "ot_full")
    _policy(db, organization, enabled=True, approvalRequired=True, minimumOvertimeMinutes=0, overtimeHourlyRates=RATE)
    _save_day(db, organization, e, date(2026, 1, 10), 8, "ot_full")
    assert _ot(_preview(db, organization, e)) == D("1666.67"), "the admin's OT choice is the approval"
    with pytest.raises(BadRequestException, match="never deducted"):
        S.decide_short_days(db, organization.id, None, [{"employeeId": e.id, "date": "2026-01-10", "choice": "unpaid"}])
    _policy(db, organization, enabled=False)
    assert _ot(_preview(db, organization, e)) == 0
    za = _employee(db, organization, code="Z1", country="ZA")
    _policy(db, organization, enabled=True)
    with pytest.raises(BadRequestException, match="legal holiday rate"):
        _save_day(db, organization, za, date(2026, 1, 10), 8, "ot_half")


def test_day_overrides_lock_with_the_run_and_never_hold_approval(db, organization):
    import pytest
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import short_days as S
    _minimum(db, organization, required=True)
    e = _employee(db, organization); _attend(db, organization, e, [(date(2026, 1, 5), 2)])
    run = _locked_run(db, organization, e, "Review", (PS, PE), code="SD-1")
    assert S.list_short_days(db, organization.id, PS, PE)["choiceRequired"] is False
    assert S.pending_for_run(db, run) == [], "every deducted day already has a result: nothing waits for a choice"
    locked = _locked_run(db, organization, e, "Approved", (date(2026, 2, 1), date(2026, 2, 28)), code="SD-2")
    _attend(db, organization, e, [(date(2026, 2, 2), 1)])
    items = S.list_short_days(db, organization.id, date(2026, 2, 1), date(2026, 2, 28))["items"]
    assert items and items[0]["locked"] is True and locked.id
    with pytest.raises(BadRequestException):
        S.decide_short_days(db, organization.id, None, [{"employeeId": e.id, "date": "2026-02-02", "choice": "full"}])



# ── Working hours come from (Plan C, 2026-12-29) ──

def _part_time(db, org, expected=4, minimum=2):
    import pytest
    from app.modules.payroll.policy.service import get_active_policy
    p = get_active_policy(db, org.id)
    pt = next((c for c in p.employee_categories if c.category == "part_time"), None)
    if pt is None:
        pytest.skip("no Part Time category on the default policy")
    pt.expected_hours, pt.minimum_hours = expected, minimum
    db.commit()
    db.info.pop("_short_day_policy", None)


def test_working_hours_switch_decides_the_day(db, organization):
    """A Part Time employee (4 h day, 2 h minimum) works 3 h. On Standard working day (8 h, minimum 4 h) that is under the minimum (a
    whole day unpaid); on Employee categories it is a half day; with a 2 h 30 min standard minimum it is a half day."""
    from app.modules.payroll import short_days as S
    from app.modules.payroll.policy.schemas import PayrollPolicyUpdate
    from app.modules.payroll.policy.service import get_active_policy, update_policy
    _part_time(db, organization)
    e = _employee(db, organization, employment_type="part_time"); _attend(db, organization, e, [(date(2026, 1, 5), 3)])
    result = lambda: [(i["date"], i["result"], i["minimumMinutes"]) for i in S.list_short_days(db, organization.id, PS, PE)["items"]]
    assert result() == [("2026-01-05", "below_minimum", 240)] and _preview(db, organization, e)["unpaidLeaveDays"] == 1
    _policy(db, organization, thresholdSource="category_hours")
    assert result() == [("2026-01-05", "half", 120)] and _preview(db, organization, e)["unpaidLeaveDays"] == D("0.5")
    _policy(db, organization, thresholdSource="standard_day")
    update_policy(db, get_active_policy(db, organization.id).id, PayrollPolicyUpdate(standardMinimumMinutes=150), organization.id)
    assert result() == [("2026-01-05", "half", 150)], "3 h is above a 2 h 30 min standard minimum"


def test_run_preview_deducts_half_days_and_the_switch_picks_the_hours(db, organization):
    """7 h and 7 h 30 on an 8 h standard day (above the 4 h minimum, beyond the 10 min grace) are half days: 1 day unpaid, and the old
    "hours short, not deducted" note is gone. A Part Time employee working 4 h: a half day on the 8 h standard day, a full day on
    Employee categories (their own 4 h)."""
    e = _employee(db, organization); _attend(db, organization, e, [(date(2026, 1, 5), 7), (date(2026, 1, 6), "7.5"), (date(2026, 1, 7), 8)])
    before = _preview(db, organization, e)
    assert before["hoursShortfall"] is None and before["unpaidLeaveDays"] == 1
    assert before["shortDaysNote"] == "Deducted from hours worked: 2 half days."
    _part_time(db, organization)
    p = _employee(db, organization, code="O2", employment_type="part_time"); _attend(db, organization, p, [(date(2026, 1, 5), 4)])
    assert _preview(db, organization, p)["unpaidLeaveDays"] == D("0.5")                 # 4 h against the 8 h standard day
    _policy(db, organization, thresholdSource="category_hours")
    assert _preview(db, organization, p)["unpaidLeaveDays"] == 0 and _preview(db, organization, p)["shortDaysNote"] is None


def test_weekly_overtime_on_the_standard_day_ignores_category_weekly_hours():
    from types import SimpleNamespace as NS
    from app.modules.payroll.overtime_service import _thresholds
    cat = NS(category="part_time", expected_hours=4, expected_weekly_hours=20, working_days=5)
    ctx = lambda source: {"_rule_row": NS(threshold_source=source, weekly_overtime_enabled=True), "_policy": NS(employee_categories=[cat]),
                          "standardDayMinutes": 480}
    assert _thresholds(ctx("standard_day"), "part_time")["weekly_threshold_minutes"] == 480 * 5
    assert _thresholds(ctx("category_hours"), "part_time")["weekly_threshold_minutes"] == 20 * 60
    assert _thresholds(ctx("category_hours"), "part_time")["threshold_day_minutes"] == 240
