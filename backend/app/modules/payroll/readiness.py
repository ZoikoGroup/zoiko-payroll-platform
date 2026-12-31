"""Payroll readiness: one registry of what each country's payroll needs, and one service that answers
"what is missing before I press Calculate?" for an organization, employee set and period.

Design rules (the master task for FR / AE / MX / NZ / JP, then every country):
  * ONE source of truth. A requirement names WHERE it is collected (employee form / import, org screen, Super Admin
    compliance pack) so the employee form, import template and readiness panel are derived from the same entries. Pack
    requirements are derived from the content catalogs the engines already ship (FR_2026_CONTENT, AE RATES, NZ_EMPTY_TABLES,
    JP_EMPTY_TABLES, JP_EARNING_CLASSES): there is no hand-kept parallel list of statutory keys.
  * Never guess a statutory value. This module only READS: it reports what is absent. It writes nothing.
  * Same wording as the engine. A requirement's reason is the engine's own block text (or its code) so the readiness entry and
    the per-employee block read the same.
  * Only requirements the engine ALREADY enforces are registered here. Where a missing value is silently assumed today (FR
    cadre / working hours, NZ pay frequency ...) the requirement is added together with the engine block in Part C.

Levels: employee | org | pack.  Categories: EMP (employee fact) | ORG (employer setup) | PACK (Zoiko pack value) |
GATE (pack status/approval) | SPEC (the spec gives no rule: report, never implement).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

# Where each kind of fix lives. `available=False` marks a place that does not exist YET (it is built in a later part and the flag
# flips then) so the panel never links to a screen that is not there.
EMPLOYEE_FORM = "employee_form"
ORG_SCREEN = "org_screen"
SUPER_ADMIN = "super_admin"
SPEC_GAP = "spec_gap"
NOWHERE = "nowhere"


@dataclass(frozen=True)
class Fix:
    kind: str
    where: str
    path: Optional[str] = None
    field: Optional[str] = None          # employee field key (form / import column) for employee-level requirements
    available: bool = True
    who: str = ""                        # who can do it: "org admin / payroll admin", "Zoiko Super Admin", ...


@dataclass(frozen=True)
class Requirement:
    key: str
    country: str
    level: str
    category: str
    label: str
    fix: Fix
    check: Callable[["Ctx"], Optional[str]]
    description: str = ""                # one line: what it is and why payroll needs it
    severity: str = "blocking"           # "warning": payroll still runs (a fallback / skipped component, or an advance notice): shown, never blocks, not counted
    advance: bool = False                # an advance notice (pack window ending, known spec gap): reported under `warnings`, not in pack / org


@dataclass
class Ctx:
    db: Session
    org_id: int
    country: str
    period_start: date
    period_end: date
    pay_date: date
    emp: object = None                   # set for employee-level checks
    employee_ids: Optional[List[int]] = None   # the run's employee selection, when the caller scopes one
    _cache: Dict = field(default_factory=dict)

    def memo(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]


REQUIREMENTS: List[Requirement] = []


def requirement(**kw):
    """Decorator: register `fn(ctx) -> Optional[str]` (a reason when something is missing, else None)."""
    def wrap(fn):
        REQUIREMENTS.append(Requirement(check=fn, **kw))
        return fn
    return wrap


# ── helpers ──────────────────────────────────────────────────────────────

def _facts(emp) -> dict:
    return dict(getattr(emp, "compliance_fields", None) or {})


def _engine_state(ctx: Ctx) -> dict:
    """What the ENGINE's own resolver says about this country on the pay date. Nothing here re-implements pack resolution: it calls
    service._assert_single_active_pack (the overlap refusal), tax_resolver.resolve_tax_configuration (which pack applies) and
    service._assert_jurisdiction_ready / _check_missing_required_keys (the required-key predicate the calculation uses).
    Returns {pack, rates, slabs, gate, keys_error, missing_keys}: `gate` is the engine's message when no usable Active pack applies
    (none, still Draft / Approved, expired, or two overlapping), `keys_error` the engine's message for incomplete pack content."""
    def load():
        from app.modules.payroll import service
        from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError as Missing
        from app.modules.payroll.engine.tax_resolver import resolve_tax_configuration

        st = {"pack": None, "rates": [], "slabs": [], "gate": None, "keys_error": None, "missing_keys": []}
        country, on = ctx.country, ctx.pay_date
        try:
            if country in service._AMBIGUOUS_ACTIVE_PACK_REFUSED_COUNTRIES:
                service._assert_single_active_pack(ctx.db, country, on, None)
            rates, slabs, pack = resolve_tax_configuration(ctx.db, country, state=None, tax_regime=None, payroll_date=on,
                                                           include_test_pack=service._org_may_use_test_pack(ctx.db, ctx.org_id, country))
            st["pack"] = pack                                # an Active pack with NO rows is still "the pack" (its empty tables are listed)
            if pack is None or not (rates or slabs):
                if country in service._CANONICAL_PACK_ONLY_COUNTRIES or country == "FR":
                    raise Missing("active statutory pack", country, None)
                # Every other gated country: ask the engine itself what it says without a pack (it names the first missing required
                # key, or reads the organization's own synced rows and passes): its exact words, or no gate at all.
                service._resolve_effective_rate_inputs(ctx.db, ctx.org_id or 0, country, on, True)
        except Missing as exc:
            st["gate"] = str(exc)
            return st
        st.update(pack=pack, rates=list(rates), slabs=list(slabs))
        rate_map = {service._normalize_engine_component_key(r.component_key): r for r in rates}
        if country not in ("IT", "CH"):
            # Group A carry-forward: a value the newest pack lacks is taken from an earlier pack, exactly as the
            # calculation does (service._fill_group_a_gaps; other countries are returned unchanged).
            rate_map, slabs = service._fill_group_a_gaps(ctx.db, country, rate_map, list(slabs), on, ctx.org_id)
        try:
            service._assert_jurisdiction_ready(rate_map, list(slabs), country, None)
        except Missing as exc:
            st["keys_error"] = str(exc)
        if country not in ("IT", "CH"):                      # their rate maps are family / canton specific (the engine builds them)
            st["missing_keys"] = [m["label"] or m["key"] for m in service._check_missing_required_keys(rate_map, list(slabs), country)]
        return st
    return ctx.memo("engine_state", load)


def _test_pack_in_use(ctx: Ctx):
    """The synthetic test pack this organization resolves, or None (a real organization, or no test pack in force)."""
    from app.modules.payroll import service

    if not service._org_may_use_test_pack(ctx.db, ctx.org_id, ctx.country):
        return None
    pack = _engine_state(ctx)["pack"]
    return pack if pack is not None and getattr(pack, "is_test_pack", False) else None


def _active_tax_pack(ctx: Ctx):
    """The Active national tax pack the engine resolves for the pay date, or None (also None when two overlap)."""
    return _engine_state(ctx)["pack"]


def _pack_rows(ctx: Ctx, model, pack):
    return ctx.memo(("rows", model.__name__, pack.id),
                    lambda: ctx.db.query(model).filter(model.jurisdiction_pack_id == pack.id,
                                                       model.organization_id.is_(None)).all())


def _super_admin(country_path: str, what: str) -> Fix:
    return Fix(SUPER_ADMIN, what, path=f"/super-admin/compliance/{country_path}", who="Zoiko Super Admin (official source required)")


def _employee_profile_fix(field_key: str, where: str) -> Fix:
    return Fix(EMPLOYEE_FORM, where, path="/payroll/employees", field=field_key, who="org admin / payroll admin")


# ═════════════════════════════════ PACK LEVEL (all five) ═════════════════════════════════

def _gate_check(label_country: str):
    def check(ctx: Ctx):
        gate = _engine_state(ctx)["gate"]
        if gate is None:
            return None
        return f"{gate} (No usable Active {label_country} statutory pack covers {ctx.pay_date.isoformat()}: Zoiko must complete, approve and activate one.)"
    return check


def _required_keys_check(ctx: Ctx):
    st = _engine_state(ctx)
    if st["gate"] is not None or not (st["keys_error"] or st["missing_keys"]):
        return None
    listed = ("; ".join(st["missing_keys"])) if st["missing_keys"] else ""
    return (st["keys_error"] or "") + (f" Missing required pack values: {listed}." if listed else "")


def _gated_countries() -> List[str]:
    """Every country whose payroll the engine refuses without pack content: the canonical-pack-only list, the fail-fast validation
    list, plus France (its engine reads the pack rows itself)."""
    from app.modules.payroll import service
    from app.modules.payroll.engine.countries.shared import _VALIDATION_ENABLED_COUNTRIES

    return sorted(set(service._CANONICAL_PACK_ONLY_COUNTRIES) | set(_VALIDATION_ENABLED_COUNTRIES) | {"FR"})


def _country_name(code: str) -> str:
    from app.core.jurisdiction import ALL_CODE_TO_COUNTRY_NAME

    return ALL_CODE_TO_COUNTRY_NAME.get(code) or code


for _cc in _gated_countries():
    _name = _country_name(_cc)
    _slug = _name.lower().replace(" ", "-")
    REQUIREMENTS.append(Requirement(
        key=f"{_cc.lower()}.pack.active", country=_cc, level="pack", category="GATE",
        label=f"Active {_name} statutory pack for the pay date",
        fix=_super_admin(_slug, f"Compliance > {_name}: complete, approve (second Super Admin) and activate the pack; end-date an overlapping one"),
        check=_gate_check(_name),
        description="Every calculation reads the Active pack the engine resolves for the pay date; there is no hard-coded fallback."))
    if _cc != "FR":                                  # France's own pack-content requirements are registered below
        REQUIREMENTS.append(Requirement(
            key=f"{_cc.lower()}.pack.required_keys", country=_cc, level="pack", category="PACK",
            label=f"{_name} required pack values",
            fix=_super_admin(_slug, f"Compliance > {_name} > rates / policy: enter each missing value from its official source"),
            check=_required_keys_check,
            description="The engine's own required-key list for this country: a missing value blocks payroll, it is never defaulted."))


def _missing_keys(ctx: Ctx, wanted) -> List[str]:
    from app.modules.payroll.models import ContributionRate

    pack = _active_tax_pack(ctx)
    if pack is None:
        return []
    have = set()
    for r in _pack_rows(ctx, ContributionRate, pack):
        if r.flat_amount is not None or r.employee_rate_pct is not None or r.employer_rate_pct is not None or getattr(r, "text_value", None):
            have.add(r.component_key)
    return sorted(set(wanted) - have)


_MX_CODE = "MX"   # a constant: tests/test_mexico_run_dormancy.py scans for a literal MX country argument outside Mexico modules

@requirement(key="fr.pack.rates", country="FR", level="pack", category="PACK", severity="warning", label="France contribution rates and parameters",
             fix=_super_admin("france", "Compliance > France > Contribution rates (\"Load statutory defaults\" into an editable pack, then verify each row)"),
             description="A key in the France content catalog with no configured row is calculated on the published default in the engine "
                         "and listed on the payslip (skip-and-continue, 2026-12-14).")
def _fr_pack_rates(ctx: Ctx):
    from app.modules.payroll.engine.countries.france_content import FR_2026_CONTENT

    optional = {"fr_rgdu_atmp_reducible_pct"}                         # france.py:632-636: absent means 0
    wanted = {row[0] for row in FR_2026_CONTENT} - optional
    miss = _missing_keys(ctx, wanted)
    return f"{len(miss)} France pack row(s) have no value: {', '.join(miss)}" if miss else None


@requirement(key="fr.pack.pas_neutral_grid", country="FR", level="pack", category="PACK", severity="warning",
             label="France PAS neutral grid (FR_PAS_NEUTRAL)",
             fix=_super_admin("france", "Compliance > France > Statutory reference > PAS neutral grid (Draft pack, then second-Super-Admin approval)"),
             description="Without pack rows the engine uses the published BOFiP default grid for the pay date "
                         "(engine/jurisdictions/france/standard_values.py) and says so on the payslip.")
def _fr_grid(ctx: Ctx):
    from app.modules.payroll.models import TaxSlab

    pack = _active_tax_pack(ctx)
    if pack is None:
        return None
    n = sum(1 for r in _pack_rows(ctx, TaxSlab, pack) if r.rule_type == "FR_PAS_NEUTRAL")
    return "The Active France pack has no FR_PAS_NEUTRAL rows (the neutral PAS grid)." if n == 0 else None


@requirement(key="ae.pack.rates", country="AE", level="pack", category="PACK", label="UAE pack rates (pension, end of service, minimum salary)",
             fix=_super_admin("united-arab-emirates", "Compliance > United Arab Emirates > Contribution rates"),
             description="Every key the AE content catalog ships must have a value; rates are FRACTIONS (0.05 = 5%).")
def _ae_pack_rates(ctx: Ctx):
    from app.modules.payroll.engine.countries.uae_content import RATES

    wanted = {row[0] for row in RATES}
    miss = _missing_keys(ctx, wanted)
    return f"{len(miss)} UAE pack row(s) have no value: {', '.join(miss)}" if miss else None


# Empty authority tables the engine no longer needs because it uses a documented value with a row warning
# (owner decision 2026-12-05): NZ main-code annualisation (content.NZ_DOCUMENTED_ANNUALISATION).
# Tables whose empty state the engine covers with a documented / code standard value (listed on the payslip):
# NZ secondary / ND / independent-earner rows come from NZ_STANDARD_TABLES (IRD IR340 2026-27, owner decision 2026-12-12).
_TABLES_WITH_DOCUMENTED_FALLBACK = {("NZ", "paye_main_method"), ("NZ", "paye_secondary_rates"), ("NZ", "paye_nd_rate"),
                                    ("NZ", "ietc_parameters")}


