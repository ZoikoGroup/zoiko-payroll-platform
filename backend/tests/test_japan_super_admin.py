"""Japan Super Admin pack-data entry (japan_super_admin.py): the import path for the authority tables, the REVIEW earning
classifications, the jp_* scalars, the progress view and the maker-checker. EVERY number here is SYNTHETIC test data in the
throwaway test DB (never a statutory value). Lazy imports only (tests/conftest.py explains why)."""
import csv
import io
from datetime import date

import pytest

MAKER, CHECKER = 41, 42


@pytest.fixture()
def pack(db):
    from app.modules.payroll.japan_service import seed_japan_pack

    return seed_japan_pack(db)


def _csv(table, rows, *, headers=None):
    from app.modules.payroll import japan_super_admin as jsa

    spec = jsa.table_spec(table)
    heads = headers or jsa.template_headers(spec)[:-1]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(heads)
    for row in rows:
        writer.writerow([row.get(h, "") for h in heads])
    return out.getvalue().encode("utf-8")


def _import(db, pack, table, rows, *, dry_run=True, ref="S1", actor=MAKER, headers=None, **kw):
    from app.modules.payroll import japan_super_admin as jsa

    return jsa.import_table(db, pack.id, table, _csv(table, rows, headers=headers), "t.csv", source_ref=ref,
                            source_note="synthetic test page", reason="synthetic test import", actor_id=actor,
                            dry_run=dry_run, **kw)


def _wht(dep="0", lo="0", hi="1000", amt="10", col="PRIMARY"):
    return {"tax_column": col, "dependants": dep, "pay_from": lo, "pay_to": hi, "tax_amount": amt}


def _messages(report):
    return [f"{e['row']}:{e['column']}:{e['message']}" for e in report["errors"]]


# ── templates ───────────────────────────────────────────────────────────────
def test_every_table_has_a_template_with_exactly_the_engine_columns_and_a_fake_example_that_cannot_be_imported(db, pack):
    from app.modules.payroll import japan_super_admin as jsa

    assert set(jsa.tables()) == {"JP_WHT_MONTHLY", "JP_WHT_CMP_EID", "JP_WHT_CMP_RATE", "JP_WHT_BONUS", "JP_YEA_EID",
                                 "JP_YEA_BASIC", "JP_YEA_SPOUSE", "JP_YEA_DEPENDANT", "JP_YEA_LIFE_INS", "JP_YEA_RATE",
                                 "JP_SMR_GRADE", "JP_HEALTH_RATE", "JP_MIN_WAGE", "JP_HOLIDAY"}
    for table, spec in jsa.tables().items():
        for fmt in ("csv", "xlsx"):
            name, data, _media = jsa.import_template(table, fmt)
            assert name.startswith("japan_") and name.endswith(fmt)
            report = jsa.import_table(db, pack.id, table, data, name, source_ref=spec.sources[0], source_note="p1",
                                      reason="r", actor_id=MAKER, dry_run=True)
            assert report["fatal"] == [] and report["importable"] is False, table
            assert any("example row" in e["message"] for e in report["errors"]), (table, fmt)
    wht = jsa.table_spec("JP_WHT_MONTHLY")
    assert jsa.template_headers(wht) == ["tax_column", "dependants", "pay_from", "pay_to", "tax_amount", "note"]


def test_the_template_example_cannot_be_forced_through_a_real_import(db, pack):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_super_admin as jsa

    _name, data, _m = jsa.import_template("JP_MIN_WAGE", "csv")
    with pytest.raises(BadRequestException, match="Nothing was imported"):
        jsa.import_table(db, pack.id, "JP_MIN_WAGE", data, "x.csv", source_ref="S15", source_note="p", reason="r",
                         actor_id=MAKER, dry_run=False)


# ── validation ──────────────────────────────────────────────────────────────
def test_a_gap_between_bands_is_named(db, pack):
    report = _import(db, pack, "JP_WHT_MONTHLY", [_wht(lo="0", hi="1000"), _wht(lo="1500", hi="2000")])
    assert not report["importable"]
    assert any("gap between 1000" in m for m in _messages(report))


