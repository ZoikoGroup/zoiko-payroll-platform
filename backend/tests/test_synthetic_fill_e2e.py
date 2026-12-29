"""Part 4: the end-to-end proof for the test-organization filler. A synthetic France test organization with the production shape of Tester_france
(19 employees with no establishment facts, no cadre / short contract / apprentice, no PAS rate - since skip-and-continue (2026-12-14)
they already calculate on the defaults) is filled by the filler; the real preview then calculates all 19 on the filled data, a REAL run produces 19 payslips each with its PAS line, and the payslip, run and preview totals reconcile.
Lazy app.* imports (tests/conftest.py). The fixtures live in test_synthetic_fill.py."""
from datetime import date
from decimal import Decimal

import pytest

from tests.test_synthetic_fill import PAY_DATE, START, _fr_test_org, _log_session_on_the_test_database, _super_admin  # noqa: F401


def _shim_lock(db):
    raw = db.connection().connection.dbapi_connection
    if hasattr(raw, "create_function"):                        # SQLite: the run-code generator's Postgres advisory lock
        raw.create_function("pg_advisory_xact_lock", 1, lambda key: 1)


def test_filler_then_preview_calculates_all_19_with_a_pas_line_and_reconciling_totals(db, organization, monkeypatch):
    from app.modules.payroll import service, synthetic_fill as sf
    from app.modules.payroll.models import PayslipItem
    from app.modules.payroll.schemas import PayrollRunCreate

    _shim_lock(db)
    monkeypatch.setattr(service, "enforce_attendance_readiness", lambda *a, **k: None)
    # The run period must have ended (no future payroll): pin the clock past this fixed period.
    monkeypatch.setattr(service, "_utc_now", lambda: __import__("datetime").datetime(2030, 1, 1, 12, tzinfo=__import__("datetime").timezone.utc))
    monkeypatch.setattr("app.modules.payroll.pay_period_rules.organization_today", lambda *a: date(2030, 1, 1))
    pack, rows = _fr_test_org(db, organization, n=19)
    approver = _super_admin(db)
    before = sf.preview_counts_for_test_org(db, organization.id, "FR", PAY_DATE)
    assert before["calculated"] == 19 and before["blocked"] == 0                 # the production shape now calculates on the defaults

    result = sf.apply_fill(db, organization.id, "FR", PAY_DATE, approver.id, confirm_name=organization.organization_name)
    kinds = [d["kind"] for d in result["done"]]
    assert kinds.count("establishment") == 1 and kinds.count("rate_period") == 1 and kinds.count("employee_facts") == 19 and kinds.count("pas_rate") == 19
    after = sf.preview_counts_for_test_org(db, organization.id, "FR", PAY_DATE)
    assert after["calculated"] == 19 and after["blocked"] == 0, after["reasons"]

    # The REAL run (not only the preview): 19 payslips, none failed, each with its PAS line, and every total reconciles.
    # Preview before the run: since 2026-12-29 a preview after it shows these employees as "Already generated".
    totals = service.preview_payroll_run(db, organization.id, [r.id for r in rows], "FR", START, PAY_DATE, pay_date=PAY_DATE)["totals"]
    run = service.create_payroll_run(db, None, PayrollRunCreate(periodStart=START, periodEnd=PAY_DATE, payDate=PAY_DATE, periodLabel="Dec 2026"),
                                     organization.id)
    items = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id).all()
    assert len(items) == 19 and run.employee_count == 19
    assert not [i for i in items if str(i.status).upper().endswith("FAILED")]
    for i in items:
        pas = (i.fr_calculation_snapshot or {}).get("pas")
        assert pas and pas["rate_type"] == "PERSONALIZED" and Decimal(pas["rate_pct"]) == 0 and str(pas["rate_id"]).startswith("TEST-")     # the PAS line
        assert Decimal(str(i.gross_pay)) - Decimal(str(i.total_deductions)) == Decimal(str(i.net_pay))                                       # payslip reconciles
    assert sum(Decimal(str(i.gross_pay)) for i in items) == Decimal(str(run.total_gross))
    assert sum(Decimal(str(i.total_deductions)) for i in items) == Decimal(str(run.total_deductions))
    assert sum(Decimal(str(i.net_pay)) for i in items) == Decimal(str(run.total_net))
    assert Decimal(str(run.total_gross)) - Decimal(str(run.total_deductions)) == Decimal(str(run.total_net))                                 # run reconciles
    assert Decimal(str(totals["totalNet"])) == Decimal(str(run.total_net)) and totals["count"] == 19                                          # preview == run
