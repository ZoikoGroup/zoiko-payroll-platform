"""Policy-driven overtime from attendance, for countries whose engine has no overtime path of its own.

Nothing statutory is typed in here. The rule (basis, thresholds, multipliers, monthly-hours divisor) is read from the country pack's
own keys; when the pack carries no multiplier the organisation's Payroll Policy supplies an explicit one; when neither does, overtime is
BLOCKED (readiness row "Overtime rule not configured for <country>") and never assumed.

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
    "SA": "Saudi engine: approved overtime hours input (sa_overtime_hours) priced by spec section 11 and checked against ctx.overtime (saudi labour.overtime_pay)",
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


def resolve_rule(country: Optional[str], rate_map: dict, policy_rule, standard_day_minutes: int, weekly_working_days: int = 5) -> dict:
    """The overtime rule for a country: {configured, source, basis, dailyThresholdMin, weeklyThresholdMin, tier1Multiplier, tier2Multiplier,
    tier2AfterWeeklyMin, divisor, divisorSource, reason}. configured=False carries the reason; nothing is guessed."""
    c = (country or "").upper()
    rm, extras = normalize_pack(c, rate_map)
    daily = _hours_key(rm, "ot_daily_threshold_hours")
    weekly = _hours_key(rm, "ot_weekly_threshold_hours")
    p_mult = _hours_key(rm, "ot_tier1_multiplier")
    p_mult2 = _hours_key(rm, "ot_tier2_multiplier")
    p_after = _hours_key(rm, "ot_tier2_after_weekly_hours")
    pol_basis = (getattr(policy_rule, "overtime_basis", None) or "").lower() or None
    pol_mult = _dec(getattr(policy_rule, "overtime_multiplier", None))
    pol_mult2 = _dec(getattr(policy_rule, "overtime_tier2_multiplier", None))
    pol_after = _dec(getattr(policy_rule, "overtime_tier2_after_weekly_hours", None))

    source_parts = []
    if p_mult is not None:
        mult1, mult2, after = p_mult, p_mult2, p_after
        source_parts.append("pack:ot_tier1_multiplier")
    elif pol_mult is not None and pol_mult > 0:
        mult1, mult2, after = pol_mult, (pol_mult2 if pol_mult2 and pol_mult2 > 0 else None), (pol_after if pol_after and pol_after > 0 else None)
        source_parts.append("policy:overtime_multiplier")
    else:
        return {"configured": False, "country": c, "reason": f"Overtime rule not configured for {c or 'this country'}: the country pack has no overtime "
                "multiplier (ot_tier1_multiplier) and the Payroll Policy has no explicit Overtime rate. Overtime is not paid until one of them is set.",
                "fixWhere": "Policy > Leave & Overtime > Overtime rate (or a Super Admin adds the pack's overtime keys)"}

    std = Decimal(int(standard_day_minutes or 480)) / 60
    if daily is not None or weekly is not None:
        basis = "both" if (daily is not None and weekly is not None) else ("daily" if daily is not None else "weekly")
        d_thr, w_thr = daily, weekly
        source_parts.append("pack:thresholds")
    elif pol_basis in ("daily", "weekly"):
        basis = pol_basis
        d_thr = std if basis == "daily" else None
        w_thr = std * Decimal(int(weekly_working_days or 5)) if basis == "weekly" else None
        source_parts.append("policy:basis+standard day")
    else:
        return {"configured": False, "country": c, "reason": f"Overtime rule not configured for {c or 'this country'}: no overtime basis (daily or weekly) "
                "in the country pack or the Payroll Policy.", "fixWhere": "Policy > Leave & Overtime > Overtime rate > Counted per day / per week"}

    divisor = _hours_key(rm, "ot_monthly_hours_divisor")
    divisor_source = "pack:ot_monthly_hours_divisor" if divisor is not None else None
    if divisor is None:
        divisor = _hours_key(rm, "fr_fulltime_monthly_hours")
        divisor_source = "pack:fr_fulltime_monthly_hours" if divisor is not None else None
    if divisor is None:
        weekly_std = (w_thr if w_thr is not None else std * Decimal(int(weekly_working_days or 5)))
        divisor = weekly_std * 52 / 12          # NOT rounded: 173.333..., so hourly = base x 12 / (weekly hours x 52) exactly
        divisor_source = "policy: weekly standard hours x 52 / 12"
    return {"configured": True, "country": c, "source": "+".join(source_parts), "basis": basis,
            "dailyThresholdMin": int((d_thr * 60).to_integral_value()) if d_thr is not None else None,
            "weeklyThresholdMin": int((w_thr * 60).to_integral_value()) if w_thr is not None else None,
            "tier1Multiplier": mult1, "tier2Multiplier": mult2,
            "tier2AfterWeeklyMin": int((after * 60).to_integral_value()) if after is not None else None,
            "standardDayMin": int(standard_day_minutes or 480),
            "divisor": divisor, "divisorSource": divisor_source, "baseLock": extras["baseLock"], "restDayScope": extras["restDayScope"],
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
                   weekly_off_days: Optional[Iterable[int]] = None, holidays: Optional[Iterable[date]] = None) -> List[dict]:
    """Overtime per counting unit: [{unit: 'day'|'week', key: ISO date (day, or the week's Monday), workedMinutes, thresholdMinutes,
    tier1Minutes, tier2Minutes, [multiplier, premium]}] — only units at or above the policy minimum. Weekly units belong to the run containing the
    week's Sunday. Where the pack defines a rest-day / public-holiday multiplier (ZA, AE) the hours worked on such a day are one premium unit at
    that multiplier and are left out of the daily / weekly excess, so an hour is never paid twice."""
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
        all_extra = (d.weekday() in off or d in hol) and (rule["basis"] == "weekly" or _premium(rule, d, off, hol)[0] is not None)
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
    per_day = {d: m for d, m in per_day.items() if d not in premium_days}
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


def price_overtime(units: List[dict], rule: dict, monthly_base: Decimal, approval_required: bool, approved_minutes: Optional[Dict[str, int]] = None) -> dict:
    """Money for the units. hourly = monthly base / divisor, divided ONCE at full precision; nothing is rounded until the total, which is rounded
    half-up to 2 dp (the engines' common money rule) once. approval_required: only approved minutes are paid (approved_minutes[unit:key] =
    approved total minutes, taken from the first band first); the rest is reported as pending, never silently paid."""
    divisor = rule["divisor"]
    hourly = Decimal(monthly_base) / divisor
    m1, m2 = rule["tier1Multiplier"], rule.get("tier2Multiplier") or rule["tier1Multiplier"]
    buckets: Dict[tuple, int] = {}                       # (period label or None, band, multiplier) -> paid minutes
    pend = 0
    pending_units, paid_keys = [], []
    for u in units:
        t1, t2 = u["tier1Minutes"], u["tier2Minutes"]
        mult1 = u.get("multiplier") or m1
        if approval_required:
            ok = int((approved_minutes or {}).get(f"{u['unit']}:{u['key']}", 0))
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
                      "amount": raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)})
    total = exact.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {"amount": total, "hours": sum((l["hours"] for l in lines), ZERO), "hourlyRate": hourly, "lines": lines,
            "pendingMinutes": pend, "pendingUnits": pending_units, "paidUnitKeys": paid_keys,
            "rounding": "hourly rate at full precision; total rounded half-up to 2 dp once"}
