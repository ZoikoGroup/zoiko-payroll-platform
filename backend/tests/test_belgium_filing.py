"""Belgium (ZP-BE-ENG-001) Block C1: filings and obligations (spec §10, §16
Dimona/DmfA family; BE-014 / BE-018 / BE-033 .. BE-037; D9).

SYNTHETIC TEST ONLY content (tests/_be_filing_helpers.py: made-up schema
versions TEST-A / TEST-B, a synthetic XSD and renderer). Users: a = maker,
b = checker, c = third person."""
import json
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.core.exceptions import BadRequestException, NotFoundException
from tests._be_filing_helpers import REAL_ARCHIVED_SCHEMA, accept, broken_renderer, install_filing_content
from tests.test_belgium_run_lifecycle import NISS, _approve, _run, world  # noqa: F401  (pytest fixture)

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


def _bf():
    from app.modules.payroll import belgium_filing

    return belgium_filing


def _filings(w, **filters):
    from app.modules.payroll.models import PayrollBeFiling

    return w.db.query(PayrollBeFiling).filter_by(organization_id=w.org, **filters).order_by(PayrollBeFiling.id).all()


def _classification(w):
    from app.modules.payroll.models import PayrollBeEmploymentClassification

    return w.db.query(PayrollBeEmploymentClassification).filter_by(organization_id=w.org, status="ACTIVE").one()


def _source(w):
    from app.modules.payroll.models import SourceArtifact

    row = SourceArtifact(agency="TEST ONLY", title="TEST ONLY operational calendar")
    w.db.add(row)
    w.db.flush()
    return row


def _calendar(w, report_type, period, due, status="Active", sourced=True):
    from app.modules.payroll.models import StatutoryFilingCalendar

    row = StatutoryFilingCalendar(jurisdiction_country="BE", report_type=report_type, reporting_year=period[:4],
                                  period_key=period, period_label=f"TEST ONLY {period}", due_date=due, status=status,
                                  source_document_id=_source(w).id if sourced else None)
    w.db.add(row)
    w.db.commit()
    return row


# ── Dimona (BE-033) ────────────────────────────────────────────────────────
def test_on_time_dimona_in_is_accepted_and_clears_the_preflight(world):
    w = world
    dimona = _filings(w, form_code="DIMONA")
    assert [(f.kind, f.status, f.payload["event"]) for f in dimona] == [("ORIGINAL", "ACCEPTED", "IN")]
    payload = dimona[0].payload
    assert payload["startDate"] == "2025-01-01" and payload["employmentLine"] == "MAIN"
    assert dimona[0].authority == "ONSS" and dimona[0].receipt_ref and dimona[0].mandate_ref == "TEST ONLY"
    assert _bf().dimona_status(w.db, w.org, w.employee.id, "MAIN", date(2026, 3, 31))["ok"]
    assert not [x for x in _bf().exception_queue(w.db, w.org) if x["category"] == "LATE_DIMONA"]
    # rebuilding with nothing changed is a no-op (idempotent)
    again = _bf().build_be_dimona_events(w.db, w.org, w.employee.id, w.a)
    assert [r.id for r in again] == [dimona[0].id] and len(_filings(w, form_code="DIMONA")) == 1


def test_late_and_rejected_dimona_events_reach_the_exception_queue(world):
    from app.modules.payroll import belgium_service as be

    w = world
    line = _classification(w)
    line.employment_line = "SECOND"                           # a new line with no Dimona yet (TEST ONLY edit)
    w.db.commit()
    rows = _bf().build_be_dimona_events(w.db, w.org, w.employee.id, w.a)
    w.db.commit()
    late = [x for x in _bf().exception_queue(w.db, w.org, today="2026-03-01") if x["category"] == "LATE_DIMONA"]
    assert [x["filingId"] for x in late] == [rows[0].id] and late[0]["blocks"] == "payroll"
    bf = _bf()
    bf.validate_be_filing(w.db, w.org, rows[0].id, w.a)
    bf.approve_be_filing(w.db, w.org, rows[0].id, w.b)
    bf.record_be_filing_submission(w.db, w.org, rows[0].id, {"submissionRef": "SUB-LATE"}, w.a)
    with pytest.raises(BadRequestException, match="errorCodes"):
        bf.record_be_filing_response(w.db, w.org, rows[0].id, {"outcome": "REJECTED"}, w.a)
    bf.record_be_filing_response(w.db, w.org, rows[0].id, {"outcome": "REJECTED", "errorCodes": ["TEST-E1"]}, w.a)
    w.db.commit()
    queue = bf.exception_queue(w.db, w.org)
    assert {"REJECTED_FILING", "LATE_DIMONA"} <= {x["category"] for x in queue}
    assert bf.dimona_status(w.db, w.org, w.employee.id, "SECOND", date(2026, 3, 31))["code"] == \
        "BE_DIMONA_IN_NOT_ACCEPTED"
    # a rejected event is followed by a NEW ORIGINAL version linked to it (never an edit)
    line.contract_start_date = date(2025, 1, 2)
    w.db.commit()
    retry = bf.build_be_dimona_events(w.db, w.org, w.employee.id, w.a)[0]
    assert (retry.kind, retry.version, retry.previous_version_id) == ("ORIGINAL", 2, rows[0].id)
    assert rows[0].status == "REJECTED" and rows[0].rejection["codes"] == ["TEST-E1"]
    assert retry.idempotency_key != rows[0].idempotency_key
    assert be                                                     # imported for the seam


def test_a_changed_period_after_acceptance_is_a_linked_update_never_an_overwrite(world):
    w = world
    original = _filings(w, form_code="DIMONA")[0]
    sent = json.dumps(original.payload, sort_keys=True)
    line = _classification(w)
    line.contract_type, line.contract_end_date = "FIXED_TERM", date(2026, 12, 31)
    w.db.commit()
    rows = _bf().build_be_dimona_events(w.db, w.org, w.employee.id, w.a)
    w.db.commit()
    update = [r for r in rows if r.kind == "CORRECTION"]
    out = [r for r in rows if r.payload.get("event") == "OUT"]
    assert len(update) == 1 and update[0].corrects_id == original.id
    assert update[0].payload["event"] == "UPDATE" and update[0].payload["previousEndDate"] is None
    assert update[0].payload["endDate"] == "2026-12-31"
    assert len(out) == 1 and out[0].payload["inFilingId"] == original.id and out[0].period_key == "2026-12-31"
    assert json.dumps(original.payload, sort_keys=True) == sent and original.status == "ACCEPTED"   # untouched
    # cancelling the IN is a CANCELLATION linked to it (reason required)
    with pytest.raises(BadRequestException, match="reason"):
        _bf().build_be_dimona_events(w.db, w.org, w.employee.id, w.a, event="CANCEL")
    cancel = _bf().build_be_dimona_events(w.db, w.org, w.employee.id, w.a, event="CANCEL", reason="TEST ONLY")[0]
    assert (cancel.kind, cancel.corrects_id, cancel.payload["event"]) == ("CANCELLATION", original.id, "CANCEL")