def test_overlapping_bands_are_named(db, pack):
    report = _import(db, pack, "JP_WHT_MONTHLY", [_wht(lo="0", hi="1000"), _wht(lo="900", hi="2000")])
    assert any("overlaps" in m for m in _messages(report))


def test_an_open_ended_band_must_be_last(db, pack):
    report = _import(db, pack, "JP_WHT_MONTHLY", [_wht(lo="0", hi=""), _wht(lo="1000", hi="2000")])
    assert any("open-ended" in m for m in _messages(report))


def test_contiguous_bands_per_column_and_dependants_are_independent_sets(db, pack):
    rows = [_wht(dep="0", lo="0", hi="1000"), _wht(dep="0", lo="1000", hi=""),
            _wht(dep="1", lo="0", hi="500"), _wht(dep="1", lo="500", hi=""),
            _wht(col="SECONDARY", dep="0", lo="0", hi="")]
    report = _import(db, pack, "JP_WHT_MONTHLY", rows)
    assert report["errors"] == [] and report["importable"] and report["validRows"] == 5


@pytest.mark.parametrize("row,fragment", [
    (_wht(col="TERTIARY"), "must be one of PRIMARY, SECONDARY"),
    (_wht(col="丙"), "must be one of PRIMARY, SECONDARY"),
    (_wht(dep="8"), "between 0 and 7"),
    (_wht(dep="x"), "whole number"),
    (_wht(amt="-1"), "cannot be negative"),
    (_wht(amt="1.234"), "decimal places"),
    (_wht(amt=""), "is required"),
    (_wht(lo="1000", hi="1000"), "greater than the band's lower bound"),
])
def test_bad_values_name_their_row_and_column(db, pack, row, fragment):
    report = _import(db, pack, "JP_WHT_MONTHLY", [row])
    assert not report["importable"]
    assert any(fragment in m and m.startswith("2:") for m in _messages(report)), _messages(report)


def test_bad_prefecture_and_dates_are_refused(db, pack):
    bad = _import(db, pack, "JP_MIN_WAGE", [{"prefecture": "48", "hourly_minimum": "1", "effective_from": "2026-01-01"},
                                             {"prefecture": "AB", "hourly_minimum": "1", "effective_from": "2026-01-01"},
                                             {"prefecture": "13", "hourly_minimum": "1", "effective_from": "2026/01/01"},
                                             {"prefecture": "14", "hourly_minimum": "1", "effective_from": "2026-05-01",
                                              "effective_to": "2026-04-01"}], ref="S15")
    messages = _messages(bad)
    assert any("01-47" in m and m.startswith("2:") for m in messages)
    assert any("01-47" in m and m.startswith("3:") for m in messages)
    assert any("YYYY-MM-DD" in m and m.startswith("4:") for m in messages)
    assert any("cannot be before effective_from" in m and m.startswith("5:") for m in messages)


def test_kyokai_needs_a_jis_code_and_a_society_takes_its_own_code(db, pack):
    report = _import(db, pack, "JP_HEALTH_RATE", [
        {"insurer_type": "KYOKAI_KENPO", "prefecture_or_insurer_code": "99", "rate_pct": "1", "effective_from": "2026-03-01"},
        {"insurer_type": "HEALTH_INSURANCE_SOCIETY", "prefecture_or_insurer_code": "SOC-1", "rate_pct": "1", "effective_from": "2026-03-01"},
    ], ref="S10")
    assert [m for m in _messages(report) if m.startswith("2:")] and not [m for m in _messages(report) if m.startswith("3:")]


def test_unknown_or_missing_columns_are_fatal(db, pack):
    wrong = _import(db, pack, "JP_WHT_MONTHLY", [_wht()], headers=["tax_column", "dependants", "pay_from", "pay_to", "mystery"])
    assert wrong["fatal"] and "unknown column" in wrong["fatal"][0] or "missing" in " ".join(wrong["fatal"])
    assert not wrong["importable"]


