"""Employee facts collected on the employee form / import for countries whose engines read effective-dated, second-person-approved
profile records (NZ, JP, MX).

The facts are declared as ordinary `compliance_fields` (so the form, the import template and validation work like every other
country) and are then turned into profile versions through the countries' OWN services:
- NZ and JP: DRAFT records. Nothing is made ACTIVE here; the existing maker-checker approval (a different user approves) is untouched.
- MX: the Mexico statutory profile has NO draft / approval state (it is effective-dated and in force at once), exactly as when it is
  entered in the Mexico panel. The form / import therefore takes effect immediately for MX; there is no second-user step to bypass.
Only a first declaration is ever created: an employee who already has a profile (any status) is never touched. Enumerations come
straight from the engines' content modules: one source of truth.

Statutory values are never defaulted. The only derived value is the profile's effective date, taken from the employee's date of
joining (stated in the message when it is missing).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Callable, Dict, List, Optional, Tuple

from app.core.exceptions import BadRequestException


@dataclass(frozen=True)
class Declared:
    key: str                                   # compliance_fields key and import-column key
    label: str
    kind: str = "text"                         # select | text | date
    choices: Tuple[str, ...] = ()
    pattern: Optional[str] = None
    error: str = ""
    note: str = ""

    def spec(self) -> dict:
        """The employee validator FIELD_SPECS entry for this field."""
        out: dict = {"required": False}
        if self.kind == "select" or self.choices:
            out.update({"upper": True, "choices": list(self.choices)})
        if self.pattern:
            out.update({"pattern": re.compile(self.pattern), "error": self.error or f"{self.key} format is invalid."})
        if self.kind == "date":
            out.update({"pattern": re.compile(r"^\d{4}-\d{2}-\d{2}$"), "error": f"{self.key} must be YYYY-MM-DD."})
        return out


_YES_NO = ("YES", "NO")


def _nz() -> List[Declared]:
    from app.modules.payroll.engine.countries import new_zealand_content as c

    return [
        Declared("nz_tax_code", "Tax code", "select", tuple(c.SUPPORTED_TAX_CODES), error="Tax code is not a supported New Zealand code."),
        Declared("nz_tax_code_source", "Tax code source", "select", tuple(c.TAX_CODE_SOURCES)),
        Declared("nz_ird_number_state", "IRD number state", "select", tuple(s for s in c.IRD_NUMBER_STATES if s != "VALID"),
                 note="The IRD number itself is held only in the encrypted IRD vault; set VALID in the employee's New Zealand panel after storing it."),
        Declared("nz_pay_frequency", "Pay frequency", "select", tuple(c.PAY_FREQUENCIES)),
        Declared("nz_kiwisaver_state", "KiwiSaver membership", "select", tuple(c.KS_MEMBERSHIP_STATES)),
        Declared("nz_kiwisaver_employee_rate", "KiwiSaver employee rate (%)", "text", pattern=r"^\d{1,2}(\.\d{1,2})?$",
                 error="KiwiSaver employee rate must be a percentage such as 3.5."),
    ]


def _jp() -> List[Declared]:
    from app.modules.payroll.engine.countries import japan_content as c

    return [
        Declared("jp_residency_status", "Tax residency", "select", tuple(c.RESIDENCY_STATUSES)),
        Declared("jp_declaration_class", "Withholding declaration class", "select", tuple(c.DECLARATION_CLASSES)),
        Declared("jp_dependants_count", "Dependants (withholding)", "text", pattern=r"^[0-7]$",
                 error="Dependants must be a whole number 0 to 7 (8 or more is not supported: spec gap)."),
        Declared("jp_health_eligible", "Health insurance eligible", "select", _YES_NO),
        Declared("jp_pension_eligible", "Pension insurance eligible", "select", _YES_NO),
        Declared("jp_smr_health_grade", "SMR health grade", "text", pattern=r"^\d{1,3}$", error="SMR grade must be a whole number."),
        Declared("jp_smr_pension_grade", "SMR pension grade", "text", pattern=r"^\d{1,3}$", error="SMR grade must be a whole number."),
        Declared("jp_care_state", "Care insurance", "select", ("NOT_COVERED", "COVERED", "EXEMPT"),
                 note="Empty means no care-insurance charge: set COVERED for employees aged 40 to 64."),
        Declared("jp_child_support_state", "Child support contribution", "select", ("COVERED", "EXEMPT")),
    ]


# Hong Kong and South Africa (2026-12-10): the import template had no way to carry the statutory profile or the date of birth, so an employee
# imported from the template still showed "missing payroll data". The facts below become the FIRST profile version (in force from the date
# of joining, like SE / IT / CH); later changes go through the country's own profile panel. date_of_birth is a real employee column: it is
# declared here so it appears in the template, and apply_* copies it to the column (it never overwrites a date already on file).
def _dob() -> "Declared":
    return Declared("date_of_birth", "Date of birth", "date", note="Needed for MPF coverage (HK) / age rebates (ZA).")


def _hk() -> List[Declared]:
    return [
        _dob(),
        Declared("hk_employment_relationship", "Employment relationship", "select", ("EMPLOYEE", "CASUAL_INDUSTRY", "DOMESTIC", "CONTRACTOR_REVIEW")),
        Declared("hk_pay_basis", "Pay basis", "select", ("MONTHLY", "DAILY", "HOURLY", "PIECE")),
        Declared("hk_mpf_exemption_code", "MPF exemption", "select", ("NONE", "EXEMPT_AGE", "EXEMPT_DOMESTIC", "EXEMPT_STATUTORY_SCHEME",
                                                                      "EXEMPT_ORSO", "EXEMPT_INBOUND", "INDUSTRY_SCHEME_SPECIAL"),
                 note="NONE for an ordinary MPF member; an exemption that needs evidence is recorded in the Hong Kong profile panel."),
        Declared("hk_contractual_weekly_hours", "Contractual weekly hours", "text", pattern=r"^\d{1,3}(\.\d{1,2})?$",
                 error="Weekly hours must be a number such as 44."),
    ]


def _za() -> List[Declared]:
    return [
        _dob(),
        Declared("za_tax_residency", "Tax residency", "select", ("RESIDENT", "NON_RESIDENT")),
        Declared("za_employment_type", "SARS employment category", "select", ("STANDARD", "NON_STANDARD")),
        Declared("za_is_director", "Company director", "select", _YES_NO),
        Declared("za_medical_scheme_member", "Medical scheme member", "select", _YES_NO),
        Declared("za_medical_dependants", "Medical scheme dependants (0 if none)", "text", pattern=r"^\d{1,2}$",
                 error="Dependants must be a whole number (0 if none)."),
    ]


def _mx() -> List[Declared]:
    from app.modules.payroll.engine.countries import mexico_content as c

    return [
        Declared("mx_daily_salary", "Daily salary (MXN)", "text", pattern=r"^\d{1,9}(\.\d{1,2})?$", error="Daily salary must be an amount in MXN."),
        Declared("mx_seniority_date", "Seniority date", "date"),
        Declared("mx_work_state", "Work state", "select", tuple(code for code, _ in c.MX_FEDERAL_ENTITIES),
                 note="Only CDMX has income-tax-on-payroll (ISN) content today; other states block."),
        Declared("mx_work_municipality", "Work municipality", "text"),
        Declared("mx_pay_frequency_code", "Pay frequency code (SAT)", "select", tuple(sorted(c.MX_PAY_FREQUENCY_ISR_PERIOD)),
                 note="Only mapped codes are listed; 01 Diario is an open decision (D-02)."),
        Declared("mx_salary_type", "Salary type", "select", ("FIXED", "VARIABLE", "MIXED"),
                 note="Anything other than FIXED also needs an opening balance."),
    ]


# Group A (2026-12-05): Sweden, Italy and Switzerland. Their statutory profile has no draft / approval state (like MX), so
# a first declaration on the form / import is in force at once; later changes go through the country's own panel.
# Same values as service._SE_* (the profile validator); a test keeps them identical. Not imported from service.py because
# these lists are built while service.py is still loading (employee_validation registers them at import).
SE_TAX_STATUSES = ("A_TAX", "OTHER", "SINK", "SPECIAL_DECISION")
SE_INCOME_ROLES = ("MAIN_INCOME", "ONE_TIME_PAYMENT", "POST_EMPLOYMENT", "SUPPLEMENTARY_INCOME")
SE_TAX_TABLES = tuple(str(n) for n in range(29, 43))
SE_SINK_STATUSES = ("EXPIRED", "NOT_APPLICABLE", "PENDING", "VALID")
SE_SOCIAL_INSURANCE_STATUSES = ("A1", "FOREIGN_COVERAGE", "SOCIAL_SECURITY_AGREEMENT", "SWEDISH")


def _se() -> List[Declared]:
    return [
        Declared("se_tax_status", "Tax status (Skatteverket)", "select", SE_TAX_STATUSES,
                 note="A_TAX for an ordinary employee; SINK also needs the SINK status."),
        Declared("se_income_role", "Income role", "select", SE_INCOME_ROLES,
                 note="MAIN_INCOME for the main employer; SUPPLEMENTARY_INCOME pays the flat side-income rate."),
        Declared("se_tax_table", "Tax table", "select", SE_TAX_TABLES,
                 note="From the employee's Skatteverket tax decision (table 29 to 42)."),
        Declared("se_tax_column", "Tax column", "select", ("1", "2", "3", "4", "5", "6"),
                 note="From the Skatteverket tax decision (column 1 to 6)."),
        Declared("se_sink_status", "SINK status", "select", SE_SINK_STATUSES,
                 note="Only for SINK (non-resident) employees."),
        Declared("se_social_insurance_status", "Social insurance", "select", SE_SOCIAL_INSURANCE_STATUSES),
    ]


def _it() -> List[Declared]:
    from app.modules.payroll.engine.countries import italy as e, italy_content as c

    return [
        Declared("it_worker_class", "Worker class (INPS qualifica)", "select", ("OPERAIO", "IMPIEGATO", "QUADRO", "DIRIGENTE"),
                 note="Must match a class the INPS rate table in the Italy pack has."),
        Declared("it_contract_type", "Contract type", "select", tuple(e.CONTRACT_PERMANENT + e.CONTRACT_FIXED_TERM)),
        Declared("it_tfr_destination", "TFR destination", "select", tuple(e.TFR_DESTINATIONS),
                 note="FONDO_PENSIONE also needs the pension fund name."),
        Declared("it_pension_fund", "Pension fund (for FONDO_PENSIONE)", "text"),
        Declared("it_tax_domicile_region", "Tax domicile region (ISTAT code)", "select", tuple(code for code, _ in c.IT_REGIONS)),
        Declared("it_tax_domicile_comune", "Tax domicile comune (cadastral code)", "text", pattern=r"^[A-Za-z][0-9]{3}$",
                 error="The comune is its cadastral code: a letter and three digits (e.g. F205 = Milano)."),
        Declared("it_cnel_code", "CCNL code (CNEL)", "text"),
        Declared("it_cnel_level", "CCNL level", "text"),
        Declared("it_contractual_weekly_hours", "Contractual weekly hours", "text", pattern=r"^\d{1,2}(\.\d{1,2})?$",
                 error="Contractual weekly hours must be a number such as 40."),
    ]


def _ch() -> List[Declared]:
    from app.modules.payroll.switzerland_service import CH_CANTON_CODES, CH_QST_SUBJECT_VALUES

    return [
        Declared("ch_work_canton", "Work canton", "select", tuple(CH_CANTON_CODES)),
        Declared("ch_residence_country", "Residence country (ISO code)", "text", pattern=r"^[A-Za-z]{2}$",
                 error="Residence country is a two-letter code (CH, FR, DE, IT, AT ...)."),
        Declared("ch_residence_canton", "Residence canton (Swiss residents)", "select", tuple(CH_CANTON_CODES)),
        Declared("ch_qst_canton", "Tax-at-source canton", "select", tuple(CH_CANTON_CODES),
                 note="Only for employees taxed at source (QST)."),
        Declared("ch_permit_type", "Residence permit", "text", pattern=r"^[A-Za-z]{1,3}$",
                 error="Permit type is its letter code (e.g. B, C, G, L)."),
        Declared("ch_qst_subject", "Taxed at source (QST)", "select", tuple(CH_QST_SUBJECT_VALUES)),
        Declared("ch_qst_tariff_code", "QST tariff code", "text", pattern=r"^[A-Za-z]([0-9]{1,2}[YNyn])?$",
                 error="QST tariff code is the tariff letter (A) or the full ESTV code like A0N (letter, children, "
                       "church tax Y/N)."),
        Declared("ch_marital_status", "Marital status", "select", ("SINGLE", "MARRIED", "REGISTERED_PARTNERSHIP", "DIVORCED", "WIDOWED", "SEPARATED")),
        Declared("ch_children_count", "Children", "text", pattern=r"^\d{1,2}$", error="Children must be a whole number."),
        Declared("ch_church_tax", "Church tax", "select", _YES_NO),
        Declared("ch_weekly_hours", "Weekly hours", "text", pattern=r"^\d{1,3}(\.\d{1,2})?$",
                 error="Weekly hours must be a number such as 42."),
        Declared("ch_uvg_risk_class", "UVG risk class", "text", pattern=r"^[A-Za-z0-9_-]{1,20}$",
                 error="UVG risk class is the code from the employer's accident policy (e.g. A1).",
                 note="Optional when the employer's accident policy has only one risk class."),
    ]


# Netherlands (2026-12-07): the NL statutory profile was only creatable one employee at a time in the Netherlands panel,
# so a bulk-imported workforce stayed blocked with "no Netherlands statutory profile in force". Same values as
# netherlands_service._ALLOWED (a test keeps them identical); not imported for the same load-order reason as SE above.
NL_TABLE_COLORS = ("WHITE", "GREEN")
NL_ZVW_PATHS = ("EMPLOYER_LEVY", "EMPLOYEE_CONTRIBUTION")
NL_CROSS_BORDER_STATUSES = ("NONE", "SUPPORTED", "BLOCKED")


def _nl() -> List[Declared]:
    return [
        Declared("nl_table_color", "Wage-tax table colour", "select", NL_TABLE_COLORS,
                 note="WHITE for ordinary employment income; GREEN (former employment) is not certified in this release."),
        Declared("nl_zvw_path", "Zvw path", "select", NL_ZVW_PATHS,
                 note="EMPLOYER_LEVY for ordinary employees; never assumed."),
        Declared("nl_ei_insured", "Insured for employee insurances (WW/WIA/ZW)", "select", _YES_NO,
                 note="NO also needs the insurance exception code."),
        Declared("nl_insurance_exception_code", "Insurance exception code (when not insured)", "text"),
        Declared("nl_cross_border_status", "Cross-border / A1 status", "select", NL_CROSS_BORDER_STATUSES,
                 note="NONE for an ordinary Netherlands employee; BLOCKED stops payroll."),
        Declared("nl_contract_hours_per_week", "Contract hours per week", "text", pattern=r"^\d{1,2}(\.\d{1,2})?$",
                 error="Contract hours per week must be a number such as 40."),
        Declared("nl_vacation_allowance_pct", "Vacation allowance (%)", "text", pattern=r"^\d{1,2}(\.\d{1,2})?$",
                 error="Vacation allowance must be a percentage such as 8."),
        Declared("nl_voluntary_extra_withholding", "Voluntary extra wage tax (EUR per period)", "text",
                 pattern=r"^\d{1,7}(\.\d{1,2})?$", error="Voluntary extra wage tax must be an amount in EUR."),
    ]


def _sa() -> List[Declared]:
    """Saudi Arabia (2026-12-10): the statutory profile could only be made one employee at a time in the Saudi panel,
    so an imported workforce was blocked ("no Saudi statutory profile in force"). Same vocabularies as the engine."""
    from app.modules.payroll.engine.countries import saudi_arabia as sa_engine, saudi_arabia_content as c

    return [
        Declared("sa_worker_class", "Worker class (GOSI)", "select", tuple(c.WORKER_CLASSES_SUPPORTED),
                 note="SAUDI or NON_SAUDI; decides the GOSI branches (GCC and domestic workers are not supported)."),
        Declared("sa_cohort", "GOSI cohort (Saudi workers)", "select", tuple(sa_engine.COHORTS),
                 note="Saudi workers only: NEW or LEGACY pension system, from GOSI."),
        Declared("sa_cohort_evidence_ref", "GOSI cohort evidence reference", "text",
                 note="Saudi workers only: the GOSI / onboarding reference for the cohort."),
        # Owner decision 2026-12-10 (Option 2): the spec's GOSI classification stays (only basic + housing count; other
        # allowances need a signed rule), so the wage registered with GOSI is importable - without it an employee paid a
        # special allowance is blocked.
        Declared("sa_contributory_wage", "Registered GOSI contributory wage (SAR per month)", "text",
                 pattern=r"^\d{1,9}(\.\d{1,2})?$", error="Registered GOSI contributory wage must be an amount in SAR.",
                 note="The monthly wage registered with GOSI. Needed when the employee is paid any allowance other than "
                      "basic and housing."),
        Declared("sa_contributory_wage_gosi_ref", "GOSI registration reference (contributory wage)", "text",
                 note="Optional: the GOSI reference for the registered wage."),
    ]


# Poland (owner decision 2026-12-10, skip and continue): every worker fact has a standard value in the engine (an
# ordinary full-time employment contract). The one choice it cannot assume is PPK enrolment: blank = no PPK. Opt-outs
# keep their signed statement in the employee's Poland panel.
_PL_PPK_IMPORT_STATES = ("ENROLLED", "ELIGIBLE_NOT_ENROLLED", "NOT_ELIGIBLE")


def _pl() -> List[Declared]:
    return [
        Declared("pl_ppk_state", "PPK participation", "select", _PL_PPK_IMPORT_STATES,
                 note="Optional. Blank = no PPK contributions. ENROLLED needs the enrolment date; record an opt-out "
                      "with the employee's statement in the Poland panel."),
        Declared("pl_ppk_enrolment_date", "PPK enrolment date", "date", note="Needed when PPK participation is ENROLLED."),
    ]


# Malaysia (owner decision 2026-12-10, skip and continue): every fact is optional. The calculation reads them straight
# from the employee record (no profile record is created): blank citizenship = Malaysian citizen, blank tax residence =
# resident, blank tax category = 1 (single). EPF / PERKESO / EIS classes follow from citizenship and date of birth.
MY_TAX_CATEGORIES = ("1", "2", "3")


def _my() -> List[Declared]:
    from app.modules.payroll.engine.countries import malaysia_content as c

    return [
        Declared("my_citizenship", "Citizenship", "select", tuple(c.CITIZENSHIP),
                 note="Optional. Blank = Malaysian citizen. Decides the EPF, PERKESO and EIS classes with the date of "
                      "birth."),
        Declared("my_tax_residence", "Tax residence (PCB)", "select",
                 tuple(t for t in c.TAX_RESIDENCE if t != "REVIEW_REQUIRED"),
                 note="Optional. Blank = resident. NON_RESIDENT uses the flat non-resident PCB rate."),
        Declared("my_tax_category", "PCB category", "select", MY_TAX_CATEGORIES,
                 note="Optional. 1 = single; 2 = married, spouse not working; 3 = married, spouse working (or single "
                      "parent). Blank = 1."),
        Declared("my_child_units", "Child relief units", "text", pattern=r"^\d{1,2}(\.\d{1,2})?$",
                 error="Child relief units must be a number such as 2 or 2.5.",
                 note="Optional. Number of child relief units claimed (categories 2 and 3)."),
        Declared("my_disabled", "Employee is disabled", "select", _YES_NO, note="Optional. Blank = NO."),
        Declared("my_spouse_disabled", "Spouse is disabled", "select", _YES_NO,
                 note="Optional (category 2). Blank = NO."),
    ]


# Belgium (owner decision 2026-12-11, production live): every fact is optional. The calculation reads them straight
# from the employee record when the employee has no Belgian record of its own (no profile record is created): blank =
# white-collar (ONSS worker code 495; 015 for a manual worker), joint committee 200, indefinite contract, 38 hours.
BE_WORKER_CATEGORIES = ("EMPLOYEE", "MANUAL")
BE_WORKER_CODES = ("495", "015")
BE_CONTRACT_TYPES = ("INDEFINITE", "FIXED_TERM", "SPECIFIC_WORK", "REPLACEMENT")


def _be() -> List[Declared]:
    return [
        Declared("be_worker_category", "Worker category", "select", BE_WORKER_CATEGORIES,
                 note="Optional. Blank = EMPLOYEE (white-collar). MANUAL = blue-collar (ONSS on 108 % of pay)."),
        Declared("be_worker_code", "ONSS worker code", "select", BE_WORKER_CODES,
                 note="Optional. Blank = 495 for a white-collar worker, 015 for a manual worker."),
        Declared("be_joint_committee", "Joint committee (PC/CP)", "text", pattern=r"^\d{3}(\.\d{1,2})?$",
                 error="Joint committee must be the committee number, such as 200 or 124.01.",
                 note="Optional. Blank = 200 (auxiliary joint committee for white-collar workers)."),
        Declared("be_contract_type", "Contract type", "select", BE_CONTRACT_TYPES,
                 note="Optional. Blank = INDEFINITE."),
        Declared("be_weekly_hours", "Weekly hours", "text", pattern=r"^\d{1,2}(\.\d{1,2})?$",
                 error="Weekly hours must be a number such as 38 or 19.",
                 note="Optional. Blank = 38 (full time)."),
    ]


_BUILDERS: Dict[str, Callable[[], List[Declared]]] = {"NZ": _nz, "JP": _jp, "MX": _mx, "SE": _se, "IT": _it, "CH": _ch,
                                                      "NL": _nl, "SA": _sa, "HK": _hk, "ZA": _za, "PL": _pl,
                                                      "MY": _my, "BE": _be}


def declared_fields(country: str) -> List[Declared]:
    build = _BUILDERS.get((country or "").upper())
    return build() if build else []


def field_specs(country: str) -> dict:
    return {d.key: d.spec() for d in declared_fields(country)}


# ── creating the DRAFT profile versions ──────────────────────────────────────

_NZ_FREQ_LABEL = {"WEEKLY": "Weekly", "FORTNIGHTLY": "Fortnightly", "FOUR_WEEKLY": "Four-weekly", "MONTHLY": "Monthly"}


def _effective_from(employee) -> date:
    if not getattr(employee, "date_of_joining", None):
        raise BadRequestException("Date of joining is required: it dates the statutory profile created from these facts.")
    return employee.date_of_joining


def _apply_nz(db, employee, facts: dict, actor_id) -> List[str]:
    from app.modules.payroll import new_zealand_service as nz
    from app.modules.payroll.models import PayrollNzEmployeeTaxProfile as T, PayrollNzKiwiSaverElection as K

    done: List[str] = []
    freq = str(facts.get("nz_pay_frequency") or "").upper()
    if freq and _NZ_FREQ_LABEL.get(freq) and employee.pay_frequency != _NZ_FREQ_LABEL[freq]:
        employee.pay_frequency = _NZ_FREQ_LABEL[freq]
        done.append("pay frequency")
    code = str(facts.get("nz_tax_code") or "").upper()
    if code and db.query(T.id).filter(T.employee_id == employee.id).first() is None:
        missing = [k for k in ("nz_tax_code_source", "nz_ird_number_state") if not facts.get(k)]
        if missing:
            raise BadRequestException("New Zealand tax profile needs " + ", ".join(missing) + " together with the tax code.")
        nz.record_nz_tax_profile(db, employee.organization_id, employee.id, {
            "effective_from": _effective_from(employee), "tax_code": code, "tax_code_source": facts["nz_tax_code_source"],
            "ird_number_state": facts["nz_ird_number_state"]}, actor_id, reason="Declared on the employee record (import / form)")
        done.append("tax profile")
    state = str(facts.get("nz_kiwisaver_state") or "").upper()
    if state and db.query(K.id).filter(K.employee_id == employee.id).first() is None:
        payload = {"effective_from": _effective_from(employee), "membership_state": state}
        if facts.get("nz_kiwisaver_employee_rate"):
            payload["employee_rate_pct"] = facts["nz_kiwisaver_employee_rate"]
        nz.record_nz_kiwisaver_election(db, employee.organization_id, employee.id, payload, actor_id,
                                        reason="Declared on the employee record (import / form)")
        done.append("KiwiSaver election")
    return done


def _apply_jp(db, employee, facts: dict, actor_id) -> List[str]:
    from app.modules.payroll import japan_service as jp
    from app.modules.payroll.models import PayrollJpSocialInsuranceEnrollment as E, PayrollJpWorkerTaxProfile as P

    done: List[str] = []
    if facts.get("jp_declaration_class") and db.query(P.id).filter(P.employee_id == employee.id).first() is None:
        payload = {"effective_from": _effective_from(employee), "declaration_class": facts["jp_declaration_class"]}
        if facts.get("jp_residency_status"):
            payload["residency_status"] = facts["jp_residency_status"]
        if facts.get("jp_dependants_count") not in (None, ""):
            payload["dependants_count"] = facts["jp_dependants_count"]
        jp.record_worker_tax_profile(db, employee.organization_id, employee.id, payload, actor_id)
        done.append("worker tax profile (draft)")
    if facts.get("jp_health_eligible") and facts.get("jp_pension_eligible") \
            and db.query(E.id).filter(E.employee_id == employee.id).first() is None:
        payload = {"effective_from": _effective_from(employee), "health_eligible": facts["jp_health_eligible"] == "YES",
                   "pension_eligible": facts["jp_pension_eligible"] == "YES"}
        for key, col in (("jp_smr_health_grade", "smr_health_grade"), ("jp_smr_pension_grade", "smr_pension_grade"),
                         ("jp_care_state", "care_state"), ("jp_child_support_state", "child_support_state")):
            if facts.get(key) not in (None, ""):
                payload[col] = facts[key]
        jp.record_social_insurance_enrollment(db, employee.organization_id, employee.id, payload, actor_id)
        done.append("social insurance enrolment (draft)")
    return done


_MX_PROFILE_KEYS = ("mx_daily_salary", "mx_seniority_date", "mx_work_state", "mx_work_municipality", "mx_pay_frequency_code",
                    "mx_salary_type")


def _apply_mx(db, employee, facts: dict, actor_id) -> List[str]:
    from app.modules.payroll import service
    from app.modules.payroll.models import EmployeeStatutoryProfile as P
    from app.modules.payroll.schemas import EmployeeStatutoryProfileCreate

    declared = {k: facts[k] for k in _MX_PROFILE_KEYS if facts.get(k) not in (None, "")}
    if not declared or db.query(P.id).filter(P.employee_id == employee.id, P.country_code == "MX").first() is not None:
        return []
    data = EmployeeStatutoryProfileCreate.model_validate({
        "countryCode": "MX", "effectiveFrom": _effective_from(employee), "reason": "Declared on the employee record (import / form)",
        **{_camel(k): v for k, v in declared.items()}})
    service.create_employee_statutory_profile_version(db, employee.id, employee.organization_id, data, actor_id)
    return ["Mexico statutory profile"]


def _camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(p.title() for p in rest)


def _same_value(current, wanted) -> bool:
    if current is None or wanted is None:
        return current is None and wanted is None
    if isinstance(current, bool) or isinstance(wanted, bool):
        return bool(current) == bool(wanted)
    try:
        from decimal import Decimal

        return Decimal(str(current)) == Decimal(str(wanted))
    except Exception:                                 # noqa: BLE001 - not numbers: compare as text
        return str(current).strip().upper() == str(wanted).strip().upper()


def _declared_profile(db, employee, facts: dict, actor_id, country: str, convert=None, keys=None, rename=None,
                      first_only: bool = False) -> List[str]:
    """SE / IT / CH / NL: the statutory profile from the declared facts (in force at once, validated by the country's own
    profile rules).

    - No profile yet: the first version, effective from the date of joining.
    - A profile exists and the declared facts DIFFER from the version in force (2026-12-07, bulk edit / fill-in sheet
      corrections): a NEW version carrying every other field of the current one, effective from the first day of the
      current month (or the day after the current version starts, if later), so this month's payroll uses it. The old
      version is closed and kept as history. Identical facts change nothing."""
    from datetime import date as date_cls, timedelta

    from app.modules.payroll import service
    from app.modules.payroll.models import EmployeeStatutoryProfile as P
    from app.modules.payroll.schemas import EmployeeStatutoryProfileCreate

    keys = list(keys) if keys is not None else [d.key for d in declared_fields(country)]
    declared = {k: facts[k] for k in keys if facts.get(k) not in (None, "")}
    if not declared:
        return []
    if rename:                      # form fact name -> profile column name (DE: steuerklasse -> de_tax_class)
        declared = {rename.get(k, k): v for k, v in declared.items()}
    if convert:
        declared = convert(dict(declared))
    current = (db.query(P).filter(P.employee_id == employee.id, P.country_code == country)
               .order_by(P.effective_from.desc(), P.id.desc()).first())
    if current is None:
        data = EmployeeStatutoryProfileCreate.model_validate({
            "countryCode": country, "effectiveFrom": _effective_from(employee),
            "reason": "Declared on the employee record (import / form)",
            **{_camel(k): v for k, v in declared.items()}})
        service.create_employee_statutory_profile_version(db, employee.id, employee.organization_id, data, actor_id)
        return [f"{country} statutory profile"]

    if first_only:                  # an existing profile is the authority (effective-dated); never overwritten from the form
        return []
    changed = {k: v for k, v in declared.items() if not _same_value(getattr(current, k, None), v)}
    if not changed:
        return []
    prefix = country.lower() + "_"
    carried = {}
    for name, fld in EmployeeStatutoryProfileCreate.model_fields.items():
        if name.startswith(prefix):
            value = getattr(current, name, None)
            if value is not None:
                carried[fld.validation_alias if isinstance(fld.validation_alias, str) else name] = value
    start = max(date_cls.today().replace(day=1), current.effective_from + timedelta(days=1))
    data = EmployeeStatutoryProfileCreate.model_validate({
        **carried, "countryCode": country, "effectiveFrom": start,
        "reason": "Corrected on the employee record (bulk edit / fill-in sheet / form): " + ", ".join(sorted(changed)),
        **{_camel(k): v for k, v in declared.items()}})
    service.create_employee_statutory_profile_version(db, employee.id, employee.organization_id, data, actor_id)
    return [f"{country} statutory profile updated from {start.isoformat()} ({', '.join(sorted(changed))})"]


def _ch_convert(values: dict) -> dict:
    if "ch_church_tax" in values:
        values["ch_church_tax"] = str(values["ch_church_tax"]).upper() == "YES"
    for key in ("ch_permit_type", "ch_qst_tariff_code", "ch_residence_country"):
        if key in values:
            values[key] = str(values[key]).upper()
    return values


def _nl_convert(values: dict) -> dict:
    if "nl_ei_insured" in values:
        values["nl_ei_insured"] = str(values["nl_ei_insured"]).upper() == "YES"
    if "nl_insurance_exception_code" in values:
        values["nl_insurance_exception_code"] = str(values["nl_insurance_exception_code"]).strip().upper()
    return values


def _upper_convert(*keys):
    def convert(values: dict) -> dict:
        for key in keys:
            if key in values:
                values[key] = str(values[key]).upper()
        return values
    return convert


# Germany (2026-12-10): the employee form / import / bulk edit / API already collect "Steuerklasse" as the compliance field
# `steuerklasse`, but nothing turned it into the EmployeeStatutoryProfile the Germany engine reads, so an employee with the class
# on file stayed "missing payroll data" and blocked ("No effective EmployeeStatutoryProfile"). Only the facts that have a real
# counterpart on the profile are carried: the tax class. Steuer-ID / RV-Nummer stay compliance fields (the profile has no column
# for them). Krankenkasse is free text while the profile's de_health_fund_code is a registry code: no mapping is guessed.
# First declaration only (like NZ / JP / MX): a German profile carries effective-dated ELStAM history (Class I, then III from 1 Jul),
# so a stale form value must never rewrite it; later class changes are recorded in the Germany statutory profile panel.
# Not in _BUILDERS on purpose: the form already has its own (required) Steuerklasse spec, which must not be loosened.
DE_FORM_TO_PROFILE = {"steuerklasse": "de_tax_class", "health_insurance_status": "de_health_insurance_status",
                       "children_count": "de_child_count", "health_fund_code": "de_health_fund_code"}


_HK_ALIAS = {"hk_employment_relationship": "hkgEmploymentRelationship", "hk_pay_basis": "hkgPayBasis",
             "hk_mpf_exemption_code": "hkgMpfExemptionCode", "hk_contractual_weekly_hours": "hkgContractualWeeklyHours"}


def _hk_convert(values: dict) -> dict:
    return {_HK_ALIAS.get(k, k): (str(v).upper() if k != "hk_contractual_weekly_hours" else v) for k, v in values.items()}


def _za_convert(values: dict) -> dict:
    for key in ("za_is_director", "za_medical_scheme_member"):
        if key in values:
            values[key] = str(values[key]).upper() == "YES"
    for key in ("za_tax_residency", "za_employment_type"):
        if key in values:
            values[key] = str(values[key]).upper()
    if "za_medical_dependants" in values:
        values["za_medical_dependants"] = int(values["za_medical_dependants"])
    return values


def _set_date_of_birth(db, employee, facts: dict) -> List[str]:
    from datetime import date as date_cls

    raw = str(facts.get("date_of_birth") or "").strip()
    if not raw or getattr(employee, "date_of_birth", None):
        return []                                    # never overwrite a date already on file
    employee.date_of_birth = date_cls.fromisoformat(raw)
    db.flush()
    return ["date of birth"]


def _apply_hk_za(country: str, convert, keys):
    def apply(db, employee, facts, actor):
        done = _set_date_of_birth(db, employee, facts)
        return done + _declared_profile(db, employee, facts, actor, country, convert, keys=keys, first_only=True)
    return apply


_APPLY = {"NZ": _apply_nz, "JP": _apply_jp, "MX": _apply_mx,
          "SE": lambda db, emp, facts, actor: _declared_profile(db, emp, facts, actor, "SE"),
          "IT": lambda db, emp, facts, actor: _declared_profile(db, emp, facts, actor, "IT", _upper_convert("it_tax_domicile_comune")),
          "CH": lambda db, emp, facts, actor: _declared_profile(db, emp, facts, actor, "CH", _ch_convert),
          "NL": lambda db, emp, facts, actor: _declared_profile(db, emp, facts, actor, "NL", _nl_convert),
          "DE": lambda db, emp, facts, actor: _declared_profile(db, emp, facts, actor, "DE", _upper_convert("de_tax_class", "de_health_insurance_status", "de_health_fund_code"),
                                                                keys=tuple(DE_FORM_TO_PROFILE), rename=DE_FORM_TO_PROFILE,
                                                                first_only=True),
          "HK": _apply_hk_za("HK", _hk_convert, tuple(_HK_ALIAS)),
          "ZA": _apply_hk_za("ZA", _za_convert, ("za_tax_residency", "za_employment_type", "za_is_director", "za_medical_scheme_member",
                                                 "za_medical_dependants")),
          "SA": lambda db, emp, facts, actor: _declared_profile(db, emp, facts, actor, "SA",
                                                                _upper_convert("sa_worker_class", "sa_cohort"))}


def _apply_pl(db, employee, facts: dict, actor_id) -> List[str]:
    """First PPK participation only (live on save, one person): an employee who already has one is changed in the
    Poland panel. The worker profile is not created here: the engine uses the standard employment-contract values."""
    from app.modules.payroll import poland_service as pl

    state = str(facts.get("pl_ppk_state") or "").strip().upper()
    if not state:
        return []
    P = pl._models().PayrollPlPpkParticipation
    if db.query(P.id).filter(P.organization_id == employee.organization_id, P.employee_id == employee.id).first():
        return []
    payload = {"effective_from": _effective_from(employee), "state": state}
    if facts.get("pl_ppk_enrolment_date"):
        payload["enrolment_date"] = str(facts["pl_ppk_enrolment_date"])[:10]
    pl.record_pl_ppk_participation(db, employee.organization_id, employee.id, payload, actor_id,
                                   reason="Declared on the employee record (import / form)")
    return ["PL PPK participation"]


_APPLY["PL"] = _apply_pl


def apply_declared_profiles(db, employee, actor_id: Optional[int] = None) -> List[str]:
    """Create the profile versions the employee's declared facts describe. Idempotent: an existing profile is never replaced (changes
    go through the country's own panel and approval). Raises BadRequestException with the exact reason when a record is refused."""
    fn = _APPLY.get((employee.country_code or "").upper())
    if fn is None:
        return []
    return fn(db, employee, dict(employee.compliance_fields or {}), actor_id)


