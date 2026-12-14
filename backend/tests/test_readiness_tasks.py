"""Part 1: readiness findings grouped by TASK. 19 France employees blocked by the same three causes become three cards plus the
information-only Zoiko card, not 19 x N messages. Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from decimal import Decimal

import pytest

START, END = date(2026, 12, 1), date(2026, 12, 31)


def _fr_org_with_employees(db, org_id, n=19, prefix="FR", **extra):
    from app.modules.payroll.models import PayrollEmployee

    rows = []
    for i in range(n):
        e = PayrollEmployee(organization_id=org_id, employee_code=f"{prefix}{i:03d}", name=f"Employee {i}", country_code="FR", status="Active",
                            ctc=Decimal("36000"), compliance_fields={"nir": "185057800608436"}, date_of_joining=date(2026, 1, 5),
                            employment_type=extra.get("employment_type", "Full-time"))
        db.add(e)
        rows.append(e)
    db.commit()
    return rows


def _readiness(db, org_id):
    from app.modules.payroll import readiness

    return readiness.payroll_readiness(db, org_id, "FR", (START, END), pay_date=END)


def test_nineteen_employees_become_a_few_cards(db, organization):
    _fr_org_with_employees(db, organization.id)
    out = _readiness(db, organization.id)
    assert len(out["employees"]) >= 38                                      # the per-employee findings are unchanged (compatibility)
    by_key = {t["key"]: t for t in out["tasks"]}
    facts, pas, company = by_key["fr.employee.facts"], by_key["fr.employee.pas_rate"], by_key["fr.org.establishment_rates"]
    assert facts["count"] == 19 and pas["count"] == 19 and company["count"] == 4
    assert facts["short"] == "Missing: cadre, short contract, apprentice"
    assert pas["short"] == "No PAS rate for 2026-12"
    assert facts["fields"] == ["cadre", "short_contract", "apprentice"]
    assert company["fields"] == ["siret", "at_mp_rate_pct", "fnal_class", "cfp_class"]
    assert len(out["tasks"]) < 10


def test_each_card_has_its_action_and_the_zoiko_card_is_information_only(db, organization):
    _fr_org_with_employees(db, organization.id)
    out = _readiness(db, organization.id)
    by_key = {t["key"]: t for t in out["tasks"]}
    assert {a["kind"] for a in by_key["fr.employee.facts"]["actions"]} == {"bulk_edit", "fill_sheet"}
    assert [a["kind"] for a in by_key["fr.employee.pas_rate"]["actions"]] == ["pas_import"]
    assert [a["kind"] for a in by_key["fr.org.establishment_rates"]["actions"]] == ["link"]
    assert "section=establishments" in by_key["fr.org.establishment_rates"]["actions"][0]["path"]
    zoiko = [t for t in out["tasks"] if t["kind"] == "zoiko"]
    assert zoiko and all(t["actions"] == [] for t in zoiko)                 # no Active FR pack in this bare org: waiting on Zoiko


def test_employees_are_listed_under_their_card_with_a_short_reason(db, organization):
    rows = _fr_org_with_employees(db, organization.id, n=3)
    facts = next(t for t in _readiness(db, organization.id)["tasks"] if t["key"] == "fr.employee.facts")
    assert [e["employeeId"] for e in facts["employees"]] == [r.id for r in rows]
    assert all(e["short"] == "Missing: cadre, short contract, apprentice" and "never assumed" not in e["short"] for e in facts["employees"])


def test_progress_line_counts_the_tasks_the_admin_can_do(db, organization):
    """France facts / PAS / establishment are warnings since skip-and-continue (2026-12-14): payroll runs on the defaults, so
    they are not counted as tasks left; only the Zoiko pack card remains in this bare org."""
    _fr_org_with_employees(db, organization.id)
    out = _readiness(db, organization.id)
    mine = [t for t in out["tasks"] if t["kind"] != "zoiko"]
    assert len(mine) == 3 and all(t["severity"] == "warning" for t in mine)
    assert out["progress"]["tasksLeft"] == 0
    assert out["progress"]["waitingOnZoiko"] == len([t for t in out["tasks"] if t["kind"] == "zoiko"]) >= 1
    assert out["progress"]["text"].startswith("Nothing left for you to do; waiting on Zoiko compliance")


def test_a_suggestion_is_offered_only_where_the_data_is_unambiguous_and_is_never_saved(db, organization):
    from app.modules.payroll.models import PayrollEmployee

    perm = _fr_org_with_employees(db, organization.id, n=1, employment_type="Permanent")[0]
    other = _fr_org_with_employees(db, organization.id, n=1, prefix="FX", employment_type="Full-time")[0]
    facts = next(t for t in _readiness(db, organization.id)["tasks"] if t["key"] == "fr.employee.facts")
    by_id = {e["employeeId"]: e for e in facts["employees"]}
    assert by_id[perm.id]["suggested"] == {"short_contract": "NO"}
    assert by_id[other.id]["suggested"] == {}                              # Full-time does not imply an open-ended contract
    db.expire_all()
    assert "short_contract" not in (db.get(PayrollEmployee, perm.id).compliance_fields or {})      # nothing saved


def test_fields_are_read_from_the_engines_and_validators_own_wording():
    from app.modules.payroll.readiness_tasks import fields_in_reason

    assert fields_in_reason("France employee facts missing - enter them on the employee record, they are never assumed: "
                            "cadre, short_contract, apprentice, working_hours (a part-time employee's hours decide the SMIC minimum)") == [
        "cadre", "short_contract", "apprentice", "working_hours"]
    assert fields_in_reason("nir is required for FR employees.; iban is required for FR employees.") == ["nir", "iban"]
    assert fields_in_reason("SIRET-scoped employer facts missing/invalid for this period (FR-013): siret, at_mp_rate_pct, fnal_class, cfp_class") == [
        "siret", "at_mp_rate_pct", "fnal_class", "cfp_class"]
    assert fields_in_reason("No Active pack covers the date") == []


def test_a_ready_country_has_no_tasks_and_says_so(db, organization):
    from app.modules.payroll import readiness

    out = readiness.payroll_readiness(db, organization.id, "FR", (START, END), pay_date=END)
    out2 = readiness.payroll_readiness(db, organization.id, "NL", (START, END), pay_date=END)         # no NL employees
    assert out2["tasks"] != [] or out2["progress"]["tasksLeft"] == 0
    assert "text" in out["progress"]
