"""Italy, 2026-12-07 (Bellavista Tech S.r.l): every employee blocked with "no INPS contribution-rate rows configured for
CSC_70501" although the Active Italy pack has exactly those rows. The org had never been assigned the pack ("Apply Tax &
Sync Rates"), so the run read the org's own copied rates, which can never hold the CSC-scoped INPS matrix. Italy now always
uses the Active pack, and readiness names the employer's classification, fund and headcount in the engine's words.
Synthetic data only."""
from datetime import date
from decimal import Decimal as D

import pytest

from app.modules.payroll import declared_profiles, italy_service, service
from app.modules.payroll.models import CompanyComplianceDetails, EmployerItalyProfile, PayrollEmployee
from app.modules.payroll.readiness import payroll_readiness

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))
FACTS = {"codice_fiscale": "RSSMRA85M01H501Q", "it_worker_class": "OPERAIO", "it_contract_type": "INDETERMINATO",
         "it_tfr_destination": "FONDO_PENSIONE", "it_pension_fund": "Fondo Cometa",
         "it_tax_domicile_region": "03", "it_tax_domicile_comune": "F205"}


@pytest.fixture()
def italy_org(db, organization):
    """An Italian org with an Active Italy pack that was NEVER assigned to it (no active_pack_id)."""
    italy_service.seed_italy_pack(db, status="Active")
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country="Italy"))
    db.commit()
    return organization


def _employer(db, org, csc="70501", ca=None, fund=None, headcount=10):
    db.add(EmployerItalyProfile(organization_id=org.id, csc_code=csc, ca_code=ca,
                                fund_status=fund if fund is not None else {"fund": "CIG"},
                                prior_year_avg_headcount=headcount))
    db.commit()


def _employee(db, org, facts=None, code="IT-1"):
    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code="IT",
                          ctc=D("42000"), date_of_joining=date(2025, 1, 6), date_of_birth=date(1990, 3, 3),
                          compliance_fields=dict(FACTS if facts is None else facts))
    db.add(emp)
    db.commit()
    db.refresh(emp)
    declared_profiles.apply_declared_profiles(db, emp, None)
    db.commit()
    return emp


def _preview(db, org, emp):
    return service.preview_payroll_run(db, org.id, [emp.id], "IT", *PERIOD, pay_date=PERIOD[1])["employees"][0]


def _blocked_text(row):
    return f"{row.get('blockedReasonCode')} {row.get('blockedReasonMessage')}"


# ── the run ────────────────────────────────────────────────────────────────

def test_an_org_never_assigned_the_pack_still_finds_the_inps_matrix(db, italy_org):
    assert not service._org_uses_canonical_tax_pack(db, italy_org.id)
    _employer(db, italy_org)
    emp = _employee(db, italy_org)

    row = _preview(db, italy_org, emp)

    assert "no INPS contribution-rate rows" not in _blocked_text(row)
    assert "it_inps_classification" not in _blocked_text(row).lower()


def test_each_worker_class_keeps_its_own_inps_rows(db, italy_org):
    rate_map, _slabs, _rates, pack = service._resolve_effective_rate_inputs(db, italy_org.id, "IT", PERIOD[1], False)

    assert pack is not None
    for worker_class in ("OPERAIO", "IMPIEGATO", "QUADRO"):
        assert f"CSC_70501|{worker_class}|it_inps_ivs" in rate_map
        assert rate_map[f"CSC_70501|{worker_class}|it_inps_ivs"].tax_regime == worker_class


def test_an_unknown_classification_still_blocks_and_never_takes_another_rate(db, italy_org):
    _employer(db, italy_org, csc="7010101", ca="0J")
    emp = _employee(db, italy_org)

    row = _preview(db, italy_org, emp)

    assert "no INPS contribution-rate rows configured for CSC_7010101_CA_0J" in _blocked_text(row)


# ── readiness ──────────────────────────────────────────────────────────────

def _org_findings(db, org, emp=None):
    out = payroll_readiness(db, org.id, "IT", PERIOD, employee_ids=[emp.id] if emp else [])
    return {f["key"]: f for f in out["org"]}, {f["key"]: f for f in out["employees"]}


def test_readiness_names_an_unconfigured_classification_and_what_the_pack_has(db, italy_org):
    _employer(db, italy_org, csc="7010101", ca="0J")

    org, _ = _org_findings(db, italy_org)

    reason = org["it.org.employer_profile"]["reason"]
    assert "no INPS contribution-rate rows configured for CSC_7010101_CA_0J" in reason
    assert "CSC_70501" in reason                                         # what the Active pack does have
    assert org["it.org.employer_profile"]["fix"]["path"] == "/payroll/compliances?tab=Italy%20Employer%20Profile"


@pytest.mark.parametrize("profile,words", [
    (None, "employer's CSC code"),
    ({"fund": {}}, "income-support fund position"),
    ({"fund": {"fund": "FIS"}}, "size band"),
    ({"fund": {"fund": "SECTOR_FUND"}}, "sector bilateral-fund"),
])
def test_readiness_names_each_employer_gap_in_the_engines_words(db, italy_org, profile, words):
    if profile is not None:
        _employer(db, italy_org, **profile)

    org, _ = _org_findings(db, italy_org)

    assert words in org["it.org.employer_profile"]["reason"]


def test_readiness_is_quiet_when_the_employer_is_complete(db, italy_org):
    _employer(db, italy_org)
    emp = _employee(db, italy_org)

    org, emps = _org_findings(db, italy_org, emp)

    assert "it.org.employer_profile" not in org and "it.org.prior_year_headcount" not in org
    assert "it.employee.inps_worker_class" not in emps


def test_readiness_names_a_worker_class_the_classification_has_no_rows_for(db, italy_org):
    _employer(db, italy_org)
    emp = _employee(db, italy_org, {**FACTS, "it_worker_class": "DIRIGENTE"})

    _, emps = _org_findings(db, italy_org, emp)

    reason = emps["it.employee.inps_worker_class"]["reason"]
    assert "no INPS rows for worker class DIRIGENTE within CSC_70501" in reason and "OPERAIO" in reason


def test_headcount_is_asked_for_only_when_an_employee_keeps_tfr_with_the_employer(db, italy_org):
    _employer(db, italy_org, headcount=None)
    _employee(db, italy_org)                                             # TFR to a pension fund: not needed
    org, _ = _org_findings(db, italy_org)
    assert "it.org.prior_year_headcount" not in org

    _employee(db, italy_org, {**FACTS, "it_tfr_destination": "AZIENDA", "it_pension_fund": ""}, code="IT-2")
    org, _ = _org_findings(db, italy_org)
    assert "1 employee(s) have TFR destination AZIENDA" in org["it.org.prior_year_headcount"]["reason"]