def test_a_line_without_a_contract_start_cannot_be_declared(world):
    w = world
    _classification(w).contract_start_date = None
    w.db.commit()
    with pytest.raises(HTTPException, match="BE_DIMONA_START_MISSING"):
        _bf().build_be_dimona_events(w.db, w.org, w.employee.id, w.a)


# ── state machine, four-eyes, transmission (D9) ────────────────────────────
def _dmfa(w):
    _approve(w, _run(w))
    filing, obligations = _bf().build_be_dmfa(w.db, w.org, "2026Q1", None, w.a)
    w.db.commit()
    return filing, obligations


def test_the_filing_state_machine_and_four_eyes(world):
    bf = _bf()
    w = world
    filing, _o = _dmfa(w)
    with pytest.raises(BadRequestException, match="VALIDATED"):
        bf.approve_be_filing(w.db, w.org, filing.id, w.b)
    with pytest.raises(BadRequestException, match="APPROVED"):
        bf.record_be_filing_submission(w.db, w.org, filing.id, {"submissionRef": "S"}, w.a)
    with pytest.raises(BadRequestException, match="TRANSMITTED"):
        bf.record_be_filing_response(w.db, w.org, filing.id, {"outcome": "ACCEPTED", "receiptRef": "R"}, w.a)
    bf.validate_be_filing(w.db, w.org, filing.id, w.a)
    assert filing.status == "VALIDATED" and filing.schema_version == "TEST-A"
    w.db.commit()                                         # the routes commit; a refused four-eyes attempt rolls back
    with pytest.raises(BadRequestException, match="preparer|approver|four"):
        bf.approve_be_filing(w.db, w.org, filing.id, w.a)               # the maker cannot approve
    bf.approve_be_filing(w.db, w.org, filing.id, w.b)
    assert filing.status == "APPROVED"
    with pytest.raises(HTTPException, match="BE_TRANSMISSION_NOT_CERTIFIED"):
        bf.transmit_be_filing(w.db, w.org, filing.id, w.a)                 # D9: G3 not certified
    bf.record_be_filing_submission(w.db, w.org, filing.id, {"submissionRef": "SUB-1", "mandateRef": "M-1"}, w.a)
    assert bf.record_be_filing_submission(w.db, w.org, filing.id, {"submissionRef": "SUB-1"}, w.a) is filing
    with pytest.raises(HTTPException, match="ALREADY_SUBMITTED"):
        bf.record_be_filing_submission(w.db, w.org, filing.id, {"submissionRef": "SUB-2"}, w.a)
    bf.record_be_filing_response(w.db, w.org, filing.id, {"outcome": "ACCEPTED", "receiptRef": "R-1"}, w.a)
    assert bf.record_be_filing_response(w.db, w.org, filing.id, {"outcome": "ACCEPTED", "receiptRef": "R-1"},
                                        w.a) is filing                      # idempotent retry
    with pytest.raises(HTTPException, match="immutable"):
        bf.record_be_filing_response(w.db, w.org, filing.id, {"outcome": "REJECTED", "errorCodes": ["X"]}, w.a)
    view = bf.get_be_filing(w.db, w.org, filing.id)
    assert (view["status"], view["receiptRef"], view["mandateRef"], view["transmittedById"]) == \
        ("ACCEPTED", "R-1", "M-1", w.a)
    assert view["rendition"] and view["payloadHash"] == bf.canonical_hash(view["payload"])   # BE-037


def test_the_database_refuses_an_approval_by_the_creator(world):
    from sqlalchemy.exc import IntegrityError

    w = world
    filing, _o = _dmfa(w)
    filing.status, filing.schema_version, filing.approved_by_id = "APPROVED", "TEST-A", w.a
    with pytest.raises(IntegrityError):
        w.db.commit()
    w.db.rollback()


def test_filings_are_scoped_to_the_organisation(world):
    from tests._mx_employer_helpers import make_org

    w = world
    filing, _o = _dmfa(w)
    other = make_org(w.db, name="Other BV", code="BEOTHR", admins=1, country="BE").org.id
    with pytest.raises(NotFoundException):
        _bf().get_be_filing(w.db, other, filing.id)
    assert _bf().list_be_filings(w.db, other) == [] and _bf().list_be_obligations(w.db, other) == []


# ── idempotency and personal data (BE-037, spec §15) ───────────────────────
def test_builds_are_idempotent_and_carry_no_personal_data(world):
    from app.modules.payroll import belgium_service as be
    from app.modules.payroll.models import TaxConfigurationAudit

    w = world
    be.create_be_identifier(w.db, w.org, "NISS", NISS, w.a, employee_id=w.employee.id)
    w.db.commit()
    filing, obligations = _dmfa(w)
    again, again_obligations = _bf().build_be_dmfa(w.db, w.org, "2026Q1", None, w.a)
    assert again.id == filing.id and again.idempotency_key == filing.idempotency_key
    assert [o.id for o in again_obligations] == [o.id for o in obligations]
    assert len(_filings(w, form_code="DMFA")) == 1
    text = json.dumps([filing.payload, filing.rendition, filing.idempotency_key,
                       [o.obligation_key for o in obligations]], default=str)
    assert NISS not in text and w.employee.name not in filing.idempotency_key
    assert filing.payload["workers"][0]["identifierMasked"] and NISS not in filing.payload["workers"][0][
        "identifierMasked"]
    audits = json.dumps([[a.new_value, a.old_value, a.reason] for a in w.db.query(TaxConfigurationAudit).all()],
                        default=str)
    assert NISS not in audits


# ── schema registry: the 30 Sep / 1 Oct boundary (BE-034) ───────────────────
BOUNDARY = {"DMFA": [("2026-01-01", "2026-09-30", "TEST-A"), ("2026-10-01", None, "TEST-B")]}


