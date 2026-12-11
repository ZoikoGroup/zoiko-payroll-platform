"""Malaysia applicability (ZP-MY-ENG-001 §1, §4, §6-§8; MY-004 / MY-007 / MY-008 / MY-026).

Determines, BEFORE any calculation, the coverage decision of every national
obligation — PCB, EPF, PERKESO (SOCSO), EIS, HRD — each with a reason code,
from the APPROVED worker profile and employer registration in force. Never one
"Malaysia covered" flag (MY-004). A missing or contradictory fact fails only
the affected obligation (MY-008): it is returned under ``blocked`` with its
code instead of raising. Whole-payslip problems (no profile / registration,
unsupported worker type or pay frequency) raise.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from app.modules.payroll.engine.countries import malaysia_content as content
from app.modules.payroll.engine.jurisdictions.malaysia import errors as E
from app.modules.payroll.engine.jurisdictions.malaysia.pack import MyPack, as_date, field, in_window, upper

_MALAYSIAN = ("CITIZEN", "PERMANENT_RESIDENT")


def age_on(dob: date, on: date) -> int:
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


def _active(record, on: date) -> bool:
    return (record is not None and upper(field(record, "status")) == "ACTIVE"
            and in_window(field(record, "effective_from"), field(record, "effective_to"), on))


def _decision(applies: bool, reason: str, **extra) -> dict:
    return {"applies": applies, "reason": reason, **extra}


def _blocked(code: str, reason: str) -> dict:
    return {"code": code, "reason": reason}


def _epf(pack: MyPack, profile, start: date, end: date):
    cls = upper(field(profile, "epf_member_class"))
    if not cls:
        return None, _blocked(E.keyed(E.FACT_MISSING, "epf_member_class"), "the EPF member class is not recorded")
    if cls == "NOT_COVERED":
        return _decision(False, "EPF_NOT_COVERED"), None
    citizenship = upper(field(profile, "citizenship"))
    if not citizenship:
        return None, _blocked(E.keyed(E.FACT_MISSING, "citizenship"), "citizenship decides the EPF branch")
    allowed = {"MY_PR_BELOW_60": _MALAYSIAN, "MY_60_PLUS": ("CITIZEN",),
               "PR_OR_PRE1998_NONMY_60_PLUS": ("PERMANENT_RESIDENT", "NON_CITIZEN"),
               "NONMY_POST_1998": ("NON_CITIZEN",)}[cls]
    if citizenship not in allowed:
        return None, _blocked(E.keyed(E.FACT_CONFLICT, "epf_member_class"),
                              f"member class {cls} does not fit citizenship {citizenship}")
    if cls == "NONMY_POST_1998":
        # MY-012: the mandatory non-Malaysian branch applies from its effective
        # wage month only; earlier wage months are never restated.
        if not pack.in_force("my_epf_rate_non_malaysian", on=end):
            return _decision(False, "EPF_NON_MALAYSIAN_BEFORE_EFFECTIVE_DATE"), None
        return _decision(True, "EPF_NON_MALAYSIAN_PART_F", memberClass=cls), None
    dob = as_date(field(profile, "date_of_birth"))
    if dob is None:
        # Owner decision 2026-12-10: no date of birth -> the recorded class is used as it stands, recorded.
        pack.fallback("MY_AGE_STANDARD", "no date of birth: the recorded EPF / PERKESO / EIS classes are used")
        return _decision(True, f"EPF_{cls}", memberClass=cls), None
    threshold = pack.amount("my_epf_age_threshold")
    before, after = age_on(dob, start) >= threshold, age_on(dob, end) >= threshold
    if before != after:
        try:
            rule = pack.text("my_epf_age_transition_rule", content.EPF_AGE_TRANSITION_RULES)
        except E.MYCalculationBlockedError as exc:
            return None, _blocked(E.EPF_AGE_TRANSITION,
                                  f"the worker reaches the EPF age threshold in this wage month: {exc.reason}")
        over_60 = before if rule == "AGE_AT_WAGE_MONTH_START" else False
    else:
        over_60 = before
    if over_60 != (cls in ("MY_60_PLUS", "PR_OR_PRE1998_NONMY_60_PLUS")):
        return None, _blocked(E.keyed(E.FACT_CONFLICT, "epf_member_class"),
                              f"member class {cls} does not fit the worker's age")
    return _decision(True, f"EPF_{cls}", memberClass=cls), None


def _socso(profile):
    category = upper(field(profile, "socso_category"))
    if not category:
        return None, _blocked(E.keyed(E.FACT_MISSING, "socso_category"), "the PERKESO category is not recorded")
    if category == "NOT_COVERED":
        return _decision(False, "SOCSO_NOT_COVERED"), None
    citizenship = upper(field(profile, "citizenship"))
    if not citizenship:
        return None, _blocked(E.keyed(E.FACT_MISSING, "citizenship"), "citizenship decides the PERKESO schedule")
    if (category == "FOREIGN_WORKER") != (citizenship == "NON_CITIZEN"):
        return None, _blocked(E.keyed(E.FACT_CONFLICT, "socso_category"),
                              f"category {category} does not fit citizenship {citizenship} — foreign workers use "
                              "their own schedule, never the local one")
    rule = content.MY_FW_SOCSO_SCHEDULE_RULE if category == "FOREIGN_WORKER" else content.MY_SOCSO_SCHEDULE_RULE
    return _decision(True, f"SOCSO_{category}", category=category, schedule=rule), None


def _eis(pack: MyPack, profile, start: date, end: date):
    state = upper(field(profile, "eis_state"))
    if not state:
        return None, _blocked(E.keyed(E.FACT_MISSING, "eis_state"), "the EIS state is not recorded")
    citizenship = upper(field(profile, "citizenship"))
    if state != "COVERED":
        return _decision(False, f"EIS_{state}"), None
    if citizenship == "NON_CITIZEN":
        return None, _blocked(E.keyed(E.FACT_CONFLICT, "eis_state"), "foreign workers are excluded from EIS (spec §7)")
    if not citizenship:
        return None, _blocked(E.keyed(E.FACT_MISSING, "citizenship"), "citizenship decides EIS coverage")
    dob = as_date(field(profile, "date_of_birth"))
    if dob is None:
        pack.fallback("MY_AGE_STANDARD", "no date of birth: the recorded EPF / PERKESO / EIS classes are used")
        return _decision(True, "EIS_COVERED"), None
    try:
        rule = pack.text("my_eis_age_rule", content.EIS_AGE_RULES)
        low, high = pack.amount("my_eis_min_age"), pack.amount("my_eis_max_age")
    except E.MYCalculationBlockedError as exc:
        return None, _blocked(exc.key, exc.reason)
    age = age_on(dob, start if rule == "AGE_AT_WAGE_MONTH_START" else end)
    if age < low or age > high:
        return None, _blocked(E.keyed(E.FACT_CONFLICT, "eis_state"), f"EIS is marked COVERED but the worker is {age}")
    return _decision(True, "EIS_COVERED"), None


def _hrd(pack: MyPack, registration, profile, end: date):
    category = upper(field(registration, "hrd_category"))
    if category == "NOT_REGISTERED":
        return _decision(False, "HRD_NOT_REGISTERED"), None
    if category not in content.HRD_CATEGORIES:
        return None, _blocked(E.keyed(E.FACT_MISSING, "hrd_category"), "the HRD category is not recorded")
    since = as_date(field(registration, "hrd_category_from"))
    if since is not None and since > end:
        # Owner decision 2026-12-11: registered from a later month -> no levy for this wage month (recorded).
        pack.fallback("MY_HRD_NOT_YET_REGISTERED", "the HRD registration starts after this wage month: no levy")
        return _decision(False, "HRD_NOT_YET_REGISTERED"), None
    if since is None:
        pack.fallback("MY_HRD_START_STANDARD", "no HRD category start date: the registered category applies")
    if upper(field(profile, "citizenship")) == "NON_CITIZEN":
        try:
            rule = pack.text("my_hrd_non_malaysian_rule", content.HRD_NON_MALAYSIAN_RULES)
        except E.MYCalculationBlockedError as exc:
            return None, _blocked(exc.key, exc.reason)
        if rule == "MALAYSIAN_EMPLOYEES_ONLY":
            return _decision(False, "HRD_NON_MALAYSIAN_EXCLUDED"), None
    return _decision(True, f"HRD_{category}", category=category), None


def _as_dict(record) -> dict:
    if isinstance(record, dict):
        return dict(record)
    return {k: v for k, v in vars(record).items() if not k.startswith("_")}


def _with_defaults(pack: MyPack, record, defaults: dict, on: date, code: str, what: str, facts=None) -> dict:
    """Owner decision 2026-12-10 (skip and continue): a missing / not-ACTIVE record uses the standard values and
    a blank fact its standard value - each recorded on the payslip. Facts held on the employee record (citizenship,
    date of birth, tax residence) fill a blank before any standard value."""
    if record is None or not _active(record, on):
        pack.fallback(code, f"no ACTIVE {what} on the pay date: the standard values are used")
        data = {}
    else:
        data = _as_dict(record)
    for key, value in (facts or {}).items():
        if data.get(key) in (None, "") and value not in (None, ""):
            data[key] = value
    blank = sorted(k for k, v in defaults.items() if data.get(k) in (None, ""))
    for key in blank:
        data[key] = defaults[key]
    if blank and record is not None and _active(record, on):
        pack.fallback(f"{code}_FIELDS", f"blank {what} facts use the standard values: {', '.join(blank)}")
    data["status"] = "ACTIVE"
    return data


def _over_threshold(pack: MyPack, dob: date, start: date, end: date, rule_key: str, rules) -> bool:
    threshold = pack.amount("my_epf_age_threshold")
    before, after = age_on(dob, start) >= threshold, age_on(dob, end) >= threshold
    if before == after:
        return before
    return before if pack.text(rule_key, rules) == "AGE_AT_WAGE_MONTH_START" else False


def _derive_classes(pack: MyPack, profile: dict, start: date, end: date) -> None:
    """EPF member class, PERKESO category and EIS state worked out from citizenship and age when not recorded
    (owner decision 2026-12-10). No date of birth -> the under-threshold classes, recorded."""
    citizenship = upper(profile.get("citizenship"))
    dob = as_date(profile.get("date_of_birth"))
    derived = []
    if dob is None and not all(profile.get(k) for k in ("epf_member_class", "socso_category", "eis_state")):
        pack.fallback("MY_AGE_STANDARD", "no date of birth: the recorded EPF / PERKESO / EIS classes are used")
    if not profile.get("epf_member_class"):
        if citizenship == "NON_CITIZEN":
            cls = "NONMY_POST_1998"
        elif dob is not None and _over_threshold(pack, dob, start, end, "my_epf_age_transition_rule",
                                                 content.EPF_AGE_TRANSITION_RULES):
            cls = "MY_60_PLUS" if citizenship == "CITIZEN" else "PR_OR_PRE1998_NONMY_60_PLUS"
        else:
            cls = "MY_PR_BELOW_60"
        profile["epf_member_class"] = cls
        derived.append(f"EPF {cls}")
    if not profile.get("socso_category"):
        if citizenship == "NON_CITIZEN":
            category = "FOREIGN_WORKER"
        elif dob is not None and age_on(dob, end) >= pack.amount("my_epf_age_threshold"):
            category = "EI_ONLY"
        else:
            category = "EI_AND_INVALIDITY"
        profile["socso_category"] = category
        derived.append(f"PERKESO {category}")
    if not profile.get("eis_state"):
        if citizenship == "NON_CITIZEN":
            state = "FOREIGN_EXCLUDED"
        elif dob is not None:
            rule = pack.text("my_eis_age_rule", content.EIS_AGE_RULES)
            age = age_on(dob, start if rule == "AGE_AT_WAGE_MONTH_START" else end)
            low, high = pack.amount("my_eis_min_age"), pack.amount("my_eis_max_age")
            state = "EXEMPT_AGE" if age < low or age > high else "COVERED"
        else:
            state = "COVERED"
        profile["eis_state"] = state
        derived.append(f"EIS {state}")
    if derived:
        pack.fallback("MY_CLASSES_DERIVED", "worked out from citizenship and age: " + ", ".join(derived))
    if upper(profile.get("tax_residence")) not in ("RESIDENT", "NON_RESIDENT"):
        profile["tax_residence"] = "RESIDENT"
        pack.fallback("MY_TAX_RESIDENCE_STANDARD", "tax residence not reviewed: the resident PCB formula is used")


_RECORDED_CLASS = {"EPF": "epf_member_class", "SOCSO": "socso_category", "EIS": "eis_state"}


def determine(ctx, pack: MyPack, pay_date: date, start: date, end: date) -> dict:
    """{"profile", "registration", "coverage": {obligation: decision},
    "blocked": {obligation: {code, reason}}} — whole-payslip problems raise."""
    profile = _with_defaults(pack, getattr(ctx, "my_profile", None), content.DEFAULT_WORKER_PROFILE, pay_date,
                             "MY_PROFILE_STANDARD", "worker profile", getattr(ctx, "my_employee_facts", None))
    registration = _with_defaults(pack, getattr(ctx, "my_registration", None),
                                  content.DEFAULT_EMPLOYER_REGISTRATION, pay_date, "MY_REGISTRATION_STANDARD",
                                  "employer registration")
    if upper(profile.get("socso_category")) == "UNSUPPORTED_DOMESTIC":
        profile["socso_category"] = None
    _derive_classes(pack, profile, start, end)
    # Owner decision 2026-12-11 (nobody blocked): a worker type / pay frequency outside release 1 is calculated as
    # the standard monthly contract of service, recorded on the payslip for review.
    contract = upper(field(profile, "contract_type"))
    if contract not in pack.text_list("my_supported_contract_types"):
        standard = content.DEFAULT_WORKER_PROFILE["contract_type"]
        pack.fallback(f"MY_CONTRACT_STANDARD:{contract or 'NONE'}",
                      f"worker type {contract or 'not recorded'} is calculated as {standard} - review it")
        contract = profile["contract_type"] = standard
    frequency = upper(field(profile, "pay_frequency"))
    if frequency not in pack.text_list("my_supported_pay_frequencies"):
        standard = content.DEFAULT_WORKER_PROFILE["pay_frequency"]
        pack.fallback(f"MY_PAY_FREQUENCY_STANDARD:{frequency or 'NONE'}",
                      f"pay frequency {frequency or 'not recorded'} is calculated as {standard} - review it")
        frequency = profile["pay_frequency"] = standard
    coverage, blocked = {"PCB": _decision(True, "PCB_EMPLOYMENT_INCOME")}, {}
    checks = {"EPF": lambda: _epf(pack, profile, start, end), "SOCSO": lambda: _socso(profile),
              "EIS": lambda: _eis(pack, profile, start, end), "HRD": lambda: _hrd(pack, registration, profile, end)}
    for name, check in checks.items():
        decision, problem = check()
        fact = _RECORDED_CLASS.get(name)
        if problem is not None and fact and problem["code"].split(":")[0] in (E.FACT_CONFLICT, E.FACT_MISSING):
            # A recorded class that contradicts citizenship / age is replaced by the derived one (recorded).
            pack.fallback(f"MY_CLASS_CORRECTED:{fact}", f"{problem['reason']}: the class worked out from "
                                                         "citizenship and age is used")
            profile[fact] = None
            _derive_classes(pack, profile, start, end)
            decision, problem = check()
        if problem is not None:
            blocked[name] = problem
        else:
            coverage[name] = decision
    return {"profile": profile, "registration": registration, "coverage": coverage, "blocked": blocked,
            "contractType": contract, "payFrequency": frequency}


def residence(profile) -> Optional[str]:
    """The REVIEWED tax residence (MY-007); REVIEW_REQUIRED is not a decision."""
    value = upper(field(profile, "tax_residence"))
    return value if value in ("RESIDENT", "NON_RESIDENT") else None
