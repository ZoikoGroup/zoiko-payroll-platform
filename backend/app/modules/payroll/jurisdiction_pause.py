"""
payroll/jurisdiction_pause.py
-----------------------------
One answer to "is this country paused?" for every gate (owner decision 2026-12-29: 22 countries live, 11 paused,
quality before quantity).

Two sources, combined:

  * Italy, Mexico and Brazil keep their own server settings (italy_dormancy / mexico_dormancy / brazil_dormancy),
    unchanged, with their own messages;
  * every other country is paused by a Super Admin on the Jurisdiction status page (payroll_jurisdiction_pauses):
    with a reason, from a date (the 30-day notice runs until then; organisations see a banner meanwhile) and an
    optional planned reopening. Re-open puts everything back with no data step.

While a country is paused: it is hidden from sign-up and Add country, no organisation can move into it, no employee
of it can be created, imported or edited, payroll preview and runs leave its employees out (the rest of a mixed run is
paid), its country write screens refuse, and its readiness checks are skipped. History stays readable and
downloadable; 2026 year-end forms can still be generated until YEAR_END_GRACE_UNTIL (D4). It does not count toward
the plan's country limit and its employees are not billed (D5, D6).

The countries the owner fixed as live can never be paused here (PROTECTED).

Gates without a database session (the engine-level resolver, the employee validator) read a per-process cache that
reloads every CACHE_SECONDS with its own short session; a change made on one server process is applied there at once
and reaches the others within CACHE_SECONDS. If the table cannot be read, the last known state is kept (empty at
start-up: no country is paused by this module until it is read).
"""

from __future__ import annotations

import time
from datetime import date
from typing import Optional

PAUSED = "PAUSED"
SCHEDULED = "SCHEDULED"
OPEN = "OPEN"

# Owner decisions: the 8 Caribbean countries, India, UK, US, Canada, Australia and South Africa stay live (2026-12-29);
# Belgium is never paused (2026-12-11).
PROTECTED = frozenset({"DO", "BB", "BS", "KY", "PR", "TT", "JM", "GY", "IN", "UK", "US", "CA", "AU", "ZA", "BE"})
# Paused by their own server settings (see the module docstring); never a row in the table.
SETTING_COUNTRIES = ("IT", "MX", "BR")

# D4: year-end forms for 2026 and earlier stay available for a paused country until this date.
YEAR_END_GRACE_UNTIL = date(2027, 3, 31)
YEAR_END_LAST_YEAR = 2026

# D7: organisations with paying customers get this much notice (the Super Admin page suggests the date).
NOTICE_DAYS = 30

CACHE_SECONDS = 30.0
_cache: dict = {"at": None, "rows": {}}


# ── names and codes ─────────────────────────────────────────────────────────

def code_of(country: Optional[str]) -> Optional[str]:
    """Code or name, as the jurisdiction registry knows it. Blank / unknown -> None."""
    if not country:
        return None
    from app.core.jurisdiction import get_jurisdiction_code

    try:
        return get_jurisdiction_code(country)
    except Exception:
        return None


def country_name(code: Optional[str]) -> str:
    from app.core.jurisdiction import ALL_CODE_TO_COUNTRY_NAME

    return ALL_CODE_TO_COUNTRY_NAME.get((code or "").upper(), code or "This country")


def paused_message(code: str) -> str:
    name = country_name(code)
    return (f"{name} is paused on this platform: payroll, employees and sign-up for {name} are disabled until Zoiko "
            f"re-opens it. Existing data is kept and can still be viewed and downloaded.")


# ── the table, through a short cache ────────────────────────────────────────

def _read(db) -> dict:
    from app.modules.payroll.models import PayrollJurisdictionPause as P

    return {r.country_code: {"status": r.status, "effective_from": r.effective_from, "reason": r.reason,
                             "planned_reopen": r.planned_reopen,
                             "changed_at": r.updated_at or r.created_at}
            for r in db.query(P).all()}


def _load() -> Optional[dict]:
    try:
        from app.database import SessionLocal

        session = SessionLocal()
        try:
            return _read(session)
        finally:
            session.close()
    except Exception:
        return None


