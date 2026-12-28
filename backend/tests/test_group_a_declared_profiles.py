"""Group A, 2026-12-05: Sweden, Italy and Switzerland employee facts entered on the form / import / fill-in sheet create the
employee's statutory profile (declared_profiles), readiness names a missing profile with the engine's own words, and the
canonical -> organisation copy keeps text settings for every country (New Zealand lost 22). Synthetic data only."""
from datetime import date
from decimal import Decimal as D

import pytest

from app.core.exceptions import BadRequestException
from app.modules.payroll import declared_profiles, italy_service, service
from app.modules.payroll.models import (
    CompanyComplianceDetails, ContributionRate, EmployeeStatutoryProfile, EmployerItalyProfile, JurisdictionPack,
    PayrollEmployee,
)
from app.modules.payroll.readiness import payroll_readiness

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))


def _employee(db, org, country, facts, code=None, **kw):
    emp = PayrollEmployee(organization_id=org.id, employee_code=code or f"{country}-1", name=f"Emp {country}",
                          country_code=country, ctc=D("480000"), date_of_joining=date(2025, 1, 6),
                          date_of_birth=date(1990, 3, 3), compliance_fields=dict(facts), **kw)
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _profile(db, emp):
    return db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == emp.id).one_or_none()


# ── New Zealand: text settings survive the organisation copy ────────────────

def test_the_organisation_copy_keeps_text_settings_for_every_country(db, organization):
    pack = JurisdictionPack(pack_id="NZ-PAYROLL-2026-27", jurisdiction_country="NZ", pack_type="tax", version="1.0",
                            status="Active", effective_from=date(2026, 4, 1), effective_to=date(2027, 3, 31))
    db.add(pack)
    db.commit()
    db.add(ContributionRate(organization_id=None, jurisdiction_country="NZ", jurisdiction_pack_id=pack.id,
                            component_key="nz_paye_rounding", label="PAYE rounding", employee_share="-",
                            employer_share="-", total="-", text_value="NEAREST_CENT_HALF_UP"))
    db.commit()

    service.sync_org_rates_from_canonical(db, organization.id, "NZ", payroll_date=date(2026, 11, 30))
    db.commit()

    row = db.query(ContributionRate).filter(ContributionRate.organization_id == organization.id,
                                            ContributionRate.component_key == "nz_paye_rounding").one()
    assert row.text_value == "NEAREST_CENT_HALF_UP"


# ── Sweden ──────────────────────────────────────────────────────────────────

SE_FACTS = {"swedish_id_number": "19900303-1234", "se_tax_status": "A_TAX", "se_income_role": "SUPPLEMENTARY_INCOME"}


def test_sweden_form_facts_create_the_tax_profile(db, organization):
    emp = _employee(db, organization, "SE", {**SE_FACTS, "se_tax_table": "33", "se_tax_column": "1"})

    assert declared_profiles.apply_declared_profiles(db, emp, None) == ["SE statutory profile"]

    p = _profile(db, emp)
    assert (p.country_code, p.se_tax_status, p.se_income_role, p.se_tax_table, p.se_tax_column) == (
        "SE", "A_TAX", "SUPPLEMENTARY_INCOME", "33", "1")
    assert p.effective_from == date(2025, 1, 6)


def test_a_swedish_employee_declared_on_the_form_is_calculated(db, organization):
    from scripts import seed_sweden_canonical_packs as seed

    seed.seed_sweden(db)
    db.query(JurisdictionPack).filter(JurisdictionPack.pack_id == "SE-PAYROLL-2026").update({"status": "Active"})
    db.commit()
    emp = _employee(db, organization, "SE", SE_FACTS)
    declared_profiles.apply_declared_profiles(db, emp, None)

    row = service.preview_payroll_run(db, organization.id, [emp.id], "SE", *PERIOD, pay_date=PERIOD[1])["employees"][0]

    assert not row.get("blocked"), row.get("blockedReasonMessage")
    assert D(str(row["monthlyNet"])) < D(str(row["monthlyGross"]))       # withholding / contributions applied
    # 2026-12-28: the badge beside the preliminary tax is its effective rate, never "0%" (Sweden's tax is not `tds`).
    tax, gross = D(str(row["monthlyTax"])), D(str(row["monthlyGross"]))
    assert tax > 0 and row["taxSlabRate"] == service._effective_rate_badge(tax, gross) and row["taxSlabRate"] != "0%"


def test_sweden_profile_rules_still_apply_to_declared_facts(db, organization):
    emp = _employee(db, organization, "SE", {"se_tax_status": "A_TAX", "se_income_role": "MAIN_INCOME"})

    with pytest.raises(BadRequestException) as exc:
        declared_profiles.apply_declared_profiles(db, emp, None)
    assert "se_tax_table" in str(exc.value.detail)
    assert _profile(db, emp) is None


def test_the_declared_swedish_values_match_the_profile_validator():
    assert set(declared_profiles.SE_TAX_STATUSES) == service._SE_TAX_STATUSES
    assert set(declared_profiles.SE_INCOME_ROLES) == service._SE_INCOME_ROLES
    assert set(declared_profiles.SE_TAX_TABLES) == service._SE_TAX_TABLES
    assert set(declared_profiles.SE_SINK_STATUSES) == service._SE_SINK_STATUSES
    assert set(declared_profiles.SE_SOCIAL_INSURANCE_STATUSES) == service._SE_SOCIAL_INSURANCE_STATUSES