def test_the_schema_is_chosen_by_submission_date_across_the_boundary(world, monkeypatch):
    bf = _bf()
    w = world
    filing, _o = _dmfa(w)
    install_filing_content(monkeypatch, versions=BOUNDARY)
    bf.validate_be_filing(w.db, w.org, filing.id, w.a, "2026-09-30")
    assert (filing.status, filing.schema_version) == ("VALIDATED", "TEST-A")
    bf.validate_be_filing(w.db, w.org, filing.id, w.a, "2026-10-01")
    assert (filing.status, filing.schema_version) == ("VALIDATED", "TEST-B")
    bf.validate_be_filing(w.db, w.org, filing.id, w.a, "2026-09-30")
    # validated for 30 Sep, approved on 1 Oct: the schema changed -> back to DRAFT, validate again
    with pytest.raises(HTTPException, match="FILING_SCHEMA_MISMATCH"):
        bf.approve_be_filing(w.db, w.org, filing.id, w.b, on="2026-10-01")
    assert filing.status == "DRAFT" and filing.schema_version is None and "validate again" in filing.validation_note
    # approved on 30 Sep, submitted on 1 Oct: refused the same way
    bf.validate_be_filing(w.db, w.org, filing.id, w.a, "2026-09-30")
    bf.approve_be_filing(w.db, w.org, filing.id, w.b, on="2026-09-30")
    with pytest.raises(HTTPException, match="FILING_SCHEMA_MISMATCH"):
        bf.record_be_filing_submission(w.db, w.org, filing.id, {"submissionRef": "S"}, w.a, on="2026-10-01")
    assert filing.status == "DRAFT"


@pytest.mark.parametrize("case, note", [
    ("pending", "schema version content pending"),
    ("archive", "schema not archived"),
    ("mapping", "no mapping of the canonical payload"),
    ("xsd", "XSD validation failed"),
])
def test_without_signed_archived_mapped_schema_the_filing_stays_draft(world, monkeypatch, case, note):
    bf = _bf()
    w = world
    filing, _o = _dmfa(w)
    if case == "pending":
        install_filing_content(monkeypatch, versions={})
    elif case == "archive":
        install_filing_content(monkeypatch, archived=False)
    elif case == "mapping":
        monkeypatch.setattr(bf, "RENDERERS", {})
    else:
        install_filing_content(monkeypatch, renderer=broken_renderer)
    bf.validate_be_filing(w.db, w.org, filing.id, w.a)
    assert filing.status == "DRAFT" and note in filing.validation_note
    assert any(x["category"] == "FILING_NOT_VALIDATED" for x in bf.exception_queue(w.db, w.org))
    with pytest.raises(BadRequestException, match="VALIDATED"):
        bf.approve_be_filing(w.db, w.org, filing.id, w.b)


def test_a_source_without_an_archived_file_is_not_an_archived_schema(world):
    w = world
    row = {"source_document_id": _source(w).id}
    assert REAL_ARCHIVED_SCHEMA(w.db, row) is None
    assert REAL_ARCHIVED_SCHEMA(w.db, {"source_document_id": None}) is None


# ── DmfA content and the authority calendar (BE-034 / BE-035) ──────────────
def test_dmfa_is_built_from_the_ledger_per_employment_line(world):
    from app.modules.payroll.models import PayrollBeAccumulatorEntry, PayslipItem

    w = world
    filing, obligations = _dmfa(w)
    entries = w.db.query(PayrollBeAccumulatorEntry).filter_by(organization_id=w.org).all()
    ledger = {}
    for e in entries:
        ledger[e.accumulator] = ledger.get(e.accumulator, Decimal("0")) + e.amount
    item = w.db.query(PayslipItem).filter_by(organization_id=w.org).one()
    line = filing.payload["workers"][0]["employmentLines"][0]
    assert (line["employmentLine"], line["jointCommittee"], line["contractType"]) == ("MAIN", "200", "INDEFINITE")
    assert Decimal(line["employeeContribution"]) == ledger["ONSS_EMPLOYEE"]
    assert Decimal(line["bases"]["ONSS_EMPLOYEE_BASE"]) == ledger["ONSS_EMPLOYEE_BASE"]
    employer = Decimal(item.be_calculation_snapshot["be_employer_total"])
    assert Decimal(line["employerContributions"]) == employer and line["coding"] == "PENDING_CONTENT"
    quarter = [o for o in obligations if o.obligation_type == "ONSS_QUARTER"][0]
    assert quarter.amount_due == ledger["ONSS_EMPLOYEE"] + employer
    assert filing.payload["employer"]["enterpriseNumber"] == "0999999999"


def test_no_committed_payroll_no_dmfa(world):
    w = world
    _run(w)                                                    # generated, never approved: nothing in the ledger
    with pytest.raises(HTTPException, match="BE_NO_COMMITTED_PAYROLL"):
        _bf().build_be_dmfa(w.db, w.org, "2026Q1", None, w.a)
    with pytest.raises(BadRequestException, match="YYYYQn"):
        _bf().build_be_dmfa(w.db, w.org, "2026-03", None, w.a)


def test_the_2026_q3_deadline_comes_from_a_calendar_row_never_a_formula(world):
    bf = _bf()
    w = world
    assert bf.due_on(w.db, "DMFA", "2026Q3") == (None, bf.UNSOURCED)            # no "31 October" assumption
    _calendar(w, "BE_DMFA", "2026Q3", date(2026, 10, 30), status="Draft")
    _calendar(w, "BE_DMFA", "2026Q3", date(2026, 10, 30), sourced=False)
    assert bf.due_on(w.db, "DMFA", "2026Q3") == (None, bf.UNSOURCED)            # Draft / unsourced never count
    _calendar(w, "BE_DMFA", "2026Q3", date(2026, 10, 30))
    assert bf.due_on(w.db, "DMFA", "2026Q3") == (date(2026, 10, 30), None)
    assert bf.due_on(w.db, "ONSS_QUARTER", "2026Q3")[0] == date(2026, 10, 30)
    view = bf.calendar_view(w.db, 2026)
    assert [r["used"] for r in view] == [False, False, True]


def test_the_dmfa_due_date_and_overdue_obligations(world):
    bf = _bf()
    w = world
    _calendar(w, "BE_DMFA", "2026Q1", date(2026, 4, 30))
    filing, obligations = _dmfa(w)
    assert filing.due_on == date(2026, 4, 30) and obligations[0].due_on == date(2026, 4, 30)
    overdue = [x for x in bf.exception_queue(w.db, w.org, today="2026-05-01") if x["category"] == "OVERDUE_OBLIGATION"]
    assert [x["obligationId"] for x in overdue] == [obligations[0].id]


