"""Policy-driven overtime from attendance, for countries whose engine has no overtime path of its own.

Nothing statutory is typed in here. Two ways overtime is paid:
  * statutory: the country pack carries a legal overtime multiplier (ZA BCEA, AE Labour Law, or the generic ot_tier1_multiplier key);
    hourly = monthly base / divisor, x the multiplier, exactly as the law reads;
  * organisation rate (every other country): approved hours x the organisation's own overtime pay per hour, set in the Payroll Policy
    for the employee's payroll currency (Policy > Leave & Overtime). No Basic / HRA / DA / multiplier is involved.
When neither applies (no legal multiplier and no rate for the employee's currency) overtime is BLOCKED with a readiness row and never
assumed, converted from another currency or guessed. Overtime counts above the standard working day (daily) unless the pack sets its
own daily / weekly thresholds.

Pack keys read (all optional; a pack only gets them from its spec):
  ot_daily_threshold_hours        hours in a day above which overtime starts            (daily basis)
  ot_weekly_threshold_hours       hours in an ISO week above which overtime starts      (weekly basis)
  ot_tier1_multiplier             premium multiplier for the first overtime band
  ot_tier2_multiplier             premium multiplier above ot_tier2_after_weekly_hours
  ot_tier2_after_weekly_hours     weekly hours above which the second band applies
  ot_monthly_hours_divisor        monthly base / this = hourly rate   (FR: the pack's fr_fulltime_monthly_hours is used when absent)

Countries whose engine already computes overtime (or must not be touched) are listed in COUNTRY_MANAGED and are never computed here, so
overtime can't be counted twice.
"""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, Iterable, List, Optional

ZERO = Decimal("0")

# Each already has its own overtime handling (own work-record / event path) or is out of scope for this feature.
COUNTRY_MANAGED = {
    "SA": "Saudi Arabia engine: approved overtime hours input (sa_overtime_hours) priced by spec section 11 and checked against ctx.overtime (saudi labour.overtime_pay)",
    "SG": "attendance-based statutory minimum (singapore labour module)",
    "HK": "contractual rate on verified work-hours records (hong_kong_service.overtime_pay)",
    "MX": "weekly work records, overtime/Sunday premium (mexico_run_service)",
    "DE": "overtime work-record module with premium components (germany/overtime)",
    "JP": "approved attendance hours with statutory premium classification (japan engine)",
    "BE": "working-time module with signed premium rows (belgium/working_time)",
    "BR": "CLT art. 59 overtime in brazil labor module",
    "MY": "approved overtime events (my_overtime_events)",
    "PL": "overtime events (pl_overtime_events)",
    "NZ": "own named OVERTIME component",
}


def _dec(value) -> Optional[Decimal]:
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError, AttributeError):
        return None


def _hours_key(rate_map: dict, key: str) -> Optional[Decimal]:
    v = _dec((rate_map or {}).get(key))
    return v if v is not None and v > 0 else None



# Currencies paid in whole units (no minor unit): mirrors service._WHOLE_UNIT_CURRENCIES, the payslip rounding rule.
WHOLE_UNIT_CURRENCIES = frozenset({"JPY"})
MAX_HOURLY_RATE = Decimal("1000000")


def currency_places(currency: Optional[str]) -> int:
    return 0 if (currency or "").upper() in WHOLE_UNIT_CURRENCIES else 2