# ── Italy ───────────────────────────────────────────────────────────────────

IT_FACTS = {"codice_fiscale": "RSSMRA85M01H501Q", "it_worker_class": "OPERAIO", "it_contract_type": "INDETERMINATO",
            "it_tfr_destination": "AZIENDA", "it_tax_domicile_region": "03", "it_tax_domicile_comune": "f205"}


def test_italy_form_facts_create_the_statutory_profile(db, organization):
    emp = _employee(db, organization, "IT", IT_FACTS)

    assert declared_profiles.apply_declared_profiles(db, emp, None) == ["IT statutory profile"]

    p = _profile(db, emp)
    assert (p.it_worker_class, p.it_contract_type, p.it_tfr_destination, p.it_tax_domicile_comune) == (
        "OPERAIO", "INDETERMINATO", "AZIENDA", "F205")


def test_an_italian_employee_declared_on_the_form_gets_past_the_profile_block(db, organization):
    pack = italy_service.seed_italy_pack(db, status="Active")
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country="Italy", active_pack_id=pack.id))
    db.add(EmployerItalyProfile(organization_id=organization.id, csc_code="70501",
                                fund_status={"fund": "FIS", "fisBand": "UP_TO_5"}, prior_year_avg_headcount=10))
    db.commit()
    emp = _employee(db, organization, "IT", IT_FACTS)
    before = service.preview_payroll_run(db, organization.id, [emp.id], "IT", *PERIOD, pay_date=PERIOD[1])["employees"][0]
    declared_profiles.apply_declared_profiles(db, emp, None)

    after = service.preview_payroll_run(db, organization.id, [emp.id], "IT", *PERIOD, pay_date=PERIOD[1])["employees"][0]

    assert "italy_statutory_profile" in f"{before.get('blockedReasonCode')} {before.get('blockedReasonMessage')}".lower()
    assert "italy_statutory_profile" not in f"{after.get('blockedReasonCode')} {after.get('blockedReasonMessage')}".lower()


# ── Switzerland ─────────────────────────────────────────────────────────────

CH_FACTS = {"ahv_number": "756.0000.0000.02", "ch_work_canton": "CH-ZH", "ch_residence_country": "ch",
            "ch_residence_canton": "CH-ZH", "ch_qst_subject": "NO", "ch_marital_status": "SINGLE",
            "ch_children_count": "0", "ch_church_tax": "NO", "ch_weekly_hours": "42"}


def test_switzerland_form_facts_create_the_statutory_profile(db, organization):
    emp = _employee(db, organization, "CH", CH_FACTS)

    assert declared_profiles.apply_declared_profiles(db, emp, None) == ["CH statutory profile"]

    p = _profile(db, emp)
    assert (p.ch_work_canton, p.ch_residence_country, p.ch_qst_subject, p.ch_church_tax, p.ch_weekly_hours) == (
        "CH-ZH", "CH", "NO", False, D("42.00"))


# ── shared behaviour ────────────────────────────────────────────────────────

@pytest.mark.parametrize("country,facts", [("SE", SE_FACTS), ("IT", IT_FACTS), ("CH", CH_FACTS)])
def test_an_existing_profile_is_never_overwritten(db, organization, country, facts):
    emp = _employee(db, organization, country, facts)
    declared_profiles.apply_declared_profiles(db, emp, None)
    first = _profile(db, emp).id

    assert declared_profiles.apply_declared_profiles(db, emp, None) == []
    assert db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == emp.id).count() == 1
    assert _profile(db, emp).id == first


@pytest.mark.parametrize("country,key,message", [
    ("SE", "se.employee.tax_profile", "no withholding profile"),
    ("IT", "it.employee.statutory_profile", "no Italian statutory profile"),
])     # CH: an employee with no profile is calculated on the record + fallbacks since 2026-12-10 (not listed)
def test_readiness_names_a_missing_profile_in_the_engines_words(db, organization, country, key, message):
    emp = _employee(db, organization, country, {})

    findings = payroll_readiness(db, organization.id, country, PERIOD, employee_ids=[emp.id])["employees"]

    hit = [f for f in findings if f["key"] == key and f["employeeId"] == emp.id]
    assert hit and message in hit[0]["reason"]


@pytest.mark.parametrize("country,facts", [("SE", SE_FACTS), ("IT", IT_FACTS), ("CH", CH_FACTS)])
def test_readiness_is_satisfied_once_the_profile_exists(db, organization, country, facts):
    emp = _employee(db, organization, country, facts)
    declared_profiles.apply_declared_profiles(db, emp, None)

    findings = payroll_readiness(db, organization.id, country, PERIOD, employee_ids=[emp.id])["employees"]

    assert not any(f["key"].endswith(("tax_profile", "statutory_profile")) for f in findings)


def test_the_new_fields_reach_the_employee_form_specs():
    from app.modules.payroll.employee_validation import CHEmployeeValidation, ITEmployeeValidation, SEEmployeeValidation

    assert {"se_tax_status", "se_tax_table", "se_tax_column"} <= set(SEEmployeeValidation.FIELD_SPECS)
    assert {"it_worker_class", "it_tax_domicile_comune"} <= set(ITEmployeeValidation.FIELD_SPECS)
    assert {"ch_work_canton", "ch_qst_tariff_code"} <= set(CHEmployeeValidation.FIELD_SPECS)
