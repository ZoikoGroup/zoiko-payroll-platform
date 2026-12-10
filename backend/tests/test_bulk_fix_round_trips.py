"""Bulk-fix tools must SAVE what the readiness card asks for (Bulk edit dialog and fill-in sheet upload both end in bulk_update_employees).

Each test sends the row exactly as the corrected frontend builds it (fillInSheet.bulkRowFor: a real employee column at the top level, compliance
facts under complianceFields, no empty complianceFields), then checks the stored value AND that the readiness finding for it is gone. The
fail-closed side is in every group: an employee whose fact is still missing stays BLOCKED with its named finding, and a bad value changes
nothing. Nothing here defaults or weakens a block. Lazy app.* imports (tests/conftest.py)."""
from datetime import date

import pytest

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))
ZA_ID = "8001015009087"           # SA ID (valid check digit); the ZA validator needs an ID or a passport before it accepts the row's compliance facts


@pytest.fixture(autouse=True)
def _activity_log_goes_to_the_test_database(monkeypatch, db):
    import app.database as database
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False))


def _emp(db, org, country, code, facts=None, **kw):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code=country, status="Active",
                        date_of_joining=date(2020, 1, 1), compliance_fields=dict(facts or {}), **kw)
    db.add(e)
    db.commit()
    return e


def _bulk(db, org, *rows):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import BulkEmployeeItem, BulkEmployeeRequest

    return service.bulk_update_employees(db, BulkEmployeeRequest(employees=[BulkEmployeeItem(**r) for r in rows]), org.id, actor_id=1)


def _keys(db, org, country, emp):
    from app.modules.payroll import readiness

    out = readiness.payroll_readiness(db, org.id, country, PERIOD, pay_date=PERIOD[1])
    return {f["key"] for f in out["employees"] if f.get("employeeId") == emp.id}


# ── South Africa: date of birth is a real column ───────────────────────────────────────────────────────────────

def test_za_date_of_birth_saved_through_bulk_edit_clears_the_readiness_task(db, organization):
    a = _emp(db, organization, "ZA", "ZA1", {"national_id": ZA_ID})
    b = _emp(db, organization, "ZA", "ZA2", {"passport_number": "A1234567"})
    assert "za.employee.date_of_birth" in _keys(db, organization, "ZA", a)
    out = _bulk(db, organization, {"id": a.id, "name": a.name, "dateOfBirth": "1990-01-31"})
    assert out["updated"] == 1 and not out["failed"], out["failed"]
    db.refresh(a), db.refresh(b)
    assert a.date_of_birth == date(1990, 1, 31)
    assert "za.employee.date_of_birth" not in _keys(db, organization, "ZA", a)
    # fail-closed: the employee that was not filled in is still blocked, by name
    assert b.date_of_birth is None and "za.employee.date_of_birth" in _keys(db, organization, "ZA", b)


def test_za_date_of_birth_alone_does_not_trigger_compliance_validation(db, organization):
    """A DOB-only row (no complianceFields) must save even when the employee's other compliance facts are incomplete."""
    e = _emp(db, organization, "ZA", "ZA3", {})                         # neither an ID nor a passport yet
    out = _bulk(db, organization, {"id": e.id, "name": e.name, "dateOfBirth": "1985-06-15"})
    assert out["updated"] == 1 and not out["failed"]
    db.refresh(e)
    assert e.date_of_birth == date(1985, 6, 15)
    assert "za.employee.compliance_fields" in _keys(db, organization, "ZA", e)      # the missing ID is still named, not hidden


@pytest.mark.parametrize("bad", ["03/04/1990", "1990-02-31", "not a date", "31-01-1990"])
def test_za_an_unreadable_date_of_birth_changes_nothing_and_names_the_problem(db, organization, bad):
    e = _emp(db, organization, "ZA", "ZA4", {"national_id": ZA_ID}, date_of_birth=date(1970, 5, 5))
    out = _bulk(db, organization, {"id": e.id, "name": e.name, "dateOfBirth": bad})
    assert out["updated"] == 0 and len(out["failed"]) == 1 and "not a valid date" in out["failed"][0]["reason"]
    db.refresh(e)
    assert e.date_of_birth == date(1970, 5, 5)                            # never erased


def test_za_a_blank_date_of_birth_leaves_the_recorded_one_alone(db, organization):
    e = _emp(db, organization, "ZA", "ZA5", {"national_id": ZA_ID}, date_of_birth=date(1970, 5, 5))
    _bulk(db, organization, {"id": e.id, "name": e.name, "dateOfBirth": ""})
    db.refresh(e)
    assert e.date_of_birth == date(1970, 5, 5)