def clean_hourly_rates(value) -> dict:
    """Validate the policy's {currency: amount per hour} map -> {"INR": "250.00", "JPY": "1500"} (amount as text at the currency's
    precision). A blank amount drops that currency. Refused: a code that is not 3 letters, an amount that is not a number, zero or
    negative, above MAX_HOURLY_RATE, or with more decimals than the currency has (no silent rounding of what the organisation typed)."""
    if not isinstance(value, dict):
        raise ValueError("overtimeHourlyRates must be an object of {currency code: amount per hour}.")
    out = {}
    for code, raw in value.items():
        cur = str(code or "").strip().upper()
        if len(cur) != 3 or not cur.isalpha():
            raise ValueError(f"'{code}' is not a currency code (3 letters, e.g. INR, GBP).")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        if isinstance(raw, bool):
            raise ValueError(f"Overtime rate for {cur} must be a number.")
        amount = _dec(str(raw).replace(",", ""))
        if amount is None or not amount.is_finite():
            raise ValueError(f"Overtime rate for {cur} must be a number.")
        if amount <= 0:
            raise ValueError(f"Overtime rate for {cur} must be more than 0.")
        if amount > MAX_HOURLY_RATE:
            raise ValueError(f"Overtime rate for {cur} looks too high (max {MAX_HOURLY_RATE:,} per hour).")
        places = currency_places(cur)
        if -amount.normalize().as_tuple().exponent > places:
            raise ValueError(f"Overtime rate for {cur} can have at most {places} decimal place{'s' if places != 1 else ''}"
                             + (" (whole amounts only)." if places == 0 else "."))
        out[cur] = str(amount.quantize(Decimal(1).scaleb(-places)))
    return out


def policy_hourly_rate(policy_rule, currency: Optional[str]) -> Optional[Decimal]:
    """The organisation's overtime rate per hour for `currency`, or None when it has none (never another currency's rate)."""
    rates = getattr(policy_rule, "overtime_hourly_rates", None) or {}
    v = _dec(rates.get((currency or "").upper())) if isinstance(rates, dict) else None
    return v if v is not None and v > 0 else None


def _row_value(row):
    """A pack row's numeric value: flat_amount (hours, multipliers, divisors) else total."""
    v = getattr(row, "flat_amount", None)
    return v if v is not None else getattr(row, "total", row)


def pack_values(rate_map: dict) -> dict:
    """{key: value string} from engine rate rows (or plain values, for tests)."""
    return {k: _row_value(v) for k, v in (rate_map or {}).items()}


def normalize_pack(country: Optional[str], rate_map: dict) -> tuple:
    """(values, extras): the generic ot_* view of a country pack. ZA and AE keep their overtime values under their own keys; they are read
    here (never retyped): ZA za_bcea_overtime / sunday / public_holiday multipliers (flat_amount), AE ae_ot_* premiums (a fraction, so the
    multiplier is 1 + premium) with Basic hourly = Basic / ae_eos_day_divisor / ae_ot_hours_per_day. extras = {baseLock, sundayMultiplier,
    publicHolidayMultiplier}."""
    c = (country or "").upper()
    rows = rate_map or {}
    values = pack_values(rows)
    extras = {"baseLock": None, "sundayMultiplier": None, "publicHolidayMultiplier": None, "restDayScope": None}
    if c == "ZA":
        for src, dst in (("za_bcea_overtime_multiplier", "ot_tier1_multiplier"),):
            v = _dec(_row_value(rows[src])) if src in rows else None
            if v is not None and v > 0:
                values[dst] = str(v)
        for src, key in (("za_bcea_sunday_multiplier", "sundayMultiplier"), ("za_bcea_public_holiday_multiplier", "publicHolidayMultiplier")):
            v = _dec(_row_value(rows[src])) if src in rows else None
            extras[key] = v if v is not None and v > 0 else None
        extras["restDayScope"] = "sunday"        # BCEA: Sunday work (when Sunday is the employee's day off) and public holidays
    elif c == "AE":
        def frac(key):
            row = rows.get(key)
            v = _dec(getattr(row, "employee_rate_pct", None)) if row is not None else None
            return v
        ordinary, rest = frac("ae_ot_ordinary"), frac("ae_ot_rest_day")
        per_day = _dec(_row_value(rows["ae_ot_hours_per_day"])) if "ae_ot_hours_per_day" in rows else None
        day_div = _dec(_row_value(rows["ae_eos_day_divisor"])) if "ae_eos_day_divisor" in rows else None
        if ordinary is not None:
            values["ot_tier1_multiplier"] = str(1 + ordinary)
        if rest is not None:
            extras["sundayMultiplier"] = extras["publicHolidayMultiplier"] = 1 + rest
        if per_day is not None and per_day > 0:
            values["ot_daily_threshold_hours"] = str(per_day)
            if day_div is not None and day_div > 0:
                values["ot_monthly_hours_divisor"] = str(day_div * per_day)
        extras["restDayScope"] = "weekly_off"     # rest day = a weekly-off day of the Payroll Policy
        extras["baseLock"] = "basic"          # UAE overtime is paid on Basic Wage, never total Wage (uae/overtime.py, spec 11 / F6)
    return values, extras


