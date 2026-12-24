"""
tests/test_us_federal_deposit_schedule.py
---------------------------------------------
Coverage for service.calculate_us_federal_deposit_schedule (ZP-TAX-US-
2026-001 §3.5, gap-closure 2026-09-12) — org-scoped (no employee_id) IRS
federal deposit/filing calendar: depositor status, deposit due date,
$100,000 next-day rule, $500 FUTA deposit trigger, and the Form W-2/W-3
January 31 deadline.

Weekday facts used below (2026-01-01 is a Thursday):
  2026-01-07 Wed, 2026-01-08 Thu, 2026-01-09 Fri,
  2026-01-10 Sat, 2026-01-11 Sun, 2026-01-12 Mon, 2026-01-13 Tue.
  2027-01-31 is a Sunday (365-day 2026 pushes 2027-01-01 to Friday).
"""
from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.payroll import service


def test_deposit_schedule_rejects_negative_lookback_liability(db, organization):
    with pytest.raises(BadRequestException):
        service.calculate_us_federal_deposit_schedule(db, organization.id, Decimal("-1"), date(2026, 3, 10))


def test_deposit_schedule_rejects_negative_optional_liabilities(db, organization):
    with pytest.raises(BadRequestException):
        service.calculate_us_federal_deposit_schedule(
            db, organization.id, Decimal("10000"), date(2026, 3, 10), accumulated_undeposited_liability=Decimal("-1"),
        )
    with pytest.raises(BadRequestException):
        service.calculate_us_federal_deposit_schedule(
            db, organization.id, Decimal("10000"), date(2026, 3, 10), quarterly_futa_liability=Decimal("-1"),
        )


def test_monthly_depositor_at_or_below_threshold_due_15th_of_next_month(db, organization):
    result = service.calculate_us_federal_deposit_schedule(db, organization.id, Decimal("50000"), date(2026, 3, 10))
    assert result["depositor_status"] == "MONTHLY"
    # April 15, 2026 is a Wednesday -- no weekend adjustment needed here.
    assert result["deposit_due_date"] == date(2026, 4, 15)


def test_semiweekly_depositor_above_threshold(db, organization):
    result = service.calculate_us_federal_deposit_schedule(db, organization.id, Decimal("50000.01"), date(2026, 3, 10))
    assert result["depositor_status"] == "SEMIWEEKLY"


@pytest.mark.parametrize("payday", [date(2026, 1, 7), date(2026, 1, 8), date(2026, 1, 9)])
def test_semiweekly_wed_thu_fri_payday_due_following_wednesday(db, organization, payday):
    result = service.calculate_us_federal_deposit_schedule(db, organization.id, Decimal("60000"), payday)
    assert result["depositor_status"] == "SEMIWEEKLY"
    assert result["deposit_due_date"] == date(2026, 1, 14)


@pytest.mark.parametrize("payday", [date(2026, 1, 10), date(2026, 1, 11), date(2026, 1, 12), date(2026, 1, 13)])
def test_semiweekly_sat_sun_mon_tue_payday_due_following_friday(db, organization, payday):
    result = service.calculate_us_federal_deposit_schedule(db, organization.id, Decimal("60000"), payday)
    assert result["depositor_status"] == "SEMIWEEKLY"
    assert result["deposit_due_date"] == date(2026, 1, 16)


def test_next_day_rule_not_triggered_when_absent_or_below_threshold(db, organization):
    absent = service.calculate_us_federal_deposit_schedule(db, organization.id, Decimal("10000"), date(2026, 3, 10))
    assert absent["next_day_rule_triggered"] is False
    assert absent["next_day_deposit_due_date"] is None

    below = service.calculate_us_federal_deposit_schedule(
        db, organization.id, Decimal("10000"), date(2026, 3, 10), accumulated_undeposited_liability=Decimal("99999.99"),
    )
    assert below["next_day_rule_triggered"] is False


def test_next_day_rule_triggered_at_or_above_threshold(db, organization):
    result = service.calculate_us_federal_deposit_schedule(
        db, organization.id, Decimal("10000"), date(2026, 1, 8), accumulated_undeposited_liability=Decimal("100000"),
    )
    assert result["next_day_rule_triggered"] is True
    assert result["next_day_deposit_due_date"] == date(2026, 1, 9)  # next banking day after a Thursday payday


def test_futa_deposit_required_only_above_threshold(db, organization):
    at_threshold = service.calculate_us_federal_deposit_schedule(
        db, organization.id, Decimal("10000"), date(2026, 3, 10), quarterly_futa_liability=Decimal("500"),
    )
    assert at_threshold["futa_deposit_required"] is False
    above = service.calculate_us_federal_deposit_schedule(
        db, organization.id, Decimal("10000"), date(2026, 3, 10), quarterly_futa_liability=Decimal("500.01"),
    )
    assert above["futa_deposit_required"] is True
    absent = service.calculate_us_federal_deposit_schedule(db, organization.id, Decimal("10000"), date(2026, 3, 10))
    assert absent["futa_deposit_required"] is None


def test_form_w2_w3_deadline_adjusted_for_weekend(db, organization):
    result = service.calculate_us_federal_deposit_schedule(db, organization.id, Decimal("10000"), date(2026, 6, 1))
    # 2027-01-31 is a Sunday -> pushed to Monday 2027-02-01.
    assert result["form_w2_w3_deadline"] == date(2027, 2, 1)


# ── US reports P1 (2026-12-24): calendar, settings and deposit records used by the US returns ──