def _rows() -> dict:
    now = time.monotonic()
    if _cache["at"] is None or now - _cache["at"] >= CACHE_SECONDS:
        loaded = _load()
        if loaded is not None:
            _cache["rows"] = loaded
        _cache["at"] = now
    return _cache["rows"]


def refresh(db) -> None:
    """Reload the cache from `db` (after a change, and in tests)."""
    _cache["rows"] = _read(db)
    _cache["at"] = time.monotonic()


def reset_cache() -> None:
    _cache["rows"] = {}
    _cache["at"] = None


def _row_paused(row: Optional[dict], today: Optional[date] = None) -> bool:
    if not row:
        return False
    if row["status"] == PAUSED:
        return True
    return row["status"] == SCHEDULED and row["effective_from"] <= (today or date.today())


# ── the answers every gate uses ─────────────────────────────────────────────

def _setting_refusal(code: str) -> Optional[str]:
    if code == "IT":
        from app.modules.payroll import italy_dormancy

        return italy_dormancy.PAUSED_MESSAGE if italy_dormancy.paused() else None
    if code == "MX":
        from app.modules.payroll import mexico_dormancy

        return mexico_dormancy.JURISDICTION_PAUSED_MESSAGE if mexico_dormancy.jurisdiction_paused() else None
    if code == "BR":
        from app.modules.payroll import brazil_dormancy

        return brazil_dormancy.pause_refusal(code)
    return None


def refusal(country: Optional[str]) -> Optional[str]:
    """The paused message when `country` (code or name) is paused; None otherwise."""
    code = code_of(country)
    if code is None:
        return None
    if code in SETTING_COUNTRIES:
        return _setting_refusal(code)
    return paused_message(code) if _row_paused(_rows().get(code)) else None


def is_paused(country: Optional[str]) -> bool:
    return refusal(country) is not None


def table_paused(country: Optional[str]) -> bool:
    """Paused by the Super Admin switch (not Italy / Mexico / Brazil, which keep their own gates)."""
    code = code_of(country)
    return code is not None and code not in SETTING_COUNTRIES and _row_paused(_rows().get(code))


def any_paused() -> bool:
    return any(_setting_refusal(c) for c in SETTING_COUNTRIES) or any(_row_paused(r) for r in _rows().values())


def paused_codes() -> list:
    """Italy, Mexico, Brazil (in that order, as sign-up always listed them), then the switch-paused countries A-Z."""
    codes = [c for c in SETTING_COUNTRIES if _setting_refusal(c)]
    return codes + sorted(c for c, r in _rows().items() if _row_paused(r) and c not in SETTING_COUNTRIES)


def entering_refusal(old_country: Optional[str], new_country: Optional[str]) -> Optional[str]:
    """Refuse a change that moves an organisation INTO a paused country (one already there is not 'entering')."""
    new_code = code_of(new_country)
    if new_code is None or new_code == code_of(old_country):
        return None
    return refusal(new_code)


def assert_open(country: Optional[str]) -> None:
    """For a country's own write endpoints: 403 while paused."""
    message = refusal(country)
    if message:
        from app.core.exceptions import ForbiddenException

        raise ForbiddenException(message)


def scheduled_notices(today: Optional[date] = None) -> list:
    """Pauses announced but not yet in effect (the notice-period banner)."""
    today = today or date.today()
    return sorted(({"code": c, "name": country_name(c), "effectiveFrom": r["effective_from"].isoformat(),
                    "plannedReopen": r["planned_reopen"].isoformat() if r["planned_reopen"] else None}
                   for c, r in _rows().items() if r["status"] == SCHEDULED and r["effective_from"] > today),
                  key=lambda n: (n["effectiveFrom"], n["code"]))