def resolve_rule(country: Optional[str], rate_map: dict, policy_rule, standard_day_minutes: int, weekly_working_days: int = 5,
                 currency: Optional[str] = None, threshold_day_minutes: Optional[int] = None, threshold_label: Optional[str] = None,
                 weekly_threshold_minutes: Optional[int] = None) -> dict:
    """The overtime rule for a country: {configured, mode ('statutory' | 'organisation_rate'), source, basis, dailyThresholdMin,
    weeklyThresholdMin, tier1Multiplier, tier2Multiplier, tier2AfterWeeklyMin, divisor, divisorSource, hourlyRate, currency, decimals,
    reason, thresholdLabel}. configured=False carries the reason; nothing is guessed.

    Where the pack sets no thresholds of its own, overtime starts after `threshold_day_minutes` (the employee's category expected
    hours, when the Payroll Policy says so) or else the standard working day; `weekly_threshold_minutes` (Payroll Policy "also count
    weekly overtime") adds a weekly threshold on top, so the basis becomes "both" and no minute is paid twice."""
    c = (country or "").upper()
    cur = (currency or "").upper() or None
    rm, extras = normalize_pack(c, rate_map)
    daily = _hours_key(rm, "ot_daily_threshold_hours")
    weekly = _hours_key(rm, "ot_weekly_threshold_hours")
    p_mult = _hours_key(rm, "ot_tier1_multiplier")
    std = Decimal(int(standard_day_minutes or 480)) / 60
    places = currency_places(cur)

    source_parts = []
    flat_rate = None
    if p_mult is not None:
        mode = "statutory"
        mult1, mult2, after = p_mult, _hours_key(rm, "ot_tier2_multiplier"), _hours_key(rm, "ot_tier2_after_weekly_hours")
        source_parts.append("pack:ot_tier1_multiplier")
    else:
        flat_rate = policy_hourly_rate(policy_rule, cur)
        if flat_rate is None:
            return {"configured": False, "country": c, "currency": cur,
                    "reason": f"Overtime hourly rate not set for {cur or c or 'this currency'}: overtime for {c or 'this country'} is paid at the "
                              f"organisation's own rate per hour, and the Payroll Policy has no rate in {cur or 'this currency'}. Overtime is not "
                              "paid until it is set.",
                    "fixWhere": "Policy > Leave & Overtime > Overtime payment rate per hour"}
        mode = "organisation_rate"
        mult1, mult2, after = Decimal(1), None, None
        source_parts.append(f"policy:overtime_hourly_rates.{cur}")
        extras = {**extras, "baseLock": None}

    if daily is not None or weekly is not None:
        basis = "both" if (daily is not None and weekly is not None) else ("daily" if daily is not None else "weekly")
        d_thr, w_thr = daily, weekly
        source_parts.append("pack:thresholds")
        label = "the country's overtime hours"
    else:
        basis, w_thr = "daily", None
        if threshold_day_minutes:
            d_thr = Decimal(int(threshold_day_minutes)) / 60
            source_parts.append("policy:category expected hours")
            label = threshold_label or "the category's expected hours"
        else:
            d_thr = std
            source_parts.append("policy:standard working day")
            label = "Standard working day"
        if weekly_threshold_minutes:
            basis, w_thr = "both", Decimal(int(weekly_threshold_minutes)) / 60
            source_parts.append("policy:weekly hours")
    pack_weekly = weekly                                  # the statutory hourly divisor never follows the policy's own weekly hours

    divisor = divisor_source = None
    if mode == "statutory":
        divisor = _hours_key(rm, "ot_monthly_hours_divisor")
        divisor_source = "pack:ot_monthly_hours_divisor" if divisor is not None else None
        if divisor is None:
            divisor = _hours_key(rm, "fr_fulltime_monthly_hours")
            divisor_source = "pack:fr_fulltime_monthly_hours" if divisor is not None else None
        if divisor is None:
            weekly_std = (pack_weekly if pack_weekly is not None else std * Decimal(int(weekly_working_days or 5)))
            divisor = weekly_std * 52 / 12          # NOT rounded: 173.333..., so hourly = base x 12 / (weekly hours x 52) exactly
            divisor_source = "policy: weekly standard hours x 52 / 12"
    return {"configured": True, "country": c, "mode": mode, "source": "+".join(source_parts), "basis": basis,
            "dailyThresholdMin": int((d_thr * 60).to_integral_value()) if d_thr is not None else None,
            "weeklyThresholdMin": int((w_thr * 60).to_integral_value()) if w_thr is not None else None,
            "tier1Multiplier": mult1, "tier2Multiplier": mult2,
            "tier2AfterWeeklyMin": int((after * 60).to_integral_value()) if after is not None else None,
            "standardDayMin": int(standard_day_minutes or 480), "thresholdLabel": label,
            "divisor": divisor, "divisorSource": divisor_source, "hourlyRate": flat_rate, "currency": cur, "decimals": places,
            "baseLock": extras["baseLock"], "restDayScope": extras["restDayScope"],
            "sundayMultiplier": extras["sundayMultiplier"], "publicHolidayMultiplier": extras["publicHolidayMultiplier"]}


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def worked_minutes(record) -> Optional[int]:
    """Minutes worked (clock-out minus clock-in minus break, already stored as the record's decimal hours); None when not a worked day."""
    if (getattr(record, "status", "present") or "present") != "present":
        return None
    h = _dec(getattr(record, "hours", None))
    if h is None or h <= 0:
        return None
    return int((h * 60).to_integral_value())


