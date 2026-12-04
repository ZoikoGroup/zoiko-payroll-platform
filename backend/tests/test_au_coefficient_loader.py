"""scripts/load_au_payg_coefficients.py and the Australian pack audit in scripts/preflight_ca_au_tax_data.py.

EVERY NUMBER BELOW IS SYNTHETIC TEST DATA - NOT AN ATO FIGURE. The datasets are deliberately round formulas that prove the
loader's validation, transaction and governance behaviour; they say nothing about Schedule 1 or Schedule 8. Lazy app.* imports
(see tests/conftest.py)."""
import json
from datetime import date

import pytest

SCALES_1 = ("SCALE_1", "SCALE_2", "SCALE_3", "SCALE_5", "SCALE_6")
FAMILIES = ("STSL_CLAIMED_OR_FOREIGN", "STSL_NOT_CLAIMED")
SOURCE = "SYNTHETIC-TEST-DOC (not ATO), 2026-06-01"
ACTOR = 7                                    # SQLite does not enforce the users foreign key


def _loader():
    import scripts.load_au_payg_coefficients as loader

    return loader


def _rows(schedule, scales, bands):
    return [{"schedule": schedule, "scale": s, "min_weekly": lo, "max_weekly": hi, "coefficient_a": a, "coefficient_b": b}
            for s in scales for lo, hi, a, b in bands]


S1 = [("0", "300", "0", "0"), ("300", "800", "0.10", "30"), ("800", "", "0.30", "190")]
S8 = [("0", "500", "0", "0"), ("500", "", "0.02", "10")]


def _dataset(**kw):
    """A complete synthetic dataset: five Schedule 1 scales and both Schedule 8 families."""
    rows = _rows("SCHEDULE_1", kw.get("scales", SCALES_1), kw.get("s1", S1)) + _rows("SCHEDULE_8", kw.get("families", FAMILIES), kw.get("s8", S8))
    return rows


def _write(tmp_path, rows, name="au.json"):
    path = tmp_path / name
    path.write_text(json.dumps(rows), encoding="utf-8")
    return str(path)


def _bands(tmp_path, rows):
    return _loader().read_dataset(_write(tmp_path, rows))


@pytest.fixture()
def au_pack(db):
    from app.modules.payroll.models import JurisdictionPack

    def make(status="Draft", tax_year="2026-27", start=date(2026, 7, 1), end=date(2027, 6, 30), version="1.0"):
        pack = JurisdictionPack(pack_id="AU-2026-27-FED", jurisdiction_country="AU", pack_type="tax", version=version, status=status,
                                tax_year=tax_year, effective_from=start, effective_to=end, currency="AUD")
        db.add(pack)
        db.commit()
        db.refresh(pack)
        return pack

    return make


def _slab_count(db):
    from app.modules.payroll.models import TaxSlab

    return db.query(TaxSlab).filter(TaxSlab.rule_type.in_(["AU_PAYG_COEFFICIENT", "AU_STSL_COEFFICIENT"])).count()


def _apply(db, bands, **kw):
    kw.setdefault("confirmed", True)
    return _loader().apply_dataset(db, "AU-2026-27-FED", bands, kw.pop("source", SOURCE), kw.pop("actor_id", ACTOR), **kw)


# ── reading and file-level validation ─────────────────────────────────────

def test_a_missing_file_or_empty_dataset_reports_that_the_ato_data_is_missing(tmp_path, capsys):
    loader = _loader()
    assert loader.main([]) == 1 and "not in this repository" in capsys.readouterr().err
    with pytest.raises(loader.GridError, match="dataset is missing"):
        loader.read_dataset(_write(tmp_path, []))
    with pytest.raises(loader.GridError, match="file not found"):
        loader.read_dataset(str(tmp_path / "nope.csv"))


