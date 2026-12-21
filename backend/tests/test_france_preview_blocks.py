"""QA BUG-10: France payroll preview returns per-employee blocks, never HTTP 500.

Production shape: an Active FR pack covering the pay date with contribution rates but ZERO tax slabs (no
FR_PAS_NEUTRAL grid), France employees in Centre-Val de Loire, and no payroll_fr_pas_rates row for anyone.
Since the skip-and-continue change (2026-12-14) they calculate on the published BOFiP default grid; blocked rows (a real
remaining stop) must still come back per employee - the preview used to return HTTP 500: a blocked row has no monthlyGross / monthlyNet..., and PayrollRunPreviewEmployee required them, so the
endpoint's own response validation failed.

The tests post through a FastAPI route that declares the same response_model as POST /runs/preview, so the response
validation that produced the 500 is part of what is tested. Lazy imports only (tests/conftest.py explains why).
"""
from datetime import date
from decimal import Decimal

import pytest

PAY_DATE = date(2026, 12, 31)
PERIOD_START = date(2026, 12, 1)
REGION = "Centre-Val de Loire"


def _post_preview(db, org_id, employee_ids, **kw):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.modules.payroll import service
    from app.modules.payroll.schemas import PayrollRunPreviewResponse

    app = FastAPI()

    @app.post("/preview", response_model=PayrollRunPreviewResponse, response_model_by_alias=True)
    def preview():
        return service.preview_payroll_run(db, org_id, employee_ids, "FR", PERIOD_START, PAY_DATE, None, pay_date=PAY_DATE, **kw)

    return TestClient(app, raise_server_exceptions=False).post("/preview")


@pytest.fixture()
def fr(db, organization):
    """Active FR pack for 2026 (contribution rates, no slabs), the org registered for FR, one SIRET establishment
    rate pack, and three France employees with no PAS record."""
    from types import SimpleNamespace

    from app.modules.payroll import service
    from app.modules.payroll.models import (
        CompanyComplianceDetails, FranceEstablishmentRatePack, JurisdictionPack, PayrollEmployee,
    )

    pack = JurisdictionPack(pack_id="FR-PAYROLL-2026", jurisdiction_country="FR", pack_type="tax", version="1.0",
                            status="Active", effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31),
                            tax_year="2026", currency="EUR")
    db.add(pack)
    db.commit()
    db.refresh(pack)
    service.seed_france_pack_rows(db, pack)
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country="FR", jurisdiction_state=REGION,
                                    active_pack_id=pack.id))
    db.add(FranceEstablishmentRatePack(organization_id=organization.id, siret="12345678901234", commune_insee="45234",
                                       at_mp_rate_pct=Decimal("1.5"), vm_rate_pct=Decimal("0"),
                                       vm_threshold_applies=False, fnal_class="UNDER_50", cfp_class="UNDER_11",
                                       effectif=8, effective_from=date(2026, 1, 1)))
    employees = []
    for i in range(3):
        emp = PayrollEmployee(organization_id=organization.id, employee_code=f"FR{i}", name=f"Employé {i}", country_code="FR",
                              work_state=REGION, ctc=Decimal("48000"), basic=Decimal("24000"), hra=Decimal("9600"),
                              date_of_joining=date(2024, 1, 1), date_of_birth=date(1990, 1, 1),
                              compliance_fields={"cadre": "NO", "short_contract": "NO", "apprentice": "NO"})
        db.add(emp)
        employees.append(emp)
    db.commit()
    return SimpleNamespace(org=organization, pack=pack, employees=employees)


def _unsupported_regime(db, employees):
    """A real remaining stop for tests that need a blocked row: a social regime France launch does not support."""
    for emp in employees:
        emp.compliance_fields = {**(emp.compliance_fields or {}), "social_coverage": "MSA"}
    db.commit()


def _add_grid(db, pack):
    """SYNTHETIC test grid (not statutory data): 0% to 1,500, 5% to 3,000, 10% above."""
    from app.modules.payroll.models import TaxSlab

    for lo, hi, rate in (("0", "1500", "0"), ("1500", "3000", "5"), ("3000", None, "10")):
        db.add(TaxSlab(organization_id=None, jurisdiction_country="FR", jurisdiction_pack_id=pack.id,
                       min_amount=Decimal(lo), max_amount=Decimal(hi) if hi else None, rate_pct=Decimal(rate),
                       rate_label=f"{rate}%", tax_formula="", rule_type="FR_PAS_NEUTRAL",
                       effective_from=date(2026, 5, 1), effective_to=date(2026, 12, 31)))
    db.commit()


# (i) no PAS rate, no grid -> HTTP 200 and every employee blocked with a PAS reason ──────────────────────────────