def test_za_a_date_of_birth_sent_inside_compliance_fields_is_saved_to_the_column(db, organization):
    """South Africa declares date_of_birth as an import-template column (2026-12-10), so the same value inside complianceFields now
    reaches the real column (a date already on file is never overwritten); the fill-in sheet still sends it at the top level."""
    e = _emp(db, organization, "ZA", "ZA6", {"national_id": ZA_ID})
    _bulk(db, organization, {"id": e.id, "name": e.name, "complianceFields": {"date_of_birth": "1990-01-31"}})
    db.refresh(e)
    assert e.date_of_birth == date(1990, 1, 31) and "za.employee.date_of_birth" not in _keys(db, organization, "ZA", e)


def test_za_tax_number_already_saves_through_compliance_fields(db, organization):
    e = _emp(db, organization, "ZA", "ZA7", {"national_id": ZA_ID})
    assert "za.employee.tax_number" in _keys(db, organization, "ZA", e)
    out = _bulk(db, organization, {"id": e.id, "name": e.name, "complianceFields": {"tax_number": "1234567890"}})
    assert out["updated"] == 1 and not out["failed"]
    db.refresh(e)
    assert e.compliance_fields["tax_number"] == "1234567890" and "za.employee.tax_number" not in _keys(db, organization, "ZA", e)
    assert _bulk(db, organization, {"id": e.id, "name": e.name, "complianceFields": {"tax_number": "12"}})["failed"]      # a bad value is refused


def test_bulk_create_also_accepts_a_date_of_birth(db, organization, monkeypatch):
    import app.core.code_generation as cg
    from app.modules.payroll import service

    monkeypatch.setattr(cg, "generate_employee_code", lambda *a, **k: "ZEMP001")      # the real one takes a Postgres advisory lock
    from app.modules.payroll.models import PayrollEmployee
    from app.modules.payroll.schemas import BulkEmployeeItem, BulkEmployeeRequest

    out = service.bulk_create_employees(db, BulkEmployeeRequest(countryCode="ZA", employees=[BulkEmployeeItem(
        name="New Z", email="newz@example.com", dateOfJoining="2024-01-01", dateOfBirth="1992-02-29", countryCode="ZA",
        complianceFields={"national_id": ZA_ID})]), organization.id, actor_id=1)
    assert not out["failed"], out["failed"]
    assert db.query(PayrollEmployee).filter(PayrollEmployee.email == "newz@example.com").one().date_of_birth == date(1992, 2, 29)


# ── UAE / France / Hong Kong: compliance facts that are declared in the validator ────────────────────────────────

def test_ae_nationality_category_round_trips_and_missing_still_blocks(db, organization):
    a = _emp(db, organization, "AE", "AE1", {})
    b = _emp(db, organization, "AE", "AE2", {})
    assert "ae.employee.nationality_category" in _keys(db, organization, "AE", a)
    # An expatriate also needs the end-of-service regime (the validator's own rule): the pair saves together.
    out = _bulk(db, organization, {"id": a.id, "name": a.name, "complianceFields": {"nationality_category": "EXPATRIATE", "eos_regime": "TRADITIONAL"}})
    assert out["updated"] == 1 and not out["failed"], out["failed"]
    assert "ae.employee.nationality_category" not in _keys(db, organization, "AE", a)
    assert "ae.employee.nationality_category" in _keys(db, organization, "AE", b)


def test_ae_an_expatriate_without_an_eos_regime_is_refused_loudly_not_dropped(db, organization):
    e = _emp(db, organization, "AE", "AE4", {})
    out = _bulk(db, organization, {"id": e.id, "name": e.name, "complianceFields": {"nationality_category": "EXPATRIATE"}})
    assert out["updated"] == 0 and "eos_regime" in out["failed"][0]["reason"]
    db.refresh(e)
    assert not e.compliance_fields.get("nationality_category")                        # nothing half-saved


def test_ae_pension_and_end_of_service_facts_are_saved(db, organization):
    e = _emp(db, organization, "AE", "AE3", {"nationality_category": "EXPATRIATE"})
    out = _bulk(db, organization, {"id": e.id, "name": e.name, "complianceFields": {"pension_scheme": "NONE", "eos_regime": "TRADITIONAL"}})
    assert out["updated"] == 1 and not out["failed"], out["failed"]
    db.refresh(e)
    assert e.compliance_fields["pension_scheme"] == "NONE" and e.compliance_fields["eos_regime"] == "TRADITIONAL"


def test_fr_facts_round_trip_and_missing_still_blocks(db, organization):
    a = _emp(db, organization, "FR", "FR1", {"nir": "185057800608436"})
    b = _emp(db, organization, "FR", "FR2", {"nir": "185057800608436"})
    assert "fr.employee.facts" in _keys(db, organization, "FR", a)
    out = _bulk(db, organization, {"id": a.id, "name": a.name, "complianceFields": {"cadre": "YES", "short_contract": "NO", "apprentice": "NO"}})
    assert out["updated"] == 1 and not out["failed"], out["failed"]
    assert "fr.employee.facts" not in _keys(db, organization, "FR", a)
    assert "fr.employee.facts" in _keys(db, organization, "FR", b)