def test_a_rate_over_100_percent_and_a_bonus_secondary_with_dependants_are_refused(db, pack):
    report = _import(db, pack, "JP_WHT_BONUS", [
        {"tax_column": "PRIMARY", "dependants": "0", "prior_month_from": "0", "prior_month_to": "", "rate_pct": "100.01"},
        {"tax_column": "SECONDARY", "dependants": "2", "prior_month_from": "0", "prior_month_to": "", "rate_pct": "1"},
        {"tax_column": "PRIMARY", "dependants": "", "prior_month_from": "0", "prior_month_to": "", "rate_pct": "1"},
    ])
    text = " | ".join(_messages(report))
    assert "too large" in text and "must be empty for the SECONDARY" in text and "required for the PRIMARY" in text


def test_a_value_less_row_of_a_formula_free_band_table_is_refused(db, pack):
    report = _import(db, pack, "JP_WHT_CMP_EID", [{"band_from": "0", "band_to": ""}])
    assert any("fill at least one of" in m for m in _messages(report))


def test_a_duplicate_grade_and_a_repeated_start_date_are_refused(db, pack):
    smr = _import(db, pack, "JP_SMR_GRADE", [
        {"scheme": "HEALTH", "grade": "1", "remuneration_from": "0", "remuneration_to": "100", "smr_amount": "50"},
        {"scheme": "HEALTH", "grade": "1", "remuneration_from": "100", "remuneration_to": "", "smr_amount": "150"}], ref="S7")
    assert any("grade 1 appears twice" in m for m in _messages(smr))
    holiday = _import(db, pack, "JP_HOLIDAY", [{"holiday_date": "2026-01-01", "name": "A"}, {"holiday_date": "2026-01-01", "name": "B"}], ref="S14")
    assert any("already has a row" in m for m in _messages(holiday))


# ── source reference and Draft-only ─────────────────────────────────────────
def test_a_source_reference_note_and_reason_are_required_and_must_fit_the_table(db, pack):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_super_admin as jsa

    data = _csv("JP_WHT_MONTHLY", [_wht()])
    for kwargs, match in (({"source_ref": ""}, "source reference is required"), ({"source_ref": "S99"}, "source reference is required"),
                          ({"source_ref": "S3"}, "not a source for this table"), ({"source_note": " "}, "page / section"),
                          ({"reason": ""}, "change reason")):
        args = dict(source_ref="S1", source_note="p", reason="r")
        args.update(kwargs)
        with pytest.raises(BadRequestException, match=match):
            jsa.import_table(db, pack.id, "JP_WHT_MONTHLY", data, "t.csv", actor_id=MAKER, dry_run=True, **args)


def test_a_dry_run_writes_nothing_and_a_real_import_lands_in_the_draft_pack_only(db, pack):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import TaxSlab

    def count():
        return db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id, TaxSlab.rule_type == "JP_WHT_MONTHLY").count()

    assert _import(db, pack, "JP_WHT_MONTHLY", [_wht()], dry_run=True)["importable"] and count() == 0
    report = _import(db, pack, "JP_WHT_MONTHLY", [_wht(lo="0", hi="1000"), _wht(lo="1000", hi="")], dry_run=False)
    assert report["written"] == 2 and count() == 2
    row = db.query(TaxSlab).filter(TaxSlab.rule_type == "JP_WHT_MONTHLY").order_by(TaxSlab.id).first()
    assert (row.tax_column, row.tax_table_number, str(row.flat_amount), row.organization_id, row.jurisdiction_country) == \
        ("PRIMARY", "0", "10.00", None, "JP")
    assert row.source_document_id is not None and "S1" in row.rate_label
    pack.status = "Approved"
    db.flush()
    with pytest.raises(BadRequestException, match="Draft pack only"):
        _import(db, pack, "JP_WHT_MONTHLY", [_wht(dep="3")], dry_run=False)