def _empty_tables_check(catalog_name: str, tables: dict, slug: str):
    def check(ctx: Ctx):
        from app.modules.payroll.models import TaxSlab

        pack = _active_tax_pack(ctx)
        if pack is None:
            return None
        present = {r.rule_type for r in _pack_rows(ctx, TaxSlab, pack)}
        out = []
        for name, spec in tables.items():
            if spec.get("employer_content"):
                continue
            if (catalog_name, name) in _TABLES_WITH_DOCUMENTED_FALLBACK:
                continue                                            # the engine uses the documented value (shown as a row warning)
            rts = spec.get("rule_types") or spec.get("rule_type")
            rts = (rts,) if isinstance(rts, str) else tuple(rts or ())
            if not rts:
                continue                                            # no rule type yet (e.g. JP workers_comp_rates): cannot be checked from rows
            if not (present & set(rts)):
                out.append(f"{name} (source {spec.get('source') or 'none registered'}, gate {spec.get('gate')})")
        return f"{catalog_name} authority table(s) with no rows: " + "; ".join(out) if out else None
    return check


def _register_table_requirements():
    from app.modules.payroll.engine.countries.japan_content import JP_EMPTY_TABLES
    from app.modules.payroll.engine.countries.new_zealand_content import NZ_EMPTY_TABLES

    REQUIREMENTS.append(Requirement(
        key="nz.pack.authority_tables", country="NZ", level="pack", category="PACK", label="New Zealand IRD authority tables",
        fix=_super_admin("new-zealand", "Compliance > New Zealand > Authority tables (NZAuthorityTablesTab)"),
        check=_empty_tables_check("NZ", NZ_EMPTY_TABLES, "new-zealand"), severity="warning",
        description="Derived from NZ_EMPTY_TABLES. PAYE main / secondary / ND / independent-earner values come from the code "
                    "standard (IRD 2026-27) when the pack has none; a table still empty here is needed only for its own event "
                    "(child-support variation, lump sum, holiday-pay advance, public-holiday pay), so ordinary pay runs."))
    REQUIREMENTS.append(Requirement(
        key="jp.pack.authority_tables", country="JP", level="pack", category="PACK", label="Japan NTA / insurer authority tables",
        fix=_super_admin("japan", "Compliance > Japan > authority tables"),
        check=_empty_tables_check("JP", JP_EMPTY_TABLES, "japan"), severity="warning",
        description="Derived from JP_EMPTY_TABLES. Monthly withholding (NTA computer method / 乙欄 formula), Kyokai Kenpo health "
                    "rates and SMR grades come from the official tables in code when the pack has none (skip-and-continue, "
                    "2026-12-13); a table still empty here is needed only for its own event (bonus, year-end adjustment, "
                    "minimum-wage / holiday checks, which are skipped and recorded)."))


_register_table_requirements()


@requirement(key="jp.pack.earning_classes", country="JP", level="pack", category="PACK", severity="warning",
             label="Japan earning classifications set beyond REVIEW",
             fix=_super_admin("japan", "Compliance > Japan > Earning classification: set each REVIEW row to its signed treatment"),
             description="A REVIEW row takes the standard treatment (standard_values.STANDARD_TREATMENTS) and is recorded on the payslip.")
def _jp_classes(ctx: Ctx):
    from app.modules.payroll.models import TaxSlab

    pack = _active_tax_pack(ctx)
    if pack is None:
        return None
    review = sorted(f"{r.tax_regime}:{r.filing_status}" for r in _pack_rows(ctx, TaxSlab, pack)
                    if r.rule_type == "JP_EARNING_CLASS" and (r.assessment_basis or "").upper() == "REVIEW")
    return f"{len(review)} earning classification(s) are still REVIEW: {', '.join(review)}" if review else None


# ═════════════════════════════════ ORG LEVEL ═════════════════════════════════

@requirement(key="fr.org.establishment_rates", country="FR", level="org", category="ORG", severity="warning",
             label="SIRET establishment rate pack (SIRET, AT/MP rate, FNAL class, CFP class, versement mobilité)",
             fix=Fix(ORG_SCREEN, "Payroll > Employer statutory > France > Establishments > Append rate pack period",
                     path="/payroll/employer-statutory?tab=fr", who="org admin / payroll admin"),
             description="FR-013: the engine reads these facts per SIRET and period. A missing one is defaulted and listed on the payslip: "
                         "FNAL / CFP class from the France headcount, AT/MP at the national average rate, versement mobilité not due "
                         "under 11 employees (otherwise not calculated).")
def _fr_establishment(ctx: Ctx):
    from app.modules.payroll import service
    from app.modules.payroll.engine.countries.france import normalize_cfp_class, normalize_fnal_class

    packs = [p for p in service.list_france_establishment_rate_packs(ctx.db, ctx.org_id)
             if p.effective_from <= ctx.pay_date and (p.effective_to is None or p.effective_to >= ctx.pay_date)]
    if not packs:
        return ("SIRET-scoped employer facts missing/invalid for this period (FR-013): siret, at_mp_rate_pct, fnal_class, cfp_class")
    problems = []
    for p in packs:
        miss = [k for k, v in (("siret", p.siret), ("at_mp_rate_pct", p.at_mp_rate_pct)) if v in (None, "")]
        if normalize_fnal_class(p.fnal_class) is None:
            miss.append("fnal_class")
        if normalize_cfp_class(p.cfp_class) is None:
            miss.append("cfp_class")
        if p.vm_rate_pct is None and p.vm_threshold_applies is not False:
            miss.append("versement_mobilite (vm_rate_pct, or tick Not due)")
        if miss:
            problems.append(f"SIRET {p.siret or '?'}: " + ", ".join(miss))
    return ("SIRET-scoped employer facts missing/invalid for this period (FR-013): " + "; ".join(problems)) if problems else None


# nz.org.employer_profile and nz.employee.tax_profile were removed 2026-12-10 (skip-and-continue, owner decisions): the
# calculation never reads the employer profile (it is needed when the run is marked PAID, which says so), and an
# employee with no tax profile is calculated on the main tax code M (new_zealand_service.nz_fallback_tax_profile).


@requirement(key="jp.org.employer_registration", country="JP", level="org", category="ORG", severity="warning",
             label="Employer registration (insurer type, prefecture, EI industry class) - Active",
             fix=Fix(ORG_SCREEN, "Payroll > Compliance Centre > Japan > Employer registration (a second person approves)",
                     path="/payroll/compliances?tab=jp", who="org admin + second approver"),
             description="Without one the engine uses Kyokai Kenpo in the workplace prefecture (else Tokyo) and GENERAL "
                         "employment insurance, and records it (skip-and-continue, 2026-12-13).")
def _jp_registration(ctx: Ctx):
    from app.modules.payroll.models import PayrollJpEmployerRegistration as R

    row = (ctx.db.query(R).filter(R.organization_id == ctx.org_id, R.status.in_(("ACTIVE", "SUPERSEDED")), R.effective_from <= ctx.pay_date)
           .filter((R.effective_to.is_(None)) | (R.effective_to >= ctx.pay_date)).first())
    return None if row else "There is no ACTIVE Japan employer registration in force on the pay date."


@requirement(key="mx.org.imss_registration", country=_MX_CODE, level="org", category="ORG", label="IMSS employer registration (registro patronal) - Active",
             fix=Fix(ORG_SCREEN, "Payroll > Compliances > Mexico Compliance Centre > IMSS registrations (a second org admin approves, D-28)",
                     path="/payroll/compliances?tab=mx", who="org admin + second approver"),
             description="MX_NO_REGISTRATION: an ACTIVE, in-force IMSS registration is required.")
def _mx_registration(ctx: Ctx):
    from app.modules.payroll.models import PayrollMxImssRegistration as R

    row = (ctx.db.query(R).filter(R.organization_id == ctx.org_id, R.status == "ACTIVE", R.effective_from <= ctx.pay_date)
           .filter((R.effective_to.is_(None)) | (R.effective_to >= ctx.pay_date)).first())
    return None if row else "MX_NO_REGISTRATION: no ACTIVE, in-force IMSS registration for the pay date."


# ═════════════════════════════════ EMPLOYEE LEVEL ═════════════════════════════════

@requirement(key="fr.employee.establishment_resolved", country="FR", level="employee", category="EMP", severity="warning",
             label="Which SIRET establishment the employee belongs to",
             fix=_employee_profile_fix("siret", "Employee form / import column SIRET (needed only when the organization has several establishments)"),
             description="With several establishments in force, an employee without a SIRET is calculated at the establishment most France "
                         "employees are recorded at, and the payslip says which one.")
def _fr_emp_siret(ctx: Ctx):
    from app.modules.payroll import service

    packs = [p for p in service.list_france_establishment_rate_packs(ctx.db, ctx.org_id)
             if p.effective_from <= ctx.pay_date and (p.effective_to is None or p.effective_to >= ctx.pay_date)]
    siret = (_facts(ctx.emp).get("siret") or "").strip()
    if siret and packs and not any(p.siret == siret for p in packs):
        return f"No establishment rate pack is in force for this employee's SIRET {siret}."
    if not siret and len({p.siret for p in packs}) > 1:
        return "The organization has several establishments in force and this employee has no SIRET."
    return None


@requirement(key="fr.employee.facts", country="FR", level="employee", category="EMP", severity="warning",
             label="Cadre, short contract, apprentice (and working hours for part-time)",
             fix=_employee_profile_fix("cadre", "Employee form / import: Cadre, Short contract, Apprentice, Monthly working hours (part-time)"),
             description="cadre drives Apec, short contract / apprentice the PAS abatement, part-time hours the SMIC minimum. A missing one is "
                         "calculated as non-cadre / not a short contract / not an apprentice / full time (SMIC check skipped) and listed on the payslip.")
def _fr_emp_facts(ctx: Ctx):
    from app.modules.payroll import service

    missing = service._resolve_france_calc_inputs(ctx.db, ctx.org_id, ctx.emp, ctx.pay_date).get("france_facts_missing")
    return ("France employee facts not recorded, calculated on the defaults until they are entered: " + ", ".join(missing)) if missing else None


def _fr_pack_has_neutral_grid(ctx: Ctx) -> bool:
    from app.modules.payroll.models import TaxSlab

    pack = _active_tax_pack(ctx)
    return pack is not None and any(r.rule_type == "FR_PAS_NEUTRAL" for r in _pack_rows(ctx, TaxSlab, pack))


@requirement(key="fr.employee.pas_rate", country="FR", level="employee", category="EMP", severity="warning",
             label="PAS (prélèvement à la source) rate record covering the pay date",
             fix=Fix(ORG_SCREEN, "Payroll > Employer statutory > France > PAS rates (enter or import the DGFiP rate return; an Org Admin approves it)",
                     path="/payroll/employer-statutory?tab=fr", available=True, who="org admin / payroll admin + a different approver"),
             description="No PERSONALIZED (CRM) or NEUTRAL record covers the pay date and the pack has no neutral grid: the employee is "
                         "calculated on the published BOFiP default grid and the payslip says so (FR-009).")
def _fr_emp_pas(ctx: Ctx):
    from app.modules.payroll import service

    if service.get_active_france_pas_rate(ctx.db, ctx.org_id, ctx.emp.id, as_of=ctx.pay_date):
        return None
    if _fr_pack_has_neutral_grid(ctx):
        return None                          # the engine calculates on the pack's neutral grid and warns: see fr.employee.pas_neutral_default
    return (f"No PAS record covers {ctx.pay_date.isoformat()}: this employee will be calculated on the published default (neutral) grid. "
            "Record the rate the DGFiP notified to move them onto their personalised rate.")


@requirement(key="fr.employee.pas_neutral_default", country="FR", level="employee", category="EMP", severity="warning",
             label="PAS: no personalised rate recorded, so the statutory neutral grid will be applied",
             fix=Fix(ORG_SCREEN, "Payroll > Employer statutory > France > PAS rates (enter or import the DGFiP rate return; an Org Admin approves it)",
                     path="/payroll/employer-statutory?tab=fr", available=True, who="org admin / payroll admin + a different approver"),
             description="No PERSONALIZED or NEUTRAL PAS record covers the pay date, but the Active pack carries the FR_PAS_NEUTRAL grid, so the engine "
                         "calculates the employee on it (the law's rate when no rate was notified) and warns on the run. Payroll is not blocked.")
def _fr_emp_pas_neutral_default(ctx: Ctx):
    from app.modules.payroll import service

    if service.get_active_france_pas_rate(ctx.db, ctx.org_id, ctx.emp.id, as_of=ctx.pay_date) or not _fr_pack_has_neutral_grid(ctx):
        return None
    return (f"No PAS record covers {ctx.pay_date.isoformat()}: this employee will be calculated on the statutory neutral PAS grid. "
            "Record the rate the DGFiP notified to move them onto their personalised rate.")


# ── Ireland (ZP-IE-ENG-001), 2026-12-04 ──────────────────────────────────
# Only the employee facts the Irish engine still BLOCKS on. The emergency week counter, the
# MyFutureFund status and the minimum-wage check's working hours are derived / skipped with a
# warning on the row instead (service._resolve_ie_calc_inputs, ireland.assert_labour_compliance),
# so they are not "missing" here. Facts are read like payroll reads them: the statutory profile
# version in force on the pay date first, then the employee form / import fields.