def _premium(rule: dict, d: date, off: set, hol: set) -> tuple:
    """(multiplier, kind) when the pack pays the whole of day `d` at a rest-day / public-holiday rate, else (None, None)."""
    if d in hol and rule.get("publicHolidayMultiplier"):
        return rule["publicHolidayMultiplier"], "public_holiday"
    if rule.get("sundayMultiplier"):
        scope = rule.get("restDayScope")
        if (scope == "sunday" and d.weekday() == 6 and 6 in off) or (scope == "weekly_off" and d.weekday() in off):
            return rule["sundayMultiplier"], "rest_day"
    return None, None


def overtime_units(records: Iterable, rule: dict, minimum_minutes: int, period_start: date, period_end: date,
                   weekly_off_days: Optional[Iterable[int]] = None, holidays: Optional[Iterable[date]] = None,
                   holiday_work: Optional[Dict[date, bool]] = None) -> List[dict]:
    """Overtime per counting unit: [{unit: 'day'|'week', key: ISO date (day, or the week's Monday), workedMinutes, thresholdMinutes,
    tier1Minutes, tier2Minutes, [multiplier, premium]}] — only units at or above the policy minimum. Weekly units belong to the run containing the
    week's Sunday. Where the pack defines a rest-day / public-holiday multiplier (ZA, AE) the hours worked on such a day are one premium unit at
    that multiplier and are left out of the daily / weekly excess, so an hour is never paid twice.

    holiday_work (Bug 3, 2027-01-01): {date: explicit} for work on a public holiday / weekly off that Day overrides (explicit=True) or
    the Policy default (explicit=False) pays as overtime. Every hour of such a day is one unit (premium "holiday_work", at the normal
    overtime rate), left out of the daily / weekly excess like a premium day. An explicit choice is the approval (preApproved); a day
    paid by the default still needs approval when the policy asks for it. A pack premium day (ZA / AE) keeps its legal rate instead."""
    if not rule.get("configured"):
        return []
    per_day: Dict[date, int] = {}
    override: Dict[date, int] = {}                       # days whose record carries an overtime override (normally none)
    for r in records or []:
        m = worked_minutes(r)
        d = getattr(r, "date", None)
        if m is not None and d is not None:
            per_day[d] = per_day.get(d, 0) + m
            extra = getattr(r, "overtime_minutes", None)
            if extra is not None:
                override[d] = override.get(d, 0) + max(0, int(extra))
    minimum = int(minimum_minutes or 0)
    units: List[dict] = []
    off = set(weekly_off_days if weekly_off_days is not None else (5, 6))
    hol = set(holidays or ())
    normal_day = rule.get("dailyThresholdMin") or rule.get("standardDayMin") or 480
    for d, extra in override.items():
        # An override only ever lowers the overtime: normal time plus at most `extra`, never more than was worked. A weekly off day or holiday
        # that is paid at a premium, or counted per week, is extra time from its first minute, so its normal part is 0.
        all_extra = (d.weekday() in off or d in hol) and (rule["basis"] == "weekly" or _premium(rule, d, off, hol)[0] is not None
                                                          or d in (holiday_work or {}))
        per_day[d] = min(per_day[d], (0 if all_extra else normal_day) + extra)
    premium_days: Dict[date, tuple] = {}
    for d, m in per_day.items():
        mult, kind = _premium(rule, d, off, hol)
        if mult is not None:
            premium_days[d] = (mult, kind)
    for d in sorted(premium_days):
        if period_start <= d <= period_end and per_day[d] > 0 and per_day[d] >= minimum:
            mult, kind = premium_days[d]
            units.append({"unit": "day", "key": d.isoformat(), "workedMinutes": per_day[d], "thresholdMinutes": 0, "tier1Minutes": per_day[d],
                          "tier2Minutes": 0, "multiplier": mult, "premium": kind})
    holiday_days = {d: bool(explicit) for d, explicit in (holiday_work or {}).items() if d in per_day and d not in premium_days}
    for d in sorted(holiday_days):
        if period_start <= d <= period_end and per_day[d] > 0 and per_day[d] >= minimum:
            units.append({"unit": "day", "key": d.isoformat(), "workedMinutes": per_day[d], "thresholdMinutes": 0, "tier1Minutes": per_day[d],
                          "tier2Minutes": 0, "premium": "holiday_work", "preApproved": holiday_days[d]})
    per_day = {d: m for d, m in per_day.items() if d not in premium_days and d not in holiday_days}
    basis = rule["basis"]
    daily_counted_by_week: Dict[date, int] = {}
    if basis in ("daily", "both"):
        thr = rule["dailyThresholdMin"]
        for d in sorted(per_day):
            if not (period_start <= d <= period_end):
                continue
            excess = per_day[d] - thr
            if excess > 0 and excess >= minimum:
                units.append({"unit": "day", "key": d.isoformat(), "workedMinutes": per_day[d], "thresholdMinutes": thr, "tier1Minutes": excess, "tier2Minutes": 0})
                wk = monday_of(d)
                daily_counted_by_week[wk] = daily_counted_by_week.get(wk, 0) + excess
    if basis in ("weekly", "both"):
        thr = rule["weeklyThresholdMin"]
        after = rule.get("tier2AfterWeeklyMin")
        weeks: Dict[date, int] = {}
        for d, m in per_day.items():
            weeks[monday_of(d)] = weeks.get(monday_of(d), 0) + m
        for wk in sorted(weeks):
            if not (period_start <= wk + timedelta(days=6) <= period_end):
                continue
            total = weeks[wk]
            already = daily_counted_by_week.get(wk, 0)
            if after is not None and total > after:
                t2 = total - after
                t1 = max(0, after - thr)
            else:
                t2 = 0
                t1 = max(0, total - thr)
            t1 = max(0, t1 - already)
            if (t1 + t2) > 0 and (t1 + t2) >= minimum:
                units.append({"unit": "week", "key": wk.isoformat(), "workedMinutes": total, "thresholdMinutes": thr, "tier1Minutes": t1, "tier2Minutes": t2})
    return units


