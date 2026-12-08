"""Netherlands, 2026-12-07: a run blocked every NL employee with "employee has no Netherlands statutory profile in force
on the pay date" while readiness listed nothing, and the profile could only be created one employee at a time in the
Netherlands panel. The NL facts are now declared on the form / import / bulk edit (declared_profiles) and readiness names
each block in the engine's own words. Synthetic data only."""
from datetime import date
from decimal import Decimal as D

import pytest

from app.modules.payroll import declared_profiles, netherlands_service
from app.modules.payroll.models import EmployeeStatutoryProfile, PayrollEmployee
from app.modules.payroll.readiness import payroll_readiness

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))

NL_FACTS = {"nl_table_color": "white", "nl_zvw_path": "EMPLOYER_LEVY", "nl_ei_insured": "YES",
            "nl_cross_border_status": "NONE", "nl_contract_hours_per_week": "40", "nl_vacation_allowance_pct": "8"}


def _employee(db, org, facts, code="NL-1", **kw):
    data = {"date_of_birth": date(1990, 3, 3), **kw}
    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code="NL",
                          ctc=D("60000"), date_of_joining=date(2025, 1, 6), compliance_fields=dict(facts), **data)
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _profiles(db, emp):
    return (db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == emp.id)
            .order_by(EmployeeStatutoryProfile.effective_from).all())


def _findings(db, org, emp):
    return {f["key"]: f["reason"] for f in payroll_readiness(db, org.id, "NL", PERIOD, employee_ids=[emp.id])["employees"]
            if f["employeeId"] == emp.id}


def test_form_facts_create_the_dutch_statutory_profile(db, organization):
    emp = _employee(db, organization, NL_FACTS)

    assert declared_profiles.apply_declared_profiles(db, emp, None) == ["NL statutory profile"]

    [p] = _profiles(db, emp)
    assert (p.country_code, p.nl_table_color, p.nl_zvw_path, p.nl_ei_insured, p.nl_cross_border_status) == (
        "NL", "WHITE", "EMPLOYER_LEVY", True, "NONE")
    assert (p.nl_contract_hours_per_week, p.nl_vacation_allowance_pct) == (D("40"), D("8"))
    assert p.effective_from == date(2025, 1, 6)
    assert netherlands_service.nl_profile(db, emp, organization.id, PERIOD[1]).id == p.id


def test_not_insured_is_stored_as_false_with_its_exception_code(db, organization):
    emp = _employee(db, organization, {**NL_FACTS, "nl_ei_insured": "no", "nl_insurance_exception_code": "dga"})

    declared_profiles.apply_declared_profiles(db, emp, None)

    [p] = _profiles(db, emp)
    assert (p.nl_ei_insured, p.nl_insurance_exception_code) == (False, "DGA")


def test_identical_facts_change_nothing_and_a_correction_adds_a_version(db, organization):
    emp = _employee(db, organization, NL_FACTS)
    declared_profiles.apply_declared_profiles(db, emp, None)

    assert declared_profiles.apply_declared_profiles(db, emp, None) == []
    emp.compliance_fields = {**NL_FACTS, "nl_contract_hours_per_week": "32"}
    db.commit()
    done = declared_profiles.apply_declared_profiles(db, emp, None)

    assert done and "nl_contract_hours_per_week" in done[0]
    old, new = _profiles(db, emp)
    assert new.nl_contract_hours_per_week == D("32")
    assert (new.nl_table_color, new.nl_zvw_path, new.nl_ei_insured) == ("WHITE", "EMPLOYER_LEVY", True)   # carried forward


def test_declared_values_match_the_profile_validator():
    allowed = netherlands_service._ALLOWED
    assert set(declared_profiles.NL_TABLE_COLORS) == set(allowed["nl_table_color"])
    assert set(declared_profiles.NL_ZVW_PATHS) <= set(allowed["nl_zvw_path"])
    assert set(declared_profiles.NL_CROSS_BORDER_STATUSES) == set(allowed["nl_cross_border_status"])


def test_the_fields_reach_the_dutch_employee_form_specs():
    from app.modules.payroll.employee_validation import NLEmployeeValidation

    assert {"bsn", "nl_table_color", "nl_zvw_path", "nl_ei_insured"} <= set(NLEmployeeValidation.FIELD_SPECS)


# ── readiness ───────────────────────────────────────────────────────────────

