"""
tests/test_payslips_revisions.py
--------------------------------
Payslips module, phase 6: cancel / supersede published payslips and the
revision history.

  * only PUBLISHED payslips can be cancelled or superseded, with a reason of
    at least 10 characters, and only once;
  * the payslip row, its figures and its run are never changed;
  * a replacement must be a different, published, live payslip of the same
    employee, paid on or after the original, replacing nothing else;
    the line differences are recorded and chains count revision numbers;
  * revised payslips show Cancelled / Superseded in lists, filters, detail
    and the dashboard, cannot be emailed and disappear from employee links;
  * revision history and country corrections are organisation-scoped;
  * migration 9a4f6c2d8b31 is additive and idempotent both ways.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.organizations.models import Organization
from app.modules.payroll import payslip_access, payslip_revisions as rev, service
from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem, PayslipRevision

D = Decimal
REASON = "Issued with the wrong HRA amount"


def _org(db, code):
    org = Organization(organization_name=f"Org {code}", organization_code=code, country="IN")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _emp(db, org, code):
    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code="IN",
                          ctc=D("600000"), email=f"{code.lower()}@example.com")
    db.add(emp)
    db.flush()
    return emp


def _run(db, org, code, status, pay_date):
    run = PayrollRun(organization_id=org.id, run_code=code, period_label=pay_date.strftime("%B %Y"), pay_date=pay_date,
                     period_start=pay_date.replace(day=1), period_end=pay_date, status=status)
    db.add(run)
    db.flush()
    return run


def _slip(db, org, run, emp, hra="20000"):
    gross = D("50000") + D(hra)
    item = PayslipItem(organization_id=org.id, payroll_run_id=run.id, employee_id=emp.id, employee_name=emp.name,
                       payslip_number=f"PS-{run.run_code}-{emp.employee_code}", country_code="IN",
                       basic_salary=D("50000"), hra=D(hra), gross_pay=gross, tds=D("5000"),
                       total_deductions=D("5000"), net_pay=gross - D("5000"), status="Pending")
    db.add(item)
    db.flush()
    return item


@pytest.fixture()
def world(db):
    org = _org(db, "PRV1")
    e1, e2 = _emp(db, org, "E1"), _emp(db, org, "E2")
    june = _run(db, org, "JUN", "Paid", date(2026, 6, 30))
    fix = _run(db, org, "JUNFIX", "Paid", date(2026, 7, 5))          # correction run
    draft = _run(db, org, "JUL", "Draft", date(2026, 7, 31))
    s = {"june": _slip(db, org, june, e1), "fix": _slip(db, org, fix, e1, hra="22000"),
         "e2": _slip(db, org, june, e2), "draft": _slip(db, org, draft, e1)}
    db.commit()
    return {"org": org, "e1": e1, "e2": e2, "slips": s, "other": _org(db, "PRV2")}


# ── cancel ───────────────────────────────────────────────────────────────────

def test_cancel_records_reason_and_keeps_the_payslip(db, world):
    org, june = world["org"].id, world["slips"]["june"]
    before = (june.gross_pay, june.net_pay, june.status)
    with pytest.raises(BadRequestException):
        rev.cancel_payslip(db, org, june.id, "too short", None)
    out = rev.cancel_payslip(db, org, june.id, f"  {REASON}  ", None)
    assert out["action"] == "cancelled" and out["reason"] == REASON and out["revisionNo"] == 1
    assert out["previousGross"] == 70000.0 and out["previousNet"] == 65000.0 and out["replacementPayslipId"] is None
    db.refresh(june)
    assert (june.gross_pay, june.net_pay, june.status) == before                # nothing overwritten
    with pytest.raises(HTTPException) as exc:
        rev.cancel_payslip(db, org, june.id, REASON, None)
    assert exc.value.status_code == 409


def test_only_published_payslips_and_own_org(db, world):
    org = world["org"].id
    with pytest.raises(HTTPException) as exc:
        rev.cancel_payslip(db, org, world["slips"]["draft"].id, REASON, None)
    assert exc.value.status_code == 409
    with pytest.raises(NotFoundException):
        rev.cancel_payslip(db, world["other"].id, world["slips"]["june"].id, REASON, None)
    assert db.query(PayslipRevision).count() == 0


# ── supersede ────────────────────────────────────────────────────────────────

def test_supersede_records_differences(db, world):
    org, s = world["org"].id, world["slips"]
    assert [c["id"] for c in rev.replacement_candidates(db, org, s["june"].id)] == [s["fix"].id]
    out = rev.supersede_payslip(db, org, s["june"].id, s["fix"].id, REASON, None)
    assert out["action"] == "superseded" and out["replacementPayslipId"] == s["fix"].id
    assert out["previousGross"] == 70000.0 and out["revisedGross"] == 72000.0
    assert out["diff"]["gross"] == 2000.0 and out["diff"]["net"] == 2000.0
    hra = [line for line in out["diff"]["lines"] if line["difference"]]
    assert len(hra) == 1 and hra[0]["previous"] == 20000.0 and hra[0]["revised"] == 22000.0
    # the replacement is used up; the superseded one cannot be revised again
    assert rev.replacement_candidates(db, org, s["fix"].id) == []
    with pytest.raises(HTTPException):
        rev.cancel_payslip(db, org, s["june"].id, REASON, None)


@pytest.mark.parametrize("case", ["self", "other_employee", "unpublished", "earlier", "not_int"])
def test_supersede_rejects_bad_replacements(db, world, case):
    org, s = world["org"].id, world["slips"]
    original, replacement = s["june"].id, {
        "self": s["june"].id, "other_employee": s["e2"].id, "unpublished": s["draft"].id,
        "earlier": s["june"].id, "not_int": "7"}[case]
    if case == "earlier":                              # fix (5 Jul) cannot be replaced by June (30 Jun)
        original, replacement = s["fix"].id, s["june"].id
    with pytest.raises((BadRequestException, HTTPException)):
        rev.supersede_payslip(db, org, original, replacement, REASON, None)
    assert db.query(PayslipRevision).count() == 0


def test_chain_numbers_revisions(db, world):
    org, s = world["org"].id, world["slips"]
    rev.supersede_payslip(db, org, s["june"].id, s["fix"].id, REASON, None)
    second = rev.cancel_payslip(db, org, s["fix"].id, "Correction itself was wrong too", None)
    assert second["revisionNo"] == 2


# ── effects everywhere ───────────────────────────────────────────────────────

def test_revised_payslips_show_their_status_everywhere(db, world, monkeypatch):
    org, s = world["org"].id, world["slips"]
    rev.supersede_payslip(db, org, s["june"].id, s["fix"].id, REASON, None)
    rev.cancel_payslip(db, org, s["e2"].id, "Issued to the wrong employee", None)

    page = service.list_payslips_page(db, org, page_size=50)
    by_id = {p["id"]: p for p in page["items"]}
    assert by_id[s["june"].id]["lifecycleStatus"] == "Superseded" and by_id[s["june"].id]["revision"]["action"] == "superseded"
    assert by_id[s["e2"].id]["lifecycleStatus"] == "Cancelled"
    assert by_id[s["fix"].id]["lifecycleStatus"] == "Published" and by_id[s["fix"].id]["replacesPayslipId"] == s["june"].id

    def ids(*statuses):
        return {p["id"] for p in service.list_payslips_page(db, org, statuses=list(statuses))["items"]}
    assert ids("Cancelled", "Superseded") == {s["june"].id, s["e2"].id}
    assert ids("Published") == {s["fix"].id}

    detail, _item, _run = service.get_payslip_by_id(db, s["june"].id, org)
    assert detail["lifecycleStatus"] == "Superseded" and detail["revision"]["replacementPayslipId"] == s["fix"].id
    summary = service.payslip_summary(db, org)
    assert summary["byStatus"]["Cancelled"] == 1 and summary["byStatus"]["Superseded"] == 1
    assert summary["byStatus"]["Published"] == 1

    # cannot be emailed
    with pytest.raises(HTTPException) as exc:
        service.send_payslip_email(db, org, s["e2"].id, None)
    assert exc.value.status_code == 409 and "cancelled" in exc.value.detail
    # gone from the employee's link (only the replacement remains)
    monkeypatch.setattr(service, "generate_payslip_pdf_bytes", lambda *a, **k: b"%PDF")
    _l, raw = payslip_access.issue_link(db, org, world["e1"].id, "manual")
    db.commit()
    assert [p["id"] for p in payslip_access.public_overview(db, raw)["payslips"]] == [s["fix"].id]
    with pytest.raises(NotFoundException):
        payslip_access.public_payslip_pdf(db, raw, s["june"].id, "viewed")
    acks = payslip_access.list_acknowledgements(db, org)
    assert {a["payslipId"] for a in acks["items"]} == {s["fix"].id}


# ── history ──────────────────────────────────────────────────────────────────

def test_history_filters_and_scoping(db, world):
    org, s = world["org"].id, world["slips"]
    rev.supersede_payslip(db, org, s["june"].id, s["fix"].id, REASON, None)
    rev.cancel_payslip(db, org, s["e2"].id, "Issued to the wrong employee", None)
    page = rev.list_revisions(db, org)
    assert page["total"] == 2 and page["items"][0]["action"] == "cancelled"
    assert page["items"][1]["replacementPayslipNumber"] == "PS-JUNFIX-E1"
    assert rev.list_revisions(db, org, action="superseded")["total"] == 1
    assert rev.list_revisions(db, org, search="wrong employee")["total"] == 1
    assert rev.list_revisions(db, org, employee_id=world["e1"].id)["total"] == 1
    with pytest.raises(BadRequestException):
        rev.list_revisions(db, org, action="deleted")
    assert rev.list_revisions(db, world["other"].id)["total"] == 0
    assert rev.country_corrections(db, org) == []


# ── migration ────────────────────────────────────────────────────────────────

def test_migration_creates_and_drops_the_table_idempotently():
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "9a4f6c2d8b31_payslip_revisions.py"
    spec = importlib.util.spec_from_file_location("payslip_revisions_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "7d2b9e4c1a60"

    engine = sa.create_engine("sqlite://")
    with engine.connect() as connection:
        connection.begin()
        for table in ("organizations", "payslip_items", "users"):
            connection.execute(sa.text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
        module.op = Operations(MigrationContext.configure(connection))
        module.upgrade()
        module.upgrade()
        cols = {c["name"] for c in sa.inspect(connection).get_columns("payslip_revisions")}
        assert {"payslip_id", "action", "replacement_payslip_id", "revision_no", "reason", "previous_gross",
                "revised_net", "diff", "created_by"} <= cols
        module.downgrade()
        module.downgrade()
        assert "payslip_revisions" not in sa.inspect(connection).get_table_names()