def price_overtime(units: List[dict], rule: dict, monthly_base: Optional[Decimal], approval_required: bool,
                   approved_minutes: Optional[Dict[str, int]] = None) -> dict:
    """Money for the units. Organisation rate: hourly = the policy's rate per hour (monthly_base unused). Statutory: hourly = monthly
    base / divisor, divided ONCE at full precision. Nothing is rounded until the total, which is rounded half-up ONCE to the currency's
    precision (2 dp; whole units for JPY). approval_required: only approved minutes are paid (approved_minutes[unit:key] = approved
    total minutes, taken from the first band first); the rest is reported as pending, never silently paid."""
    if rule.get("hourlyRate") is not None:
        hourly = Decimal(rule["hourlyRate"])
    else:
        hourly = Decimal(monthly_base) / rule["divisor"]
    step = Decimal(1).scaleb(-int(rule.get("decimals", 2)))
    m1, m2 = rule["tier1Multiplier"], rule.get("tier2Multiplier") or rule["tier1Multiplier"]
    buckets: Dict[tuple, int] = {}                       # (period label or None, band, multiplier) -> paid minutes
    pend = 0
    pending_units, paid_keys = [], []
    for u in units:
        t1, t2 = u["tier1Minutes"], u["tier2Minutes"]
        mult1 = u.get("multiplier") or m1
        if approval_required:
            # A holiday-work day chosen as overtime in Day overrides is already approved (Bug 3).
            ok = (t1 + t2) if u.get("preApproved") else int((approved_minutes or {}).get(f"{u['unit']}:{u['key']}", 0))
            take1 = min(t1, ok)
            take2 = min(t2, max(0, ok - take1))
            lost = (t1 + t2) - (take1 + take2)
            if lost > 0:
                pend += lost
                pending_units.append({**u, "pendingMinutes": lost})
            t1, t2 = take1, take2
        if t1 + t2 > 0:
            paid_keys.append(f"{u['unit']}:{u['key']}")
        period = u.get("carriedPeriod")
        if t1:
            buckets[(period, 1, mult1)] = buckets.get((period, 1, mult1), 0) + t1
        if t2:
            buckets[(period, 2, m2)] = buckets.get((period, 2, m2), 0) + t2
    lines, exact = [], ZERO
    for (period, band, mult), minutes in sorted(buckets.items(), key=lambda kv: (kv[0][0] or "", kv[0][1], kv[0][2])):
        h = Decimal(minutes) / 60
        raw = h * hourly * mult
        exact += raw
        lines.append({"band": band, "hours": h, "multiplier": mult, "hourlyRate": hourly, "period": period,
                      "amount": raw.quantize(step, rounding=ROUND_HALF_UP)})
    total = exact.quantize(step, rounding=ROUND_HALF_UP)
    places = int(rule.get("decimals", 2))
    return {"amount": total, "hours": sum((l["hours"] for l in lines), ZERO), "hourlyRate": hourly, "lines": lines,
            "pendingMinutes": pend, "pendingUnits": pending_units, "paidUnitKeys": paid_keys,
            "rounding": f"hourly rate at full precision; total rounded half-up to {places} dp once"}
