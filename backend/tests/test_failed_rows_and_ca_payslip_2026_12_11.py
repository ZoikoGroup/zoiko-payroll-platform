"""Failed payslip rows + Canada payslip identity block (2026-12-11).

- An Australia run showed two employees Failed ($0) while the preview said Ready: running payroll again for the period skipped
  them because a FAILED row counted as "already in the run". A re-run now retries them.
- A run with a FAILED row could be approved and then stuck at Paid: approval now refuses, listing each name and reason.
- A FAILED row keeps the employee's department (the Payslips list showed "-").
- Canada payslip PDF: the SIN is masked (it was printed in full) and Transit is not printed twice.
Synthetic data only. Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from decimal import Decimal

import pytest

START, END, PAY = date(2026, 11, 1), date(2026, 11, 30), date(2026, 11, 30)


@pytest.fixture(autouse=True)
def _sqlite_and_no_attendance_gate(db, organization):
    from app.modules.payroll import service

    raw = db.connection().connection.dbapi_connection
    if hasattr(raw, "create_function"):
        raw.create_function("pg_advisory_xact_lock", 1, lambda key: 1)
    orig = service.enforce_attendance_readiness
    service.enforce_attendance_readiness = lambda *a, **k: None
    yield
    service.enforce_attendance_readiness = orig


def _emp(db, org_id, code, country="IN", **kw):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"Synthetic {code}", country_code=country,
                        ctc=Decimal("600000"), status="Active", compliance_fields={}, department="Engineering", **kw)
    db.add(e)
    db.commit()
    return e


def _run_with_failed_row(db, org_id, emp):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(organization_id=org_id, period_label="Nov 1-30, 2026", period_start=START, period_end=END, pay_date=PAY,
                     status="Draft")
    db.add(run)
    db.flush()
    db.add(PayslipItem(payroll_run_id=run.id, employee_id=emp.id, organization_id=org_id, employee_name=emp.name,
                       country_code=emp.country_code, status="Failed", notes="[SYNTHETIC] setup was missing"))
    db.commit()
    return run


def test_running_payroll_again_retries_a_failed_employee(db, organization):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayslipItem
    from app.modules.payroll.schemas import PayrollRunCreate

    emp = _emp(db, organization.id, "RETRY1")
    run = _run_with_failed_row(db, organization.id, emp)
    service.create_payroll_run(db, None, PayrollRunCreate(periodStart=START, periodEnd=END, payDate=PAY,
                                                          periodLabel="Nov 1-30, 2026", employeeIds=[emp.id]),
                               organization.id)
    rows = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id, PayslipItem.employee_id == emp.id).all()
    assert len(rows) == 1                                                   # the FAILED row was replaced, not duplicated
    assert not str(rows[0].status).upper().endswith("FAILED") and rows[0].gross_pay > 0


def test_approval_is_refused_while_a_payslip_is_failed_and_lists_the_reason(db, organization):
    from fastapi import HTTPException

    from app.modules.payroll import service
    from app.modules.payroll.models import PayslipItem

    good = _emp(db, organization.id, "GOOD1")
    bad = _emp(db, organization.id, "BAD1")
    run = _run_with_failed_row(db, organization.id, bad)
    db.add(PayslipItem(payroll_run_id=run.id, employee_id=good.id, organization_id=organization.id, employee_name=good.name,
                       country_code="IN", gross_pay=Decimal("1000"), net_pay=Decimal("1000")))
    db.commit()
    service.advance_payroll_run_status(db, run.id, None, organization.id)                 # Draft -> Review is still allowed
    with pytest.raises(HTTPException) as exc:
        service.advance_payroll_run_status(db, run.id, None, organization.id)             # Review -> Approved is refused
    assert exc.value.status_code == 409
    assert bad.name in exc.value.detail and "setup was missing" in exc.value.detail
    db.refresh(run)
    assert str(getattr(run.status, "value", run.status)) == "Review"


def test_a_failed_row_keeps_the_employee_department(db, organization):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun, PayslipItem

    blocked = _emp(db, organization.id, "AE1", country="AE")                 # bare org: no Active AE pack -> FAILED row
    run = PayrollRun(organization_id=organization.id, period_label="Nov 2026", period_start=START, period_end=END,
                     pay_date=PAY, status="Draft")
    db.add(run)
    db.commit()
    service.generate_payslips_for_run(db, run, organization.id, employee_ids=[blocked.id])
    item = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id, PayslipItem.employee_id == blocked.id).one()
    assert str(item.status).upper().endswith("FAILED")
    assert item.department == "Engineering"


def test_canada_payslip_masks_the_sin_and_does_not_repeat_transit():
    from app.modules.payroll import service

    rows = dict(service._payslip_identity_rows("CA", {"complianceFields": {
        "sin": "046 454 286", "province": "ON", "transit_number": "12345", "td1_claim_amount": "16452"}}))
    assert rows["SIN"] == "XXX-XXX-286" and "046" not in str(rows.values())
    assert "Transit No." not in rows and rows["TD1 Claim Amount"] == "16452"
    assert service._sin_masked(None) is None and service._sin_masked("12") is None


def _active_pack(db, country, state, pack_id, slab=True):
    from app.modules.payroll.models import JurisdictionPack, TaxSlab

    pack = JurisdictionPack(pack_id=pack_id, jurisdiction_country=country, jurisdiction_state=state, pack_type="tax",
                            version="1.0", status="Active")
    db.add(pack)
    db.flush()
    if slab:
        db.add(TaxSlab(organization_id=None, jurisdiction_country=country, jurisdiction_state=state,
                       jurisdiction_pack_id=pack.id, min_amount=Decimal("0"), max_amount=None, rate_pct=Decimal("10"),
                       rate_label="Band", tax_formula="", rule_type="MARGINAL_RATE"))
    db.commit()
    return pack


def test_canada_province_pack_never_replaces_the_federal_pack(db):
    """Production 2026-12-11: an Active Ontario pack (with Ontario tax bands) replaced the federal pack, so Ontario
    payslips had CPP 0, EI 0 and the wrong federal tax. Canada always resolves the federal pack; provincial rows come
    from get_state_scoped_config."""
    from app.modules.payroll.engine.tax_resolver import _find_active_tax_pack

    federal = _active_pack(db, "CA", None, "SYN-CA-FED")
    _active_pack(db, "CA", "ON", "SYN-CA-ON")
    assert _find_active_tax_pack(db, "CA", "ON", None, date(2026, 9, 1)).id == federal.id


def test_uk_scotland_pack_still_replaces_the_uk_pack(db):
    from app.modules.payroll.engine.tax_resolver import _find_active_tax_pack

    _active_pack(db, "UK", None, "SYN-UK")
    scotland = _active_pack(db, "UK", "SCT", "SYN-UK-SCT")
    assert _find_active_tax_pack(db, "UK", "SCT", None, date(2026, 9, 1)).id == scotland.id