def test_csv_and_json_read_the_same_and_a_blank_coefficient_is_never_zero(tmp_path):
    loader = _loader()
    rows = _dataset()
    csv_path = tmp_path / "au.csv"
    csv_path.write_text("schedule,scale,min_weekly,max_weekly,coefficient_a,coefficient_b\n" + "\n".join(
        f"{r['schedule']},{r['scale']},{r['min_weekly']},{r['max_weekly']},{r['coefficient_a']},{r['coefficient_b']}" for r in rows) + "\n",
        encoding="utf-8")
    assert loader.read_dataset(str(csv_path)) == loader.read_dataset(_write(tmp_path, rows))
    broken = [dict(rows[0], coefficient_b="")] + rows[1:]
    with pytest.raises(loader.GridError, match="never read as 0"):
        loader.read_dataset(_write(tmp_path, broken, "b.json"))


def test_unknown_columns_schedules_and_numbers_are_refused(tmp_path):
    loader = _loader()
    with pytest.raises(loader.GridError, match="unknown column"):
        loader.read_dataset(_write(tmp_path, [dict(_dataset()[0], extra="1")]))
    with pytest.raises(loader.GridError, match="schedule 'SCHEDULE_9'"):
        loader.read_dataset(_write(tmp_path, [dict(_dataset()[0], schedule="SCHEDULE_9")], "c.json"))
    with pytest.raises(loader.GridError, match="is not a number"):
        loader.read_dataset(_write(tmp_path, [dict(_dataset()[0], coefficient_a="abc")], "d.json"))


def test_the_print_template_is_just_the_header(capsys):
    assert _loader().main(["--print-template"]) == 0
    assert capsys.readouterr().out.strip() == "schedule,scale,min_weekly,max_weekly,coefficient_a,coefficient_b,effective_from,effective_to"


# ── validation rules ─────────────────────────────────────────────────────

def test_a_complete_synthetic_dataset_is_valid(tmp_path):
    errors, _warnings = _loader().validate_dataset(_bands(tmp_path, _dataset()))
    assert errors == []


def test_missing_schedule_1_scale_is_reported_not_filled_with_zero(tmp_path):
    errors, _ = _loader().validate_dataset(_bands(tmp_path, _dataset(scales=("SCALE_1", "SCALE_2", "SCALE_5", "SCALE_6"))))
    assert any("SCHEDULE_1: missing scale(s) SCALE_3" in e and "incomplete" in e for e in errors)


def test_missing_schedule_8_bands_are_reported(tmp_path):
    errors, _ = _loader().validate_dataset(_bands(tmp_path, _rows("SCHEDULE_1", SCALES_1, S1)))
    assert any("SCHEDULE_8: no bands at all" in e for e in errors)
    errors, _ = _loader().validate_dataset(_bands(tmp_path, _dataset(families=("STSL_NOT_CLAIMED",))))
    assert any("SCHEDULE_8: missing scale(s) STSL_CLAIMED_OR_FOREIGN" in e for e in errors)


def test_duplicate_and_conflicting_records_are_detected(tmp_path):
    rows = _dataset()
    dup = _loader().validate_dataset(_bands(tmp_path, rows + [rows[0]]))[0]
    assert any("duplicate bands starting at 0" in e for e in dup)
    conflict = _loader().validate_dataset(_bands(tmp_path, rows + [dict(rows[0], coefficient_b="1")]))[0]
    assert any("conflicting bands starting at 0" in e for e in conflict)


@pytest.mark.parametrize("scale,message", [("SCALE_9", "unsupported scale"), ("SCALE_4", "flat percentage"), ("SCALE_WHM", "flat rate")])
def test_an_unsupported_or_flat_rate_scale_is_refused(tmp_path, scale, message):
    rows = _dataset() + [dict(_dataset()[0], scale=scale)]
    errors, _ = _loader().validate_dataset(_bands(tmp_path, rows))
    assert any(scale in e and message in e for e in errors)