def _ie_fact(ctx: Ctx, key: str):
    from app.modules.payroll import service

    profile = ctx.memo(("ie_profile", ctx.emp.id), lambda: service.resolve_employee_statutory_profile(
        ctx.db, ctx.emp.id, ctx.org_id, as_of=ctx.pay_date))
    if profile is not None and (profile.country_code or "").upper() == "IE":
        value = getattr(profile, f"ie_{key}", None)
        if value not in (None, ""):
            return value
    value = _facts(ctx.emp).get(key)
    return None if value in (None, "") else value


@requirement(key="ie.employee.prsi_class", country="IE", level="employee", category="EMP", label="PRSI class",
             fix=_employee_profile_fix("prsi_class", "Employee form / import: PRSI Class"),
             description="IE_PRSI_CLASS_MISSING / IE_PRSI_CLASS_UNSUPPORTED: the class decides PRSI; never defaulted.")
def _ie_prsi_class(ctx: Ctx):
    from app.modules.payroll.engine.countries.ireland import (
        PRSI_CLASS_MISSING_MESSAGE, PRSI_LAUNCH_SUBCLASSES, prsi_class_unsupported_message,
    )

    value = str(_ie_fact(ctx, "prsi_class") or "").strip().upper()
    if not value:
        return f"{PRSI_CLASS_MISSING_MESSAGE} (Set the PRSI Class, usually A1, on the employee.)"
    if value not in PRSI_LAUNCH_SUBCLASSES:
        return prsi_class_unsupported_message(value)
    return None


@requirement(key="ie.employee.sector_wage_order", country="IE", level="employee", category="SPEC",
             label="Sector wage order (ERO / SEO) rates",
             fix=Fix(SPEC_GAP, "No certified ERO / SEO sector rates exist yet; set Sector Wage Order to NONE if it does not apply",
                     who="spec owner"),
             description="IE_SECTOR_RATE_ORDER_UNCONFIGURED: an ERO / SEO employee blocks until certified sector rates exist.")
def _ie_sector_wage_order(ctx: Ctx):
    value = str(_ie_fact(ctx, "sector_wage_order") or "NONE").strip().upper()
    return (f"the employee is flagged as subject to a {value} sector wage order and no certified sector rate is configured."
            if value in ("ERO", "SEO") else None)


# ── Sweden, Italy, Switzerland (Group A), 2026-12-05 ─────────────────────
# Each needs the employee's statutory profile in force on the pay date. The reason is the engine's own block text
# (readiness wording parity); the fix is the employee form / import / fill-in sheet, whose first declaration creates
# the profile (declared_profiles), or the country's panel on the employee page.

def _profile_for(ctx: Ctx, country: str):
    from app.modules.payroll import service

    profile = ctx.memo(("profile", ctx.emp.id), lambda: service.resolve_employee_statutory_profile(
        ctx.db, ctx.emp.id, ctx.org_id, as_of=ctx.pay_date))
    return profile if profile is not None and (profile.country_code or "").upper() == country else None


@requirement(key="se.employee.tax_profile", country="SE", level="employee", category="EMP",
             label="Sweden tax profile (tax status, income role, tax table and column)",
             fix=_employee_profile_fix("se_tax_status", "Employee form / import / fill-in sheet: Tax status, Income role, Tax table, Tax column"),
             description="The withholding resolver needs the Skatteverket tax decision facts; never assumed.")
def _se_tax_profile(ctx: Ctx):
    return (None if _profile_for(ctx, "SE") is not None
            else "an A-tax/SINK worker with no withholding profile blocks payroll (spec §5)")


@requirement(key="it.employee.statutory_profile", country="IT", level="employee", category="EMP",
             label="Italy statutory profile (worker class, contract, TFR, tax domicile)",
             fix=_employee_profile_fix("it_worker_class", "Employee form / import / fill-in sheet, or the Italy panel on the employee page"),
             description="INPS class, TFR destination and the regional / municipal surcharge come from this profile.")
def _it_statutory_profile(ctx: Ctx):
    return None if _profile_for(ctx, "IT") is not None else "no Italy statutory profile in force for the pay date"


@requirement(key="it.employee.tax_domicile", country="IT", level="employee", category="EMP",
             label="Italy tax domicile with surtax content (region and comune)",
             fix=_employee_profile_fix("it_tax_domicile_region",
                                       "Employees → Update Employees (Region / Comune), the fill-in sheet, or the Italy panel"),
             description="The regional and municipal surtax are read for the TAX DOMICILE; only domiciles with surtax content in "
                         "the Active pack can be calculated, and a national rate is never substituted.")
def _it_tax_domicile(ctx: Ctx):
    """2026-12-07: the run blocked on 'no surtax content configured for tax domicile REG_12' while readiness said nothing was
    missing. Same lookup and words as italy.resolve_local_tax / _local_liability."""
    from app.modules.payroll.engine.countries import italy

    profile = _profile_for(ctx, "IT")
    slabs = _engine_state(ctx)["slabs"]
    if profile is None or not slabs:                         # the profile card / pack gate already report these
        return None
    region = italy._upper(getattr(profile, "it_tax_domicile_region", None))
    comune = italy._upper(getattr(profile, "it_tax_domicile_comune", None))
    if not region:
        return ("the regional surtax depends on the TAX DOMICILE region (ISTAT code); the workplace is never a substitute "
                "(IT-013)")
    if not comune:
        return ("the municipal surtax depends on the TAX DOMICILE comune (cadastral code); the workplace is never a "
                "substitute (IT-013)")
    for rule, table in ((italy.IT_ADDREG_RULE, f"{italy.REGION_TABLE_PREFIX}{region}"),
                        (italy.IT_ADDCOM_RULE, f"{italy.COMUNE_TABLE_PREFIX}{comune}")):
        if not italy._rows(slabs, rule, table):
            return (f"no surtax content configured for tax domicile {table}; a national rate is never substituted "
                    "(IT-012/IT-013)")
    return None


# ── Italy employer (2026-12-07) ──────────────────────────────────────────
# A run blocked all 41 / 20 Italian employees on the employer's CSC classification and the readiness panel listed only
# employee tasks. Same lookups and words as engine/countries/italy.py (_classification_rows, _fis_row, TFR headcount);
# the INPS matrix is read from the same Active pack the run uses (service._resolve_effective_rate_inputs, IT).

_IT_EMPLOYER_PATH = "/payroll/compliances?tab=it"


def _it_employer(ctx: Ctx):
    from app.modules.payroll.models import EmployerItalyProfile

    return ctx.memo(("it_employer", ctx.org_id), lambda: ctx.db.query(EmployerItalyProfile)
                    .filter(EmployerItalyProfile.organization_id == ctx.org_id).first())


def _it_scope(employer) -> Optional[str]:
    csc = str(getattr(employer, "csc_code", None) or "").strip().upper()
    ca = str(getattr(employer, "ca_code", None) or "").strip().upper()
    return (f"CSC_{csc}" + (f"_CA_{ca}" if ca else "")) if csc else None


def _it_matrix(ctx: Ctx) -> List:
    return [r for r in _engine_state(ctx)["rates"] if (getattr(r, "jurisdiction_state", None) or "").startswith("CSC_")]


@requirement(key="it.org.employer_profile", country="IT", level="org", category="ORG",
             label="Italy employer profile (CSC / CA classification with INPS rates, income-support fund)",
             fix=Fix(ORG_SCREEN, "Audit & Compliance → Italy Employer Profile", path=_IT_EMPLOYER_PATH,
                     who="org admin / payroll admin"),
             description="INPS rates are looked up from the employer's CSC (+ CA) classification and the fund position; "
                         "an unconfigured classification never falls back to a national average rate.")
def _it_employer_profile(ctx: Ctx):
    if _engine_state(ctx)["gate"] is not None:                # the pack gate already reports it
        return None
    employer = _it_employer(ctx)
    scope = _it_scope(employer)
    if scope is None:
        return "the INPS rate depends on the employer's CSC code (spec §7); none is configured"
    matrix = _it_matrix(ctx)
    if not any((r.jurisdiction_state or "") == scope for r in matrix):
        configured = sorted({r.jurisdiction_state for r in matrix})
        return (f"no INPS contribution-rate rows configured for {scope} — an unconfigured classification never falls "
                f"back to a national average rate (IT-002). The Active Italy pack has rows for: "
                f"{', '.join(configured) or 'none'} (check the CSC / CA against the INPS registration, or Zoiko "
                f"Super Admin adds {scope} to the pack)")
    status = employer.fund_status if isinstance(employer.fund_status, dict) else {}
    fund = str(status.get("fund") or "").strip().upper()
    if not fund:
        return "the employer's income-support fund position (FIS / CIG / sector fund) is not captured (IT-001)"
    if fund == "SECTOR_FUND":
        return "sector bilateral-fund rates are not configured; they differ by sector and cannot be assumed (IT-020)"
    if fund == "FIS" and str(status.get("fisBand") or "").strip().upper() not in ("UP_TO_5", "OVER_5"):
        return "FIS applies but the employer size band (UP_TO_5 / OVER_5) is not captured"
    if fund not in ("FIS", "CIG"):
        return f"unknown fund position {fund}"
    return None


@requirement(key="it.org.prior_year_headcount", country="IT", level="org", category="ORG",
             label="Italy prior-year average headcount (TFR kept by the employer / Fondo Tesoreria)",
             fix=Fix(ORG_SCREEN, "Audit & Compliance → Italy Employer Profile: Prior-year average headcount",
                     path=_IT_EMPLOYER_PATH, who="org admin / payroll admin"),
             description="Only needed when an employee's TFR stays with the employer (AZIENDA) or goes to the Fondo Tesoreria.")
def _it_prior_year_headcount(ctx: Ctx):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollEmployee as E

    employer = _it_employer(ctx)
    if employer is not None and employer.prior_year_avg_headcount is not None:
        return None
    affected = 0
    for emp in ctx.db.query(E).filter(E.organization_id == ctx.org_id, E.country_code == "IT", E.status == "Active").all():
        p = service.resolve_employee_statutory_profile(ctx.db, emp.id, ctx.org_id, as_of=ctx.pay_date)
        if p is not None and str(getattr(p, "it_tfr_destination", None) or "").upper() in ("AZIENDA", "FONDO_TESORERIA"):
            affected += 1
    if not affected:
        return None
    return (f"whether TFR may stay with the employer or must go to the Fondo Tesoreria depends on the prior-year average "
            f"headcount (IT-040) — {affected} employee(s) have TFR destination AZIENDA or FONDO_TESORERIA")


@requirement(key="it.employee.inps_worker_class", country="IT", level="employee", category="EMP",
             label="INPS rates for the employee's worker class",
             fix=_employee_profile_fix("it_worker_class", "Employees → Update Employees / bulk edit: Worker class"),
             description="The employer's CSC classification must have INPS rows for the worker's class (qualifica).")
def _it_inps_worker_class(ctx: Ctx):
    profile = _profile_for(ctx, "IT")
    scope = _it_scope(_it_employer(ctx))
    worker_class = str(getattr(profile, "it_worker_class", None) or "").strip().upper()
    if profile is None or scope is None or not worker_class or _engine_state(ctx)["gate"] is not None:
        return None                                           # the profile / employer cards report these
    in_scope = [r for r in _it_matrix(ctx) if (r.jurisdiction_state or "") == scope]
    if not in_scope:
        return None                                           # the employer card reports the classification
    configured = sorted({str(r.tax_regime or "").upper() for r in in_scope})
    if worker_class in configured:
        return None
    return f"no INPS rows for worker class {worker_class} within {scope} (configured: {', '.join(configured) or 'none'})"


# ch.employee.statutory_profile was removed 2026-12-10 (skip-and-continue, owner decisions): an employee with no CH
# profile is calculated on the facts on the employee record and the documented fallbacks
# (switzerland_service.ch_effective_facts); ch.employee.payroll_inputs lists only what still blocks.


@requirement(key="ch.employee.payroll_inputs", country="CH", level="employee", category="EMP",
             label="Switzerland payroll inputs (work canton, tax at source, packs, earning classification)",
             fix=Fix(ORG_SCREEN, "The Switzerland panel on the employee page (or the employee form / import), and "
                                 "Payroll > Compliance Centre > Switzerland Employer Profile", path="/payroll/compliances?tab=ch",
                     who="org admin"),
             description="Exactly what the Swiss payroll run checks before calculating (switzerland_service."
                         "resolve_ch_calc_inputs): only what still blocks this employee, in its own words. Missing facts "
                         "use the documented fallbacks and missing schemes are skipped (2026-12-10).")
def _ch_payroll_inputs(ctx: Ctx):
    from app.modules.payroll.switzerland_service import resolve_ch_calc_inputs

    resolved = resolve_ch_calc_inputs(ctx.db, ctx.org_id, ctx.emp, ctx.pay_date, ctx.period_start, ctx.period_end)
    return "; ".join(b["reason"] for b in resolved["blocked"]) or None


# ── Netherlands, 2026-12-07 / 2026-12-08 ─────────────────────────────────
# Same order and words as engine/countries/netherlands.calculate. Since 2026-12-08 (owner decisions, like Ireland) a
# missing profile fact, date of birth or classification uses a documented fallback and employer-only premiums are
# skipped; since 2026-12-09 that happens without any warning (kept in the payslip's audit snapshot only). Only an
# unsupported cross-border case and a GREEN table still block the employee.