def org_notices(codes, today: Optional[date] = None) -> list:
    """For an organisation's banner: each of its countries that is paused, or scheduled to pause (notice period)."""
    today = today or date.today()
    rows = _rows()
    out = []
    for code in sorted({(c or "").upper() for c in codes if c}):
        row = rows.get(code)
        if code in SETTING_COUNTRIES:
            if _setting_refusal(code):
                out.append({"code": code, "name": country_name(code), "status": PAUSED, "effectiveFrom": None,
                            "plannedReopen": None})
            continue
        if not row or row["status"] not in (PAUSED, SCHEDULED):
            continue
        out.append({"code": code, "name": country_name(code),
                    "status": PAUSED if _row_paused(row, today) else SCHEDULED,
                    "effectiveFrom": row["effective_from"].isoformat(),
                    "plannedReopen": row["planned_reopen"].isoformat() if row["planned_reopen"] else None})
    return out


def year_end_report_allowed(country: Optional[str], period_year: Optional[int], today: Optional[date] = None) -> bool:
    """D4: for a paused country, a report for 2026 or an earlier year can still be generated until
    YEAR_END_GRACE_UNTIL; anything else is refused. An open country is always allowed."""
    if not is_paused(country):
        return True
    today = today or date.today()
    return period_year is not None and period_year <= YEAR_END_LAST_YEAR and today <= YEAR_END_GRACE_UNTIL


def report_refusal(country: Optional[str], period_year: Optional[int], today: Optional[date] = None) -> Optional[str]:
    if year_end_report_allowed(country, period_year, today):
        return None
    code = code_of(country)
    return (f"{country_name(code)} is paused on this platform: new reports can't be generated. Reports already "
            f"generated can still be viewed and downloaded. Year-end forms for {YEAR_END_LAST_YEAR} and earlier "
            f"were available until {YEAR_END_GRACE_UNTIL.strftime('%d %B %Y')}.")


# Country write screens: /api/payroll/<slug>/... (the Germany, France, Switzerland and Spain routes in payroll/router.py
# and the Japan, Malaysia, Poland and Netherlands organisation routers). Italy, Mexico and Brazil keep their own gates.
COUNTRY_PATH_SLUGS = {
    "germany": "DE", "france": "FR", "switzerland": "CH", "spain": "ES", "japan": "JP", "malaysia": "MY",
    "poland": "PL", "netherlands": "NL", "ireland": "IE", "sweden": "SE", "singapore": "SG", "hong-kong": "HK",
    "saudi-arabia": "SA", "new-zealand": "NZ", "uae": "AE",
}
_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def write_refusal(method: str, path: str, today: Optional[date] = None) -> Optional[str]:
    """For the request guard in main.py: a write to a paused country's own screens is refused once the year-end grace
    (D4) is over. Until YEAR_END_GRACE_UNTIL these screens stay usable so 2026 year-end filings can be finished;
    payroll, employees and new reports are refused at their own gates meanwhile. Reads are never refused."""
    if (method or "").upper() in _READ_METHODS or not (path or "").startswith("/api/payroll/"):
        return None
    slug = path[len("/api/payroll/"):].split("/", 1)[0]
    code = COUNTRY_PATH_SLUGS.get(slug)
    if code is None or not table_paused(code):
        return None
    if (today or date.today()) <= YEAR_END_GRACE_UNTIL:
        return None
    return paused_message(code)


# ── Super Admin changes ─────────────────────────────────────────────────────

def _audit(db, actor_id: Optional[int], event_type: str, payload: dict) -> None:
    from app.modules.billing.models import BillingCommercialAuditEvent

    db.add(BillingCommercialAuditEvent(organization_id=None, actor_user_id=actor_id, event_type=event_type,
                                       payload=payload))


def _pausable_code(country: Optional[str]) -> str:
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.employee_validation import _STRATEGIES

    code = code_of(country)
    if code is None or code not in _STRATEGIES:
        raise BadRequestException(f"{country or 'That'} is not a country Zoiko runs payroll for.")
    if code in PROTECTED:
        raise BadRequestException(f"{country_name(code)} is one of the countries that always stays live and can't be paused.")
    return code


def _clean_reason(reason: Optional[str]) -> str:
    from app.core.exceptions import BadRequestException

    text = " ".join((reason or "").split())
    if len(text) < 10:
        raise BadRequestException("Give a reason of at least 10 characters.")
    return text[:500]