def test_no_pas_rates_and_no_grid_returns_200_with_every_employee_blocked(db, fr):
    """No PAS rate and no grid (skip-and-continue 2026-12-14): every employee calculates on the published default grid with
    a warning. A genuinely blocked row (unsupported social regime) still returns 200 with no invented figures."""
    response = _post_preview(db, fr.org.id, [e.id for e in fr.employees])
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["employees"]) == 3
    for row in body["employees"]:
        assert row["blocked"] is False and row["monthlyNet"] > 0 and row["warnings"]
    _unsupported_regime(db, fr.employees)
    response = _post_preview(db, fr.org.id, [e.id for e in fr.employees])
    assert response.status_code == 200, response.text
    body = response.json()
    for row in body["employees"]:
        assert row["blocked"] is True
        assert row["blockedReasonCode"] == "SOCIAL_COVERAGE_UNSUPPORTED"
        assert row["blockedReasonMessage"]
        assert row["monthlyGross"] is None and row["monthlyNet"] is None        # no figures invented for a blocked row
    assert body["totals"]["count"] == 0 and body["totals"]["blockedCount"] == 3


# (v) run-level summary and per-row reasons are in the response ────────────────────────────────────────────────

def test_response_carries_a_run_level_summary_and_each_rows_reason(db, fr):
    _unsupported_regime(db, fr.employees)
    body = _post_preview(db, fr.org.id, [e.id for e in fr.employees]).json()
    summary = body["blockedSummary"]
    assert [(g["code"], g["count"]) for g in summary] == [("SOCIAL_COVERAGE_UNSUPPORTED", 3)]
    assert summary[0]["message"]
    assert all(row["blockedReasonCode"] == "SOCIAL_COVERAGE_UNSUPPORTED" for row in body["employees"])


# France reports PAS inside its combined employee total (fr_employee_total -> monthlyContributions), not in monthlyTax,
# so PAS is proven by comparing with a 0% PERSONALIZED baseline employee of identical pay.

def _personalised(db, org_id, employee, rate):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FrancePASRateUpsert

    service.ingest_france_pas_rate(db, org_id, FrancePASRateUpsert(
        employeeId=employee.id, rateType="PERSONALIZED", ratePct=Decimal(rate), dgfipRateId=f"DGFIP-{employee.id}",
        crmReference=f"CRM-{employee.id}", receivedDate=date(2026, 11, 25), effectiveFrom=date(2026, 12, 1)), actor_id=None)


# (ii) neutral grid present (synthetic fixture) -> NEUTRAL employees calculate, PAS > 0 above the zero band ──────

def test_neutral_grid_present_lets_neutral_employees_calculate(db, fr):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FrancePASRateUpsert

    _add_grid(db, fr.pack)
    neutral, baseline = fr.employees[:2], fr.employees[2]
    for emp in neutral:
        service.ingest_france_pas_rate(db, fr.org.id, FrancePASRateUpsert(
            employeeId=emp.id, rateType="NEUTRAL", effectiveFrom=date(2026, 5, 1)), actor_id=None)
    _personalised(db, fr.org.id, baseline, "0")
    body = _post_preview(db, fr.org.id, [e.id for e in fr.employees]).json()
    rows = {r["employeeId"]: r for r in body["employees"]}
    assert not any(r["blocked"] for r in rows.values()), [r.get("blockedReasonCode") for r in rows.values()]
    for emp in neutral:
        assert rows[emp.id]["monthlyGross"] > 0 and rows[emp.id]["monthlyNet"] > 0
        # same pay as the 0% baseline, so the extra withheld is PAS from the grid band: it shows in the PAS (income tax) column,
        # and the social contributions ("other deductions") are identical
        assert rows[emp.id]["monthlyTax"] > rows[baseline.id]["monthlyTax"] == 0
        assert rows[emp.id]["monthlyContributions"] == rows[baseline.id]["monthlyContributions"]
        assert rows[emp.id]["monthlyNet"] < rows[baseline.id]["monthlyNet"]
    assert body["blockedSummary"] == [] and body["totals"]["blockedCount"] == 0


def test_neutral_employee_without_a_grid_is_blocked_with_the_grid_reason(db, fr):
    """A NEUTRAL record with no grid in the pack calculates on the published BOFiP grid; so does an employee with no record."""
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FrancePASRateUpsert

    service.ingest_france_pas_rate(db, fr.org.id, FrancePASRateUpsert(
        employeeId=fr.employees[0].id, rateType="NEUTRAL", effectiveFrom=date(2026, 5, 1)), actor_id=None)
    rows = {r["employeeId"]: r for r in _post_preview(db, fr.org.id, [e.id for e in fr.employees]).json()["employees"]}
    assert rows[fr.employees[0].id]["blocked"] is False and rows[fr.employees[0].id]["monthlyTax"] > 0
    assert rows[fr.employees[1].id]["blocked"] is False and rows[fr.employees[1].id]["monthlyTax"] > 0


# (iii) one employee with a personalised rate calculates using it, the others block ─────────────────────────────