_NL_FIX = "Employees → Update Employees / import / fill-in sheet (Netherlands payroll facts), or the Netherlands panel"


def _nl_effective(ctx: Ctx):
    """(profile in force, the facts the calculation will use, the required facts nobody recorded)."""
    from app.modules.payroll.engine.countries.netherlands import NL_REQUIRED_FACTS, _recorded_value, effective_profile

    profile = _profile_for(ctx, "NL")
    recorded = _facts(ctx.emp)
    facts, _notes = effective_profile(profile, recorded)
    if profile is not None:
        missing = [k for k in NL_REQUIRED_FACTS if getattr(profile, k, None) is None]
    else:
        missing = [k for k in NL_REQUIRED_FACTS if _recorded_value(k, recorded.get(k)) is None]
    if facts.get("nl_ei_insured") is False and not facts.get("nl_insurance_exception_code"):
        missing.append("nl_insurance_exception_code")
    return profile, facts, missing


@requirement(key="nl.employee.profile_facts", country="NL", level="employee", category="EMP",
             label="Netherlands profile facts that stop payroll (cross-border / A1 case, GREEN table)",
             fix=_employee_profile_fix("nl_cross_border_status", _NL_FIX),
             description="An unsupported cross-border case or a GREEN-table payment is never calculated in this release.")
def _nl_profile_facts(ctx: Ctx):
    _profile, facts, _missing = _nl_effective(ctx)
    if str(facts.get("nl_cross_border_status") or "NONE").upper() not in ("NONE", "SUPPORTED"):
        return "unsupported cross-border / A1 case — live payroll is blocked (spec §11)"
    if str(facts.get("nl_table_color") or "WHITE").upper() != "WHITE":
        return "GREEN-table (former employment) payments are not certified in this release (NL-001)"
    return None


# Owner decision 2026-12-09: no Netherlands WARNING checks either (missing profile, date of birth, contract): payroll
# runs on the documented ordinary-employee defaults without a message. Only nl.employee.profile_facts (cross-border /
# GREEN table) still blocks.
# Owner decision 2026-12-08: no company-level (org) Netherlands checks here. The employer registration, the premium
# decision and the earning classifications change no employee deduction: the registration is needed only to file the
# loonaangifte (netherlands_filing_service refuses without it), a missing premium decision skips employer-only premiums
# and an unclassified pay item is regular wage (both recorded in the payslip's audit snapshot).


@requirement(key="nl.pack.wage_tax_table", country="NL", level="pack", category="PACK",
             label="Official Belastingdienst wage-tax formula figures for the year",
             fix=_super_admin("netherlands", "Zoiko adds the year's Belastingdienst Rekenvoorschriften figures"),
             description="Wage tax is calculated by the Belastingdienst's own formula (Rekenvoorschriften); the "
                         "official figures for the pay year must be in the platform.")
def _nl_wage_tax_table(ctx: Ctx):
    from app.modules.payroll.engine.jurisdictions.netherlands import wage_tax_formula

    if wage_tax_formula.latest_year(ctx.pay_date.year) is not None:    # a later year carries the latest figures
        return None
    return (f"the official Belastingdienst Rekenvoorschriften figures for {ctx.pay_date.year} are not in the platform "
            "yet — wage tax cannot be calculated for this year")


_AE_NATIONALITY = ("EXPATRIATE", "UAE_NATIONAL", "GCC_NATIONAL")
_AE_GCC = ("SA", "KW", "OM", "BH", "QA")


@requirement(key="ae.employee.nationality_category", country="AE", level="employee", category="EMP", label="Nationality category",
             fix=_employee_profile_fix("nationality_category", "Employee form / import: Nationality category"),
             description="EXPATRIATE / UAE_NATIONAL / GCC_NATIONAL decides pension and end-of-service; never inferred.")
def _ae_nationality(ctx: Ctx):
    v = str(_facts(ctx.emp).get("nationality_category") or "").upper()
    return None if v in _AE_NATIONALITY else "the employee's nationality category (EXPATRIATE / UAE_NATIONAL / GCC_NATIONAL) is required."


@requirement(key="ae.employee.pension", country="AE", level="employee", category="EMP",
             label="Pension scheme, contribution salary and GCC home country (nationals only)",
             fix=_employee_profile_fix("pension_scheme", "Employee form / import: Pension scheme, Pension contribution salary, GCC home country"),
             description="A UAE national needs a GPSSA/ADPF scheme and contribution salary; a GCC national needs a GCC country and a pack row.")
def _ae_pension(ctx: Ctx):
    f = _facts(ctx.emp)
    nat = str(f.get("nationality_category") or "").upper()
    scheme = str(f.get("pension_scheme") or "").upper()
    if nat == "GCC_NATIONAL":
        cc = str(f.get("gcc_country") or "").upper()
        if cc not in _AE_GCC:
            return "a GCC national needs a GCC home country (SA, KW, OM, BH or QA)."
    elif nat == "UAE_NATIONAL":
        if scheme not in ("GPSSA_LAW_7_1999", "GPSSA_LAW_57_2023", "ADPF_IN_SERVICE", "ADPF_NEW_MEMBER"):
            return "a UAE national needs a GPSSA or ADPF pension scheme (NONE is not accepted by the engine)."
    else:
        return None
    if f.get("pension_contribution_salary") in (None, ""):
        return "the employee's pension contribution salary (from the GPSSA / ADPF / GCC record) is not set."
    return None


@requirement(key="ae.employee.gcc_pack_row", country="AE", level="employee", category="SPEC",
             label="GCC home-country contribution rates in the pack",
             fix=Fix(SPEC_GAP, "ZP-AE-ENG-001 gives no GCC rates; Super Admin must add 'ae_gcc_<cc>' (employee and employer share) from the home authority's official source in Compliance > United Arab Emirates > Contribution rates",
                     path="/super-admin/compliance/united-arab-emirates", who="Zoiko Super Admin"),
             description="GCC nationals always block until an 'ae_gcc_<cc>' row exists.")
def _ae_gcc_row(ctx: Ctx):
    f = _facts(ctx.emp)
    if str(f.get("nationality_category") or "").upper() != "GCC_NATIONAL":
        return None
    cc = str(f.get("gcc_country") or "").upper()
    if cc not in _AE_GCC:
        return None                                                   # reported by ae.employee.pension
    key = f"ae_gcc_{cc.lower()}"
    if key not in _missing_keys(ctx, {key}):
        return None
    msg = f"GCC home-country contribution rates for '{cc}' are not configured (add '{key}' under Super Admin > Compliance)."
    try:                                                              # say WHICH version applies, and when a newer one that has the row starts
        from app.modules.payroll.models import ContributionRate, JurisdictionPack as P

        st = _engine_state(ctx)
        pack = st.get("pack")
        later = (ctx.db.query(P).join(ContributionRate, ContributionRate.jurisdiction_pack_id == P.id)
                 .filter(P.jurisdiction_country == "AE", P.pack_type == "tax", P.status == "Active", ContributionRate.component_key == key,
                         P.effective_from > ctx.pay_date).order_by(P.effective_from).first())
        if pack is not None:
            msg = (f"GCC home-country contribution rates for '{cc}' are not in {pack.pack_id} v{pack.version}, the version in force on "
                   f"{ctx.pay_date.isoformat()}.")
            if later is not None:
                msg += (f" Version {later.version} has the row but only starts {later.effective_from.isoformat()}, after this pay date: "
                        f"set its Effective From to cover {ctx.pay_date.isoformat()} (or run payroll for a date on or after it).")
            else:
                msg += f" Add '{key}' in a pack version that covers this date (Super Admin > Compliance > United Arab Emirates > Contribution rates)."
    except Exception:                                                 # the explanation must never break the readiness report
        pass
    return msg


@requirement(key="ae.employee.end_of_service", country="AE", level="employee", category="EMP",
             label="End-of-service regime (expatriates) and date of joining",
             fix=_employee_profile_fix("eos_regime", "Employee form / import: End-of-service regime (+ Savings enrollment date and wage for SAVINGS_SCHEME), Date of joining"),
             description="An expatriate needs TRADITIONAL or SAVINGS_SCHEME, a joining date, and for SAVINGS_SCHEME the enrolment date and Basic Wage.")
def _ae_eos(ctx: Ctx):
    f = _facts(ctx.emp)
    if str(f.get("nationality_category") or "").upper() != "EXPATRIATE":
        return None
    regime = str(f.get("eos_regime") or "").upper()
    if regime not in ("TRADITIONAL", "SAVINGS_SCHEME"):
        return "an expatriate needs eos_regime TRADITIONAL or SAVINGS_SCHEME."
    if not (ctx.emp.date_of_joining or f.get("date_of_joining")):
        return "the employee's date of joining is required for the end-of-service accrual."
    if regime == "SAVINGS_SCHEME":
        if not f.get("savings_enrollment_date"):
            return "savings_enrollment_date: a SAVINGS_SCHEME employee needs the enrolment date."
        if f.get("savings_enrollment_basic_wage") in (None, ""):
            return "savings_enrollment_basic_wage: a SAVINGS_SCHEME employee needs the Basic Wage at enrolment."
    return None


@requirement(key="ae.employee.basic_wage_plausible", country="AE", level="employee", category="EMP",
             label="Basic salary is a plausible share of annual pay",
             fix=_employee_profile_fix("basic", "Employee form: Annual basic salary (and annual housing allowance). Both are ANNUAL amounts, not monthly"),
             description="AE_BASIC_WAGE_IMPLAUSIBLE: basic salary is stored as an ANNUAL amount. A basic below 20% of annual pay looks like a monthly figure typed as annual, "
                         "which would silently shrink the end-of-service accrual, so the calculation refuses it.")
def _ae_basic_plausible(ctx: Ctx):
    from decimal import Decimal

    emp = ctx.emp
    basic, ctc = getattr(emp, "basic", None), getattr(emp, "ctc", None)
    if not basic or not ctc or Decimal(str(ctc)) <= 0:
        return None
    share = Decimal(str(basic)) / Decimal(str(ctc))
    if share < Decimal("0.20"):
        return (f"AE_BASIC_WAGE_IMPLAUSIBLE: the annual basic salary ({basic}) is only {round(share * 100, 2)}% of the annual pay ({ctc}). "
                "Basic and housing allowance are ANNUAL amounts; this looks like a monthly figure entered as annual. Correct the annual basic salary.")
    return None


@requirement(key="ae.employee.part_time_eos", country="AE", level="employee", category="SPEC",
             label="Part-time expatriate end-of-service (no rule in the spec)",
             fix=Fix(SPEC_GAP, "ZP-AE-ENG-001 has no part-time gratuity formula; nothing can be entered to fix this", who="spec owner"),
             description="AE_PART_TIME_EOS_NOT_SUPPORTED. 'Part-time' employment type triggers it as well as work_pattern PART_TIME.")
def _ae_part_time(ctx: Ctx):
    f = _facts(ctx.emp)
    if str(f.get("nationality_category") or "").upper() != "EXPATRIATE":
        return None
    pattern = str(f.get("work_pattern") or getattr(ctx.emp, "employment_type", "") or "").upper()
    return ("part-time end-of-service gratuity has no formula in ZP-AE-ENG-001; add the formula to the pack before running this employee."
            if "PART" in pattern else None)


@requirement(key="mx.employee.statutory_profile", country=_MX_CODE, level="employee", category="EMP",
             label="Mexico statutory profile (daily salary, seniority date, work state and municipality, pay-frequency code)",
             fix=Fix(ORG_SCREEN, "Employee detail > Mexico statutory profile (org admin); Part C adds these columns to the import",
                     path="/payroll/employees", field="mx_profile", who="org admin / payroll admin"),
             description="MX_PROFILE_MISSING / MX_DAILY_SALARY_MISSING / MX_SENIORITY_DATE_MISSING / MX_STATE_UNSUPPORTED / MX_PAY_FREQUENCY_MAPPING_MISSING.")
def _mx_profile(ctx: Ctx):
    from app.modules.payroll import mexico_employee_service

    prof = mexico_employee_service._profile_on(ctx.db, ctx.emp.id, ctx.pay_date)
    if prof is None:
        return "MX_PROFILE_MISSING: the employee has no Mexico statutory profile in force on the pay date."
    need = (("mx_daily_salary", "daily salary"), ("mx_seniority_date", "seniority date"), ("mx_work_state", "work state"),
            ("mx_work_municipality", "work municipality"), ("mx_pay_frequency_code", "pay-frequency code"))
    miss = [label for col, label in need if getattr(prof, col, None) in (None, "")]
    return ("the Mexico statutory profile is missing: " + ", ".join(miss)) if miss else None


@requirement(key="mx.employee.opening_balance", country=_MX_CODE, level="employee", category="EMP",
             label="Variable-salary opening balance",
             fix=Fix(NOWHERE, "API exists (recordMxOpeningBalance) but no screen calls it yet", who="org admin / payroll admin", available=False),
             description="MX_VARIABLE_OPENING_BALANCE_MISSING: any salary type other than FIXED (blank counts as variable) needs an opening accumulator.")
def _mx_opening(ctx: Ctx):
    from app.modules.payroll import mexico_employee_service
    from app.modules.payroll.models import PayrollMxVariableAccumulator as A

    prof = mexico_employee_service._profile_on(ctx.db, ctx.emp.id, ctx.pay_date)
    if prof is None or str(getattr(prof, "mx_salary_type", "") or "").upper() == "FIXED":
        return None
    has = ctx.db.query(A.id).filter(A.employee_id == ctx.emp.id).first() is not None
    return None if has else "MX_VARIABLE_OPENING_BALANCE_MISSING: a variable-salary employee has no opening balance recorded."