# ── acceptance vs settlement (BE-036), advances (BE-018) ───────────────────
def test_accepted_but_unpaid_stays_open_until_paid_and_reconciled(world):
    bf = _bf()
    w = world
    filing, obligations = _dmfa(w)
    quarter = obligations[0]
    accept(w.db, w.org, filing, w.b, w.a, "Q1")
    assert filing.status == "ACCEPTED" and quarter.acceptance_status == "ACCEPTED"
    assert quarter.status == "DUE" and bf.obligation_view(quarter)["open"]           # accepted, unpaid: open
    half = (quarter.amount_due / 2).quantize(Decimal("0.01"))
    bf.record_be_obligation_payment(w.db, w.org, quarter.id, {"amount": str(half), "reference": "BANK-1"}, w.a)
    assert quarter.status == "PART_PAID" and filing.status == "ACCEPTED"
    assert bf.record_be_obligation_payment(w.db, w.org, quarter.id, {"amount": str(half), "reference": "BANK-1"},
                                           w.a) is quarter                                     # idempotent
    with pytest.raises(HTTPException, match="REFERENCE_REUSED"):
        bf.record_be_obligation_payment(w.db, w.org, quarter.id, {"amount": "1", "reference": "BANK-1"}, w.a)
    bf.record_be_obligation_payment(w.db, w.org, quarter.id,
                                    {"amount": str(quarter.amount_due - half), "reference": "BANK-2"}, w.a)
    assert quarter.status == "PAID" and filing.status == "SETTLED"
    w.db.commit()                                         # the routes commit; a refused four-eyes attempt rolls back
    with pytest.raises(BadRequestException):
        bf.reconcile_be_obligation(w.db, w.org, quarter.id, w.a)                       # four-eyes
    bf.reconcile_be_obligation(w.db, w.org, quarter.id, w.b)
    assert quarter.status == "RECONCILED" and quarter.reconciled_by_id == w.b


def test_onss_advances_are_separate_obligations_and_reduce_the_quarter_balance(world):
    bf = _bf()
    w = world
    advance = bf.record_be_onss_advance(w.db, w.org, {"month": "2026-02", "amount": "10", "noticeRef": "N-1"}, w.a)
    assert bf.record_be_onss_advance(w.db, w.org, {"month": "2026-02", "amount": "10", "noticeRef": "N-1"},
                                     w.a) is advance
    with pytest.raises(HTTPException, match="BE_ADVANCE_EXISTS"):
        bf.record_be_onss_advance(w.db, w.org, {"month": "2026-02", "amount": "11", "noticeRef": "N-2"}, w.a)
    with pytest.raises(BadRequestException, match="noticeRef"):
        bf.record_be_onss_advance(w.db, w.org, {"month": "2026-03", "amount": "10"}, w.a)
    _filing, obligations = _dmfa(w)
    quarter = [o for o in obligations if o.obligation_type == "ONSS_QUARTER"][0]
    assert advance.obligation_type == "ONSS_ADVANCE" and advance.id != quarter.id
    total = Decimal(quarter.components["total"])
    assert quarter.components["advances"] == "10.00" and quarter.amount_due == total - Decimal("10")


def test_overpayment_and_a_change_after_payment_raise_variances(world):
    bf = _bf()
    w = world
    filing, obligations = _dmfa(w)
    quarter = obligations[0]
    bf.record_be_obligation_payment(w.db, w.org, quarter.id,
                                    {"amount": str(quarter.amount_due + 1), "reference": "BANK-9"}, w.a)
    assert quarter.status == "OVERPAID"
    variances = bf.list_be_variances(w.db, w.org)
    assert [v["kind"] for v in variances] == ["OVERPAID"] and variances[0]["difference"] == "1.00"
    with pytest.raises(HTTPException, match="FOUR_EYES"):
        bf.resolve_be_variance(w.db, w.org, variances[0]["id"], "refund asked", w.a)
    bf.resolve_be_variance(w.db, w.org, variances[0]["id"], "TEST ONLY refund asked", w.b)
    assert bf.list_be_variances(w.db, w.org)[0]["status"] == "RESOLVED"


# ── correction after an accepted quarter ───────────────────────────────────
def test_a_correction_of_an_accepted_quarter_is_a_linked_dmfa_correction(world):
    from app.modules.payroll import belgium_service as be
    from app.modules.payroll.models import PayrollRun, PayslipItem
    from tests.test_belgium_run_lifecycle import _acknowledge_all, _advance

    bf = _bf()
    w = world
    filing, obligations = _dmfa(w)
    accept(w.db, w.org, filing, w.b, w.a, "Q1")
    receipt, sent = filing.receipt_ref, json.dumps(filing.payload, sort_keys=True)
    quarter = obligations[0]
    bf.record_be_obligation_payment(w.db, w.org, quarter.id, {"amount": str(quarter.amount_due), "reference": "B1"},
                                    w.a)
    paid = quarter.amount_due
    original = w.db.query(PayslipItem).filter_by(organization_id=w.org).one()
    out = be.create_be_correction(w.db, w.org, original.id, {
        "reason": "TEST ONLY late raise", "evidenceRef": "TEST ONLY letter", "payDate": "2026-04-30",
        "inputDelta": {"gross": "1100", "basic": "1100"}}, w.a)
    w.db.commit()
    correction_run = w.db.get(PayrollRun, out["runId"])
    _acknowledge_all(w, correction_run)
    _advance(w, correction_run, w.b)
    assert Decimal(w.db.get(PayslipItem, out["payslipItemId"]).be_calculation_snapshot["employerTotalDelta"]) > 0
    fix, fix_obligations = bf.build_be_dmfa(w.db, w.org, "2026Q1", None, w.a)          # same quarter (source period)
    w.db.commit()
    assert (fix.kind, fix.corrects_id, fix.period_key) == ("CORRECTION", filing.id, "2026Q1")
    assert filing.status == "SETTLED" and filing.receipt_ref == receipt                # receipt immutable
    assert json.dumps(filing.payload, sort_keys=True) == sent
    assert fix_obligations[0].id == quarter.id and quarter.amount_due > paid
    assert quarter.status == "PART_PAID" and quarter.filing_id == fix.id
    assert [v["kind"] for v in bf.list_be_variances(w.db, w.org)] == ["CHANGED_AFTER_PAYMENT"]
    # the Q2 DmfA does not double-count the correction
    with pytest.raises(HTTPException, match="BE_NO_COMMITTED_PAYROLL"):
        bf.build_be_dmfa(w.db, w.org, "2026Q2", None, w.a)
    accept(w.db, w.org, fix, w.b, w.a, "Q1FIX")
    assert quarter.acceptance_status == "ACCEPTED"


# ── withholding (FinProf) and Belcotax 281.10 (BE-014) ─────────────────────
def _registration(w):
    from app.modules.payroll.models import PayrollBeEmployerRegistration

    return w.db.query(PayrollBeEmployerRegistration).filter_by(organization_id=w.org, status="ACTIVE").one()