# ── frontend mirror (single source) ──────────────────────────────────────────

def render_frontend_specs() -> str:
    """Text of frontend/.../registryFields.generated.js: the form/import field specs for the declared fields, generated from the
    same definitions the server validates with. A backend test fails when the committed file is stale."""
    import json

    out = ["// GENERATED from backend/app/modules/payroll/declared_profiles.py - do not edit.",
           "// Regenerate: python backend/scripts/export_declared_fields_js.py",
           "// Facts declared here become DRAFT statutory profiles (a different user approves) - see declared_profiles.py.",
           "export const REGISTRY_FIELD_SPECS = {"]
    for country in sorted(_BUILDERS):
        out.append(f"  {country}: [")
        for d in declared_fields(country):
            parts = [f"key: {json.dumps(d.key)}", f"label: {json.dumps(d.label)}",
                     f'type: {json.dumps("select" if d.choices else ("date" if d.kind == "date" else "text"))}']
            if d.choices:
                parts += ["upper: true", f"choices: {json.dumps(list(d.choices))}"]
            pat = r"^\d{4}-\d{2}-\d{2}$" if d.kind == "date" else d.pattern
            if pat:
                parts.append(f"pattern: /{pat}/")
            err = f"{d.key} must be YYYY-MM-DD." if d.kind == "date" else d.error
            if err:
                parts.append(f"error: {json.dumps(err)}")
            if d.note:
                parts.append(f"note: {json.dumps(d.note)}")
            out.append("    { " + ", ".join(parts) + " },")
        out.append("  ],")
    out.append("};")
    return chr(10).join(out) + chr(10)
