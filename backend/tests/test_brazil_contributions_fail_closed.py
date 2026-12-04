"""Brazil: a missing INSS / FGTS / CPP / RAT value can never yield a silent zero (Group B, Part 1).

Findings this file pins (production-shaped pack: Active, income-tax/contribution BANDS as tax slabs, ZERO ContributionRate rows):
- The Brazil engine reads statutory values from the sourced code catalog brazil_content (BR_CONTENT_ROWS), never from the DB pack, so
  an Active pack with 0 contribution rates does NOT zero the contributions; and
- when no catalog row covers the date (2027 today, content ends 2026-12-31) every path BLOCKS with BR_CONTENT_YEAR_UNAVAILABLE.
Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from decimal import Decimal

import pytest

from tests.test_brazil_employee_profile import _configured, _er_svc, _org, _profile, br_on  # noqa: F401
from tests.test_brazil_inapp_calculation import MONTHLY, _risk


def _world(db):
    org = _org(db)
    emp, est = _configured(db, org)
    emp.ctc = Decimal("60000")                                               # 5,000 a month
    db.commit()
    _risk(db, org, est)
    _profile(db, org, emp.id, br_establishment_id=est["id"], br_esocial_category="101", br_irrf_dependents_count=0)
    return org, emp


def _calc(db, emp, pay_date):
    from app.modules.payroll import jurisdiction_hooks
    from app.modules.payroll.engine.resolver import build_context_from_employee, calculate_payroll

    inputs = jurisdiction_hooks.call("BR", "calc_inputs", db, None, emp, None, as_of=pay_date, monthly=MONTHLY)
    ctx = build_context_from_employee(emp, gross=MONTHLY["basic"], basic=MONTHLY["basic"], country="BR", rate_map={}, slabs=[],
                                      brazil_inputs=inputs, pay_date=pay_date, period_start=pay_date.replace(day=1), period_end=pay_date)
    return calculate_payroll(ctx, "standard")


def test_inss_and_fgts_come_from_the_catalog_even_with_an_empty_pack(db, br_on):  # noqa: F811
    _org_, emp = _world(db)
    br = _calc(db, emp, date(2026, 3, 31)).br_result
    assert Decimal(br["br_inss_employee"]) > 0 and Decimal(br["br_fgts_deposit"]) > 0


def test_a_2027_pay_date_blocks_never_zero(db, br_on):  # noqa: F811
    from app.modules.payroll.engine.countries.brazil import BrazilCalculationBlockedError

    _org_, emp = _world(db)
    with pytest.raises(BrazilCalculationBlockedError) as exc:
        _calc(db, emp, date(2027, 1, 29))
    # The employer inputs (RAT/FAP risk assignment) are per year, so the block can come from there first; either way it is a block.
    assert exc.value.key in {"BR_CONTENT_YEAR_UNAVAILABLE", "BR_RAT_MISSING"}


def test_the_catalog_itself_has_no_2027_content_so_every_contribution_blocks():
    from app.modules.payroll.engine.countries import brazil_content as c

    for fn in (c.inss_brackets, c.inss_ceiling, c.fgts_rates, c.cpp_rates):
        with pytest.raises(c.BrazilContentMissing):
            fn(date(2027, 1, 1))


@pytest.mark.parametrize("rule", ["BR_INSS_BAND", "BR_FGTS_RATE", "BR_CPP_RATE"])
def test_removing_a_calculation_rule_from_the_catalog_blocks_the_engine(db, br_on, monkeypatch, rule):  # noqa: F811
    """Whatever contribution rule the engine calculates from is lost, it blocks; none can fall back to zero."""
    from app.modules.payroll.engine.countries import brazil_content as c
    from app.modules.payroll.engine.countries.brazil import BrazilCalculationBlockedError

    _org_, emp = _world(db)
    monkeypatch.setattr(c, "BR_CONTENT_ROWS", tuple(r for r in c.BR_CONTENT_ROWS if r.rule_type != rule))
    with pytest.raises(BrazilCalculationBlockedError) as exc:
        _calc(db, emp, date(2026, 3, 31))
    assert exc.value.key == "BR_CONTENT_YEAR_UNAVAILABLE"


@pytest.mark.parametrize("fact", ["rat_pct", "fap_factor", "third_party_pct"])
def test_a_missing_employer_charge_fact_blocks_never_zero(db, br_on, fact):  # noqa: F811
    """RAT, FAP and third-party (terceiros) percentages are employer facts the engine REQUIRES (no defaults). The RAT/FAP catalog rows
    only validate them when they are entered (brazil_employer_service), so the calculation reads the entered fact, never a rule."""
    from app.modules.payroll import jurisdiction_hooks
    from app.modules.payroll.engine.countries.brazil import BrazilCalculationBlockedError
    from app.modules.payroll.engine.resolver import build_context_from_employee, calculate_payroll

    _org_, emp = _world(db)
    pay = date(2026, 3, 31)
    inputs = jurisdiction_hooks.call("BR", "calc_inputs", db, None, emp, None, as_of=pay, monthly=MONTHLY)
    inputs["brazil_inputs"].pop(fact)
    ctx = build_context_from_employee(emp, gross=MONTHLY["basic"], basic=MONTHLY["basic"], country="BR", rate_map={}, slabs=[],
                                      brazil_inputs=inputs, pay_date=pay, period_start=pay.replace(day=1), period_end=pay)
    with pytest.raises(BrazilCalculationBlockedError) as exc:
        calculate_payroll(ctx, "standard")
    assert exc.value.key == "BR_MISSING_INPUT" and fact in str(exc.value)


def _prod_shaped_pack(db):
    """Production shape reported 2026-12-04: BR-PAYROLL-2026 Active, bracket rows only (no ContributionRate rows)."""
    from app.modules.payroll.models import JurisdictionPack, TaxSlab

    pack = JurisdictionPack(pack_id="BR-PAYROLL-2026", jurisdiction_country="BR", pack_type="tax", version="1", status="Active",
                            effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31), tax_year="2026", currency="BRL")
    db.add(pack)
    db.flush()
    db.add(TaxSlab(jurisdiction_pack_id=pack.id, organization_id=None, jurisdiction_country="BR", rule_type="BR_IRRF_TABLE",
                   min_amount=Decimal("0"), max_amount=Decimal("2428.80"), rate_pct=Decimal("0"), rate_label="BAND_1", tax_formula=""))
    db.commit()


def _preview_row(db, org, emp, pay):
    from app.modules.payroll import service

    out = service.preview_payroll_run(db, org.id, [emp.id], "BR", pay.replace(day=1), pay, pay_date=pay)
    return out["employees"][0]


def test_preview_with_the_production_shaped_pack_is_blocked_or_shows_contributions_never_zero(db, br_on):  # noqa: F811
    """The default CTC split (basic / HRA / special) has no eSocial rubric mapping yet, so Brazil BLOCKS it (BR_UNMAPPED_EARNING); a
    row that is not blocked must show real contributions. A non-blocked zero row is the failure this pins."""
    org, emp = _world(db)
    _prod_shaped_pack(db)
    row = _preview_row(db, org, emp, date(2026, 3, 31))
    if row.get("blocked"):
        assert row["blockedReasonCode"] and row["blockedReasonMessage"]
    else:
        assert float(row["monthlyPf"]) > 0


def test_preview_for_2027_is_a_blocked_row_never_a_zero_row(db, br_on):  # noqa: F811
    org, emp = _world(db)
    _prod_shaped_pack(db)
    try:
        row = _preview_row(db, org, emp, date(2027, 1, 29))
    except Exception as exc:                       # a country-level refusal (no pack covers 2027) is also a block
        assert "pack" in str(exc).lower() or "BR_" in str(exc)
        return
    assert row["blocked"] is True and row["blockedReasonCode"]


def test_real_run_for_2027_makes_a_failed_row_never_a_zero_payslip(db, br_on):  # noqa: F811
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun, PayslipItem

    org, emp = _world(db)
    _prod_shaped_pack(db)
    raw = db.connection().connection.dbapi_connection
    if hasattr(raw, "create_function"):
        raw.create_function("pg_advisory_xact_lock", 1, lambda key: 1)
    run = PayrollRun(organization_id=org.id, period_label="Jan 2027", period_start=date(2027, 1, 1), period_end=date(2027, 1, 31),
                     pay_date=date(2027, 1, 29), status="Draft")
    db.add(run)
    db.commit()
    try:
        service.generate_payslips_for_run(db, run, org.id, employee_ids=[emp.id])
    except Exception as exc:
        assert "pack" in str(exc).lower() or "BR_" in str(exc)
        return
    items = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id).all()
    assert items and all(str(i.status).upper().endswith("FAILED") for i in items)
    assert all(not (i.pf or 0) and not (i.br_fgts_deposit if hasattr(i, "br_fgts_deposit") else 0) for i in items)


def test_zero_contribution_report_lists_zero_rows_skips_failed_and_writes_nothing(db, organization):
    from sqlalchemy import text

    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem
    from scripts import report_br_zero_contributions as rpt

    run = PayrollRun(organization_id=organization.id, period_label="Mar 2026", period_start=date(2026, 3, 1), period_end=date(2026, 3, 31),
                     pay_date=date(2026, 3, 31), status="Paid")
    emps = [PayrollEmployee(organization_id=organization.id, employee_code=f"B{i}", name=f"Inactive BR {i}", country_code="BR",
                            status="Inactive", ctc=Decimal("60000"), compliance_fields={}) for i in range(4)]
    db.add_all([run, *emps])
    db.commit()

    def slip(num, emp, status, gross, inss, fgts):
        db.add(PayslipItem(payslip_number=num, payroll_run_id=run.id, employee_id=emp.id, organization_id=organization.id,
                           employee_name=emp.name, country_code="BR", status=status, gross_pay=gross, br_inss_employee=inss,
                           br_fgts_deposit=fgts))

    slip("P1", emps[0], "Generated", Decimal("5000"), Decimal("0"), Decimal("400"))       # zero INSS
    slip("P2", emps[1], "Generated", Decimal("5000"), Decimal("501.51"), Decimal("0"))    # zero FGTS
    slip("P3", emps[2], "Generated", Decimal("5000"), Decimal("501.51"), Decimal("400"))  # fine
    slip("P4", emps[3], "Failed", Decimal("0"), Decimal("0"), Decimal("0"))               # blocked row: skipped, counted
    db.commit()
    before = db.execute(text("SELECT count(*) FROM payslip_items")).scalar()
    report = rpt.run(db.get_bind())
    assert db.execute(text("SELECT count(*) FROM payslip_items")).scalar() == before
    assert report["payslips"] == 4 and report["blockedSkipped"] == 1 and report["zeroInss"] == 1 and report["zeroFgts"] == 1
    assert {r["zero"][0] for r in report["rows"]} == {"INSS", "FGTS"} and all(r["employeeStatus"] == "Inactive" for r in report["rows"])