def test_importing_the_same_file_twice_is_refused_as_overlapping(db, pack):
    _import(db, pack, "JP_WHT_MONTHLY", [_wht()], dry_run=False)
    again = _import(db, pack, "JP_WHT_MONTHLY", [_wht()])
    assert not again["importable"] and any("overlaps" in m for m in _messages(again))


def test_an_xlsx_import_reads_the_template_sheet(db, pack):
    from openpyxl import Workbook

    from app.modules.payroll import japan_super_admin as jsa

    wb = Workbook()
    ws = wb.active
    ws.title = "Instructions"
    sheet = wb.create_sheet("JP_MIN_WAGE")
    sheet.append(["prefecture", "hourly_minimum", "effective_from", "effective_to", "note"])
    sheet.append(["13", 1000.5, date(2026, 1, 1), None, ""])
    buf = io.BytesIO()
    wb.save(buf)
    report = jsa.import_table(db, pack.id, "JP_MIN_WAGE", buf.getvalue(), "m.xlsx", source_ref="S15", source_note="p", reason="r",
                              actor_id=MAKER, dry_run=False)
    assert report["written"] == 1


# ── maker-checker ───────────────────────────────────────────────────────────
def test_the_importer_cannot_approve_the_pack_and_another_super_admin_can(db, pack):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    _import(db, pack, "JP_WHT_MONTHLY", [_wht()], dry_run=False, actor=MAKER)
    with pytest.raises(BadRequestException, match="maker-checker"):
        service.set_jurisdiction_pack_approver(db, pack.id, actor_id=MAKER)
    approved = service.set_jurisdiction_pack_approver(db, pack.id, actor_id=CHECKER)
    assert approved.approved_by_id == CHECKER and approved.status == "Approved"


def test_a_change_after_approval_clears_it_and_the_checker_who_edits_cannot_re_approve(db, pack):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_super_admin as jsa, service

    _import(db, pack, "JP_WHT_MONTHLY", [_wht()], dry_run=False, actor=MAKER)
    service.set_jurisdiction_pack_approver(db, pack.id, actor_id=CHECKER)
    row = next(r for r in jsa.earning_classes(db, pack.id)["rows"] if not r["locked"])
    pack.status = "Draft"                                    # an approved pack goes back to Draft to be edited
    db.flush()
    jsa.set_earning_class(db, row["id"], {"treatment": "INCLUDED", "sourceRef": "S1", "reason": "synthetic"}, CHECKER)
    assert pack.approved_by_id is None and pack.status == "Draft"
    with pytest.raises(BadRequestException, match="maker-checker"):
        service.set_jurisdiction_pack_approver(db, pack.id, actor_id=CHECKER)
    with pytest.raises(BadRequestException, match="maker-checker"):
        service.set_jurisdiction_pack_approver(db, pack.id, actor_id=MAKER)
    assert service.set_jurisdiction_pack_approver(db, pack.id, actor_id=99).approved_by_id == 99


def test_every_import_is_audited_with_source_and_checksum(db, pack):
    from app.modules.payroll.models import TaxConfigurationAudit as A

    _import(db, pack, "JP_WHT_MONTHLY", [_wht()], dry_run=False)
    audit = db.query(A).filter(A.entity_type == "jp_statutory_table").one()
    assert audit.actor_id == MAKER and audit.new_value["sourceRef"] == "S1" and len(audit.new_value["sha256"]) == 64
    assert audit.reason == "synthetic test import"