@pytest.mark.parametrize("bands,message", [
    ([("10", "300", "0", "0"), ("300", "", "0.2", "1")], "must start at 0"),
    ([("0", "300", "0", "0"), ("350", "", "0.2", "1")], "gap between"),
    ([("0", "400", "0", "0"), ("300", "", "0.2", "1")], "overlap"),
    ([("0", "300", "0", "0"), ("300", "800", "0.2", "1")], "last band must be open-ended"),
    ([("0", "", "0", "0"), ("300", "", "0.2", "1")], "open-ended but is followed"),
    ([("0", "300", "0", "0"), ("300", "", "1.5", "1")], "outside 0-1"),
    ([("0", "300", "0", "0"), ("300", "", "0.2", "-1")], "negative coefficient_b"),
    ([("0", "0", "0", "0")], "not above min_weekly"),
])
def test_an_invalid_coefficient_structure_is_refused_with_the_reason(tmp_path, bands, message):
    errors, _ = _loader().validate_dataset(_bands(tmp_path, _dataset(s1=bands)))
    assert any(message in e for e in errors), errors


def test_financial_year_must_be_supported_and_well_formed(tmp_path):
    loader = _loader()
    bands = _bands(tmp_path, _dataset())
    assert any("not supported" in e for e in loader.validate_dataset(bands, "2025-26")[0])
    assert any("must look like" in e for e in loader.validate_dataset(bands, "2026/27")[0])
    assert any("consecutive" in e for e in loader.validate_dataset(bands, "2026-28")[0])
    assert loader.financial_year_bounds("2026-27") == (date(2026, 7, 1), date(2027, 6, 30))
    assert loader.financial_year_of(date(2026, 6, 30)) == "2025-26" and loader.financial_year_of(date(2026, 7, 1)) == "2026-27"


def test_row_dates_must_equal_the_financial_year(tmp_path):
    rows = _dataset()
    rows[0].update(effective_from="2026-10-01", effective_to="2027-06-30")
    errors, _ = _loader().validate_dataset(_bands(tmp_path, rows))
    assert any("effective_from 2026-10-01 is not 2026-07-01" in e and "new pack version" in e for e in errors)
    rows[0].update(effective_from="2026-07-01", effective_to="2027-06-30")
    assert _loader().validate_dataset(_bands(tmp_path, rows))[0] == []


def test_the_script_embeds_no_ato_values():
    """The only numeric literals are sanity bounds (0 and 1) and decimal-place limits."""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parent.parent / "scripts" / "load_au_payg_coefficients.py").read_text(encoding="utf-8")
    assert set(re.findall(r'Decimal\("([0-9.]+)"\)', source)) <= {"0", "1"}


# ── dry run, import, idempotence ─────────────────────────────────────────

def test_dry_run_reads_and_writes_nothing(db, au_pack, tmp_path):
    au_pack()
    info = _loader().plan(db, "AU-2026-27-FED", _bands(tmp_path, _dataset()))
    assert info["errors"] == [] and len(info["new_rows"]) == 5 * 3 + 2 * 2 and info["mode"] == "in-place"
    assert _slab_count(db) == 0