def test_readiness_warns_about_a_missing_profile_naming_only_the_facts_not_recorded(db, organization):
    # 2026-12-08: payroll runs on the ordinary-employee defaults, so this is a WARNING naming what is assumed.
    emp = _employee(db, organization, {"nl_table_color": "WHITE", "nl_ei_insured": "YES"})

    out = payroll_readiness(db, organization.id, "NL", PERIOD, employee_ids=[emp.id])
    finding = next(f for f in out["employees"] if f["key"] == "nl.employee.statutory_profile")

    assert finding["severity"] == "warning"
    assert finding["reason"].endswith("each fact not recorded: nl_zvw_path, nl_cross_border_status")
    card = next(t for t in out["tasks"] if t["key"] == "nl.employee.statutory_profile")
    assert card["short"] == "Missing: nl zvw path, nl cross border status"           # not every Dutch field
    assert "nl.employee.profile_facts" not in {f["key"] for f in out["employees"]}


def test_recorded_facts_without_a_profile_ask_only_for_a_save(db, organization):
    emp = _employee(db, organization, NL_FACTS)                 # facts recorded, profile never created

    reason = _findings(db, organization, emp)["nl.employee.statutory_profile"]

    assert reason.startswith("Netherlands statutory profile not created yet")


def test_missing_dutch_facts_are_warnings_not_blocks(db, organization):
    emp = _employee(db, organization, {}, date_of_birth=None)

    out = payroll_readiness(db, organization.id, "NL", PERIOD, employee_ids=[emp.id])

    severity = {f["key"]: f["severity"] for f in out["employees"]}
    assert severity["nl.employee.statutory_profile"] == severity["nl.employee.date_of_birth"] == "warning"
    assert severity["nl.employee.contract"] == "warning"                 # employer premiums skipped, employee paid
    # 2026-12-08: no company-level Netherlands cards (they change no employee deduction).
    assert not [f for f in out["org"] if f["key"].startswith("nl.org.")]
    warning_cards = [t for t in out["tasks"] if t["severity"] == "warning"]
    assert out["progress"]["tasksLeft"] == len(out["tasks"]) - len(warning_cards) - out["progress"]["waitingOnZoiko"]


def test_readiness_reports_a_missing_date_of_birth(db, organization):
    emp = _employee(db, organization, NL_FACTS, date_of_birth=None)

    assert "date of birth not recorded" in _findings(db, organization, emp)["nl.employee.date_of_birth"]


@pytest.mark.parametrize("facts,words", [
    ({"nl_table_color": "GREEN"}, "GREEN-table"),
    ({"nl_cross_border_status": "BLOCKED"}, "cross-border"),
])
def test_readiness_names_the_first_profile_fact_the_engine_blocks_on(db, organization, facts, words):
    emp = _employee(db, organization, {**NL_FACTS, **facts})
    declared_profiles.apply_declared_profiles(db, emp, None)

    assert words in _findings(db, organization, emp)["nl.employee.profile_facts"]


def test_readiness_names_a_missing_zvw_path(db, organization):
    emp = _employee(db, organization, {k: v for k, v in NL_FACTS.items() if k != "nl_zvw_path"})
    declared_profiles.apply_declared_profiles(db, emp, None)

    reason = _findings(db, organization, emp)["nl.employee.statutory_profile"]
    assert reason.startswith("the Netherlands statutory profile is incomplete") and reason.endswith(": nl_zvw_path")


def test_not_insured_without_an_exception_code_is_named(db, organization):
    emp = _employee(db, organization, {**NL_FACTS, "nl_ei_insured": "NO"})
    declared_profiles.apply_declared_profiles(db, emp, None)

    assert _findings(db, organization, emp)["nl.employee.statutory_profile"].endswith(": nl_insurance_exception_code")


def test_an_insured_employee_needs_a_contract_version(db, organization):
    emp = _employee(db, organization, NL_FACTS)
    declared_profiles.apply_declared_profiles(db, emp, None)

    found = _findings(db, organization, emp)

    assert "nl.employee.statutory_profile" not in found and "nl.employee.profile_facts" not in found
    assert "no contract version in force" in found["nl.employee.contract"]


def test_a_not_insured_employee_needs_no_contract(db, organization):
    emp = _employee(db, organization, {**NL_FACTS, "nl_ei_insured": "NO", "nl_insurance_exception_code": "DGA"})
    declared_profiles.apply_declared_profiles(db, emp, None)

    found = _findings(db, organization, emp)

    assert not {"nl.employee.statutory_profile", "nl.employee.profile_facts", "nl.employee.contract"} & set(found)


def test_the_profile_card_offers_bulk_edit_of_the_dutch_facts(db, organization):
    emp = _employee(db, organization, {})

    tasks = payroll_readiness(db, organization.id, "NL", PERIOD, employee_ids=[emp.id])["tasks"]

    card = next(t for t in tasks if t.get("key") == "nl.employee.statutory_profile")
    bulk = next(a for a in card["actions"] if a["kind"] == "bulk_edit")
    assert {"nl_table_color", "nl_zvw_path", "nl_ei_insured"} <= set(bulk["fields"])