# ── earning classification ──────────────────────────────────────────────────
def test_the_review_rows_are_editable_and_the_five_decided_rows_are_locked(db, pack):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_super_admin as jsa

    view = jsa.earning_classes(db, pack.id)
    locked = [r for r in view["rows"] if r["locked"]]
    assert len(view["rows"]) == 30 and len(locked) == 5 and view["reviewCount"] == 25
    assert {(r["obligation"], r["component"]) for r in locked} == {("WHT", "SALARY"), ("WHT", "BONUS"), ("SI", "SALARY"),
                                                                   ("SI", "BONUS"), ("EI", "SALARY")}
    with pytest.raises(BadRequestException, match="decided by the specification"):
        jsa.set_earning_class(db, locked[0]["id"], {"treatment": "EXCLUDED", "sourceRef": "S1", "reason": "x"}, MAKER)
    ot_salary = next(r for r in view["rows"] if (r["obligation"], r["component"]) == ("OT_BASE", "SALARY"))
    jsa.set_earning_class(db, ot_salary["id"], {"treatment": "included", "sourceRef": "S14", "reason": "synthetic"}, MAKER)
    after = jsa.earning_classes(db, pack.id)
    assert next(r for r in after["rows"] if r["id"] == ot_salary["id"])["treatment"] == "INCLUDED" and after["reviewCount"] == 24


def test_an_earning_class_change_needs_a_source_a_reason_and_an_allowed_treatment(db, pack):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_super_admin as jsa

    rows = {(r["obligation"], r["component"]): r for r in jsa.earning_classes(db, pack.id)["rows"]}
    salary, ei_bonus = rows[("OT_BASE", "SALARY")], rows[("EI", "BONUS")]
    for payload, match in (({"treatment": "INCLUDED", "reason": "r"}, "source reference is required"),
                           ({"treatment": "INCLUDED", "sourceRef": "S14"}, "change reason"),
                           ({"treatment": "BONUS_PATH", "sourceRef": "S14", "reason": "r"}, "not allowed"),
                           ({"treatment": "MAYBE", "sourceRef": "S14", "reason": "r"}, "not allowed")):
        with pytest.raises(BadRequestException, match=match):
            jsa.set_earning_class(db, salary["id"], payload, MAKER)
    with pytest.raises(BadRequestException, match="not allowed"):
        jsa.set_earning_class(db, ei_bonus["id"], {"treatment": "BONUS_PATH", "sourceRef": "S13", "reason": "r"}, MAKER)
    jsa.set_earning_class(db, ei_bonus["id"], {"treatment": "EXCLUDED", "sourceRef": "S13", "reason": "r"}, MAKER)


# ── scalars ─────────────────────────────────────────────────────────────────
def _scalar(db, pack, key):
    from app.modules.payroll import japan_super_admin as jsa

    return next(r for r in jsa.scalar_rows(db, pack.id)["rows"] if r["key"] == key)


def test_a_scalar_cannot_be_saved_without_a_source_or_with_a_value_the_engine_would_not_read(db, pack):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_super_admin as jsa

    rounding = _scalar(db, pack, "jp_wht_rounding")
    assert rounding["textValue"] == "PENDING_G1" and rounding["notConfigured"]
    with pytest.raises(BadRequestException, match="source reference is required"):
        jsa.set_scalar(db, rounding["id"], {"textValue": "HALF_DOWN", "reason": "r"}, MAKER)
    with pytest.raises(BadRequestException, match="must be one of"):
        jsa.set_scalar(db, rounding["id"], {"textValue": "WHATEVER", "sourceRef": "S1", "reason": "r"}, MAKER)
    with pytest.raises(BadRequestException, match="must be one of"):
        jsa.set_scalar(db, rounding["id"], {"textValue": "PENDING_G1", "sourceRef": "S1", "reason": "r"}, MAKER)
    with pytest.raises(BadRequestException, match="must be one of"):          # the withholding rounder cannot read HALF_DOWN
        jsa.set_scalar(db, rounding["id"], {"textValue": "HALF_DOWN", "sourceRef": "S1", "reason": "r"}, MAKER)
    jsa.set_scalar(db, rounding["id"], {"textValue": "down_100", "sourceRef": "S1", "reason": "synthetic"}, MAKER)
    assert _scalar(db, pack, "jp_wht_rounding")["textValue"] == "DOWN_100"
    assert "HALF_DOWN" in _scalar(db, pack, "jp_si_employee_share_rounding")["vocabulary"]