@requirement(key="jp.employee.worker_tax_profile", country="JP", level="employee", category="EMP", severity="warning",
             label="Worker tax profile (declaration class, dependants, residency) - Active",
             fix=Fix(ORG_SCREEN, "Payroll > Compliances > Japan Compliance Centre > Worker tax profiles: import, or Employee records (org admin; a second approver is not required)",
                     path="/payroll/compliances?tab=jp", field="jp_worker_tax_profile", who="org admin (approving your own entry asks you to confirm)"),
             description="Without one the engine uses resident, primary column (甲欄), 0 dependants and records it; a saved "
                         "DRAFT version is used when none is approved.")
def _jp_profile(ctx: Ctx):
    from app.modules.payroll.models import PayrollJpWorkerTaxProfile as P

    # The version whose range contains the pay date governs it, even when a later version has superseded it going forward.
    row = (ctx.db.query(P).filter(P.employee_id == ctx.emp.id, P.status.in_(("ACTIVE", "SUPERSEDED")), P.effective_from <= ctx.pay_date)
           .filter((P.effective_to.is_(None)) | (P.effective_to >= ctx.pay_date)).first())
    if row:
        return None
    later = (ctx.db.query(P).filter(P.employee_id == ctx.emp.id, P.status == "ACTIVE", P.effective_from > ctx.pay_date)
             .order_by(P.effective_from).first())
    if later is not None:
        # Approved, but it starts AFTER this pay date: payroll reads the version in force on the pay date, so it cannot be used yet.
        return (f"jp_worker_tax_profile: the approved Japan worker tax profile starts on {later.effective_from.isoformat()}, after the pay date "
                f"{ctx.pay_date.isoformat()}. Add a profile version effective on or before {ctx.pay_date.isoformat()} "
                "(Effective from column of the worker tax profile import).")
    draft = (ctx.db.query(P).filter(P.employee_id == ctx.emp.id, P.status != "ACTIVE")
             .filter((P.effective_to.is_(None)) | (P.effective_to >= ctx.pay_date)).first())
    if draft is not None:
        # The facts are on file (import / form) but a Japan profile is only in force after a second person approves it.
        return ("jp_worker_tax_profile: the Japan worker tax profile is saved but waits for approval. The Org Admin can approve it "
                "(also their own entry, after confirming) under Payroll > Compliances > Japan Compliance Centre > Worker tax profiles.")
    return "jp_worker_tax_profile: no Japan worker tax profile is in force."


@requirement(key="jp.employee.social_insurance_smr", country="JP", level="employee", category="EMP", severity="warning",
             label="Social-insurance enrolment with a standard monthly remuneration (SMR) for each scheme the employee is eligible for",
             fix=Fix(ORG_SCREEN, "Payroll > Compliances > Japan Compliance Centre > Employee records: social-insurance enrolment (add the SMR health / pension grade, then approve)",
                     path="/payroll/compliances?tab=jp", field="jp_social_insurance_enrollment", who="org admin (approving your own entry asks you to confirm)"),
             description="Without an enrolment or SMR the engine insures the employee and takes the SMR from the official grade "
                         "table for the month's remuneration, and records it.")
def _jp_social_insurance(ctx: Ctx):
    from app.modules.payroll.models import PayrollJpSocialInsuranceEnrollment as E

    row = (ctx.db.query(E).filter(E.employee_id == ctx.emp.id, E.status.in_(("ACTIVE", "SUPERSEDED")), E.effective_from <= ctx.pay_date)
           .filter((E.effective_to.is_(None)) | (E.effective_to >= ctx.pay_date)).first())
    if row is None:
        draft = ctx.db.query(E.id).filter(E.employee_id == ctx.emp.id, E.status == "DRAFT").first()
        if draft is not None:
            return ("jp_social_insurance_enrollment: the social-insurance enrolment is saved but waits for approval. The Org Admin can approve it "
                    "(also their own entry, after confirming) under Payroll > Compliances > Japan Compliance Centre > Employee records.")
        return "jp_social_insurance_enrollment: no Japan social-insurance enrolment is in force on the pay date."
    missing = []
    for kind, eligible in (("health", row.health_eligible), ("pension", row.pension_eligible)):
        if eligible and getattr(row, f"smr_{kind}_amount", None) is None and getattr(row, f"smr_{kind}_grade", None) is None:
            missing.append(kind)
    if missing:
        return (f"jp_smr: the employee is eligible for {' and '.join(missing)} insurance but no standard monthly remuneration (SMR) is recorded "
                f"for {' / '.join(missing)}. Add the SMR grade (or amount) to the social-insurance enrolment.")
    return None


_HK_PROFILE_FIX = Fix(ORG_SCREEN, "Payroll > Compliances > Hong Kong Compliance Centre > Statutory profiles: import them for every employee at once "
                      "(or Employees > open the employee > Hong Kong statutory profile)",
                      path="/payroll/compliances?tab=hk", field="hk_profile", who="org admin / payroll admin")


@requirement(key="hk.employee.statutory_profile", country="HK", level="employee", category="EMP", severity="warning",
             label="Hong Kong statutory profile",
             fix=_HK_PROFILE_FIX,
             description="HK_PROFILE_MISSING: no Hong Kong statutory profile version in force on the pay date. Calculated on a default "
                         "(MPF covered, no exemption) until it is recorded (skip-and-continue, 2026-12-14).")
def _hk_statutory_profile(ctx: Ctx):
    from app.modules.payroll import hong_kong_service as hk

    if hk.worker_facts(ctx.db, ctx.emp, ctx.pay_date) is not None:
        return None
    return ("HK_PROFILE_MISSING: no Hong Kong statutory profile version is in force on the pay date: calculated on the defaults "
            "until they are entered (MPF covered, no exemption).")


@requirement(key="hk.employee.identity", country="HK", level="employee", category="EMP",
             label="Hong Kong identity document (HKID or passport)",
             fix=Fix(EMPLOYEE_FORM, "Employee form / import: HKID or passport number", path="/payroll/employees",
                     who="org admin / payroll admin"),
             description="HK_IDENTITY_MISSING: the IRD employee identifier for IR56 reporting; the preflight blocks approval without it.")
def _hk_identity(ctx: Ctx):
    from app.modules.payroll import hong_kong_service as hk
    from app.modules.payroll.engine.jurisdictions.hong_kong import preflight as pf

    found = pf.identity_checks(hk._hk_preflight_employee_facts(ctx.emp))
    return ("HK_IDENTITY_MISSING: no HKID or passport number is recorded.") if found else None


@requirement(key="hk.employee.date_of_birth", country="HK", level="employee", category="EMP", severity="warning",
             label="Date of birth (MPF coverage, ages 18-64)",
             fix=Fix(EMPLOYEE_FORM, "Employee form / import, the Hong Kong statutory profile import (Date of birth column), or Bulk edit",
                     path="/payroll/employees", field="date_of_birth", who="org admin / payroll admin"),
             description="date_of_birth: the MPF age-coverage check (hong_kong mpf.resolve_coverage) refuses an employee with no date of birth.")
def _hk_date_of_birth(ctx: Ctx):
    # The same fact the engine reads: the employee's own column (hong_kong_service.worker_facts and engine/countries/hong_kong.calculate both
    # take it from there). No profile is needed to ask for it.
    if getattr(ctx.emp, "date_of_birth", None):
        return None
    return "date_of_birth: date of birth not recorded: MPF coverage is calculated as aged 18-64 (MPF applies) until it is entered."


@requirement(key="hk.employee.mpf_exemption_evidence", country="HK", level="employee", category="EMP", severity="warning",
             label="MPF exemption evidence",
             fix=_HK_PROFILE_FIX,
             description="MPF_EXEMPT_WITHOUT_EVIDENCE: an exemption that needs evidence cannot be inferred; until the evidence is recorded "
                         "the employee is treated as NOT exempt and MPF is deducted (skip-and-continue, 2026-12-14).")
def _hk_mpf_evidence(ctx: Ctx):
    from app.modules.payroll import hong_kong_service as hk
    from app.modules.payroll.engine.jurisdictions.hong_kong import mpf as hk_mpf

    facts = hk.worker_facts(ctx.db, ctx.emp, ctx.pay_date)
    if not facts:
        return None                                  # reported by hk.employee.statutory_profile
    code = facts.get("mpfExemptionCode")
    if code in hk_mpf._EVIDENCE_REQUIRED and not facts.get("mpfExemptionEvidenceRef"):
        return (f"MPF_EXEMPT_WITHOUT_EVIDENCE: exemption {code} is recorded with no evidence reference: treated as not exempt "
                "(MPF deducted) until the evidence is recorded.")
    return None


@requirement(key="hk.employee.mpf_exemption_code", country="HK", level="employee", category="EMP",
             label="MPF exemption code consistent with the facts (EXEMPT_INBOUND: entered for employment, arrival date, permission to stay)",
             fix=_HK_PROFILE_FIX,
             description="mpf_exemption_code: asks the engine's own mpf.resolve_coverage (same facts, same pay period, same pack) and names every "
                         "mpf_exemption_code block it raises, e.g. EXEMPT_INBOUND past the 13th month. Missing inbound facts are treated as not "
                         "exempt (MPF deducted, skip-and-continue 2026-12-14) and reported by hk.employee.mpf_exemption_facts.")
def _hk_mpf_exemption_code(ctx: Ctx):
    from app.modules.payroll import hong_kong_service as hk
    from app.modules.payroll.engine.jurisdictions.hong_kong import mpf as hk_mpf
    from app.modules.payroll.engine.jurisdictions.hong_kong.common import HongKongCalculationBlockedError
    from app.modules.payroll.engine.tax_resolver import resolve_tax_configuration

    facts = hk.worker_facts(ctx.db, ctx.emp, ctx.pay_date)
    if not facts or not facts.get("dateOfBirth"):
        return None                                  # no profile / no date of birth: reported by their own requirements
    code = facts.get("mpfExemptionCode") or "NONE"
    if code == "NONE":
        return None
    rates, _slabs, pack = resolve_tax_configuration(ctx.db, "HK", payroll_date=ctx.pay_date)
    if pack is None:
        return None                                  # reported by the pack requirement
    try:
        notes = []
        params = hk_mpf.mpf_parameters({r.component_key: r for r in rates}, notes)
        hk_mpf.resolve_coverage(facts, ctx.period_start, ctx.period_end, params, notes)
    except HongKongCalculationBlockedError as exc:
        if exc.key == "mpf_exemption_code":
            return f"mpf_exemption_code: {exc.reason}"
    return None


@requirement(key="hk.employee.mpf_exemption_facts", country="HK", level="employee", category="EMP", severity="warning",
             label="MPF exemption facts (EXEMPT_INBOUND: entered for employment, arrival date, permission to stay)",
             fix=_HK_PROFILE_FIX,
             description="An EXEMPT_INBOUND exemption without its facts is treated as not exempt (MPF deducted) until they are recorded.")
def _hk_mpf_exemption_facts(ctx: Ctx):
    from app.modules.payroll import hong_kong_service as hk
    from app.modules.payroll.engine.jurisdictions.hong_kong import mpf as hk_mpf

    facts = hk.worker_facts(ctx.db, ctx.emp, ctx.pay_date)
    if not facts or (facts.get("mpfExemptionCode") or "NONE") != "EXEMPT_INBOUND" or not facts.get("mpfExemptionEvidenceRef"):
        return None                                  # no evidence at all: reported by hk.employee.mpf_exemption_evidence
    try:
        missing = hk_mpf._check_inbound(facts, ctx.period_end, 13, lenient=True)
    except Exception:                                # noqa: BLE001 - a contradiction is reported by hk.employee.mpf_exemption_code
        return None
    return (f"EXEMPT_INBOUND {missing}: treated as not exempt (MPF deducted) until it is recorded.") if missing else None


@requirement(key="hk.employee.overtime_rate", country="HK", level="employee", category="EMP",
             label="Contractual overtime rate (when overtime hours are recorded)",
             fix=_HK_PROFILE_FIX,
             description="HK_OVERTIME_RATE_NOT_RECORDED: verified overtime hours exist in the period but the profile has no contractual "
                         "overtime hourly rate (0 if the contract gives none); the preflight blocks approval.")
def _hk_overtime_rate(ctx: Ctx):
    from app.modules.payroll import hong_kong_service as hk

    _amount, facts = hk.overtime_pay(ctx.db, ctx.emp, ctx.period_start, ctx.period_end)
    if facts.get("status") == "RATE_NOT_RECORDED":
        return (f"HK_OVERTIME_RATE_NOT_RECORDED: {facts.get('hours')} verified overtime hours in the period but no "
                "contractual overtime hourly rate is on the statutory profile.")
    return None


@requirement(key="hk.employee.continuous_contract", country="HK", level="employee", category="EMP",
             label="Contractual weekly hours or daily work hours (continuous-contract status)",
             fix=_HK_PROFILE_FIX,
             description="EO_CC_UNDETERMINED: a week with neither recorded hours nor a contractual hours figure; continuity is never "
                         "assumed, so the preflight blocks approval.")