def schedule_pause(db, country: str, reason: str, effective_from: Optional[date] = None,
                   planned_reopen: Optional[date] = None, actor_id: Optional[int] = None,
                   today: Optional[date] = None) -> dict:
    """Pause `country` from `effective_from` (today or no date = at once). A later date is a scheduled pause:
    organisations see a notice banner until then."""
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import PayrollJurisdictionPause as P

    if code_of(country) in SETTING_COUNTRIES:
        raise BadRequestException(f"{country_name(code_of(country))} is paused by a server setting, not on this page.")
    code = _pausable_code(country)
    text = _clean_reason(reason)
    today = today or date.today()
    start = effective_from or today
    if start < today:
        raise BadRequestException("The pause date can't be in the past.")
    if planned_reopen is not None and planned_reopen <= start:
        raise BadRequestException("The planned reopening must be after the pause date.")
    status = PAUSED if start <= today else SCHEDULED
    row = db.query(P).filter(P.country_code == code).first()
    if row is not None and row.status in (PAUSED, SCHEDULED) and _row_paused(
            {"status": row.status, "effective_from": row.effective_from}, today):
        raise BadRequestException(f"{country_name(code)} is already paused.")
    if row is None:
        row = P(country_code=code)
        db.add(row)
    row.status, row.effective_from, row.reason = status, start, text
    row.planned_reopen, row.changed_by_id = planned_reopen, actor_id
    _audit(db, actor_id, "JURISDICTION_PAUSE_SCHEDULED" if status == SCHEDULED else "JURISDICTION_PAUSED",
           {"country_code": code, "effective_from": start.isoformat(), "reason": text,
            "planned_reopen": planned_reopen.isoformat() if planned_reopen else None})
    db.commit()
    refresh(db)
    return {"code": code, "status": status, "effectiveFrom": start.isoformat()}


def reopen(db, country: str, reason: str, actor_id: Optional[int] = None) -> dict:
    """Re-open a paused country, or cancel a scheduled pause. Nothing else changes: the data was kept."""
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import PayrollJurisdictionPause as P

    code = code_of(country)
    if code in SETTING_COUNTRIES:
        raise BadRequestException(f"{country_name(code)} is paused by a server setting, not on this page.")
    text = _clean_reason(reason)
    row = db.query(P).filter(P.country_code == code).first() if code else None
    if row is None or row.status == OPEN:
        raise BadRequestException(f"{country_name(code)} is not paused.")
    was = row.status
    row.status, row.reason, row.changed_by_id = OPEN, text, actor_id
    _audit(db, actor_id, "JURISDICTION_REOPENED" if was == PAUSED or _row_paused(
        {"status": was, "effective_from": row.effective_from}) else "JURISDICTION_PAUSE_CANCELLED",
           {"country_code": code, "reason": text, "was": was})
    db.commit()
    refresh(db)
    return {"code": code, "status": OPEN}


def settle_scheduled(db, today: Optional[date] = None) -> list:
    """SCHEDULED rows whose date has come become PAUSED (the gates already treat them as paused; this keeps the
    page and the audit trail plain). Returns the codes changed."""
    from app.modules.payroll.models import PayrollJurisdictionPause as P

    today = today or date.today()
    changed = []
    for row in db.query(P).filter(P.status == SCHEDULED, P.effective_from <= today).all():
        row.status = PAUSED
        _audit(db, row.changed_by_id, "JURISDICTION_PAUSED", {"country_code": row.country_code,
                                                               "effective_from": row.effective_from.isoformat(),
                                                               "scheduled": True})
        changed.append(row.country_code)
    if changed:
        db.commit()
        refresh(db)
    return changed


# ── Super Admin page: status, who each pause affects (Phase 1), reopening checks (Phase 6) ──

_OPEN_RUN_STATUSES = ("Draft", "Review", "Approved", "Authorized")
_PACK_BLOCKING = frozenset({"BLOCKED_NOW", "NO_PACK", "GAP"})


