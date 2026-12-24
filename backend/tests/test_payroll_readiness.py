"""Part B: the per-country payroll readiness registry and service (app/modules/payroll/readiness.py).

Proves: every registered requirement names where it is fixed; the readiness answer agrees with the engine's own preview block
(same employees blocked, same wording); pack requirements are derived from the shipped content catalogs; nothing is written;
the new routes are in the authz registry with the right class. Lazy app.* imports (tests/conftest.py explains why)."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

START, PAY = date(2026, 11, 1), date(2026, 11, 30)
BACKEND = Path(__file__).resolve().parents[1]


def _emp(db, org_id, country, code, facts=None, **kw):
    from app.modules.payroll.models import PayrollEmployee

    kw.setdefault("ctc", Decimal("360000"))
    kw.setdefault("status", "Active")
    emp = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"Emp {code}", country_code=country,
                          compliance_fields=facts or {}, **kw)
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _ready(db, org_id, country, **kw):
    from app.modules.payroll import readiness

    return readiness.payroll_readiness(db, org_id, country, (START, PAY), **kw)


# ── registry shape ───────────────────────────────────────────────────────

def test_every_requirement_says_where_it_is_fixed_and_has_a_valid_level():
    from app.modules.payroll import readiness as r

    assert {x.country for x in r.REQUIREMENTS} >= {"FR", "AE", "MX", "NZ", "JP"}
    assert len({x.key for x in r.REQUIREMENTS}) == len(r.REQUIREMENTS)                    # keys are unique
    for x in r.REQUIREMENTS:
        assert x.level in ("employee", "org", "pack") and x.category in ("EMP", "ORG", "PACK", "GATE", "SPEC"), x.key
        assert x.fix.kind in (r.EMPLOYEE_FORM, r.ORG_SCREEN, r.SUPER_ADMIN, r.SPEC_GAP, r.NOWHERE) and x.fix.where, x.key
        assert x.label and x.description, x.key
        if x.level == "pack" and x.category != "SPEC":
            assert x.fix.kind == r.SUPER_ADMIN, f"{x.key}: only Zoiko Super Admin fixes pack content"
        if x.category == "SPEC":
            assert x.fix.kind == r.SPEC_GAP, f"{x.key}: a spec gap is reported, never given a fix screen"


def test_a_fix_that_does_not_exist_yet_is_marked_unavailable_not_linked():
    from app.modules.payroll import readiness as r

    pas = next(x for x in r.REQUIREMENTS if x.key == "fr.employee.pas_rate")
    assert pas.fix.available is True                                                      # Part D built the PAS rates screen
    mx = [x for x in r.REQUIREMENTS if x.fix.available is False]
    assert mx and all(x.fix.kind in ("nowhere", "spec_gap") for x in mx)                              # what still has no screen says so


# ── France: same wording as the engine ───────────────────────────────────

def test_france_readiness_matches_the_engine_block_in_a_bare_org(db, organization):
    """Bare org (no establishment, no PAS record, no FR pack): the engine calculates on the defaults (skip-and-continue
    2026-12-14) and readiness lists the same gaps as warnings, each with its fix screen."""
    from app.modules.payroll import service

    emp = _emp(db, organization.id, "FR", "FR1", {"nir": "185057800608436", "cadre": "NO", "short_contract": "NO", "apprentice": "NO"})
    engine = service.preview_payroll_run(db, organization.id, [emp.id], "FR", START, PAY, pay_date=PAY)["employees"][0]
    assert not engine.get("blocked")
    out = _ready(db, organization.id, "FR")
    org = {f["key"]: f for f in out["org"]}
    assert org["fr.org.establishment_rates"]["severity"] == "warning"
    assert "SIRET-scoped employer facts" in org["fr.org.establishment_rates"]["reason"]
    assert org["fr.org.establishment_rates"]["fix"]["path"].startswith("/payroll/employer-statutory")
    assert any(f["key"] == "fr.pack.active" for f in out["pack"])                         # no FR pack exists
    pas = [f for f in out["employees"] if f["employeeId"] == emp.id and f["key"] == "fr.employee.pas_rate"]
    assert pas and pas[0]["severity"] == "warning"                                        # calculated on the default grid


def test_france_pas_requirement_clears_when_a_record_covers_the_pay_date(db, organization):
    from app.modules.payroll.models import FrancePASRate

    emp = _emp(db, organization.id, "FR", "FR2")
    assert "fr.employee.pas_rate" in {f["key"] for f in _ready(db, organization.id, "FR")["employees"]}
    db.add(FrancePASRate(organization_id=organization.id, employee_id=emp.id, rate_type="NEUTRAL", source="NEUTRAL_GRID",
                         effective_from=date(2026, 1, 1), status="ACTIVE"))
    db.commit()
    assert "fr.employee.pas_rate" not in {f["key"] for f in _ready(db, organization.id, "FR")["employees"]}


def test_france_establishment_requirement_clears_once_the_rate_pack_is_complete(db, organization):
    from app.modules.payroll.models import FranceEstablishmentRatePack as P

    _emp(db, organization.id, "FR", "FR3")
    assert "fr.org.establishment_rates" in {f["key"] for f in _ready(db, organization.id, "FR")["org"]}
    db.add(P(organization_id=organization.id, siret="12345678901234", commune_insee="45234", at_mp_rate_pct=Decimal("1.5"),
             vm_rate_pct=Decimal("0"), vm_threshold_applies=False, fnal_class="UNDER_50", cfp_class="UNDER_11",
             effective_from=date(2026, 1, 1)))
    db.commit()
    assert "fr.org.establishment_rates" not in {f["key"] for f in _ready(db, organization.id, "FR")["org"]}


def test_france_incomplete_rate_pack_names_each_missing_fact(db, organization):
    from app.modules.payroll.models import FranceEstablishmentRatePack as P

    _emp(db, organization.id, "FR", "FR4")
    db.add(P(organization_id=organization.id, siret="12345678901234", effective_from=date(2026, 1, 1)))
    db.commit()
    reason = next(f for f in _ready(db, organization.id, "FR")["org"] if f["key"] == "fr.org.establishment_rates")["reason"]
    for fact in ("at_mp_rate_pct", "fnal_class", "cfp_class", "versement_mobilite"):
        assert fact in reason


# ── UAE: readiness and the engine agree on WHO is blocked ────────────────

@pytest.fixture()
def ae_org(db, organization):
    from app.modules.payroll.models import CompanyComplianceDetails
    from scripts.seed_uae_canonical_pack import seed_uae_pack

    pack = seed_uae_pack(db)
    pack.status = "Active"
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country="AE", active_pack_id=pack.id))
    db.commit()
    return organization


def _ae(db, org_id, code, facts, **kw):
    return _emp(db, org_id, "AE", code, facts, work_state=None, basic=Decimal("180000"), hra=Decimal("72000"),
                date_of_joining=kw.pop("joined", date(2022, 1, 1)), date_of_birth=date(1985, 1, 1), **kw)


def test_uae_readiness_agrees_with_the_engine_on_who_is_blocked(db, ae_org):
    from app.modules.payroll import service

    ok = _ae(db, ae_org.id, "OK", {"nationality_category": "EXPATRIATE", "eos_regime": "TRADITIONAL"})
    no_regime = _ae(db, ae_org.id, "NOREG", {"nationality_category": "EXPATRIATE"})
    no_nat = _ae(db, ae_org.id, "NONAT", {})
    nat_none = _ae(db, ae_org.id, "NATNONE", {"nationality_category": "UAE_NATIONAL", "pension_scheme": "NONE"})
    gcc_no_row = _ae(db, ae_org.id, "GCC", {"nationality_category": "GCC_NATIONAL", "gcc_country": "SA",
                                            "pension_scheme": "GCC_EXTENSION", "pension_contribution_salary": "15000"})
    emps = [ok, no_regime, no_nat, nat_none, gcc_no_row]
    rows = {r["employeeId"]: r for r in service.preview_payroll_run(db, ae_org.id, [e.id for e in emps], "AE", START, PAY,
                                                                      pay_date=PAY)["employees"]}
    found = {}
    for f in _ready(db, ae_org.id, "AE")["employees"]:
        found.setdefault(f["employeeId"], []).append(f)
    for e in emps:
        assert bool(rows[e.id].get("blocked")) == bool(found.get(e.id)), (e.employee_code, rows[e.id].get("blockedReasonMessage"), found.get(e.id))
    assert not found.get(ok.id)
    # same wording as the engine for the facts the engine words itself
    assert found[no_regime.id][0]["reason"] in rows[no_regime.id]["blockedReasonMessage"]
    assert found[no_nat.id][0]["reason"] in rows[no_nat.id]["blockedReasonMessage"]
    assert found[gcc_no_row.id][0]["category"] == "SPEC" and found[gcc_no_row.id][0]["fix"]["kind"] == "spec_gap"


def test_uae_part_time_expatriate_is_reported_as_a_spec_gap_not_a_fixable_field(db, ae_org):
    emp = _ae(db, ae_org.id, "PT", {"nationality_category": "EXPATRIATE", "eos_regime": "TRADITIONAL"}, employment_type="Part Time")
    f = next(x for x in _ready(db, ae_org.id, "AE")["employees"] if x["employeeId"] == emp.id)
    assert f["key"] == "ae.employee.part_time_eos" and f["category"] == "SPEC" and f["fix"]["kind"] == "spec_gap"


def test_uae_savings_scheme_needs_its_enrolment_facts(db, ae_org):
    emp = _ae(db, ae_org.id, "SAV", {"nationality_category": "EXPATRIATE", "eos_regime": "SAVINGS_SCHEME"})
    f = next(x for x in _ready(db, ae_org.id, "AE")["employees"] if x["employeeId"] == emp.id)
    assert "savings_enrollment_date" in f["reason"]


# ── excluded employees are never silently dropped ────────────────────────

def test_inactive_and_late_joining_employees_are_listed_with_the_reason(db, ae_org):
    inactive = _ae(db, ae_org.id, "OFF", {"nationality_category": "EXPATRIATE", "eos_regime": "TRADITIONAL"}, status="Inactive")
    late = _ae(db, ae_org.id, "LATE", {"nationality_category": "EXPATRIATE", "eos_regime": "TRADITIONAL"}, joined=date(2026, 11, 15))
    out = _ready(db, ae_org.id, "AE")
    reasons = {e["employeeId"]: e["reason"] for e in out["excluded"]}
    assert reasons[inactive.id] == "NOT_ACTIVE" and reasons[late.id] == "JOINS_AFTER_PERIOD_START"
    assert all(f.get("employeeId") not in (inactive.id, late.id) for f in out["employees"])       # not also reported as missing data


# ── pack requirements come from the shipped catalogs ─────────────────────

def _active_pack(db, country, **kw):
    from app.modules.payroll.models import JurisdictionPack

    pack = JurisdictionPack(pack_id=f"{country}-T", jurisdiction_country=country, pack_type="tax", version="1", status="Active",
                            effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31), tax_year="2026", **kw)
    db.add(pack)
    db.commit()
    db.refresh(pack)
    return pack


def test_nz_pack_requirement_lists_every_empty_table_with_its_source_and_clears_per_table(db, organization):
    from app.modules.payroll import readiness
    from app.modules.payroll.engine.countries.new_zealand_content import NZ_EMPTY_TABLES
    from app.modules.payroll.models import TaxSlab

    pack = _active_pack(db, "NZ", currency="NZD")
    out = readiness.pack_completeness(db, "NZ", PAY)
    tables = next(f for f in out["missing"] if f["key"] == "nz.pack.authority_tables")["reason"]
    # paye_main_method is not listed since 2026-12-05 (documented annualisation), and since 2026-12-12 the
    # secondary / ND / IETC tables are not either: the engine uses the IRD code standard rows while they are empty.
    covered = ("paye_main_method", "paye_secondary_rates", "paye_nd_rate", "ietc_parameters")
    required = [n for n, s in NZ_EMPTY_TABLES.items() if not s.get("employer_content") and n not in covered]
    assert all(n in tables for n in required) and "acc_employer_classifications" not in tables
    assert not any(n in tables for n in covered)
    assert "cs_variation_codes (source S3" in tables
    db.add(TaxSlab(jurisdiction_pack_id=pack.id, organization_id=None, jurisdiction_country="NZ", rule_type="NZ_CS_VARIATION",
                   min_amount=Decimal("0"), rate_pct=Decimal("0"), rate_label="x", tax_formula=""))
    db.commit()
    tables = next(f for f in readiness.pack_completeness(db, "NZ", PAY)["missing"] if f["key"] == "nz.pack.authority_tables")["reason"]
    assert "cs_variation_codes" not in tables and "lump_sum_method" in tables


def test_jp_pack_requirement_lists_review_earning_classes(db):
    from app.modules.payroll import readiness
    from app.modules.payroll.models import TaxSlab

    pack = _active_pack(db, "JP", currency="JPY")
    for regime, comp, basis in (("OT_BASE", "SALARY", "REVIEW"), ("WHT", "SALARY", "INCLUDED")):
        db.add(TaxSlab(jurisdiction_pack_id=pack.id, organization_id=None, jurisdiction_country="JP", rule_type="JP_EARNING_CLASS",
                       min_amount=Decimal("0"), rate_pct=Decimal("0"), rate_label="x", tax_formula="", tax_regime=regime,
                       filing_status=comp, assessment_basis=basis))
    db.commit()
    reason = next(f for f in readiness.pack_completeness(db, "JP", PAY)["missing"] if f["key"] == "jp.pack.earning_classes")["reason"]
    assert "OT_BASE:SALARY" in reason and "WHT:SALARY" not in reason


def test_pack_completeness_for_a_country_without_a_pack_says_so(db):
    from app.modules.payroll import readiness

    out = readiness.pack_completeness(db, "FR", PAY)
    assert out["complete"] is False and out["missing"][0]["key"] == "fr.pack.active"
    assert out["missing"][0]["fix"]["kind"] == "super_admin"


# ── read-only checks for Super Admin ─────────────────────────────────────

def test_pack_windows_flags_a_pack_ending_soon_and_ignores_one_that_is_far_away(db):
    from app.modules.payroll import readiness
    from app.modules.payroll.models import JurisdictionPack

    _active_pack(db, "JP", currency="JPY")                                              # ends 2026-12-31
    db.add(JurisdictionPack(pack_id="XX-LONG", jurisdiction_country="FR", pack_type="tax", version="1", status="Active",
                            effective_from=date(2026, 1, 1), effective_to=date(2028, 12, 31), tax_year="2027"))
    db.commit()
    by = {w["country"]: w for w in readiness.pack_windows(db, date(2026, 12, 4))}
    assert by["JP"]["status"] == "SUCCESSOR_NEEDED" and by["FR"]["status"] == "OK"
    assert "windows" in readiness.pack_completeness(db, "JP", date(2026, 12, 4))


def test_ae_percent_looking_rates_are_reported_and_nothing_is_changed(db):
    from app.modules.payroll import readiness
    from app.modules.payroll.models import ContributionRate

    pack = _active_pack(db, "AE", currency="AED")
    ok = ContributionRate(jurisdiction_pack_id=pack.id, organization_id=None, jurisdiction_country="AE", component_key="ae_gpssa_law7",
                          label="ok", employee_share="5%", employer_share="15%", total="20%", employee_rate_pct=Decimal("0.05"),
                          employer_rate_pct=Decimal("0.15"))
    bad = ContributionRate(jurisdiction_pack_id=pack.id, organization_id=None, jurisdiction_country="AE", component_key="ae_adpf_new",
                           label="bad", employee_share="11%", employer_share="15%", total="26%", employee_rate_pct=Decimal("11"),
                           employer_rate_pct=Decimal("0.15"))
    db.add_all([ok, bad])
    db.commit()
    found = readiness.ae_percent_looking_rates(db)
    assert [(f["componentKey"], f["side"], f["value"]) for f in found] == [("ae_adpf_new", "employee", "11.0000")] or \
        [(f["componentKey"], f["side"]) for f in found] == [("ae_adpf_new", "employee")]
    db.refresh(bad)
    assert bad.employee_rate_pct == Decimal("11")                                        # report only: stored data untouched


# ── read-only and routing ────────────────────────────────────────────────

def test_readiness_writes_nothing(db, organization):
    _emp(db, organization.id, "FR", "RO1")
    db.commit()
    _ready(db, organization.id, "FR")
    assert not db.new and not db.dirty and not db.deleted


def test_new_routes_are_registered_with_the_right_class():
    entries = json.loads((BACKEND / "app" / "core" / "authz" / "route_registry.json").read_text(encoding="utf-8"))["entries"]
    by = {(e["method"], e["path"]): e for e in entries}
    ready = by[("GET", "/api/payroll/readiness")]
    assert ready["data_class"] == "worker" and set(ready["principals"]) == {"org_admin", "payroll_admin"}
    for path in ("/api/super-admin/compliance/pack-completeness", "/api/super-admin/compliance/pack-windows"):
        assert by[("GET", path)]["data_class"] == "platform" and by[("GET", path)]["principals"] == ["super_admin"]


def test_uae_a_monthly_basic_typed_as_annual_is_flagged_and_the_engine_agrees(db, ae_org):
    from app.modules.payroll import service

    bad = _emp(db, ae_org.id, "AE", "MONTHLY", {"nationality_category": "EXPATRIATE", "eos_regime": "TRADITIONAL"}, work_state=None,
               basic=Decimal("9000"), hra=Decimal("3000"), date_of_joining=date(2022, 1, 1), date_of_birth=date(1985, 1, 1))
    row = {r["employeeId"]: r for r in service.preview_payroll_run(db, ae_ready_org_id(ae_org), [bad.id], "AE", START, PAY, pay_date=PAY)["employees"]}[bad.id]
    found = [f for f in _ready(db, ae_org.id, "AE")["employees"] if f["employeeId"] == bad.id]
    assert row.get("blocked") and found and "annual" in found[0]["reason"].lower()


def ae_ready_org_id(org):
    return org.id


# ── date of birth (2026-12-24) ───────────────────────────────────────────

def test_missing_date_of_birth_is_a_warning_that_never_blocks_and_clears_once_entered(db, organization):
    from app.modules.payroll import readiness as r

    emp = _emp(db, organization.id, "PL", "PL-DOB-1")
    out = _ready(db, organization.id, "PL")
    found = [f for f in out["employees"] if f["key"] == "pl.employee.date_of_birth" and f["employeeId"] == emp.id]
    assert found and found[0]["severity"] == "warning" and "under-26" in found[0]["reason"]
    assert found[0]["fix"]["field"] == "date_of_birth"
    assert not any(f["key"].endswith(".date_of_birth") and f.get("severity") != "warning" for f in out["employees"])

    emp.date_of_birth = date(1990, 5, 20)
    db.commit()
    out = _ready(db, organization.id, "PL")
    assert not [f for f in out["employees"] if f["key"] == "pl.employee.date_of_birth"]
    # owner decisions: no warnings for these countries
    for cc in ("NL", "IE", "NZ", "CH", "SA"):
        assert not [q for q in r.requirements_for(cc, "employee") if q.key == f"{cc.lower()}.employee.date_of_birth"]