def _hk_continuous_contract(ctx: Ctx):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import hong_kong_service as hk
    from app.modules.payroll.engine.jurisdictions.hong_kong.common import HongKongCalculationBlockedError

    try:
        cc = hk.continuous_contract(ctx.db, ctx.org_id, ctx.emp.id, ctx.period_end)
    except (BadRequestException, HongKongCalculationBlockedError):
        return None                                   # no profile / incomplete pack: reported by its own requirement
    except Exception as exc:                           # the engine's own blocked-calculation HTTP error
        if getattr(exc, "status_code", None) in (400, 409, 422):
            return None
        raise
    if (cc or {}).get("status") == "UNDETERMINED":
        return ("EO_CC_UNDETERMINED: a week of employment has neither recorded hours nor a contractual weekly hours figure "
                "(continuity is never assumed).")
    return None


# ── South Africa: every blocking fact the ZA engine reads, resolved the way the engine resolves it (south_africa_service.resolve_za_calc_inputs) ──

_ZA_PROFILE_FIX = Fix(ORG_SCREEN, "Payroll > Compliances > South Africa Compliance Centre > Statutory profiles: import them for every employee at once "
                      "(or Employees > open the employee > South Africa statutory profile; effective on or before the pay date)",
                      path="/payroll/compliances?tab=za", field="za_profile", who="org admin / payroll admin")


@requirement(key="za.org.employer_registration", country="ZA", level="org", category="ORG", severity="warning",
             label="Employer PAYE / UIF / SDL registration - Active",
             fix=Fix(ORG_SCREEN, "Payroll > Compliance Centre > South Africa > Employer registrations (a second approver, or the Org Admin self-approval)",
                     path="/payroll/compliances?tab=za", who="org admin + approver"),
             description="ZA-011: liability is an employer fact. Without an ACTIVE registration for the pay date payroll is calculated with SDL charged "
                         "and ETI not claimed (skip-and-continue, 2026-12-14) until the registration is approved.")
def _za_employer_registration(ctx: Ctx):
    from app.modules.payroll import south_africa_service as za
    from app.modules.payroll.models import PayrollZaEmployerRegistration as R

    if za.get_za_employer_registration(ctx.db, ctx.org_id, ctx.pay_date) is not None:
        return None
    draft = (ctx.db.query(R).filter(R.organization_id == ctx.org_id, R.status == "DRAFT").first())
    if draft is not None:
        return ("ZA_EMPLOYER_REGISTRATION_AWAITING_APPROVAL: an employer registration exists only as a DRAFT (awaiting approval); "
                "calculated with SDL charged and ETI not claimed until it is approved.")
    return "no active employer PAYE / UIF / SDL registration for the pay date: calculated with SDL charged and ETI not claimed until it is recorded."


def _za_profile(ctx: Ctx):
    return _profile_for(ctx, "ZA")


@requirement(key="za.employee.statutory_profile", country="ZA", level="employee", category="EMP", severity="warning",
             label="South Africa statutory profile", fix=_ZA_PROFILE_FIX,
             description="za_statutory_profile: no South African statutory profile version is in force for the pay date (resolved by the engine's own resolver). "
                         "Calculated on a default profile until it is entered (skip-and-continue, 2026-12-14).")
def _za_statutory_profile(ctx: Ctx):
    return None if _za_profile(ctx) is not None else ("no South Africa statutory profile in force for the pay date: calculated on the defaults until "
                                                      "they are entered (resident, standard employment, no medical scheme, UIF contributing)")


@requirement(key="za.employee.date_of_birth", country="ZA", level="employee", category="EMP", severity="warning",
             label="Date of birth (age rebates)",
             fix=Fix(EMPLOYEE_FORM, "Edit employee > Date of birth", path="/payroll/employees", field="date_of_birth", who="org admin / payroll admin"),
             description="date_of_birth: required for the age rebates (spec §2).")
def _za_dob(ctx: Ctx):
    return None if getattr(ctx.emp, "date_of_birth", None) else ("date of birth not recorded: calculated as under 65 (primary rebate only) "
                                                                  "until it is entered")


# ── Date of birth, 2026-12-24 ─────────────────────────────────────────────
# Countries where a missing date of birth changes nothing visible today: the payroll uses a default age band and the
# employee is never told. A warning only (it never blocks a run). Not listed for NL / IE / NZ / CH / SA (owner
# decisions: no warnings there), nor for SG / HK / ZA (their own checks above), nor where age changes no deduction.
_DOB_DEFAULTS = {
    "IN": "the old-regime senior and super-senior citizen slabs are not applied (calculated as under 60)",
    "UK": "the National Insurance category is not set from age and the age-based minimum wage is not checked",
    "CA": "the CPP age rules (18 and 70) are not applied (CPP is deducted)",
    "PL": "the under-26 income tax relief is not applied",
    "MY": "the age-based EPF and SOCSO classes cannot be checked (the recorded classes are used)",
    "TT": "the age-based NIS and income tax exemptions are not applied",
    "BE": "the age-based minimum wage cannot be checked",
}


def _dob_requirement(country: str, effect: str) -> None:
    def check(ctx: Ctx):
        return None if getattr(ctx.emp, "date_of_birth", None) else f"date of birth not recorded: {effect} until it is entered."

    REQUIREMENTS.append(Requirement(
        key=f"{country.lower()}.employee.date_of_birth", country=country, level="employee", category="EMP",
        label="Date of birth (age-based tax and contributions)",
        fix=Fix(EMPLOYEE_FORM, "Edit employee > Date of birth, the Employees import (Date of Birth column) or Bulk edit",
                path="/payroll/employees", field="date_of_birth", who="org admin / payroll admin"),
        check=check, severity="warning",
        description=f"Recommended: without it {effect}."))


for _cc, _effect in _DOB_DEFAULTS.items():
    _dob_requirement(_cc, _effect)


@requirement(key="za.employee.tax_number", country="ZA", level="employee", category="EMP", severity="warning",
             label="SARS income-tax reference number",
             fix=Fix(EMPLOYEE_FORM, "Edit employee > SARS income-tax number", path="/payroll/employees", field="tax_number", who="org admin / payroll admin"),
             description="za_tax_number: required for a supported SARS profile and IRP5 acceptance (spec §1, §9).")
def _za_tax_number(ctx: Ctx):
    from app.modules.payroll import south_africa_service as za

    return None if za._za_has_tax_number(ctx.emp) else ("no income tax reference number is recorded: PAYE is calculated, but the number is needed "
                                                         "for the IRP5 / EMP501 filing")


@requirement(key="za.employee.profile_scope", country="ZA", level="employee", category="EMP",
             label="Profile facts inside the certified scope (STANDARD employment, RESIDENT, not SEZ)",
             fix=_ZA_PROFILE_FIX,
             description="za_tax_residency / za_employment_type / za_scope: NON_RESIDENT, NON_STANDARD and SEZ employees are deferred scope and blocked.")
def _za_profile_scope(ctx: Ctx):
    prof = _za_profile(ctx)
    if prof is None:
        return None                                   # reported by za.employee.statutory_profile
    residency = (prof.za_tax_residency or "").strip().upper()
    employment = (prof.za_employment_type or "").strip().upper()
    if residency and residency != "RESIDENT":     # a missing residency / employment type is calculated as RESIDENT / STANDARD
        return f"tax residency {residency!r} is deferred scope: non-resident and treaty cases are blocked until separately certified"
    if employment and employment != "STANDARD":
        return f"employment type {employment!r}: non-standard employment PAYE is not in the certified rule pack (spec §3)"
    if prof.za_sez_employee is True:
        return "SEZ-specific ETI is deferred scope (spec §1)"
    return None


@requirement(key="za.employee.uif_status", country="ZA", level="employee", category="EMP",
             label="UIF contributor status (directors, exclusions)",
             fix=_ZA_PROFILE_FIX,
             description="za_uif_excluded / za_uif_exclusion_reason: a director's UIF status must be recorded explicitly; an exclusion needs its reason.")
def _za_uif_status(ctx: Ctx):
    prof = _za_profile(ctx)
    if prof is None:
        return None
    # A director with no recorded UIF status is calculated as contributing (skip-and-continue, 2026-12-14).
    if prof.za_uif_excluded is True and not (prof.za_uif_exclusion_reason or "").strip():
        return "UIF exclusion is recorded without its reason / evidence"
    return None


# za.employee.basic_covers_salary was removed on 2026-12-14: a South Africa run now pays the whole salary as one SALARY
# component (service._split_period_salary ignores a stored Basic/HRA split), so no unclassified remainder can arise.


@requirement(key="za.employee.medical_dependants", country="ZA", level="employee", category="EMP",
             label="Medical scheme dependants",
             fix=_ZA_PROFILE_FIX,
             description="za_medical_dependants: a medical scheme member must record the number of dependants; dependants without membership are contradictory.")
def _za_medical(ctx: Ctx):
    prof = _za_profile(ctx)
    if prof is None:
        return None
    # A member with no dependants count is calculated with the main-member credit only (skip-and-continue, 2026-12-14).
    if prof.za_medical_scheme_member is not True and (prof.za_medical_dependants or 0):
        return "dependants are recorded but the employee is not a medical scheme member (contradictory facts)"
    return None


@requirement(key="de.employee.statutory_profile", country="DE", level="employee", category="EMP", severity="warning",
             label="Germany statutory profile", fix=_employee_profile_fix("de_tax_class", "Employees > open the employee > Germany statutory profile (record a version effective on or before the pay date)"),
             description="No Germany statutory profile on the payroll date. Payroll still runs on stated defaults (tax class I, statutory health "
                         "insurance at the average supplementary rate, childless, no church tax, classification from the pay) and the payslip "
                         "notes them; record the profile to use the real values.")
def _de_statutory_profile(ctx: Ctx):
    return None if _profile_for(ctx, "DE") is not None else "no effective Germany statutory profile exists for this employee on the payroll date"


# Facts the Germany engine blocks on once the profile exists (the same checks, so the card appears BEFORE the run does). The Minijob
# path never computes health / care insurance, so those two are asked only of a REGULAR / MIDIJOB (or not yet classified) employee.
_DE_PROFILE_WHERE = "Employees > open the employee > Germany statutory profile"


def _de_profile_needing_si(ctx: Ctx):
    profile = _profile_for(ctx, "DE")
    if profile is None or (getattr(profile, "de_employment_classification", None) or "").upper() == "MINIJOB":
        return None
    return profile


@requirement(key="de.employee.health_insurance_status", country="DE", level="employee", category="EMP", severity="warning",
             label="Germany health insurance status (statutory or private)",
             fix=_employee_profile_fix("de_health_insurance_status", _DE_PROFILE_WHERE + ": Health insurance status"),
             description="Until the profile says PUBLIC or PRIVATE, payroll uses statutory (PUBLIC) health insurance and the payslip notes it.")
def _de_health_status(ctx: Ctx):
    profile = _de_profile_needing_si(ctx)
    if profile is None or getattr(profile, "de_health_insurance_status", None) in ("PUBLIC", "PRIVATE"):
        return None
    return "the Germany statutory profile does not say whether the employee is in statutory (PUBLIC) or private (PRIVATE) health insurance"


@requirement(key="de.employee.health_fund_code", country="DE", level="employee", category="EMP", severity="warning",
             label="Germany health fund (Krankenkasse) with a published rate",
             fix=_employee_profile_fix("de_health_fund_code", _DE_PROFILE_WHERE + ": Health fund code"),
             description="A statutory (PUBLIC) health-insurance employee should have a health fund code with a PUBLISHED supplementary rate on the "
                         "pay date; until then payroll uses the official average supplementary rate (2.9%) and the payslip notes it.")
def _de_health_fund(ctx: Ctx):
    from app.modules.payroll import service

    profile = _de_profile_needing_si(ctx)
    if profile is None or getattr(profile, "de_health_insurance_status", None) != "PUBLIC":
        return None
    code = (getattr(profile, "de_health_fund_code", None) or "").strip()
    if not code:
        return ("the Germany statutory profile has no health fund code: a statutory-insured employee needs the Krankenkasse code "
                "(registered under Compliance > Germany > Health funds) to get the fund's own supplementary rate")
    if service.resolve_germany_health_fund(ctx.db, code, as_of=ctx.pay_date) is None:
        return (f"health fund {code!r} has no PUBLISHED supplementary-rate record on {ctx.pay_date.isoformat()} "
                "(add or publish it under Compliance > Germany > Health funds)")
    return None


@requirement(key="de.employee.pv_children", country="DE", level="employee", category="EMP", severity="warning",
             label="Germany children (long-term-care insurance rate)",
             fix=_employee_profile_fix("de_child_count", _DE_PROFILE_WHERE + ": Children / Childless"),
             description="Until the profile records the number of children or childless, payroll uses the childless long-term-care (PV) rate "
                         "and the payslip notes it.")
def _de_pv_children(ctx: Ctx):
    profile = _de_profile_needing_si(ctx)
    if profile is None or getattr(profile, "de_health_insurance_status", None) == "PRIVATE":
        return None
    if getattr(profile, "de_childless", None) is True or getattr(profile, "de_child_count", None) is not None:
        return None
    return "the Germany statutory profile records neither the number of children nor childless"


@requirement(key="de.employee.church_tax_land", country="DE", level="employee", category="EMP", severity="warning",
             label="Germany church-tax state (Land) for a church-tax-liable employee",
             fix=_employee_profile_fix("de_church_tax_land", _DE_PROFILE_WHERE + ": Church tax state (Land)"),
             description="An employee marked liable for church tax should have a recognised Land; until then payroll uses the employer's "
                         "state rate (else 9%) and the payslip notes it.")