def test_hk_identity_card_offers_hkid_and_passport_and_round_trips(db, organization):
    from app.modules.payroll import readiness, readiness_tasks

    a = _emp(db, organization, "HK", "HK1", {})
    b = _emp(db, organization, "HK", "HK2", {})
    out = readiness.payroll_readiness(db, organization.id, "HK", PERIOD, pay_date=PERIOD[1])
    card = [t for t in out["tasks"] if t["key"] == "hk.employee.identity"][0]
    assert card["fields"] == ["hkid", "passport_number"]                          # Bulk edit used to open with no column at all
    assert {a_["kind"] for a_ in card["actions"]} == {"bulk_edit", "fill_sheet"}
    res = _bulk(db, organization, {"id": a.id, "name": a.name, "complianceFields": {"hkid": "A123456(3)"}})
    assert res["updated"] == 1 and not res["failed"], res["failed"]
    assert "hk.employee.identity" not in _keys(db, organization, "HK", a)
    assert "hk.employee.identity" in _keys(db, organization, "HK", b)             # still blocked


def test_hk_profile_cards_point_at_the_bulk_importer_tab(db, organization):
    from app.modules.payroll import readiness

    _emp(db, organization, "HK", "HK3", {})
    out = readiness.payroll_readiness(db, organization.id, "HK", PERIOD, pay_date=PERIOD[1])
    cards = [t for t in out["tasks"] if t["key"] == "hk.employee.statutory_profile"]
    assert cards and cards[0]["actions"] and cards[0]["actions"][0]["path"] == "/payroll/compliances?tab=hk"


# ── Japan: facts become a DRAFT profile; the second approver is not bypassed ───────────────────────────────────────

def test_jp_bulk_facts_create_a_draft_only_and_the_employee_stays_blocked(db, organization):
    from app.modules.payroll.models import PayrollJpWorkerTaxProfile as P

    e = _emp(db, organization, "JP", "JP1", {})
    out = _bulk(db, organization, {"id": e.id, "name": e.name, "complianceFields": {
        "jp_residency_status": "RESIDENT", "jp_declaration_class": "PRIMARY", "jp_dependants_count": "0"}})
    assert out["updated"] == 1, out
    rows = db.query(P).filter(P.employee_id == e.id).all()
    assert rows and all(r.status == "DRAFT" for r in rows)                          # never ACTIVE from a bulk save
    assert "jp.employee.worker_tax_profile" in _keys(db, organization, "JP", e)    # four-eyes: still blocked until approved


# ── follow-ups: card routing (ZA) and card fields (AE) ─────────────────────────────────────────────────────────────

def test_za_profile_cards_open_the_compliance_centre_bulk_importer(db, organization):
    from app.modules.payroll import readiness

    for fix_key in ("za.employee.statutory_profile", "za.employee.profile_scope", "za.employee.uif_status", "za.employee.medical_dependants"):
        req = [r for r in readiness.requirements_for("ZA", "employee") if r.key == fix_key][0]
        assert req.fix.path == "/payroll/compliances?tab=za", fix_key
    _emp(db, organization, "ZA", "ZA8", {"national_id": ZA_ID})
    out = readiness.payroll_readiness(db, organization.id, "ZA", PERIOD, pay_date=PERIOD[1])
    card = [t for t in out["tasks"] if t["key"] == "za.employee.statutory_profile"][0]
    assert card["actions"] and card["actions"][0]["kind"] == "link" and card["actions"][0]["path"] == "/payroll/compliances?tab=za"


def test_ae_cards_name_every_fact_the_validator_couples_so_one_save_succeeds(db, organization):
    from app.modules.payroll import readiness

    _emp(db, organization, "AE", "AE5", {})
    out = readiness.payroll_readiness(db, organization.id, "AE", PERIOD, pay_date=PERIOD[1])
    for key in ("ae.employee.nationality_category", "ae.employee.compliance_fields"):
        card = [t for t in out["tasks"] if t["key"] == key][0]
        assert card["fields"][0] == "nationality_category"
        assert {"eos_regime", "pension_scheme", "pension_contribution_salary", "gcc_country",
                "savings_enrollment_date", "savings_enrollment_basic_wage"} <= set(card["fields"]), card["fields"]
        assert {"bulk_edit", "fill_sheet"} <= {a["kind"] for a in card["actions"]}


