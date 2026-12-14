"""Poland applicability and coverage (ZP-PL-ENG-001 §3, PL-001 / PL-002 / PL-006).

Applicability precedes calculation. The contract label is an INPUT checked
against the signed scope rows; the obligations themselves come from the
approved worker profile's coverage facts and the employer registration —
never derived from the label. For each obligation the result is
``{"applies": bool, "reason": code}``. A missing high-risk fact (other
insurance titles, A1 certificate, student / pensioner status, any coverage
flag) BLOCKS: the lowest-cost treatment is never guessed (spec §3 control).
"""
from __future__ import annotations

from datetime import date

from app.modules.payroll.engine.countries import poland_content as content
from app.modules.payroll.engine.jurisdictions.poland import errors as E
from app.modules.payroll.engine.jurisdictions.poland.pack import PlPack, as_date, field, in_window, upper

_COVERAGE_FLAGS = {"EMERYTALNE": "cov_pension", "RENTOWE": "cov_disability", "CHOROBOWE": "cov_sickness",
                   "WYPADKOWE": "cov_accident", "ZDROWOTNE": "cov_health"}
_REQUIRED_FACTS = ("other_titles_declared", "a1_certificate", "is_student", "is_pensioner")


def _usable(record, on: date) -> bool:
    return (record is not None and upper(field(record, "status")) == "ACTIVE"
            and in_window(field(record, "effective_from"), field(record, "effective_to"), on))


def _with_defaults(pack: PlPack, record, defaults: dict, on: date, code: str, name: str) -> dict:
    """Owner decision 2026-12-10: the recorded values when an ACTIVE record is in force, every blank field (or the
    whole record when there is none) from the legal standard values, each use recorded on the payslip."""
    if not _usable(record, on):
        pack.fallback(code, f"no {name} in force on the pay date: the standard values are used")
        return {**defaults, "status": "ACTIVE"}
    out = dict(record) if isinstance(record, dict) else {k: v for k, v in vars(record).items()
                                                          if not k.startswith("_")}
    blanks = [k for k, v in defaults.items() if v is not None and out.get(k) in (None, "")]
    for key in blanks:
        out[key] = defaults[key]
    if blanks:
        pack.fallback(f"{code}_FIELDS", f"blank {name} field(s) {', '.join(sorted(blanks))}: standard values used")
    return out