def test_a_valid_import_writes_schedule_1_and_schedule_8_with_source_audit_and_no_activation(db, au_pack, tmp_path):
    from app.modules.payroll.models import TaxConfigurationAudit, TaxSlab

    pack = au_pack()
    result = _apply(db, _bands(tmp_path, _dataset()), sha256="ab" * 32)
    assert result["written"] == 19 and _slab_count(db) == 19
    s1 = db.query(TaxSlab).filter_by(rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_2").order_by(TaxSlab.min_amount).all()
    assert [(float(r.min_amount), None if r.max_amount is None else float(r.max_amount), float(r.rate_pct), float(r.flat_amount)) for r in s1] == [
        (0, 300, 0, 0), (300, 800, 0.1, 30), (800, None, 0.3, 190)]
    s8 = db.query(TaxSlab).filter_by(rule_type="AU_STSL_COEFFICIENT", filing_status="STSL_NOT_CLAIMED").count()
    assert s8 == 2
    assert all(r.jurisdiction_pack_id == pack.id and r.organization_id is None and SOURCE in r.tax_formula
               for r in db.query(TaxSlab).filter(TaxSlab.rule_type.in_(["AU_PAYG_COEFFICIENT", "AU_STSL_COEFFICIENT"])))
    audit = db.query(TaxConfigurationAudit).filter_by(entity_type="tax_slab").all()
    assert len(audit) == 19 and all(SOURCE in a.reason and "abababababababab" in a.reason for a in audit)
    db.refresh(pack)
    assert pack.status == "Draft" and pack.approved_by_id is None             # never approved, never activated


def test_schedule_1_alone_is_refused_so_an_incomplete_schedule_is_never_loaded(db, au_pack, tmp_path):
    au_pack()
    with pytest.raises(_loader().GridError, match="SCHEDULE_8: no bands at all"):
        _apply(db, _bands(tmp_path, _rows("SCHEDULE_1", SCALES_1, S1)))
    assert _slab_count(db) == 0


def test_repeating_an_import_is_idempotent(db, au_pack, tmp_path):
    au_pack()
    bands = _bands(tmp_path, _dataset())
    assert _apply(db, bands)["written"] == 19
    second = _apply(db, bands)
    assert second["written"] == 0 and second["skipped"] == 19 and _slab_count(db) == 19


def test_a_failure_part_way_rolls_back_every_row(db, au_pack, tmp_path, monkeypatch):
    from app.modules.payroll import service

    au_pack()
    calls = {"n": 0}
    real = service.record_tax_audit

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 7:
            raise RuntimeError("simulated failure on the 7th row")
        return real(*args, **kwargs)

    monkeypatch.setattr(service, "record_tax_audit", flaky)
    with pytest.raises(RuntimeError, match="7th row"):
        _apply(db, _bands(tmp_path, _dataset()))
    assert _slab_count(db) == 0                                                 # all or none


# ── governance: confirmation, source, active packs, conflicts ──────────────

def test_an_import_needs_explicit_confirmation_a_source_and_an_actor(db, au_pack, tmp_path):
    au_pack()
    bands = _bands(tmp_path, _dataset())
    loader = _loader()
    with pytest.raises(loader.GridError, match="--confirm-verified-against-ato"):
        _apply(db, bands, confirmed=False)
    with pytest.raises(loader.GridError, match="--source"):
        _apply(db, bands, source="  ")
    with pytest.raises(loader.GridError, match="actor"):
        _apply(db, bands, actor_id=None)
    assert _slab_count(db) == 0


def test_an_active_pack_is_never_edited_and_new_version_creates_a_draft(db, au_pack, tmp_path):
    from app.modules.payroll.models import JurisdictionPack

    active = au_pack(status="Active")
    bands = _bands(tmp_path, _dataset())
    with pytest.raises(_loader().GridError, match="not editable in place"):
        _apply(db, bands)
    assert _slab_count(db) == 0
    result = _apply(db, bands, new_version="1.1")
    assert result["pack"].version == "1.1" and result["pack"].status == "Draft" and _slab_count(db) == 19
    assert db.get(JurisdictionPack, active.id).status == "Active"             # the live pack is untouched and stays Active


def test_existing_different_rows_are_never_silently_overwritten(db, au_pack, tmp_path):
    au_pack()
    _apply(db, _bands(tmp_path, _dataset()))
    changed = _bands(tmp_path, _dataset(s1=[("0", "300", "0", "0"), ("300", "800", "0.11", "31"), ("800", "", "0.31", "191")]))
    info = _loader().plan(db, "AU-2026-27-FED", changed)
    assert info["conflicts"] and any("never overwritten silently" in e for e in info["errors"])
    with pytest.raises(_loader().GridError, match="never overwritten silently"):
        _apply(db, changed)
    assert _slab_count(db) == 19


def test_replace_draft_rows_replaces_with_an_audited_delete_but_not_on_an_active_pack(db, au_pack, tmp_path):
    from app.modules.payroll.models import TaxConfigurationAudit, TaxSlab

    pack = au_pack()
    _apply(db, _bands(tmp_path, _dataset()))
    changed = _bands(tmp_path, _dataset(s1=[("0", "300", "0", "0"), ("300", "800", "0.11", "31"), ("800", "", "0.31", "191")]))
    result = _apply(db, changed, replace_draft_rows=True)
    assert result["replaced"] == 15 and _slab_count(db) == 19
    assert float(db.query(TaxSlab).filter_by(rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_1", min_amount=300).one().rate_pct) == 0.11
    assert db.query(TaxConfigurationAudit).filter_by(action="delete").count() == 15
    pack.status = "Active"
    db.commit()
    with pytest.raises(_loader().GridError, match="not editable in place"):
        _apply(db, _bands(tmp_path, _dataset()), replace_draft_rows=True)


def test_pack_financial_year_and_dates_must_match(db, au_pack, tmp_path):
    au_pack(tax_year="2025-26")
    info = _loader().plan(db, "AU-2026-27-FED", _bands(tmp_path, _dataset()))
    assert any("tax year '2025-26', not 2026-27" in e for e in info["errors"])
    with pytest.raises(_loader().GridError, match="incorrect financial-year"):
        _apply(db, _bands(tmp_path, _dataset()))
    assert _slab_count(db) == 0


def test_pack_with_the_wrong_effective_dates_is_refused(db, au_pack, tmp_path):
    au_pack(start=date(2026, 10, 1))
    info = _loader().plan(db, "AU-2026-27-FED", _bands(tmp_path, _dataset()))
    assert any("invalid effective dates" in e for e in info["errors"])


def test_coefficients_the_database_would_round_are_refused(db, au_pack, tmp_path, monkeypatch):
    """flat_amount is numeric(10,2) today; the ATO's b has 4 decimals. The loader reads the real column scale and refuses
    rather than store rounded official coefficients. (Synthetic 4-decimal b below.)"""
    loader = _loader()
    au_pack()
    four_dp = _bands(tmp_path, _dataset(s1=[("0", "300", "0", "0"), ("300", "800", "0.1000", "30.1234"), ("800", "", "0.3000", "190.4321")]))
    assert loader.column_scales(db)["flat_amount"] == 2                        # the schema today
    info = loader.plan(db, "AU-2026-27-FED", four_dp)
    assert any("keeps 2 decimal places" in e and "ROUNDED" in e for e in info["errors"])
    with pytest.raises(loader.GridError, match="ROUNDED"):
        _apply(db, four_dp)
    assert _slab_count(db) == 0
    monkeypatch.setattr(loader, "column_scales", lambda _db: {"flat_amount": 4, "rate_pct": 4, "min_amount": 2, "max_amount": 2})
    assert loader.plan(db, "AU-2026-27-FED", four_dp)["errors"] == []          # a widened column accepts them


# ── command line ────────────────────────────────────────────────────────

def test_cli_validate_only_needs_no_database_and_reports_problems(tmp_path, capsys):
    loader = _loader()
    assert loader.main(["--file", _write(tmp_path, _dataset()), "--validate-only"]) == 0
    assert "File is valid" in capsys.readouterr().out
    incomplete = _write(tmp_path, _rows("SCHEDULE_1", SCALES_1, S1), "inc.json")
    assert loader.main(["--file", incomplete, "--validate-only"]) == 1
    assert "SCHEDULE_8: no bands at all" in capsys.readouterr().err


def test_cli_without_a_database_asks_for_one(tmp_path, monkeypatch):
    monkeypatch.delenv("PAYROLL_DATABASE_URL", raising=False)
    assert _loader().main(["--file", _write(tmp_path, _dataset())]) == 2


# ── preflight ────────────────────────────────────────────────────────────

def _au_employee(db, org_id, code, **fields):
    from decimal import Decimal

    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=org_id, employee_code=code, name=code, country_code="AU", ctc=Decimal("60000"),
                          au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=True, status="Active", **fields)
    db.add(emp)
    db.commit()
    return emp


def _preflight_report(db, *dates):
    from scripts import preflight_ca_au_tax_data as pre

    return pre.run(db.get_bind(), list(dates))


def test_preflight_reports_a_missing_pack_and_a_wrong_financial_year(db, organization, au_pack):
    from app.modules.payroll.models import CompanyComplianceDetails

    _au_employee(db, organization.id, "AU-1")
    report = _preflight_report(db, date(2026, 8, 31))
    assert any("No Active Australian federal tax pack is in force" in e for e in report["packAudit"][0]["errors"]) and report["auditErrors"] >= 1
    pack = au_pack(status="Active", tax_year="2025-26")
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country="AU", active_pack_id=pack.id))
    db.commit()
    errors = _preflight_report(db, date(2026, 8, 31))["packAudit"][0]["errors"]
    assert any("wrong financial-year assignment" in e for e in errors)