def _commercial_label(org, subscription) -> str:
    if getattr(org, "is_test_org", False):
        return "Test"
    if (getattr(org, "workspace_type", None) or "PRODUCTION") == "EVALUATION":
        return "Evaluation"
    status = (getattr(subscription, "status", None) or "").lower()
    if not status:
        return "No subscription"
    if status in ("trialing", "trial"):
        return "Trial"
    if status in ("active", "past_due"):
        return "Paying"
    return status.replace("_", " ").capitalize()


def _impact(db, today: date) -> dict:
    """{country_code: [organisation dicts]} for every organisation that has the country ACTIVE in its ledger.
    Aggregate counts only: no employee row is returned."""
    from sqlalchemy import func

    from app.modules.billing.entitlements import get_active_subscription
    from app.modules.billing.jurisdiction_entitlement import _current_plan_code
    from app.modules.billing.models import OrganizationJurisdiction as OJ
    from app.modules.organizations.models import Organization
    from app.modules.payroll.models import PayrollEmployee, PayrollRun

    ledger: dict = {}
    for org_id, code in db.query(OJ.organization_id, OJ.country_code).filter(OJ.status == "ACTIVE").all():
        ledger.setdefault(org_id, set()).add((code or "").upper())
    if not ledger:
        return {}
    org_ids = list(ledger)
    orgs = {o.id: o for o in db.query(Organization).filter(Organization.id.in_(org_ids)).all()}
    employees = {(o, (c or "").upper()): int(n) for o, c, n in
                 db.query(PayrollEmployee.organization_id, PayrollEmployee.country_code, func.count(PayrollEmployee.id))
                 .filter(PayrollEmployee.organization_id.in_(org_ids))
                 .group_by(PayrollEmployee.organization_id, PayrollEmployee.country_code).all()}
    last_run = dict(db.query(PayrollRun.organization_id, func.max(PayrollRun.pay_date))
                    .filter(PayrollRun.organization_id.in_(org_ids), PayrollRun.status != "Draft")
                    .group_by(PayrollRun.organization_id).all())
    open_runs = dict(db.query(PayrollRun.organization_id, func.count(PayrollRun.id))
                     .filter(PayrollRun.organization_id.in_(org_ids), PayrollRun.status.in_(_OPEN_RUN_STATUSES))
                     .group_by(PayrollRun.organization_id).all())
    paused_now = set(paused_codes())
    out: dict = {}
    for org_id, codes in ledger.items():
        org = orgs.get(org_id)
        if org is None:
            continue
        sub = get_active_subscription(db, org_id)
        base = {"organizationId": org_id, "name": org.organization_name,
                "registrationCountry": code_of(org.country) or org.country,
                "commercial": _commercial_label(org, sub),
                "planCode": _current_plan_code(db, sub) if sub is not None else None,
                "countries": sorted(codes),
                "lastPayDate": last_run[org_id].isoformat() if last_run.get(org_id) else None,
                "openRuns": int(open_runs.get(org_id, 0))}
        for code in codes:
            others_live = sorted(c for c in codes if c != code and c not in paused_now)
            out.setdefault(code, []).append({
                **base, "employees": employees.get((org_id, code), 0),
                "registrationCountryAffected": base["registrationCountry"] == code,
                # D8: with this country paused, does the organisation keep any live country?
                "otherLiveCountries": others_live,
                "allCountriesPaused": not others_live})
    for rows in out.values():
        rows.sort(key=lambda r: (-r["employees"], r["name"] or ""))
    return out