def test_the_policy_keys_without_an_engine_vocabulary_accept_only_not_supported(db, pack):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_super_admin as jsa

    for key in ("jp_holiday_substitute_rule", "jp_wht_due_non_business_day_rule"):
        row = _scalar(db, pack, key)
        assert row["onlyNotSupported"] and row["vocabulary"] == []
        with pytest.raises(BadRequestException, match="no engine vocabulary"):
            jsa.set_scalar(db, row["id"], {"textValue": "NEXT_BUSINESS_DAY", "sourceRef": "S14", "reason": "r"}, MAKER)
        jsa.set_scalar(db, row["id"], {"textValue": "NOT_SUPPORTED", "sourceRef": "S14", "reason": "r"}, MAKER)


def test_numeric_scalars_are_checked_by_kind(db, pack):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_super_admin as jsa

    basic = _scalar(db, pack, "jp_wht_cmp_basic_deduction")
    assert basic["notConfigured"]
    for bad in ("-1", "abc", "1.234"):
        with pytest.raises(BadRequestException):
            jsa.set_scalar(db, basic["id"], {"flatAmount": bad, "sourceRef": "S1", "reason": "r"}, MAKER)
    jsa.set_scalar(db, basic["id"], {"flatAmount": "12345", "sourceRef": "S1", "reason": "synthetic"}, MAKER)
    assert _scalar(db, pack, "jp_wht_cmp_basic_deduction")["flatAmount"] == "12345.00"
    total = _scalar(db, pack, "jp_epi_total")
    with pytest.raises(BadRequestException, match="exceed 100"):
        jsa.set_scalar(db, total["id"], {"flatAmount": "100.5", "sourceRef": "S6", "reason": "r"}, MAKER)


# ── progress ────────────────────────────────────────────────────────────────
def test_progress_reports_rows_dates_and_whether_2027_is_covered(db, pack):
    from app.modules.payroll import japan_super_admin as jsa

    start = jsa.progress(db, pack.id)
    by = {t["table"]: t for t in start["tables"]}
    assert len(by) == 14 and all(t["rows"] == 0 and not t["approved"] and not t["covers2027"] for t in by.values())
    assert start["earningClassesInReview"] == 25 and "jp_wht_cmp_basic_deduction" in start["scalarsNotConfigured"]
    _import(db, pack, "JP_WHT_MONTHLY", [_wht()], dry_run=False)
    _import(db, pack, "JP_MIN_WAGE", [{"prefecture": "13", "hourly_minimum": "1000", "effective_from": "2026-10-01"},
                                       {"prefecture": "14", "hourly_minimum": "1000", "effective_from": "2027-04-01"}],
            ref="S15", dry_run=False)
    after = {t["table"]: t for t in jsa.progress(db, pack.id)["tables"]}
    assert after["JP_WHT_MONTHLY"]["rows"] == 1 and after["JP_WHT_MONTHLY"]["datedByRow"] is False
    assert after["JP_MIN_WAGE"]["rows"] == 2 and after["JP_MIN_WAGE"]["coveredFrom"] == "2026-10-01"
    # the pack window ends 2026-12-31, so no row inside it can serve 2027, whatever its own dates
    assert not any(t["covers2027"] for t in after.values())
    assert "2027 needs a 2027 pack version" in after["JP_MIN_WAGE"]["next"]
    assert not any(t["approved"] for t in after.values())
    pack.effective_to = date(2027, 12, 31)                                   # a pack that spans 2027
    db.flush()
    spanning = {t["table"]: t for t in jsa.progress(db, pack.id)["tables"]}
    assert spanning["JP_MIN_WAGE"]["covers2027"] is True                     # open-ended 2026-10-01 row, latest start wins
    assert spanning["JP_WHT_MONTHLY"]["covers2027"] is False                 # one year's table is never carried over
    assert "2027 pack version" in spanning["JP_WHT_MONTHLY"]["next"]
    assert spanning["JP_HOLIDAY"]["next"] is None and spanning["JP_HOLIDAY"]["rows"] == 0