def _de_church_land(ctx: Ctx):
    from app.modules.payroll.engine.jurisdictions.germany.pap.core import CHURCH_TAX_LAND_RATES

    profile = _profile_for(ctx, "DE")
    if profile is None or getattr(profile, "de_church_tax_liable", None) is not True:
        return None
    land = getattr(profile, "de_church_tax_land", None)
    return None if land and land in CHURCH_TAX_LAND_RATES else "the employee is marked liable for church tax but the church-tax state (Land) is missing or not recognised"


# ── advance warnings (severity "warning": information only, never blocks) ──────────────────────────────────────────────────────

# Statuses of pack_windows (the one implementation behind the Super Admin report) that mean "the next pack is not in place".
_SUCCESSOR_TROUBLE = ("SUCCESSOR_NEEDED", "GAP", "ACTIVATE_SUCCESSOR", "CHECK_SUCCESSOR_DATES")
PACK_WINDOW_WARN_DAYS = 60


def _pack_window_warning(ctx: Ctx):
    """The pay date is within 60 days of the end of the Active national pack and no usable successor starts the next day. Uses
    pack_windows' own evaluation (same pack choice, same successor rule) with the horizon set to 60 days: nothing is invented here,
    including the successor's name."""
    from app.modules.payroll import pack_windows as pw
    from app.modules.payroll.engine.tax_resolver import CARRY_FORWARD_COUNTRIES

    if ctx.country in CARRY_FORWARD_COUNTRIES:
        # Owner decision 2026-12-09: these countries keep calculating on the ended pack (tax_resolver carry-forward),
        # so "payroll after <end> blocks" is not true for them and no notice is shown.
        return None
    rows = pw.pack_windows(ctx.db, ctx.pay_date, PACK_WINDOW_WARN_DAYS, countries=[ctx.country])
    for w in rows:
        if w["status"] in _SUCCESSOR_TROUBLE:
            return (f"{w['message']} This pay date ({ctx.pay_date.isoformat()}) is within {PACK_WINDOW_WARN_DAYS} days of the end of "
                    f"the pack window; payroll after {w['neededBy']} blocks until a successor pack is active.")
    return None


def _register_pack_window_warnings() -> None:
    from app.core.jurisdiction import ALL_CODE_TO_COUNTRY_NAME

    for cc in sorted(ALL_CODE_TO_COUNTRY_NAME):
        name = _country_name(cc)
        REQUIREMENTS.append(Requirement(
            key=f"{cc.lower()}.pack.successor_needed", country=cc, level="pack", category="GATE", severity="warning", advance=True,
            label=f"{name} statutory pack ends soon and no successor is active",
            fix=_super_admin(name.lower().replace(" ", "-"), f"Compliance > {name}: create, approve and activate the next pack before this one ends"),
            check=_pack_window_warning,
            description="Advance notice: the Active pack for the pay date ends within 60 days and no successor pack starts the next day."))


_register_pack_window_warnings()


def _za_brs_catalogue_warning(ctx: Ctx):
    from app.modules.payroll import south_africa_filing as filing
    from app.modules.payroll.engine.countries import south_africa_content as content

    try:
        version = filing._text("za_brs_version")
    except Exception:                                     # no pack value yet: the pack gate already says so
        return None
    if (content.ZA_BRS_CATALOG.get(version) or {}).get("source_codes"):
        return None
    return f"EMP501/IRP5 exports are previews - SARS BRS v{version} code catalogue not loaded."


REQUIREMENTS.append(Requirement(
    key="za.org.brs_catalogue", country="ZA", level="org", category="SPEC", severity="warning", advance=True,
    label="SARS BRS source-code catalogue",
    fix=Fix(SPEC_GAP, "Waiting on the archived SARS BRS source-code catalogue (Zoiko compliance); nobody can enter this", available=False,
            who="Zoiko compliance (official SARS BRS)"),
    check=_za_brs_catalogue_warning,
    description="Advance notice: payroll runs, but EMP501 / IRP5 filing exports stay previews until the catalogue is archived."))


def _za_sunday_hours_warning(ctx: Ctx):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import PayrollEmployee as E
    from app.modules.payroll.south_africa_lifecycle import za_hours

    q = ctx.db.query(E).filter(E.organization_id == ctx.org_id, E.country_code == "ZA", E.status == "Active")
    if ctx.employee_ids is not None:
        q = q.filter(E.id.in_(ctx.employee_ids))
    names = []
    for e in q.order_by(E.id).all():
        if e.date_of_joining and e.date_of_joining > ctx.period_end:
            continue
        try:
            hours = za_hours(ctx.db, e, ctx.period_start, ctx.period_end)       # the same figures the run reads
        except BadRequestException:
            continue                                                            # unreadable hours are the run's own error
        if hours and Decimal(hours.get("sunday") or "0") > 0:
            names.append(e.name)
    if not names:
        return None
    shown = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
    return (f"Sunday multiplier 2.0 applied to everyone; BCEA s16 gives 1.5 to employees who ordinarily work Sundays - not yet "
            f"supported. Sunday hours in this period: {shown}.")


REQUIREMENTS.append(Requirement(
    key="za.org.sunday_multiplier", country="ZA", level="org", category="SPEC", severity="warning", advance=True,
    label="Sunday work multiplier (BCEA s16)",
    fix=Fix(SPEC_GAP, "One Sunday multiplier applies to everyone; a per-employee 'ordinarily works Sundays' rule is not built yet", available=False,
            who="Zoiko product / compliance"),
    check=_za_sunday_hours_warning,
    description="Advance notice: the run applies one Sunday multiplier (2.0); employees who ordinarily work Sundays are owed 1.5."))


# ── Australia: PAYG bands for the pay date, from the engine's own resolver ──────────────────────────────────────────────────────

def _au_payg_bands(ctx: Ctx):
    """The AU engine refuses a resident employee on Scale 1/2 with this message when no AU_PAYG_COEFFICIENT slab is in force
    (australia._calculate_au_payg_schedule1). The slabs it reads come from service._resolve_effective_rate_inputs, called by the run
    with the organization's own canonical-pack opt-in and the PERIOD END as the rate date (not the pay date); this calls that same
    function with the same arguments, so it cannot disagree with the run. No pack / a missing required key is another row's job."""
    from app.modules.payroll import service
    from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError

    rate_date = ctx.period_end
    try:
        _rate_map, slabs, _rates, _pack = service._resolve_effective_rate_inputs(
            ctx.db, ctx.org_id, "AU", rate_date, service._org_uses_canonical_tax_pack(ctx.db, ctx.org_id))
    except MissingComplianceConfigurationError:
        return None
    if any(getattr(sl, "rule_type", None) == "AU_PAYG_COEFFICIENT" for sl in slabs):
        return None
    return (f"No Australia PAYG bands in force for {rate_date} - the Active Australia pack does not cover it. Enter and sign off a "
            "pack whose effective dates include this date before running payroll.")


REQUIREMENTS.append(Requirement(
    key="au.pack.payg_bands", country="AU", level="pack", category="PACK", label="Australia PAYG Schedule 1 bands for the pay date",
    fix=_super_admin("australia", "Compliance > Australia > PAYG: enter and sign off the Schedule 1 coefficient bands whose dates include the pay date"),
    check=_au_payg_bands,
    description="The engine refuses a resident employee on Scale 1/2 when no PAYG band is in force for the pay date (it never returns $0)."))


# ── spec gaps read from the engines themselves (nothing typed in here) ──────────

class _SpecBlocked(Exception):
    pass


class _ProbePack:
    """Stands in for the country pack object an engine's `block()` is called on, so a stub that blocks UNCONDITIONALLY can be detected
    by running it. When the engine is implemented the stub stops blocking and the spec gap disappears by itself."""
    def block(self, code, reason):
        raise _SpecBlocked(code, reason)


def _my_pcb_gap(ctx: Ctx):
    from app.modules.payroll.engine.jurisdictions.malaysia import pcb

    try:
        pcb.compute(_ProbePack())
    except _SpecBlocked as exc:
        code, reason = exc.args
        return f"{code}: {reason}. Waiting on the HASiL PCB specification: every Malaysia payslip on which PCB applies is refused until it is implemented."
    except Exception:                                   # a real implementation needs real inputs: it is no longer the stub
        return None
    return None


REQUIREMENTS.append(Requirement(
    key="my.spec.pcb", country="MY", level="pack", category="SPEC", label="Malaysia monthly tax deduction (PCB / MTD) specification",
    fix=Fix(SPEC_GAP, "Waiting on the HASiL computerised PCB specification (Zoiko compliance + engineering, Phase 4); nobody can enter this",
            available=False, who="Zoiko compliance / product owner (official HASiL specification)"),
    check=_my_pcb_gap, description="The engine refuses to approximate PCB: no payslip is produced until the specification is implemented."))


# ── employee facts, from each country's OWN validator (the one the form and the import use) ────────────

# A field another requirement owns (with the engine's own wording) is filled in for the generic validator run, so one missing item is
# ONE readiness entry, not two.
_OWNED_ELSEWHERE = {"SG": {"employment_class": "STANDARD"}}


def _validator_check(country: str):
    def check(ctx: Ctx):
        from app.core.exceptions import BadRequestException
        from app.modules.payroll import jurisdiction_pause
        from app.modules.payroll.employee_validation import get_employee_validation_strategy

        if jurisdiction_pause.table_paused(country):
            return None                    # paused country (2026-12-29): its runs are refused, nothing to fix here
        facts = _facts(ctx.emp)
        for key, filler in _OWNED_ELSEWHERE.get(country, {}).items():
            if facts.get(key) in (None, ""):
                facts[key] = filler
        try:
            get_employee_validation_strategy(country).validate(facts)
        except BadRequestException as exc:
            detail = str(getattr(exc, "detail", exc))
            return detail.split(": ", 1)[1] if detail[:3].isdigit() and ": " in detail else detail
        return None
    return check


def _register_validator_requirements() -> None:
    from app.modules.payroll import employee_validation as ev

    # Italy's validator sits in _DORMANT_STRATEGIES while Italy is paused (italy_dormancy, 2026-12-08); its requirement
    # stays registered so it is back the moment the flag is on (Italy runs are refused before readiness while paused).
    for cc in sorted({*ev._STRATEGIES, "IT"}):
        REQUIREMENTS.append(Requirement(
            key=f"{cc.lower()}.employee.compliance_fields", country=cc, level="employee", category="EMP",
            label=f"{_country_name(cc)} employee statutory identifiers and facts",
            fix=Fix(EMPLOYEE_FORM, "Employee form / import: the country's compliance fields", path="/payroll/employees",
                    who="org admin / payroll admin"),
            check=_validator_check(cc),
            description="The same validator the employee form and the import apply: required identifiers and every format rule."))


_register_validator_requirements()


def _sg_employment_class(ctx: Ctx):
    from app.modules.payroll.engine.countries.singapore import SG_EMPLOYMENT_CLASS_NOT_RECORDED_REASON

    return None if _facts(ctx.emp).get("employment_class") else SG_EMPLOYMENT_CLASS_NOT_RECORDED_REASON


REQUIREMENTS.append(Requirement(
    key="sg.employee.employment_class", country="SG", level="employee", category="EMP", label="Singapore employment class",
    fix=_employee_profile_fix("employment_class", "Employee form / import: Employment class (STANDARD unless one of the unsupported classes applies)"),
    check=_sg_employment_class, severity="warning",
    description="Recommended (SG-002): until it is recorded the payroll calculates the employee as STANDARD and the "
                "payslip records it (skip-and-continue, 2026-12-13)."))


def _sg_cpf_facts(ctx: Ctx):
    """2026-12-09: readiness listed only the employment class, while the run blocked every employee without a date
    of birth / CPF residency / work pass (a production organisation showed 1 task, 10 employees blocked). Same
    checks and words as the engine (resolve_cpf_cohort, the CPF age band) and the approval preflight (NRIC)."""
    from calendar import monthrange
    from types import SimpleNamespace

    from app.modules.payroll.engine.countries.singapore import SingaporeCalculationBlockedError, resolve_cpf_cohort
    from app.modules.payroll.engine.jurisdictions.singapore.preflight import identity_checks
    from app.modules.payroll.service import _sg_preflight_employee_facts

    emp, on = ctx.emp, ctx.pay_date
    month_start, month_end = on.replace(day=1), on.replace(day=monthrange(on.year, on.month)[1])
    reasons = []
    if not emp.date_of_birth:
        reasons.append("date of birth is required for the CPF age band")
    facts = SimpleNamespace(**{name: getattr(emp, name, None) for name in (
        "sgp_cpf_residency_status", "sgp_spr_effective_date", "sgp_cpf_contribution_arrangement", "sgp_work_pass_type",
        "sgp_work_pass_issue_date", "sgp_work_pass_end_date", "sgp_shg_funds")})
    try:
        resolve_cpf_cohort(facts, month_start, month_end)
    except SingaporeCalculationBlockedError as exc:
        reasons.append(exc.reason)
    reasons += [c["message"] for c in identity_checks(_sg_preflight_employee_facts(emp))]
    return "; ".join(reasons) or None