def determine(ctx, pack: PlPack, pay_date: date) -> dict:
    profile = _with_defaults(pack, getattr(ctx, "pl_profile", None), content.DEFAULT_WORKER_PROFILE, pay_date,
                             "PL_PROFILE_STANDARD", "worker profile")
    registration = _with_defaults(pack, getattr(ctx, "pl_registration", None), content.DEFAULT_EMPLOYER_REGISTRATION,
                                  pay_date,
                                  "PL_REGISTRATION_STANDARD", "employer registration")

    # Scope (spec §1, D2): signed scope rows, never assumed.
    contract = upper(field(profile, "contract_type"))
    if contract not in pack.text_list("pl_supported_contract_types"):
        pack.block(E.keyed(E.CONTRACT_UNSUPPORTED, contract or "NONE"),
                   "only the certified contract types are calculated (PL-002); others are gated")
    frequency = upper(field(profile, "pay_frequency")) or "MONTHLY"
    if frequency not in pack.text_list("pl_supported_pay_frequencies"):
        pack.block(E.keyed(E.FREQUENCY_UNSUPPORTED, frequency), "only the certified pay frequency is calculated")
    if upper(field(profile, "tax_residency")) != "RESIDENT":
        pack.block(E.NON_RESIDENT_UNSUPPORTED, "non-resident PIT is outside the certified scope")

    # High-risk facts must be KNOWN (spec §3 classification control).
    for name in _REQUIRED_FACTS:
        if field(profile, name) is None:
            pack.block(E.keyed(E.FACT_MISSING, name), "required coverage fact is not recorded")
    if field(profile, "other_titles_declared") is True:
        pack.block(E.MULTI_TITLE_UNSUPPORTED, "multi-title insurance aggregation is separately gated (spec §1)")
    if field(profile, "a1_certificate") is True:
        pack.block(E.A1_UNSUPPORTED, "posted-worker / A1 scenarios are separately gated (spec §1)")

    obligations = {"PIT": {"applies": True, "reason": E.R_RESIDENT_EMPLOYMENT}}
    for obligation, flag in _COVERAGE_FLAGS.items():
        value = field(profile, flag)
        if value is None:
            pack.block(E.keyed(E.COVERAGE_UNKNOWN, obligation), "coverage is not determined for this obligation")
        obligations[obligation] = {"applies": value is True, "reason": E.R_COVERED if value else E.R_NOT_COVERED}

    accident = None
    if obligations["WYPADKOWE"]["applies"]:
        rate = field(registration, "accident_rate_pct")
        rate_from = as_date(field(registration, "accident_rate_from"))
        rate_to = as_date(field(registration, "accident_rate_to"))
        source = upper(field(registration, "accident_rate_source"))
        carried = False
        if rate not in (None, "") and rate_from is not None and pay_date >= rate_from:
            # Owner decision 2026-12-10: past its contribution year (1 April - 31 March) the last recorded rate stays
            # in use until the company records the new one.
            carried = rate_to is not None and pay_date > rate_to
            if carried:
                pack.fallback("PL_ACCIDENT_RATE_CARRIED", f"the accident rate recorded for {rate_from} - {rate_to} "
                                                          "is carried past its contribution year")
        elif rate in (None, "") or rate_from is not None:
            # No usable recorded rate: the statutory rate for payers with up to 9 insured persons.
            rate, source = content.DEFAULT_ACCIDENT_RATE_PCT, "STATUTORY_DEFAULT_UP_TO_9_INSURED"
            pack.fallback("PL_ACCIDENT_RATE_STANDARD", "no accident rate covers the pay date: the statutory 1.67% "
                                                       "rate for payers with up to 9 insured persons is used")
        registration["accident_rate_pct"] = rate
        accident = {"ratePct": str(rate), "source": source, "from": str(rate_from or ""), "to": str(rate_to or ""),
                    "carried": carried}

    exemption = field(profile, "fund_exemption_code")
    for obligation, flag in (("FP_FS", "fp_fs_applicable"), ("FGSP", "fgsp_applicable")):
        value = field(registration, flag)
        if value is None:
            pack.block(E.keyed(E.FUND_APPLICABILITY_UNKNOWN, obligation),
                       "the employer registration does not decide this fund (PL-011)")
        if value is True and exemption:
            # pl_fund_exemption_rules names the statutory rules, but the engine
            # does not evaluate exemption periods yet (§6): never guessed.
            pack.block(E.keyed(E.FUND_EXEMPTION_UNSIGNED, obligation),
                       "employer-fund exemptions are not calculated yet")
        obligations[obligation] = {"applies": value is True,
                                   "reason": E.R_EMPLOYER_LIABLE if value else E.R_EMPLOYER_NOT_LIABLE}

    fep = field(profile, "fep_qualifying") is True and in_window(field(profile, "fep_from"),
                                                                  field(profile, "fep_to"), pay_date)
    obligations["FEP"] = {"applies": fep, "reason": E.R_FEP_EVIDENCED if fep else E.R_FEP_NO_EVIDENCE}

    ppk = getattr(ctx, "pl_ppk", None)
    state = upper(field(ppk, "state"))
    if not state:
        # Owner decision 2026-12-10: PPK depends on the employee's own choice, so it is never assumed; with no
        # participation recorded it is skipped (0) and listed, not blocked.
        state = "NOT_RECORDED"
        pack.fallback("PL_PPK_SKIPPED", "no PPK participation recorded: PPK skipped")
    elif state not in content.PPK_STATES:
        pack.block(E.PPK_STATE_MISSING, "the PPK participation state is not a known state (spec §7)")
    obligations["PPK"] = {"applies": state == "ENROLLED",
                          "reason": E.R_PPK_ENROLLED if state == "ENROLLED" else E.R_PPK_NOT_ENROLLED + state}

    if tuple(obligations) != content.COVERAGE_OBLIGATIONS:          # PL-006: one decision per obligation
        raise RuntimeError("Poland applicability did not decide every obligation")
    return {"obligations": obligations, "contractType": contract, "payFrequency": frequency,
            "accident": accident, "profile": profile, "registration": registration}