def test_ae_the_columns_the_card_offers_save_in_one_bulk_update_for_each_category(db, organization):
    expat = _emp(db, organization, "AE", "AE6", {})
    national = _emp(db, organization, "AE", "AE7", {})
    stuck = _emp(db, organization, "AE", "AE8", {})
    out = _bulk(
        db, organization,
        {"id": expat.id, "name": expat.name, "complianceFields": {"nationality_category": "EXPATRIATE", "eos_regime": "TRADITIONAL"}},
        {"id": national.id, "name": national.name, "complianceFields": {
            "nationality_category": "UAE_NATIONAL", "pension_scheme": "GPSSA_LAW_57_2023", "pension_contribution_salary": "12000"}})
    assert out["updated"] == 2 and not out["failed"], out["failed"]
    for e in (expat, national):
        assert "ae.employee.nationality_category" not in _keys(db, organization, "AE", e)
    assert "ae.employee.nationality_category" in _keys(db, organization, "AE", stuck)      # untouched employee: still blocked, by name
    # the validator still decides what applies: a nationality with the wrong coupled fact is refused, not defaulted
    bad = _bulk(db, organization, {"id": stuck.id, "name": stuck.name, "complianceFields": {"nationality_category": "UAE_NATIONAL"}})
    assert bad["updated"] == 0 and "pension_scheme" in bad["failed"][0]["reason"]


# ── Hong Kong: date of birth (MPF age coverage) ────────────────────────────────────────────────────────────────────

def test_hk_date_of_birth_has_its_own_card_with_bulk_actions(db, organization):
    from app.modules.payroll import readiness

    _emp(db, organization, "HK", "HK4", {})
    out = readiness.payroll_readiness(db, organization.id, "HK", PERIOD, pay_date=PERIOD[1])
    card = [t for t in out["tasks"] if t["key"] == "hk.employee.date_of_birth"][0]
    assert card["fields"] == ["date_of_birth"] and {a["kind"] for a in card["actions"]} == {"bulk_edit", "fill_sheet"}
    assert "MPF coverage" in card["reason"]


def test_hk_date_of_birth_saved_in_bulk_clears_the_card_and_untouched_employees_stay_blocked(db, organization):
    a = _emp(db, organization, "HK", "HK5", {})
    b = _emp(db, organization, "HK", "HK6", {})
    assert "hk.employee.date_of_birth" in _keys(db, organization, "HK", a)
    out = _bulk(db, organization, {"id": a.id, "name": a.name, "dateOfBirth": "1988-03-09"})      # the row bulkRowFor("HK", ...) builds
    assert out["updated"] == 1 and not out["failed"], out["failed"]
    db.refresh(a)
    assert a.date_of_birth == date(1988, 3, 9)
    assert "hk.employee.date_of_birth" not in _keys(db, organization, "HK", a)
    assert "hk.employee.date_of_birth" in _keys(db, organization, "HK", b)                         # still blocked, by name
    bad = _bulk(db, organization, {"id": b.id, "name": b.name, "dateOfBirth": "09/03/1988"})
    assert bad["updated"] == 0 and "not a valid date" in bad["failed"][0]["reason"]
    db.refresh(b)
    assert b.date_of_birth is None


def test_hk_readiness_row_agrees_with_the_engines_mpf_coverage_block(db, organization):
    """Parity: the engine's own MPF coverage function refuses without a date of birth exactly where readiness names it, and stops refusing
    once the date is recorded. (Structural test inputs only: no statutory value is asserted.)"""
    from app.modules.payroll.engine.jurisdictions.hong_kong import mpf
    from app.modules.payroll.engine.jurisdictions.hong_kong.common import HongKongCalculationBlockedError

    params = {"values": {"mpf_regular_employee_min_age": 18, "mpf_regular_employee_max_age": 64, "mpf_regular_employee_days": 60,
                         "mpf_contribution_day": 10, "mpf_inbound_exempt_months": 13}}
    facts = {"employmentRelationship": "EMPLOYEE", "mpfExemptionCode": "NONE", "dateOfJoining": "2020-01-01"}
    with pytest.raises(HongKongCalculationBlockedError) as exc:
        mpf.resolve_coverage(dict(facts), date(2026, 11, 1), date(2026, 11, 30), params)
    assert getattr(exc.value, "key", None) == "date_of_birth" or "date_of_birth" in str(exc.value)
    assert mpf.resolve_coverage({**facts, "dateOfBirth": "1988-03-09"}, date(2026, 11, 1), date(2026, 11, 30), params)["status"] == "COVERED"
    e = _emp(db, organization, "HK", "HK7", {})
    assert "hk.employee.date_of_birth" in _keys(db, organization, "HK", e)
    e.date_of_birth = date(1988, 3, 9)
    db.commit()
    assert "hk.employee.date_of_birth" not in _keys(db, organization, "HK", e)