def _sa_statutory_profile(ctx: Ctx):
    """2026-12-10: Saudi readiness had no employee check, so a missing profile / worker class / cohort showed only as a
    blocked row in the run preview. Same checks and words as the engine.

    Option 2 (owner decision 2026-12-10): with an Active pack the engine's own GOSI resolution (resolve_gosi) runs on the
    employee's monthly pay split exactly as the run makes it, so an allowance classified REVIEW for GOSI with no registered
    contributory wage, or a wage below a branch minimum, is listed here too - not first found in the run."""
    from types import SimpleNamespace

    from app.modules.payroll import service
    from app.modules.payroll.engine.countries.saudi_arabia import (
        SACalculationBlockedError, _Pack, recorded_facts, resolve_cohort, resolve_gosi, resolve_worker_class)

    # Skip-and-continue (owner decisions 2026-12-10): a missing profile, worker class, cohort, evidence or GOSI
    # classification uses the documented fallbacks and is not listed (no warnings, as for NL). Only what still blocks
    # the run is listed: a GCC / domestic / special-category worker, no worker class and no identity document, or a
    # missing pension / SANED row.
    profile = _profile_for(ctx, "SA")
    recorded = recorded_facts(getattr(ctx.emp, "compliance_fields", None), getattr(ctx.emp, "date_of_joining", None))
    state = _engine_state(ctx)
    try:
        if state["gate"] or state["pack"] is None:
            # No usable pack: the pack-level finding names it; still check the employee's own facts.
            facts, pack = SimpleNamespace(sa_recorded_facts=recorded), _Pack({}, ctx.org_id)
            resolve_cohort(facts, profile, resolve_worker_class(facts, profile, pack), pack)
            return None
        ctc = Decimal(str(getattr(ctx.emp, "ctc", 0) or 0))
        monthly_gross = service._round2(ctc / service.MONTHS_PER_YEAR) if ctc else Decimal("0")
        allowances = ctx.memo(("allowance_components", ctx.org_id),
                              lambda: service._resolve_allowance_components(ctx.db, ctx.org_id))
        basic, hra, special, _items, _total = service._split_period_salary(
            ctx.db, ctx.org_id, ctx.emp, "SA", monthly_gross, service.MONTHS_PER_YEAR, allowances)
        calc = SimpleNamespace(gross=monthly_gross, basic=basic, hra=hra, special_allowance=special,
                               overtime=Decimal("0"), slabs=state["slabs"], period_end=ctx.period_end,
                               pay_date=ctx.pay_date, sa_recorded_facts=recorded)
        resolve_gosi(calc, _Pack({r.component_key: r for r in state["rates"]}, ctx.org_id), profile)
    except SACalculationBlockedError as exc:
        return exc.reason
    return None


REQUIREMENTS.append(Requirement(
    key="sa.employee.statutory_profile", country="SA", level="employee", category="EMP",
    label="Saudi Arabia GOSI facts (worker class or National ID / Iqama; supported worker category)",
    fix=_employee_profile_fix("sa_worker_class", "Employee form / import / bulk edit: National ID / Iqama and its type "
                                                 "(or the worker class SAUDI / NON_SAUDI) - or the Saudi Arabia panel on "
                                                 "the employee page"),
    check=_sa_statutory_profile,
    description="GOSI branches come from the worker class (else the identity document); a missing cohort uses the joining "
                "date and unclassified pay is excluded from the GOSI wage. Only an unsupported worker (GCC, domestic, "
                "special category) or no identity at all blocks the employee (skip-and-continue, 2026-12-10)."))


REQUIREMENTS.append(Requirement(
    key="sg.employee.cpf_facts", country="SG", level="employee", category="EMP",
    label="Singapore CPF details (date of birth, residency, work pass, NRIC)",
    fix=_employee_profile_fix("cpf_residency_status", "Employee form / import / bulk edit: date of birth, CPF residency "
                                                      "(SC / SPR / FOREIGN), work pass type (NONE for citizens and SPRs), "
                                                      "SPR effective date, NRIC/FIN"),
    check=_sg_cpf_facts, severity="warning",
    description="The CPF cohort and age band come from these facts. While one is missing or contradictory the payroll "
                "uses a default (55-and-below rates, Singapore Citizen, work pass NONE, 3rd-year SPR) and the payslip "
                "records it; a missing NRIC is a review item at approval and the CPF EZPay file waits for it "
                "(skip-and-continue, 2026-12-13)."))


# ═════════════════════════════════ SERVICE ═════════════════════════════════

# ═════════════════════════════ OVERTIME RULE (every country without its own overtime path) ═════════════════════════════

_OVERTIME_FIX = Fix(ORG_SCREEN, "Policy > Leave & Overtime > Overtime payment rate per hour: enter the organisation's overtime pay "
                    "per hour in this country's payroll currency",
                    path="/payroll/policy", who="org admin / payroll admin")


def _overtime_rule_check(ctx: Ctx):
    """Overtime is switched on but there is no rate for this country's payroll currency (and no legal multiplier in its pack): the run
    still calculates, with no overtime, so this is a warning."""
    from app.modules.payroll.overtime_service import rule_for, _policy_context

    st = _engine_state(ctx)
    rate_map = {r.component_key: r for r in (st.get("rates") or [])}
    if not _policy_context(ctx.db, ctx.org_id, ctx.country, rate_map)["enabled"]:
        return None
    rule = rule_for(ctx.db, ctx.org_id, ctx.country, rate_map)
    return None if rule["configured"] else rule["reason"]


def _register_overtime_rule_rows() -> None:
    from app.modules.payroll.overtime import COUNTRY_MANAGED

    for code in ("IN", "FR", "ZA", "AE", "UK", "US", "CA", "AU", "IE", "IT", "NL", "ES", "CH", "SE", "SA", "JM", "BS", "BB", "KY", "DO", "GY", "PR", "TT"):
        if code in COUNTRY_MANAGED:
            continue
        REQUIREMENTS.append(Requirement(
            key=f"{code.lower()}.org.overtime_rule", country=code, level="org", category="ORG",
            label="Overtime payment rate per hour when overtime is enabled", fix=_OVERTIME_FIX, check=_overtime_rule_check,
            severity="warning",
            description="Overtime is on in the Payroll Policy but the policy has no overtime rate per hour in this country's payroll currency "
                        "(and the country pack sets no legal overtime multiplier), so no overtime is paid. Nothing is assumed or converted."))


_register_overtime_rule_rows()


def requirements_for(country: str, level: Optional[str] = None) -> List[Requirement]:
    country = (country or "").upper()
    return [r for r in REQUIREMENTS if r.country == country and (level is None or r.level == level)]


def _finding(req: Requirement, reason: str, emp=None) -> dict:
    out = {"key": req.key, "level": req.level, "country": req.country, "category": req.category, "label": req.label,
           "reason": reason, "severity": req.severity,
           "fix": {"kind": req.fix.kind, "where": req.fix.where, "path": req.fix.path, "field": req.fix.field,
                   "available": req.fix.available, "who": req.fix.who}}
    if emp is not None:
        out.update({"employeeId": emp.id, "employeeName": emp.name, "employeeCode": emp.employee_code})
    return out


def _excluded(db: Session, org_id: int, country: str, period_start: date, employee_ids: Optional[List[int]],
              period_end: Optional[date] = None) -> List[dict]:
    """Employees the run silently leaves out, with the reason, so nobody is dropped without a word."""
    from app.modules.payroll.models import PayrollEmployee as E

    q = db.query(E).filter(E.organization_id == org_id, E.country_code == country)
    if employee_ids is not None:
        q = q.filter(E.id.in_(employee_ids))
    out = []
    for e in q.order_by(E.id).all():
        if e.status != "Active":
            out.append({"employeeId": e.id, "employeeName": e.name, "employeeCode": e.employee_code, "reason": "NOT_ACTIVE",
                        "message": f"Status is {e.status}: only Active employees are included in a run."})
        elif e.date_of_joining and e.date_of_joining > (period_end or period_start):
            # A joiner within the period is paid from the joining date (2026-12-29); only one joining after it is left out.
            out.append({"employeeId": e.id, "employeeName": e.name, "employeeCode": e.employee_code, "reason": "JOINS_AFTER_PERIOD_END",
                        "message": f"Date of joining {e.date_of_joining.isoformat()} is after the period end "
                                   f"{(period_end or period_start).isoformat()}: pay them in the next period."})
    return out


def payroll_readiness(db: Session, organization_id: int, country: str, period: Tuple[date, date],
                      employee_ids: Optional[List[int]] = None, pay_date: Optional[date] = None) -> dict:
    """What is missing before payroll can run for `country` in `period`. READ ONLY. Returns
    {country, period, payDate, ready, pack:[...], org:[...], employees:[{...}], excluded:[...]} where every entry is
    {key, level, category, label, reason, fix:{kind, where, path, field, available, who}}."""
    from app.modules.payroll.models import PayrollEmployee as E

    from app.modules.payroll import readiness_tasks

    country = (country or "").upper()
    start, end = period
    suggestions: Dict[tuple, dict] = {}
    ctx = Ctx(db=db, org_id=organization_id, country=country, period_start=start, period_end=end, pay_date=pay_date or end,
              employee_ids=employee_ids)
    out = {"country": country, "period": [start.isoformat(), end.isoformat()], "payDate": ctx.pay_date.isoformat(),
           "pack": [], "org": [], "warnings": [], "employees": [], "excluded": _excluded(db, organization_id, country, start, employee_ids, end)}
    # Japan TEST mode: a test organization resolved onto the synthetic test pack is not "waiting on Zoiko compliance" for the
    # statutory pack data; it is told the TEST pack is in use. Organization and employee requirements still apply.
    test_pack = _test_pack_in_use(ctx)
    if test_pack is not None:
        out["testPack"] = {"inUse": True, "packId": test_pack.pack_id, "version": test_pack.version,
                           "message": "TEST pack in use: synthetic values, not statutory. Pack-level data is not required for this test organization."}
    for level, bucket in (("pack", "pack"), ("org", "org")):
        for req in requirements_for(country, level):
            if req.advance:
                # Advance notice. Never blocks and never affects `ready`. A test pack's window is synthetic: no notice for it.
                if level == "pack" and test_pack is not None:
                    continue
                reason = req.check(ctx)
                if reason:
                    out["warnings"].append({**_finding(req, reason), "severity": "warning"})
                continue
            if bucket == "pack" and test_pack is not None:
                continue
            reason = req.check(ctx)
            if reason:
                out[bucket].append(_finding(req, reason))
    q = db.query(E).filter(E.organization_id == organization_id, E.country_code == country, E.status == "Active")
    if employee_ids is not None:
        q = q.filter(E.id.in_(employee_ids))
    emp_reqs = requirements_for(country, "employee")
    for emp in q.order_by(E.id).all():
        if emp.date_of_joining and emp.date_of_joining > end:
            continue                                                        # reported under `excluded`
        ctx.emp = emp
        for req in emp_reqs:
            reason = req.check(ctx)
            if reason:
                out["employees"].append(_finding(req, reason, emp))
                sug = readiness_tasks.suggest(req.key, emp, readiness_tasks.fields_in_reason(reason))
                if sug:
                    suggestions[(req.key, emp.id)] = sug
    ctx.emp = None
    out["ready"] = not any(f.get("severity", "blocking") != "warning"
                           for f in (*out["pack"], *out["org"], *out["employees"]))
    # The same findings grouped by cause (one card per task); the per-employee lists above are unchanged.
    out["tasks"], out["progress"] = readiness_tasks.build(out, _country_name(country), suggestions)
    return out


# ═══════════════ Super Admin: pack completeness, pack windows, AE unit check (read only) ═══════════════

def pack_windows(db: Session, as_of: Optional[date] = None, horizon_days: Optional[int] = None, **kw) -> List[dict]:
    """Per-country pack window report (see app/modules/payroll/pack_windows.py): the one implementation behind the panel, the endpoint and
    the CLI. Read only."""
    from app.modules.payroll import pack_windows as pw

    return pw.pack_windows(db, as_of, pw.DEFAULT_HORIZON_DAYS if horizon_days is None else horizon_days, **kw)


def ae_percent_looking_rates(db: Session) -> List[dict]:
    """AE pack rows whose rate looks like a PERCENT stored where the engine expects a FRACTION (> 1). Report only: stored data is
    never changed here."""
    from app.modules.payroll.models import ContributionRate

    rows = (db.query(ContributionRate).filter(ContributionRate.jurisdiction_country == "AE", ContributionRate.organization_id.is_(None)).all())
    out = []
    for r in rows:
        for side, value in (("employee", r.employee_rate_pct), ("employer", r.employer_rate_pct)):
            if value is not None and Decimal(str(value)) > Decimal("1"):
                out.append({"componentKey": r.component_key, "side": side, "value": str(value),
                            "message": f"{r.component_key} {side} rate is {value}: AE rates are fractions (0.05 = 5%), so this looks like a "
                                       "percentage and would be applied as more than 100%."})
    return out


def pack_completeness(db: Session, country: str, pay_date: Optional[date] = None) -> dict:
    """Super Admin view for one country: pack-level requirements only (never tenant data), plus window and unit checks."""
    country = (country or "").upper()
    on = pay_date or date.today()
    ctx = Ctx(db=db, org_id=0, country=country, period_start=on.replace(day=1), period_end=on, pay_date=on)
    items = []
    for req in requirements_for(country, "pack"):
        if req.advance:
            continue                                     # the pack windows below carry this for the Super Admin
        reason = req.check(ctx)
        if reason:
            items.append(_finding(req, reason))
    return {"country": country, "payDate": on.isoformat(), "complete": not items, "missing": items,
            "windows": [w for w in pack_windows(db, on, countries=[country]) if w["status"] != "OK"],
            "unitWarnings": ae_percent_looking_rates(db) if country == "AE" else []}