def _reopen_checks(db, codes: list, today: date) -> dict:
    from sqlalchemy import func

    from app.modules.payroll import pack_windows as pw
    from app.modules.payroll.models import ReportTemplate, TestCertificationRun

    packs = {r["country"]: r for r in pw.pack_windows(db, today, countries=codes)}
    templates = dict(db.query(ReportTemplate.jurisdiction_country, func.count(ReportTemplate.id))
                     .filter(ReportTemplate.status == "Active").group_by(ReportTemplate.jurisdiction_country).all())
    certs: dict = {}
    for run in (db.query(TestCertificationRun).filter(TestCertificationRun.jurisdiction_country.in_(codes))
                .order_by(TestCertificationRun.run_at.desc()).all()):
        certs.setdefault(run.jurisdiction_country, run)
    out = {}
    for code in codes:
        pack = packs.get(code)
        cert = certs.get(code)
        n_templates = int(templates.get(code, 0) + templates.get(country_name(code), 0))
        out[code] = [
            {"key": "pack", "label": "A current tax pack is Active",
             "ok": pack is not None and pack["status"] not in _PACK_BLOCKING,
             "detail": pack["message"] if pack else "No tax pack found."},
            {"key": "reports", "label": "Category A and B reports are Active",
             "ok": n_templates > 0, "detail": f"{n_templates} Active report template(s)."},
            {"key": "certification", "label": "Test Certification recorded",
             "ok": cert is not None and (cert.status or "").upper() in ("PASSED", "PASS"),
             "detail": (f"Last run {cert.run_at.date().isoformat() if cert.run_at else ''}: {cert.status} "
                        f"({cert.passed_cases}/{cert.total_cases})") if cert else "No certification run yet."},
            {"key": "golden", "label": "Golden tests match the tax authority's worked examples", "ok": None,
             "detail": "Confirmed by the Super Admin when re-opening."},
            {"key": "pilot", "label": "A pilot customer ran 2 payroll cycles", "ok": None,
             "detail": "Confirmed by the Super Admin when re-opening."},
        ]
    return out


def status_overview(db, today: Optional[date] = None) -> dict:
    """Every payroll country with its pause state, the organisations it affects and the reopening checks."""
    from app.core.jurisdiction import ALL_CODE_TO_COUNTRY_NAME
    from app.modules.payroll.employee_validation import _DORMANT_STRATEGIES, _STRATEGIES
    from app.modules.payroll.models import PayrollJurisdictionPause as P

    today = today or date.today()
    settle_scheduled(db, today)
    refresh(db)
    rows = {r.country_code: r for r in db.query(P).all()}
    codes = sorted({*_STRATEGIES, *_DORMANT_STRATEGIES, *SETTING_COUNTRIES} & set(ALL_CODE_TO_COUNTRY_NAME),
                   key=country_name)
    impact = _impact(db, today)
    checks = _reopen_checks(db, codes, today)
    countries = []
    for code in codes:
        row = rows.get(code)
        if code in SETTING_COUNTRIES:
            state, source = (PAUSED if _setting_refusal(code) else "LIVE"), "setting"
        elif row is not None and row.status in (PAUSED, SCHEDULED):
            state, source = (PAUSED if _row_paused({"status": row.status, "effective_from": row.effective_from}, today)
                             else SCHEDULED), "switch"
        else:
            state, source = "LIVE", "switch"
        orgs = impact.get(code, [])
        countries.append({
            "code": code, "name": country_name(code), "status": state, "source": source,
            "protected": code in PROTECTED,
            "canPause": source == "switch" and code not in PROTECTED and state == "LIVE",
            "canReopen": source == "switch" and state in (PAUSED, SCHEDULED),
            "effectiveFrom": row.effective_from.isoformat() if row is not None and state != "LIVE" else None,
            "reason": row.reason if row is not None else None,
            "plannedReopen": row.planned_reopen.isoformat() if row is not None and row.planned_reopen and state != "LIVE" else None,
            "changedAt": (row.updated_at or row.created_at).isoformat() if row is not None and (row.updated_at or row.created_at) else None,
            "organizations": orgs,
            "summary": {"organizations": len(orgs), "employees": sum(o["employees"] for o in orgs),
                        "paying": sum(1 for o in orgs if o["commercial"] == "Paying"),
                        "openRuns": sum(o["openRuns"] for o in orgs),
                        "allCountriesPaused": sum(1 for o in orgs if o["allCountriesPaused"])},
            "reopenChecks": checks.get(code, []),
        })
    live = sum(1 for c in countries if c["status"] == "LIVE")
    return {"asOf": today.isoformat(), "yearEndGraceUntil": YEAR_END_GRACE_UNTIL.isoformat(),
            "noticeDays": NOTICE_DAYS, "live": live, "paused": sum(1 for c in countries if c["status"] == PAUSED),
            "scheduled": sum(1 for c in countries if c["status"] == SCHEDULED), "countries": countries}