def test_us_reports_due_dates_move_past_weekends_and_federal_holidays():
    from app.modules.payroll import us_reports as u

    assert u.quarter_range(2026, 3) == (date(2026, 7, 1), date(2026, 9, 30))
    assert u.quarter_range(2026, 4) == (date(2026, 10, 1), date(2026, 12, 31))
    # 941 Q3: 31 Oct 2026 is a Saturday -> Monday 2 Nov (the specimen's due date); Q4 -> 1 Feb 2027.
    assert u.form_941_due_date(2026, 3) == date(2026, 11, 2)
    assert u.form_941_due_date(2026, 4) == date(2027, 2, 1)
    assert u.annual_due_date(2026) == date(2027, 2, 1)
    holidays = u.federal_holidays(2026)
    assert {date(2026, 7, 3), date(2026, 11, 26), date(2026, 12, 25), date(2026, 6, 19), date(2026, 9, 7)} <= holidays
    # Semiweekly: Friday paydays -> following Wednesday (specimen Schedule B), Monday payday -> Friday.
    assert u.semiweekly_deposit_due(date(2026, 7, 10)) == date(2026, 7, 15)
    assert u.semiweekly_deposit_due(date(2026, 11, 27)) == date(2026, 12, 2)
    assert u.semiweekly_deposit_due(date(2026, 7, 13)) == date(2026, 7, 17)
    # Wednesday 1 Jul payday: Friday 3 Jul is the observed holiday, so three business days end Wednesday 8 Jul.
    assert u.semiweekly_deposit_due(date(2026, 7, 1)) == date(2026, 7, 8)
    assert u.monthly_deposit_due(date(2026, 8, 21)) == date(2026, 9, 15)
    assert u.ssn_masked("123-45-4417") == "XXX-XX-4417" and u.ssn_masked("") == "Not recorded"


def test_us_reports_employer_settings_and_ein_refusal():
    from app.modules.payroll import us_reports as u

    ids = {"ein": "234567890", "state_tax_id": "12345678", "other_state_wh_accounts": "NY=111; nj = 222;",
           "deposit_schedule": "semiweekly", "agricultural_employer": "YES", "signatory_name": "Karen Doyle",
           "signatory_title": "Payroll Manager", "form_944_notice_date": "2026-01-15"}
    assert u.ein_value(ids) == "23-4567890"
    assert u.state_withholding_accounts(ids, "pa") == {"PA": "12345678", "NY": "111", "NJ": "222"}
    settings = u.employer_settings(ids)
    assert settings["depositSchedule"] == "SEMIWEEKLY" and settings["agriculturalEmployer"] is True
    assert settings["form944NoticeDate"] == "2026-01-15"
    assert u.signatory_line(settings) == "Karen Doyle, Payroll Manager"
    with pytest.raises(BadRequestException, match="EIN"):
        u.require_ein("Form 941", {})


def test_us_deposit_and_local_payment_records(db, organization):
    from app.modules.payroll import statutory_records as sr
    from app.modules.payroll import us_reports as u

    out = sr.record(db, organization.id, record_type="US_FEDERAL_DEPOSIT", period_key="2026-q3",
                    data={"form": "941", "amount": "4662.96", "paidDate": "2026-07-15", "liabilityDate": "2026-07-10",
                          "reference": "EFT-1"})
    assert out["active"][0]["periodKey"] == "2026-Q3"
    sr.record(db, organization.id, record_type="US_FEDERAL_DEPOSIT", period_key="2026-Q3",
              data={"form": "940", "amount": "210", "paidDate": "2026-10-20"})
    rows = sr.active_records(db, organization.id, "US_FEDERAL_DEPOSIT", "2026-Q3")
    assert u.deposits_total(u.federal_deposits(rows, "941")) == 4662.96
    assert u.deposits_total(u.federal_deposits(rows, "940")) == 210.0

    sr.record(db, organization.id, record_type="US_STATE_WH_DEPOSIT", period_key="2026-07",
              data={"state": "pa", "amount": "1054.20", "paidDate": "2026-08-14"})
    sr.record(db, organization.id, record_type="US_LOCAL_TAX_PAYMENT", period_key="2026-Q3",
              data={"psdCode": "461301", "taxType": "both", "amount": "1090.14", "paidDate": "2026-10-29"})
    assert sr.active_records(db, organization.id, "US_STATE_WH_DEPOSIT", "2026-07")[0].data["state"] == "PA"
    assert "usStates" in out["options"] and out["options"]["usStates"]["PA"] == "Pennsylvania"

    with pytest.raises(BadRequestException, match="2026-Q3"):
        sr.record(db, organization.id, record_type="US_FEDERAL_DEPOSIT", period_key="2026-07",
                  data={"amount": "1", "paidDate": "2026-07-15"})
    with pytest.raises(BadRequestException, match="state"):
        sr.record(db, organization.id, record_type="US_STATE_WH_DEPOSIT", period_key="2026-07",
                  data={"state": "ZZ", "amount": "1", "paidDate": "2026-08-14"})
    with pytest.raises(BadRequestException, match="PSD"):
        sr.record(db, organization.id, record_type="US_LOCAL_TAX_PAYMENT", period_key="2026-Q3",
                  data={"psdCode": "12", "amount": "1", "paidDate": "2026-10-29"})
    with pytest.raises(BadRequestException, match="future"):
        sr.record(db, organization.id, record_type="US_FEDERAL_DEPOSIT", period_key="2026-Q4",
                  data={"amount": "1", "paidDate": "2099-01-01"})