def test_the_withholding_object_follows_the_declared_frequency(world):
    from app.modules.payroll.models import PayrollBeAccumulatorEntry

    bf = _bf()
    w = world
    _approve(w, _run(w))
    with pytest.raises(HTTPException, match="BE_WHT_FREQUENCY_UNKNOWN"):
        bf.build_be_withholding(w.db, w.org, "2026-03", None, w.a)
    _registration(w).withholding_declaration_frequency = "MONTHLY"
    w.db.commit()
    with pytest.raises(HTTPException, match="BE_WHT_PERIOD_MISMATCH"):
        bf.build_be_withholding(w.db, w.org, "2026Q1", None, w.a)
    filing, obligations = bf.build_be_withholding(w.db, w.org, "2026-03", None, w.a)
    withheld = sum((e.amount for e in w.db.query(PayrollBeAccumulatorEntry).filter_by(accumulator="WITHHOLDING")),
                   Decimal("0"))
    assert (filing.form_code, filing.authority, filing.period_key) == ("FINPROF", "SPF_FINANCE", "2026-03")
    assert Decimal(filing.payload["totalWithheld"]) == withheld == obligations[0].amount_due
    assert obligations[0].obligation_type == "WITHHOLDING"


def test_belcotax_fiche_employee_copy_correction_and_cancellation(world):
    from app.modules.payroll.models import PayrollBeAccumulatorEntry

    bf = _bf()
    w = world
    _approve(w, _run(w))
    with pytest.raises(HTTPException, match="BE_INCOME_YEAR_OPEN"):
        bf.build_be_belcotax(w.db, w.org, 2026, None, w.a, today=date(2026, 12, 31))
    fiches = bf.build_be_belcotax(w.db, w.org, 2026, None, w.a, today=date(2027, 1, 15))
    w.db.commit()
    assert len(fiches) == 1 and fiches[0].subject_key == f"E{w.employee.id}" and fiches[0].payload["fiche"] == "281.10"
    copy = bf.employee_copy(w.db, w.org, fiches[0].id)
    assert "withholding.regular" in copy["rendition"]
    with pytest.raises(HTTPException, match="BE_FILING_NOT_SENT"):
        bf.cancel_be_belcotax(w.db, w.org, fiches[0].id, "TEST ONLY", w.a)
    accept(w.db, w.org, fiches[0], w.b, w.a, "BCT")
    entry = w.db.query(PayrollBeAccumulatorEntry).filter_by(accumulator="WITHHOLDING").first()
    entry.amount = entry.amount + 1                           # TEST ONLY: the ledger changed after the fiche
    w.db.commit()
    fix = bf.build_be_belcotax(w.db, w.org, 2026, None, w.a, today=date(2027, 1, 15))[0]
    assert (fix.kind, fix.corrects_id) == ("CORRECTION", fiches[0].id)
    cancel = bf.cancel_be_belcotax(w.db, w.org, fiches[0].id, "TEST ONLY wrong employer", w.a)
    assert (cancel.kind, cancel.corrects_id, cancel.payload["cancelled"]) == ("CANCELLATION", fiches[0].id, True)


def test_the_new_schema_keys_are_catalogued_and_pending_by_default():
    from app.modules.payroll import belgium_filing as bf
    from app.modules.payroll.engine.countries import belgium_content as c

    for form, key in bf.SCHEMA_KEYS.items():
        assert c.KEYS[key][:2] == ("filing", c.KIND_VERSION), key
        assert c.SLAB_SPECS[key]["fields"] == ("name", "effectiveFrom")
    assert bf.RENDERERS == {}                                  # no official mapping is supplied (G-08)
    assert isinstance(bf.adapter_for("ONSS"), bf.UncertifiedAdapter)


# ── Belgium statutory forms P1 (2026-12-31): the readers every Category A / B form uses ──────────────────────────
def test_belgium_form_readers_show_the_committed_ledger_and_say_where_to_fix(world):
    from app.modules.payroll import belgium_statutory_forms as bsf
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollBeAccumulatorEntry

    w = world
    run = _run(w)
    assert service._be_form_rows(w.db, w.org, date(2026, 3, 1), date(2026, 3, 31)) == []   # nothing before approval
    _approve(w, run)
    rows = service._be_form_rows(w.db, w.org, date(2026, 3, 1), date(2026, 3, 31))
    assert [r["employeeId"] for r in rows] == [w.employee.id]
    row = rows[0]
    ledger = {}
    for e in w.db.query(PayrollBeAccumulatorEntry).filter_by(organization_id=w.org, employee_id=w.employee.id).all():
        ledger[e.accumulator] = ledger.get(e.accumulator, 0.0) + float(e.amount)
    for key in ("WITHHOLDING", "ONSS_EMPLOYEE", "ONSS_EMPLOYER_BASE"):
        assert row["ledger"][key] == pytest.approx(ledger[key])          # the form reads the ledger, never recomputes
    assert row["gross"] == pytest.approx(1000) and row["employerTotal"] > 0 and not row["manual"]
    assert NISS not in str(row)                                           # masked only (none on file here)
    assert bsf.employee_checks([row])[0]["code"] == "BE_NISS_MISSING"
    assert service._be_form_rows(w.db, w.org, date(2026, 4, 1), date(2026, 4, 30)) == []

    employer = service._be_form_employer(w.db, w.org, date(2026, 3, 31))
    assert employer["registered"] and employer["enterpriseNumber"]
    missing = bsf.employer_checks({"registered": True, "enterpriseNumber": None, "onssNumberMasked": "X"})
    assert [m["fix"] for m in missing] == ["compliance"]
    assert bsf.employer_checks({"registered": False})[0]["fix"] == "compliance"
    who = bsf.employee_checks([{**row, "identifierMasked": None}])
    assert who[0]["fix"] == "employee" and who[0]["employees"][0]["id"] == w.employee.id

    status, receipt, warnings = bsf.filing_status(None, "form 274", "March 2026")
    assert status == "Not filed" and receipt == bsf.NOT_RECORDED and warnings[0]["fix"] == "filings"
    status, _r, warnings = bsf.filing_status({"status": "ACCEPTED", "receiptRef": None}, "DmfA", "Q1 2026")
    assert "receipt not recorded" in status and warnings                 # never "filed" without a receipt
    assert bsf.filing_status({"status": "ACCEPTED", "receiptRef": "R-1"}, "DmfA", "Q1 2026")[2] == []

    assert bsf.rule_due("274", 2026, 12) == date(2027, 1, 15)
    assert bsf.rule_due("DMFA", 2026, 4) == date(2027, 1, 31) and bsf.rule_due("DMFA", 2026, 1) == date(2026, 4, 30)
    assert bsf.rule_due("325_10", 2027) == date(2028, 2, 29)
    due, sourced = service._be_form_due(w.db, "FINPROF", "2026-03", bsf.rule_due("274", 2026, 3))
    assert due == date(2026, 4, 15) and not sourced and bsf.due_note(sourced)[0]["code"] == "DUE_DATE_FROM_RULE"