def test_preflight_reports_missing_scales_missing_stsl_and_inconsistent_data(db, organization, au_pack, tmp_path):
    from app.modules.payroll.models import CompanyComplianceDetails

    pack = au_pack(status="Active")
    # load an INCOMPLETE set straight into the active pack (as if entered by hand): Schedule 1 scales 1/2 only, no Schedule 8
    from app.modules.payroll.models import TaxSlab

    for band in _bands(tmp_path, _rows("SCHEDULE_1", ("SCALE_1", "SCALE_2"), S1)):
        db.add(TaxSlab(organization_id=None, jurisdiction_country="AU", jurisdiction_pack_id=pack.id, min_amount=band.lo, max_amount=band.hi,
                       rate_pct=band.a, flat_amount=band.b, rate_label="t", tax_formula="", rule_type=band.rule_type, filing_status=band.scale))
    db.add(TaxSlab(organization_id=None, jurisdiction_country="AU", jurisdiction_pack_id=pack.id, min_amount=0, max_amount=300, rate_pct=0,
                   flat_amount=0, rate_label="t", tax_formula="", rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_1"))     # duplicate
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country="AU", active_pack_id=pack.id))
    _au_employee(db, organization.id, "AU-LOAN", study_loan_plan="AU_HELP", study_loan_balance=1000)
    db.commit()
    report = _preflight_report(db, date(2026, 8, 31))
    errors = report["packAudit"][0]["errors"]
    assert any("missing scale(s) SCALE_3, SCALE_5, SCALE_6" in e for e in errors)
    assert any("SCHEDULE_8: no bands at all" in e for e in errors)
    assert any("duplicate bands" in e for e in errors)
    blocked = report["organizations"][0]["payDates"][0]["blocked"]
    assert any(b["scale"] == "STSL_CLAIMED_OR_FOREIGN" and "declared study loan" in b["reason"] for b in blocked)


def test_preflight_is_clean_when_the_loaded_pack_is_complete_and_read_only(db, organization, au_pack, tmp_path):
    from app.modules.payroll.models import CompanyComplianceDetails

    pack = au_pack()
    _apply(db, _bands(tmp_path, _dataset()))
    pack.status = "Active"                                     # activation is a separate, manual step (simulated here)
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country="AU", active_pack_id=pack.id))
    _au_employee(db, organization.id, "AU-LOAN", study_loan_plan="AU_HELP", study_loan_balance=1000)
    db.commit()
    before = _slab_count(db)
    report = _preflight_report(db, date(2026, 8, 31))
    assert report["packAudit"][0]["errors"] == [] and report["wouldBlock"] == 0 and report["auditErrors"] == 0
    assert _slab_count(db) == before