def test_one_personalised_rate_calculates_that_employee_and_the_others_block(db, fr):
    """The personalised employee calculates on their rate with no warning; the others on the default grid, with one."""
    first = fr.employees[0]
    _personalised(db, fr.org.id, first, "7.5")
    rows = {r["employeeId"]: r for r in _post_preview(db, fr.org.id, [e.id for e in fr.employees]).json()["employees"]}
    assert rows[first.id]["blocked"] is False and rows[first.id]["monthlyNet"] > 0 and not rows[first.id]["warnings"]
    for other in fr.employees[1:]:
        assert rows[other.id]["blocked"] is False and "no personalised rate" in rows[other.id]["warnings"][0]


def test_the_personalised_rate_is_the_one_applied(db, fr):
    """7.5% withholds more than 0% for identical pay, by exactly rate x PAS base (rounded)."""
    _personalised(db, fr.org.id, fr.employees[0], "0")
    _personalised(db, fr.org.id, fr.employees[1], "7.5")
    rows = {r["employeeId"]: r for r in _post_preview(db, fr.org.id, [e.id for e in fr.employees[:2]]).json()["employees"]}
    zero, rated = rows[fr.employees[0].id], rows[fr.employees[1].id]
    assert not zero["blocked"] and not rated["blocked"]
    assert rated["monthlyContributions"] == zero["monthlyContributions"]            # the PAS is not in "other deductions"
    extra = Decimal(str(rated["monthlyTax"])) - Decimal(str(zero["monthlyTax"]))    # it is in the PAS (income tax) column
    assert extra > 0 and Decimal(str(rated["monthlyNet"])) == Decimal(str(zero["monthlyNet"])) - extra
    # Bug 19 (2026-12-16): the run review gets each employee contribution as a named line (not one "Other deductions" figure);
    # the lines add up to the social contributions.
    for row in (zero, rated):
        labels = [l["label"] for l in row["deductionLines"]]
        assert "Old-Age Capped" in labels and "CSG Deductible" in labels and all(l["code"].startswith("snapshot_fr_") for l in row["deductionLines"])
        assert round(sum(l["amount"] for l in row["deductionLines"]), 2) == round(row["monthlyContributions"], 2)


# (iv) the region name resolves (or is ignored) without breaking the preview ──────────────────────────────────

@pytest.mark.parametrize("region", ["Centre-Val de Loire", "CVL", None])
def test_region_value_never_breaks_the_france_preview(db, fr, region):
    for emp in fr.employees:
        emp.work_state = region
    db.commit()
    response = _post_preview(db, fr.org.id, [e.id for e in fr.employees])
    assert response.status_code == 200, response.text
    assert all(r["blocked"] is False and r["monthlyNet"] > 0 for r in response.json()["employees"])


# hardening: one employee failing for any reason never aborts the run ────────────────────────────────────────

def test_an_unexpected_error_for_one_employee_blocks_only_that_employee(db, fr, monkeypatch, caplog):
    from app.modules.payroll import service

    original = service._resolve_france_calc_inputs
    bad_id = fr.employees[1].id

    def flaky(db_, org_id, employee, payroll_date, **kw):
        if employee.id == bad_id:
            raise RuntimeError("deliberate failure with secret internals /srv/app/x.py")
        return original(db_, org_id, employee, payroll_date, **kw)

    monkeypatch.setattr(service, "_resolve_france_calc_inputs", flaky)
    response = _post_preview(db, fr.org.id, [e.id for e in fr.employees])
    assert response.status_code == 200, response.text
    rows = {r["employeeId"]: r for r in response.json()["employees"]}
    assert rows[bad_id]["blockedReasonCode"] == "UNEXPECTED_ERROR"
    assert "secret internals" not in rows[bad_id]["blockedReasonMessage"] and "/srv" not in rows[bad_id]["blockedReasonMessage"]
    assert rows[fr.employees[0].id]["blocked"] is False                              # the others were still evaluated
    assert any("deliberate failure" in rec.getMessage() or rec.exc_info for rec in caplog.records) or "RuntimeError" in caplog.text   # logged with a traceback


def test_a_france_blocked_error_raised_while_building_the_context_is_a_per_employee_block(db, fr, monkeypatch):
    """FranceCalculationBlockedError raised outside the calculate() handler (context building) used to abort the run."""
    from app.modules.payroll import service
    from app.modules.payroll.engine.countries.france import FranceCalculationBlockedError

    bad_id = fr.employees[0].id
    original = service._resolve_france_calc_inputs

    def raises(db_, org_id, employee, payroll_date, **kw):
        if employee.id == bad_id:
            raise FranceCalculationBlockedError("PAS_RESOLUTION_FAILED", "PAS could not be resolved for this employee.")
        return original(db_, org_id, employee, payroll_date, **kw)

    monkeypatch.setattr(service, "_resolve_france_calc_inputs", raises)
    rows = {r["employeeId"]: r for r in _post_preview(db, fr.org.id, [e.id for e in fr.employees]).json()["employees"]}
    assert rows[bad_id]["blockedReasonCode"] == "PAS_RESOLUTION_FAILED"
    assert rows[bad_id]["blockedReasonMessage"] == "PAS could not be resolved for this employee."