def test_belgium_due_dates_are_seeded_once_without_a_source(db):
    from scripts import seed_statutory_report_templates as seed

    rows = seed.be_filing_calendar_2026_2027()
    assert len(rows) == 2 * (12 * 2 + 4 * 2 + 2)
    assert ("BE_274", "2026-03", "March 2026", date(2026, 4, 15)) in rows
    assert ("BE_DMFA", "2026Q4", "Q4 2026 (October - December)", date(2027, 1, 31)) in rows
    from app.modules.payroll.models import StatutoryFilingCalendar

    seed.seed_belgium(db)
    first = db.query(StatutoryFilingCalendar).filter_by(jurisdiction_country="BE").count()
    seed.seed_belgium(db)
    assert db.query(StatutoryFilingCalendar).filter_by(jurisdiction_country="BE").count() == first == len(rows)
    # No source document: the Belgium filing pipeline does not use a date until a Super Admin attaches its source.
    assert {r.source_document_id for r in db.query(StatutoryFilingCalendar).filter_by(jurisdiction_country="BE")} == {None}
    assert _bf().due_on(db, "FINPROF", "2026-03") == (None, _bf().UNSOURCED)


def _active_be_form(db, report_type):
    from app.modules.payroll import service
    from scripts.seed_statutory_report_templates import BE_FORM_YEAR, _be_form_templates, _seed_template
    from tests.test_report_templates import _make_user

    (key, t), = [(k, v) for k, v in _be_form_templates().items() if v["report_type"] == report_type]
    template = _seed_template(db, template_key=key, name=t["name"], report_type=report_type, country="BE",
                              reporting_year=BE_FORM_YEAR, document_scope=t["scope"], components=t["components"])
    creator = _make_user(db, f"creator_{report_type.lower()}@test.example.com")
    approver = _make_user(db, f"approver_{report_type.lower()}@test.example.com")
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def _form_section(report, key):
    return next(s for s in report.rendered_data["formSections"] if s["key"] == key)


def _ledger_total(w, *accumulators):
    from app.modules.payroll.models import PayrollBeAccumulatorEntry

    return sum(float(e.amount) for e in w.db.query(PayrollBeAccumulatorEntry).filter(
        PayrollBeAccumulatorEntry.organization_id == w.org, PayrollBeAccumulatorEntry.accumulator.in_(accumulators)))


# ── Belgium forms P2: withholding register and form 274 ──────────────────────
def test_belgium_withholding_register_and_274_show_what_payroll_withheld(world):
    from app.modules.payroll import service

    w = world
    _approve(w, _run(w))
    withheld = _ledger_total(w, "WITHHOLDING", "WITHHOLDING_EXCEPTIONAL")
    assert withheld > 0

    register = service.generate_be_wht_register(w.db, w.org, _active_be_form(w.db, "BE_WHT_REGISTER").id, 2026, 3,
                                                actor_id=w.a)
    table = _form_section(register, "employees")["rows"]
    assert [r["employeeName"] for r in table] == ["White Collar", "Total"]
    assert table[0]["withheld"] == pytest.approx(withheld) and table[-1]["withheld"] == pytest.approx(withheld)
    assert register.rendered_data["employerTotals"]["total_withholding"] == pytest.approx(withheld)
    codes = {v["code"] for v in register.rendered_data["validation"]}
    assert "BE_NISS_MISSING" in codes and "DUE_DATE_FROM_RULE" in codes
    assert register.rendered_data["dueDate"] == "2026-04-15"

    template = _active_be_form(w.db, "BE_274")
    form = service.generate_be_274(w.db, w.org, template.id, 2026, 3, actor_id=w.a)
    rows = {r["key"]: r["value"] for r in _form_section(form, "status")["rows"]}
    assert rows["amountDue"] == pytest.approx(withheld) and rows["filing"] == "Not filed"
    assert rows["paid"] == "Not recorded"
    fixes = {v["code"]: v.get("fix") for v in form.rendered_data["validation"]}
    assert fixes["BE_FILING_NOT_BUILT"] == "filings"
    assert fixes["BE_WHT_FREQUENCY_UNKNOWN"] == "compliance"     # form incomplete until recorded
    total = _form_section(form, "declaration")["rows"][-1]
    assert total["total"] and total["withheld"] == pytest.approx(withheld)

    _registration(w).withholding_declaration_frequency = "MONTHLY"
    w.db.commit()
    _bf().build_be_withholding(w.db, w.org, "2026-03", None, w.a)          # prepared under Filings & settlement
    w.db.commit()
    again = service.generate_be_274(w.db, w.org, template.id, 2026, 3, actor_id=w.a)
    rows = {r["key"]: r["value"] for r in _form_section(again, "status")["rows"]}
    assert rows["filing"].startswith("Prepared") and rows["receipt"] == "Not recorded"   # never "filed" without receipt
    assert "BE_FORM_FILING_NOT_SENT" in {v["code"] for v in again.rendered_data["validation"]}
    assert rows["paid"] == 0 and rows["outstanding"] == pytest.approx(withheld)
    assert "BE_PAYMENT_NOT_RECORDED" in {v["code"] for v in again.rendered_data["validation"]}
    w.db.refresh(form)
    assert form.status == "Superseded"                                    # the same month generated again replaces it

    empty = service.generate_be_274(w.db, w.org, template.id, 2026, 5, actor_id=w.a)
    assert "BE_NO_APPROVED_PAYROLL" in {v["code"] for v in empty.rendered_data["validation"]}


