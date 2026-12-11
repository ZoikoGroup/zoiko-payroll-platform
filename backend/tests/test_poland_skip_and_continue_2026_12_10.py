"""Poland skip-and-continue (owner decisions 2026-12-10, "run like Sweden / Ireland / the Netherlands").

- Missing per-employee records use the standard values and are recorded (covered in test_poland_engine.py).
- Under-26 PIT-0 relief applies from the date of birth; a recorded waiver switches it off.
- January 2027 calculates and approves with the 2026 pack until a 2027 pack is Active.
- One identified person records and approves; the PESEL reveal keeps its second person.
- Only a negative net pay stops approval; minimum wage and the other exceptions stay on the payslip record.
- Polish pay is the monthly salary: no India basic / HRA / special split.
Synthetic data only."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests._pl_engine_helpers import ctx, declaration

from app.modules.payroll import poland_service as pl
from app.modules.payroll import service
from app.modules.payroll.engine import tax_resolver
from app.modules.payroll.engine.countries.poland import calculate
from app.modules.payroll.models import JurisdictionPack


def _pl(context):
    return calculate(context)["pl_result"]


def _codes(result):
    return {f["code"] for f in result["fallbacks"]}


# ── under-26 PIT-0 relief ──────────────────────────────────────────────────
def test_under_26_relief_applies_from_the_date_of_birth():
    young = _pl(ctx(pl_date_of_birth=date(2003, 6, 1)))
    older = _pl(ctx(pl_date_of_birth=date(1990, 6, 1)))
    assert "PL_PIT0_UNDER26_AUTOMATIC" in _codes(young)
    assert "PL_PIT0_UNDER26_AUTOMATIC" not in _codes(older)
    assert Decimal(young["pl_pit_advance"]) < Decimal(older["pl_pit_advance"])


def test_a_recorded_waiver_switches_the_automatic_relief_off():
    waived = _pl(ctx(pl_date_of_birth=date(2003, 6, 1),
                     declarations=(declaration("PIT2", {"allocation": "FULL"}, ident=1),
                                   declaration("PIT0_WAIVER", {}, ident=2))))
    assert "PL_PIT0_UNDER26_AUTOMATIC" not in _codes(waived)


def test_no_date_of_birth_means_no_automatic_relief():
    assert "PL_PIT0_UNDER26_AUTOMATIC" not in _codes(_pl(ctx()))


# ── January 2027 ───────────────────────────────────────────────────────────
def test_poland_carries_its_2026_pack_into_2027(db):
    assert "PL" in tax_resolver.CARRY_FORWARD_COUNTRIES
    pack = JurisdictionPack(pack_id="PL-PAYROLL-2026", jurisdiction_country="PL", pack_type="tax", version="1.0",
                            status="Active", effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31))
    db.add(pack)
    db.commit()
    assert pl._pack_in_force(db, date(2027, 1, 31)).id == pack.id


# ── one-person approval ────────────────────────────────────────────────────
@pytest.fixture
def world(db, monkeypatch):
    import json

    from app.config import settings
    from app.modules.payroll.models import PayrollEmployee
    from tests._mx_employer_helpers import make_org

    monkeypatch.setattr(settings, "PL_IDENTIFIER_KEYRING", json.dumps({"1": "k" * 32}))
    monkeypatch.setattr(settings, "PL_IDENTIFIER_FINGERPRINT_KEY", "f" * 32)
    t = make_org(db, name="Spolka Testowa", code="PLSKIP", admins=2, country="PL")
    employee = PayrollEmployee(organization_id=t.org.id, employee_code="PL9", name="Test Worker", country_code="PL")
    db.add(employee)
    db.commit()
    return SimpleNamespace(db=db, org=t.org.id, a=t.users[0].id, b=t.users[1].id, employee=employee)


def test_one_person_records_and_approves_every_record(world):
    w = world
    reg = pl.record_pl_employer_registration(w.db, w.org, {
        "effective_from": "2026-01-01", "legal_name": "X", "nip": "5261040828", "zus_deadline_class": "DAY_15"},
        w.a, "setup")
    assert reg.status == "ACTIVE"
    assert pl.verify_pl_employer_registration(w.db, w.org, reg.id, w.a, "verified", "checked").id == reg.id
    profile = pl.record_pl_worker_profile(w.db, w.org, w.employee.id, {
        "effective_from": "2026-01-01", "contract_type": "umowa_o_prace", "insurance_title_code": "011000",
        "cov_pension": True, "cov_disability": True, "cov_sickness": True, "cov_accident": True, "cov_health": True,
        "other_titles_declared": False, "a1_certificate": False, "is_student": False, "is_pensioner": False,
        "pay_frequency": "monthly", "fte_numerator": 1, "fte_denominator": 1}, w.a, "hire")
    assert pl.approve_pl_worker_profile(w.db, w.org, profile.id, w.a).status == "ACTIVE"
    statement = pl.record_pl_declaration(w.db, w.org, w.employee.id, {
        "declaration_type": "PIT2", "value": {"allocation": "FULL"}, "received_at": "2025-12-20T10:00:00",
        "effective_from": "2026-01-01", "source_channel": "PAPER", "evidence_ref": "scan"}, w.a)
    assert pl.approve_pl_declaration(w.db, w.org, statement.id, w.a).status == "APPROVED"


def test_an_approval_still_needs_an_identified_person(world):
    w = world
    statement = pl.record_pl_declaration(w.db, w.org, w.employee.id, {
        "declaration_type": "PIT2", "value": {"allocation": "FULL"}, "received_at": "2025-12-20T10:00:00",
        "effective_from": "2026-01-01", "source_channel": "PAPER", "evidence_ref": "scan"}, w.a)
    with pytest.raises(Exception):
        pl.approve_pl_declaration(w.db, w.org, statement.id, None)


# ── approval preflight ─────────────────────────────────────────────────────
def _run(db, exceptions):
    item = SimpleNamespace(employee_id=1, pl_calculation_snapshot={"exceptions": exceptions})
    return SimpleNamespace(pay_date=date(2026, 3, 31)), [item]


@pytest.mark.parametrize("code, blocks", [("NEGATIVE_NET", True), ("MIN_WAGE_BREACH", False),
                                          ("PAY_DATE_LATE", False), ("PPK_ANOMALY", False)])
def test_only_a_negative_net_pay_stops_approval(db, monkeypatch, code, blocks):
    run, items = _run(db, [{"code": code, "detail": "x"}])
    monkeypatch.setattr(pl, "_pack_in_force", lambda _db, _on: object())
    monkeypatch.setattr(pl, "_run_items", lambda _db, _run: items)
    assert bool(pl.pl_run_preflight(db, run)) is blocks


# ── monthly salary split ───────────────────────────────────────────────────
def test_polish_pay_is_the_monthly_salary_not_an_india_split(db):
    employee = SimpleNamespace(basic=None, hra=None)
    basic, hra, special, _items, allowances = service._split_period_salary(
        db, None, employee, "PL", Decimal("8000"), Decimal("1"), [])
    assert (basic, hra, special, allowances) == (Decimal("8000"), Decimal("0"), Decimal("0"), Decimal("0"))


def test_stored_india_style_values_do_not_split_polish_pay(db):
    employee = SimpleNamespace(basic=Decimal("48000"), hra=Decimal("19200"))
    basic, hra, special, _items, _allowances = service._split_period_salary(
        db, None, employee, "PL", Decimal("8000"), Decimal("1"), [])
    assert (basic, hra, special) == (Decimal("8000"), Decimal("0"), Decimal("0"))


@pytest.mark.parametrize("country", ["IN", "JP"])
def test_other_countries_keep_their_split(db, country):
    employee = SimpleNamespace(basic=Decimal("48000"), hra=Decimal("19200"))
    basic, hra, _special, _items, _allowances = service._split_period_salary(
        db, None, employee, country, Decimal("8000"), Decimal("12"), [])
    assert (basic, hra) == (Decimal("4000"), Decimal("1600"))


# ── import / employee form: PPK is the one optional column ─────────────────
def test_poland_declares_only_the_ppk_choice():
    from app.modules.payroll.declared_profiles import declared_fields

    assert [d.key for d in declared_fields("PL")] == ["pl_ppk_state", "pl_ppk_enrolment_date"]


def _import_employee(w, facts):
    w.employee.date_of_joining = date(2026, 1, 1)
    w.employee.compliance_fields = facts
    w.db.commit()
    return w.employee


def test_imported_ppk_enrolment_is_live_and_used(world):
    from app.modules.payroll.declared_profiles import apply_declared_profiles

    w = world
    emp = _import_employee(w, {"pl_ppk_state": "enrolled", "pl_ppk_enrolment_date": "2026-01-01"})
    assert apply_declared_profiles(w.db, emp, actor_id=w.a) == ["PL PPK participation"]
    w.db.commit()
    P = pl._models().PayrollPlPpkParticipation
    [row] = w.db.query(P).filter(P.employee_id == emp.id).all()
    assert (row.state, row.status) == ("ENROLLED", "ACTIVE")
    assert apply_declared_profiles(w.db, emp, actor_id=w.a) == []          # an existing record is left alone


def test_blank_ppk_creates_nothing(world):
    from app.modules.payroll.declared_profiles import apply_declared_profiles

    w = world
    assert apply_declared_profiles(w.db, _import_employee(w, {}), actor_id=w.a) == []


def test_enrolled_without_a_date_is_refused_with_the_reason(world):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.declared_profiles import apply_declared_profiles

    w = world
    with pytest.raises(BadRequestException, match="enrolment date"):
        apply_declared_profiles(w.db, _import_employee(w, {"pl_ppk_state": "ENROLLED"}), actor_id=w.a)