# ── engine reads the approved imported rows; a JP employee calculates end to end ───────────────────────────────
def test_a_jp_employee_calculates_on_the_official_tables_until_approved_imported_rows_take_over(db, pack):
    from decimal import Decimal

    from app.modules.payroll import japan_super_admin as jsa, service
    from app.modules.payroll.engine.countries import japan
    from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError
    from app.modules.payroll.models import ContributionRate, TaxSlab
    from tests.test_japan_engine import _context

    def context():
        rates = {r.component_key: r for r in db.query(ContributionRate).filter(
            ContributionRate.jurisdiction_pack_id == pack.id, ContributionRate.organization_id.is_(None)).all()}
        slabs = db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id, TaxSlab.organization_id.is_(None)).all()
        return _context(rate_map=rates, slabs=slabs)

    # Nothing entered (every table empty): skip-and-continue (2026-12-13) calculates on the official NTA method and the
    # Kyokai Kenpo table in code, and records it; the imported, approved rows below take over.
    first = japan.calculate(context())["jp_result"]
    assert first["jp_wht_branch"] == "NTA_STANDARD_PRIMARY"
    assert {"JP_WITHHOLDING_STANDARD", "JP_KYOKAI_RATE_STANDARD"} <= {f["code"] for f in first["fallbacks"]}

    _import(db, pack, "JP_WHT_MONTHLY", [{"tax_column": "PRIMARY", "dependants": "0", "pay_from": "0", "pay_to": "", "tax_amount": "5000"}],
            dry_run=False)
    _import(db, pack, "JP_HEALTH_RATE", [{"insurer_type": "KYOKAI_KENPO", "prefecture_or_insurer_code": "13", "rate_pct": "10",
                                          "effective_from": "2026-01-01"}], ref="S10", dry_run=False)
    _import(db, pack, "JP_MIN_WAGE", [{"prefecture": "13", "hourly_minimum": "1000", "effective_from": "2026-01-01"}], ref="S15",
            dry_run=False)
    rows = {(r["obligation"], r["component"]): r["id"] for r in jsa.earning_classes(db, pack.id)["rows"]}
    for (obligation, component), treatment in ((("OT_BASE", "SALARY"), "INCLUDED"), (("OT_BASE", "OVERTIME"), "EXCLUDED"),
                                               (("MIN_WAGE", "SALARY"), "INCLUDED"), (("MIN_WAGE", "OVERTIME"), "EXCLUDED")):
        src = "S14" if obligation == "OT_BASE" else "S15"
        jsa.set_earning_class(db, rows[(obligation, component)], {"treatment": treatment, "sourceRef": src, "reason": "synthetic"}, MAKER)
    for key, value in (("jp_withholding_method", "TABLES_ONLY"), ("jp_wht_rounding", "DOWN_100")):
        jsa.set_scalar(db, _scalar(db, pack, key)["id"], {"textValue": value, "sourceRef": "S1", "reason": "synthetic"}, MAKER)
    jsa.set_scalar(db, _scalar(db, pack, "jp_care_split_rule")["id"], {"textValue": "EQUAL", "sourceRef": "S12", "reason": "synthetic"}, MAKER)

    approved = service.set_jurisdiction_pack_approver(db, pack.id, actor_id=CHECKER)       # a second Super Admin
    assert approved.status == "Approved" and approved.approved_by_id == CHECKER
    result = japan.calculate(context())
    jp = result["jp_result"]
    assert result["tds"] == Decimal(5000)                                  # the imported synthetic table row
    assert jp["trace"]["withholding"]["branch"] == "TABLE"
    assert jp["jp_health_employee"] == "15000"                             # 10% total rate (imported), half to the employee
    assert jp["trace"]["tablePackId"] == pack.pack_id