# ── Belgium forms P3: 281.10 per employee and 325.10 ─────────────────────────
def test_belgium_281_10_and_325_10_follow_the_ledger_and_belcotax(world):
    from app.modules.payroll import service

    w = world
    _approve(w, _run(w))
    withheld = _ledger_total(w, "WITHHOLDING", "WITHHOLDING_EXCEPTIONAL")
    onss = _ledger_total(w, "ONSS_EMPLOYEE")

    template = _active_be_form(w.db, "BE_281_10")
    fiche = service.generate_be_281_10(w.db, w.org, template.id, w.employee.id, "2026", actor_id=w.a)
    rows = {r["key"]: r["value"] for s in fiche.rendered_data["formSections"] for r in s["rows"]
            if s["kind"] == "rows"}
    assert rows["withholding"] == pytest.approx(withheld) and rows["onssEmployee"] == pytest.approx(onss)
    assert rows["gross"] == pytest.approx(1000) and rows["fiche"] == "Not filed" and rows["version"] == "-"
    assert fiche.rendered_data["employees"][0]["values"]["withholding"] == pytest.approx(withheld)
    assert fiche.rendered_data["dueDate"] == "2027-02-28"
    codes = {v["code"] for v in fiche.rendered_data["validation"]}
    assert {"BE_BOX_CODES_PENDING", "BE_FILING_NOT_BUILT"} <= codes

    _bf().build_be_belcotax(w.db, w.org, 2026, None, w.a, today=date(2027, 1, 10))   # prepared after the year
    w.db.commit()
    fiche = service.generate_be_281_10(w.db, w.org, template.id, w.employee.id, "2026", actor_id=w.a)
    rows = {r["key"]: r["value"] for s in fiche.rendered_data["formSections"] for r in s["rows"]
            if s["kind"] == "rows"}
    assert rows["fiche"].startswith("Prepared") and rows["version"] == "Version 1 (original)"

    summary_template = _active_be_form(w.db, "BE_325_10")
    summary = service.generate_be_325_10(w.db, w.org, summary_template.id, 2026, actor_id=w.a)
    control = {r["key"]: r["value"] for r in _form_section(summary, "control")["rows"]}
    assert control["fiches"] == 1 and control["withholding"] == pytest.approx(withheld)
    assert control["belcotax"] == "1 prepared"
    march = next(r for r in _form_section(summary, "months")["rows"] if r["month"] == "March 2026")
    assert march["withheld"] == pytest.approx(withheld) and march["declared"] == "Not filed"
    assert "BE_274_NOT_FILED" in {v["code"] for v in summary.rendered_data["validation"]}

    _registration(w).withholding_declaration_frequency = "MONTHLY"
    w.db.commit()
    filing, _obligations = _bf().build_be_withholding(w.db, w.org, "2026-03", None, w.a)
    filing.payload = {**filing.payload, "totalWithheld": "1.00"}            # a 274 that differs from payroll
    w.db.commit()
    summary = service.generate_be_325_10(w.db, w.org, summary_template.id, 2026, actor_id=w.a)
    march = next(r for r in _form_section(summary, "months")["rows"] if r["month"] == "March 2026")
    assert march["declared"] == "1.00"
    diff = [v for v in summary.rendered_data["validation"] if v["code"] == "BE_325_274_DIFFERENCE"]
    assert diff and diff[0]["fix"] == "filings"


# ── Belgium forms P4: employee ONSS, employer ONSS, special contributions ───
def test_belgium_onss_forms_show_the_declared_contributions(world):
    from app.modules.payroll import service

    w = world
    _approve(w, _run(w))
    employee_onss = _ledger_total(w, "ONSS_EMPLOYEE")
    base = _ledger_total(w, "ONSS_EMPLOYEE_BASE")

    emp = service.generate_be_onss_employee(w.db, w.org, _active_be_form(w.db, "BE_ONSS_EMPLOYEE").id, 2026, 3,
                                            actor_id=w.a)
    row = _form_section(emp, "employees")["rows"][0]
    assert row["employeeOnss"] == pytest.approx(employee_onss) and row["base"] == pytest.approx(base)
    assert row["basis"] == "Standard" and row["workerClass"] == "White-collar"
    assert row["contribution"] == pytest.approx(employee_onss + row["socialWorkBonus"])
    assert emp.rendered_data["dueDate"] == "2026-04-05"

    er = service.generate_be_onss_employer(w.db, w.org, _active_be_form(w.db, "BE_ONSS_EMPLOYER").id, 2026, 3,
                                           actor_id=w.a)
    row = _form_section(er, "employees")["rows"][0]
    from app.modules.payroll.models import PayslipItem
    from app.modules.payroll import belgium_service as be

    item = w.db.query(PayslipItem).filter_by(employee_id=w.employee.id).one()
    snap = be.be_snapshot_facts(w.db, (PayslipItem.id == item.id,), total="be_employer_total",
                                lines="be_onss_employer")[0]
    assert row["employerTotal"] == pytest.approx(float(snap.total))
    assert row["basic"] == pytest.approx(float(snap.lines["BASE"]))
    assert row["holidayFund"] == 0                                         # white-collar: no 5.57% quarterly
    codes = {v["code"]: v.get("fix") for v in er.rendered_data["validation"]}
    assert codes.get("BE_JOINT_COMMITTEE_MISSING", "employee") == "employee"

    special = service.generate_be_special_contributions(
        w.db, w.org, _active_be_form(w.db, "BE_SPECIAL_CONTRIBUTIONS").id, 2026, 3, actor_id=w.a)
    lines = {r["line"]: r["amount"] for r in _form_section(special, "contributions")["rows"]}
    assert lines["Wage moderation (employer)"] == pytest.approx(float(snap.lines.get("WAGE_MODERATION") or 0))
    assert _form_section(special, "bssc")["rows"][0]["value"] == "Not calculated by payroll"   # never 0
    assert "BE_BSSC_NOT_CALCULATED" in {v["code"] for v in special.rendered_data["validation"]}


def test_belgium_onss_employee_shows_the_increased_base_for_blue_collar():
    from app.modules.payroll import belgium_statutory_forms as bsf

    row = {"employeeId": 1, "employeeName": "Blue Collar", "identifierMasked": "XX.XX.XX-XXX.XX",
           "workerCategory": "MANUAL", "manual": True, "gross": 3000,
           "ledger": {"ONSS_EMPLOYEE_BASE": 3240, "ONSS_EMPLOYEE": 423.47, "WORK_BONUS_SOCIAL": 0}}
    built = bsf.onss_employee_sections([row], "March 2026")
    table = built["formSections"][0]["rows"]
    assert table[0]["basis"] == "Blue-collar (increased base)" and table[0]["base"] == 3240   # as payroll declared it
    assert table[0]["workerClass"] == "Blue-collar" and table[-1]["total"] and built["warnings"] == []


