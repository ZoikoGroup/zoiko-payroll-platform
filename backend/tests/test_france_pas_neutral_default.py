"""France PAS: an employee with NO notified personalised rate is calculated on the statutory neutral grid when (and only when) the ACTIVE pack
itself carries that grid (FR_PAS_NEUTRAL rows), with a visible warning on the row. With no grid in the pack the published BOFiP default grid is used (skip-and-continue 2026-12-14).
Fixtures come from test_france_preview_blocks (synthetic grid: NOT statutory data). Lazy app.* imports."""
from datetime import date
from decimal import Decimal

from tests.test_france_preview_blocks import _add_grid, _personalised, _post_preview, fr  # noqa: F401


def _rows(db, fr_, employees):
    return {r["employeeId"]: r for r in _post_preview(db, fr_.org.id, [e.id for e in employees]).json()["employees"]}


def test_old_behaviour_no_grid_still_blocks_every_employee_with_no_rate(db, fr):
    """No grid in the pack (skip-and-continue 2026-12-14): the published BOFiP default grid is used, nobody is blocked, and
    every employee without a personalised rate carries the neutral-rate warning."""
    rows = _rows(db, fr, fr.employees)                                              # none of them has a PAS record
    for emp in fr.employees:
        r = rows[emp.id]
        assert r["blocked"] is False and r["monthlyNet"] > 0 and r["calculationStatus"] == "CALCULATED_WITH_WARNINGS"
        assert "no personalised rate" in r["warnings"][0] and "BOI-BAREME-000037" in r["warnings"][0]


def test_new_behaviour_grid_in_the_pack_calculates_on_it_and_warns_on_the_row(db, fr):
    _add_grid(db, fr.pack)
    rows = _rows(db, fr, fr.employees)
    for r in rows.values():
        assert r["blocked"] is False and r["monthlyNet"] > 0 and r["calculationStatus"] == "CALCULATED_WITH_WARNINGS"
        assert len(r["warnings"]) == 1
        w = r["warnings"][0]
        assert "no personalised rate" in w and "neutral" in w and "France PAS rates" in w           # why + what to do
        assert "FR_PAS_NEUTRAL" in w                                                                  # which grid band
    # the PAS really is withheld (income-tax column), not zero and not skipped
    assert all(r["monthlyTax"] > 0 for r in rows.values())


def test_the_default_is_exactly_what_an_explicit_neutral_record_gives_so_no_new_number_is_invented(db, fr):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FrancePASRateUpsert

    _add_grid(db, fr.pack)
    explicit, defaulted = fr.employees[0], fr.employees[1]
    service.ingest_france_pas_rate(db, fr.org.id, FrancePASRateUpsert(
        employeeId=explicit.id, rateType="NEUTRAL", effectiveFrom=date(2026, 5, 1)), actor_id=None)
    rows = _rows(db, fr, [explicit, defaulted])
    a, b = rows[explicit.id], rows[defaulted.id]
    assert (a["monthlyTax"], a["monthlyNet"]) == (b["monthlyTax"], b["monthlyNet"])
    assert not a["warnings"] and b["warnings"]                           # only the defaulted employee carries the warning


def test_a_short_contract_employee_gets_the_same_abatement_on_the_default_as_on_an_explicit_neutral_record(db, fr):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FrancePASRateUpsert

    _add_grid(db, fr.pack)
    explicit, defaulted = fr.employees[0], fr.employees[1]
    for emp in (explicit, defaulted):
        emp.compliance_fields = {**(emp.compliance_fields or {}), "short_contract": "YES"}
    db.commit()
    service.ingest_france_pas_rate(db, fr.org.id, FrancePASRateUpsert(
        employeeId=explicit.id, rateType="NEUTRAL", effectiveFrom=date(2026, 5, 1)), actor_id=None)
    rows = _rows(db, fr, [explicit, defaulted])
    assert rows[explicit.id]["monthlyTax"] == rows[defaulted.id]["monthlyTax"]


def test_an_employee_with_a_personalised_rate_is_untouched_and_carries_no_default_warning(db, fr):
    _add_grid(db, fr.pack)
    _personalised(db, fr.org.id, fr.employees[0], "7.5")
    rows = _rows(db, fr, fr.employees)
    p = rows[fr.employees[0].id]
    assert not p["blocked"] and not p["warnings"] and p["calculationStatus"] == "CALCULATED"
    assert rows[fr.employees[1].id]["warnings"]                                  # the others are on the default, visibly


def test_a_grid_that_does_not_cover_the_base_still_blocks_nothing_is_invented(db, fr):
    """A pack grid with no band for the base: the published grid for the pay date fills the gap (never a stop)."""
    from app.modules.payroll.models import TaxSlab

    db.add(TaxSlab(organization_id=None, jurisdiction_country="FR", jurisdiction_pack_id=fr.pack.id, min_amount=Decimal("90000"),
                   max_amount=None, rate_pct=Decimal("10"), rate_label="10%", tax_formula="", rule_type="FR_PAS_NEUTRAL"))
    db.commit()
    rows = _rows(db, fr, fr.employees[1:2])
    r = rows[fr.employees[1].id]
    assert r["blocked"] is False and r["monthlyTax"] >= 0
    assert "BOI-BAREME-000037" in r["warnings"][0]


def test_readiness_agrees_with_the_engine_block_without_a_grid_warning_with_one(db, fr):
    """Readiness warns in both cases (the engine never stops on a missing PAS rate): without a pack grid it names the
    published default grid, with one the pack's neutral grid."""
    from app.modules.payroll import readiness

    period = (date(2026, 12, 1), date(2026, 12, 31))
    emp = fr.employees[1]

    def mine():
        out = readiness.payroll_readiness(db, fr.org.id, "FR", period, pay_date=period[1])
        return [f for f in out["employees"] if f["employeeId"] == emp.id and f["key"].startswith("fr.employee.pas")]

    before = mine()
    assert [f["key"] for f in before] == ["fr.employee.pas_rate"] and before[0]["severity"] == "warning"
    assert "published default (neutral) grid" in before[0]["reason"]
    _add_grid(db, fr.pack)
    after = mine()
    assert [f["key"] for f in after] == ["fr.employee.pas_neutral_default"] and after[0]["severity"] == "warning"
    assert "neutral" in after[0]["reason"] and "personalised rate" in after[0]["reason"]