# ── Belgium forms P5: DmfA, ONSS payment, holiday contribution ──────────────
def test_belgium_dmfa_and_onss_payment_follow_the_quarter(world):
    from app.modules.payroll import service

    w = world
    _approve(w, _run(w))
    employee = _ledger_total(w, "ONSS_EMPLOYEE")

    dmfa_template = _active_be_form(w.db, "BE_DMFA")
    dmfa = service.generate_be_dmfa(w.db, w.org, dmfa_template.id, 2026, 1, actor_id=w.a)
    status = {r["key"]: r["value"] for r in _form_section(dmfa, "status")["rows"]}
    assert status["employee"] == pytest.approx(employee) and status["filing"] == "Not filed"
    assert dmfa.reporting_period == "2026Q1" and dmfa.rendered_data["dueDate"] == "2026-04-30"
    assert {v["code"] for v in dmfa.rendered_data["validation"]} >= {"BE_FILING_NOT_BUILT", "BE_DMFA_CODES_PENDING"}

    filing, obligations = _bf().build_be_dmfa(w.db, w.org, "2026Q1", None, w.a)
    w.db.commit()
    assert float(filing.payload["totals"]["onssDue"]) == pytest.approx(status["due"])    # same figure as Compliances
    pay_template = _active_be_form(w.db, "BE_ONSS_PAYMENT")
    payment = service.generate_be_onss_payment(w.db, w.org, pay_template.id, 2026, 1, actor_id=w.a)
    q1 = next(r for r in _form_section(payment, "quarters")["rows"] if r["selected"])
    assert q1["liability"] == pytest.approx(status["due"]) and q1["paid"] == 0 and q1["status"] == "Due"
    assert [r["status"] for r in _form_section(payment, "quarters")["rows"]][1:] == ["Nothing due"] * 3
    assert "BE_PAYMENT_NOT_RECORDED" in {v["code"] for v in payment.rendered_data["validation"]}

    _bf().record_be_obligation_payment(w.db, w.org, obligations[0].id,
                                       {"amount": str(obligations[0].amount_due), "reference": "BANK-Q1",
                                        "paidOn": "2026-04-20"}, w.a)
    w.db.commit()
    payment = service.generate_be_onss_payment(w.db, w.org, pay_template.id, 2026, 1, actor_id=w.a)
    q1 = next(r for r in _form_section(payment, "quarters")["rows"] if r["selected"])
    assert q1["status"] == "Paid" and q1["outstanding"] == 0
    assert _form_section(payment, "payments")["rows"][0]["reference"] == "BANK-Q1"
    assert not {"BE_PAYMENT_NOT_RECORDED", "BE_PAYMENT_SHORT"} & {v["code"] for v in payment.rendered_data["validation"]}


def test_belgium_holiday_contribution_is_for_blue_collar_workers_only(world):
    from app.modules.payroll import belgium_statutory_forms as bsf
    from app.modules.payroll import service

    w = world
    _approve(w, _run(w))
    report = service.generate_be_holiday_contribution(
        w.db, w.org, _active_be_form(w.db, "BE_HOLIDAY_CONTRIBUTION").id, 2026, actor_id=w.a)
    assert _form_section(report, "workers")["rows"] == []                 # the only worker is white-collar
    assert "BE_NO_BLUE_COLLAR" in {v["code"] for v in report.rendered_data["validation"]}
    assert report.rendered_data["dueDate"] == "2027-04-30"

    blue = {"employeeId": 7, "employeeName": "Blue Collar", "identifierMasked": "XX", "manual": True,
            "holidayFund": 180.45, "ledger": {"ONSS_MANUAL_108_BASE": 3240}}
    built = bsf.holiday_contribution_sections([blue], 2026, None)
    annual = {r["key"]: r["value"] for r in built["formSections"][1]["rows"]}
    assert annual["annual"] == "Not recorded" and annual["quarterly"] == 180.45
    assert built["warnings"][0]["fix"] == "filings"
    assert bsf.holiday_contribution_sections([blue], 2026, 999.0)["warnings"] == []


# ── Belgium forms P6: wiring, routes and form PDFs ───────────────────────────
BE_FORM_TYPES = ("BE_WHT_REGISTER", "BE_274", "BE_281_10", "BE_325_10", "BE_ONSS_EMPLOYEE", "BE_ONSS_EMPLOYER",
                 "BE_DMFA", "BE_ONSS_PAYMENT", "BE_HOLIDAY_CONTRIBUTION", "BE_SPECIAL_CONTRIBUTIONS")


def test_every_belgium_form_is_wired_end_to_end():
    from pathlib import Path

    from app.main import app
    from app.modules.payroll import service, uk_ca_form_pdf
    from scripts.seed_statutory_report_templates import _be_form_templates

    assert sorted(t["report_type"] for t in _be_form_templates().values()) == sorted(BE_FORM_TYPES)
    frontend = Path(__file__).resolve().parents[2] / "frontend" / "src"
    renderer = (frontend / "modules/payroll/Reports/templateReportRenderer.js").read_text(encoding="utf-8")
    panel = (frontend / "modules/payroll/Reports/StatutoryFormPanel.jsx").read_text(encoding="utf-8")
    for t in BE_FORM_TYPES:
        kind = service._catalog_generator("BE", t)
        assert kind.startswith("be_"), t
        assert t in service._REPORT_COMPONENTS_BY_TYPE and uk_ca_form_pdf.FORMS[t][0] == "BE", t
        assert f'"{t}"' in renderer, t
        assert f"{t}: [" in panel or kind == "be_employee_year", t
    paths = {getattr(r, "path", "") for r in app.routes}
    for slug in ("wht-register", "274", "281-10", "325-10", "onss-employee", "onss-employer", "special-contributions",
                 "dmfa", "onss-payment", "holiday-contribution"):
        assert f"/api/payroll/belgium/forms/{slug}" in paths, slug


def test_belgium_form_pdfs_print_in_euro_and_say_incomplete(world):
    from app.modules.payroll import caribbean_reports, service, uk_ca_form_pdf

    w = world
    _approve(w, _run(w))
    form = service.generate_be_274(w.db, w.org, _active_be_form(w.db, "BE_274").id, 2026, 3, actor_id=w.a)
    assert caribbean_reports.is_incomplete(form.rendered_data["validation"])     # withholding frequency missing
    pdf = uk_ca_form_pdf.uk_ca_form_pdf_bytes(w.db, w.org, form)
    assert pdf[:4] == b"%PDF" and len(pdf) > 2000 and uk_ca_form_pdf._SYMBOLS["BE"] == "€"
    fiche = service.generate_be_281_10(w.db, w.org, _active_be_form(w.db, "BE_281_10").id, w.employee.id, "2026",
                                       actor_id=w.a)
    pdf = uk_ca_form_pdf.uk_ca_form_pdf_bytes(w.db, w.org, fiche)
    assert pdf[:4] == b"%PDF" and NISS.encode() not in pdf
