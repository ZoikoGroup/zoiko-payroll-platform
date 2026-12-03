"""QA BUG-10b: scripts/load_fr_pas_neutral_grid.py (dry-run by default, governed service path, no embedded values).

Every grid below is SYNTHETIC test data, not the statutory grid. Lazy imports only (tests/conftest.py explains why)."""
import json
from datetime import date
from decimal import Decimal

import pytest

from tests.test_france_preview_blocks import _post_preview, fr  # noqa: F401  (fr is a fixture)

SOURCE = "SYNTHETIC-TEST-DOC-1, 2026-04-15"
H1 = [("0", "1500", "0"), ("1500", "3000", "5"), ("3000", None, "9")]
H2 = [("0", "1500", "0"), ("1500", "3000", "6"), ("3000", None, "10")]


def _csv(tmp_path, rows):
    path = tmp_path / "grid.csv"
    path.write_text("min_amount,max_amount,rate_pct,effective_from,effective_to\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return str(path)


def _two_windows():
    return [f"{lo},{hi or ''},{rate},2026-01-01,2026-04-30" for lo, hi, rate in H1] + \
           [f"{lo},{hi or ''},{rate},2026-05-01,2026-12-31" for lo, hi, rate in H2]


def _loader():
    import scripts.load_fr_pas_neutral_grid as loader

    return loader


# ── reading and validating the file ────────────────────────────────────────

def test_a_csv_and_a_json_grid_read_the_same(tmp_path):
    loader = _loader()
    csv_bands = loader.read_grid(_csv(tmp_path, _two_windows()))
    records = [{"min_amount": lo, "max_amount": hi, "rate_pct": rate, "effective_from": "2026-01-01", "effective_to": "2026-04-30"}
               for lo, hi, rate in H1] + [{"min_amount": lo, "max_amount": hi, "rate_pct": rate, "effective_from": "2026-05-01",
                                           "effective_to": "2026-12-31"} for lo, hi, rate in H2]
    path = tmp_path / "grid.json"
    path.write_text(json.dumps(records), encoding="utf-8")
    assert loader.read_grid(str(path)) == csv_bands and len(csv_bands) == 6


def test_a_valid_two_window_grid_passes_and_is_ordered(tmp_path):
    loader = _loader()
    windows = loader.validate_grid(loader.read_grid(_csv(tmp_path, _two_windows())), date(2026, 1, 1), date(2026, 12, 31))
    assert [(w[0], w[1]) for w in windows] == [(date(2026, 1, 1), date(2026, 4, 30)), (date(2026, 5, 1), date(2026, 12, 31))]


@pytest.mark.parametrize("rows,message", [
    (["10,1500,0", "1500,,5"], "must start at 0"),
    (["0,1500,0", "1600,,5"], "gap between"),
    (["0,1600,0", "1500,,5"], "overlap"),
    (["0,1500,0", "1500,3000,5"], "last band must be open-ended"),
    (["0,,0", "1500,,5"], "open-ended but is followed"),
    (["0,1500,0", "1500,,101"], "outside 0-100"),
    (["0,1500,-1", "1500,,5"], "outside 0-100"),
    (["0,0,0", "0,,5"], "not above min_amount"),
])
def test_a_bad_grid_is_refused_with_the_reason(tmp_path, rows, message):
    loader = _loader()
    with pytest.raises(loader.GridError, match=message):
        loader.validate_grid(loader.read_grid(_csv(tmp_path, [r + ",," for r in rows])))


def test_windows_must_sit_inside_the_pack_and_not_overlap(tmp_path):
    loader = _loader()
    inside = [f"{lo},{hi or ''},{rate},2026-01-01,2026-12-31" for lo, hi, rate in H1]
    bands = loader.read_grid(_csv(tmp_path, inside))
    with pytest.raises(loader.GridError, match="ends after the pack"):
        loader.validate_grid(bands, date(2026, 1, 1), date(2026, 6, 30))
    overlapping = [f"{lo},{hi or ''},{rate},2026-01-01,2026-05-31" for lo, hi, rate in H1] + \
                  [f"{lo},{hi or ''},{rate},2026-05-01,2026-12-31" for lo, hi, rate in H2]
    with pytest.raises(loader.GridError, match="overlap"):
        loader.validate_grid(loader.read_grid(_csv(tmp_path, overlapping)))


def test_bad_values_and_unknown_columns_are_refused(tmp_path):
    loader = _loader()
    with pytest.raises(loader.GridError, match="is not a number"):
        loader.read_grid(_csv(tmp_path, ["abc,1500,0,,"]))
    with pytest.raises(loader.GridError, match="ISO date"):
        loader.read_grid(_csv(tmp_path, ["0,1500,0,01/05/2026,"]))
    path = tmp_path / "x.csv"
    path.write_text("min,max,rate\n0,,1\n", encoding="utf-8")
    with pytest.raises(loader.GridError, match="unknown column"):
        loader.read_grid(str(path))


def test_the_script_embeds_no_grid_values():
    """No statutory number lives in the loader: the only numeric literals are the 0 and 100 bounds of the rate sanity check."""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parent.parent / "scripts" / "load_fr_pas_neutral_grid.py").read_text(encoding="utf-8")
    assert set(re.findall(r'Decimal\("([0-9.]+)"\)', source)) <= {"0", "100"}


# ── writing through the governed path ─────────────────────────────────────

def _set_pack_status(db, pack, status):
    pack.status = status
    db.commit()


def test_dry_run_reads_and_writes_nothing(db, fr, tmp_path):
    from app.modules.payroll.models import TaxSlab

    loader = _loader()
    _set_pack_status(db, fr.pack, "Draft")
    info = loader.plan(db, "FR-PAYROLL-2026", loader.read_grid(_csv(tmp_path, _two_windows())))
    assert info["mode"] == "in-place" and len(info["new_rows"]) == 6
    assert db.query(TaxSlab).filter(TaxSlab.rule_type == "FR_PAS_NEUTRAL").count() == 0


def test_apply_writes_governed_rows_with_source_dates_and_audit(db, fr, tmp_path):
    from app.modules.payroll.models import TaxConfigurationAudit, TaxSlab

    loader = _loader()
    _set_pack_status(db, fr.pack, "Draft")
    result = loader.apply_grid(db, "FR-PAYROLL-2026", loader.read_grid(_csv(tmp_path, _two_windows())), SOURCE, actor_id=None)
    assert result["written"] == 6
    rows = db.query(TaxSlab).filter(TaxSlab.rule_type == "FR_PAS_NEUTRAL").order_by(TaxSlab.effective_from, TaxSlab.min_amount).all()
    assert [(r.effective_from, r.effective_to) for r in rows[:3]] == [(date(2026, 1, 1), date(2026, 4, 30))] * 3
    assert [(r.effective_from, r.effective_to) for r in rows[3:]] == [(date(2026, 5, 1), date(2026, 12, 31))] * 3
    assert all(r.jurisdiction_pack_id == fr.pack.id and r.organization_id is None and SOURCE in r.tax_formula for r in rows)
    assert [Decimal(str(r.rate_pct)) for r in rows[3:]] == [Decimal("0"), Decimal("6"), Decimal("10")]
    audit = db.query(TaxConfigurationAudit).filter(TaxConfigurationAudit.entity_type == "tax_slab").all()
    assert len(audit) == 6 and all(SOURCE in (a.reason or "") for a in audit)


def test_apply_is_idempotent(db, fr, tmp_path):
    loader = _loader()
    _set_pack_status(db, fr.pack, "Draft")
    bands = loader.read_grid(_csv(tmp_path, _two_windows()))
    assert loader.apply_grid(db, "FR-PAYROLL-2026", bands, SOURCE, None)["written"] == 6
    second = loader.apply_grid(db, "FR-PAYROLL-2026", bands, SOURCE, None)
    assert second["written"] == 0 and second["skipped"] == 6


def test_an_active_pack_is_never_edited_in_place(db, fr, tmp_path):
    from app.modules.payroll.models import TaxSlab

    loader = _loader()
    assert fr.pack.status == "Active"
    with pytest.raises(loader.GridError, match="not editable in place"):
        loader.apply_grid(db, "FR-PAYROLL-2026", loader.read_grid(_csv(tmp_path, _two_windows())), SOURCE, None)
    assert db.query(TaxSlab).filter(TaxSlab.rule_type == "FR_PAS_NEUTRAL").count() == 0


def test_new_version_creates_a_draft_clone_and_loads_the_grid_there(db, fr, tmp_path):
    from app.modules.payroll.models import ContributionRate, JurisdictionPack, TaxSlab

    loader = _loader()
    result = loader.apply_grid(db, "FR-PAYROLL-2026", loader.read_grid(_csv(tmp_path, _two_windows())), SOURCE, None,
                               new_version="1.1")
    new_pack = result["pack"]
    assert new_pack.version == "1.1" and new_pack.status == "Draft" and result["written"] == 6
    assert db.get(JurisdictionPack, fr.pack.id).status == "Active"               # the live pack is untouched
    assert db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == fr.pack.id).count() == 0
    assert db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == new_pack.id, TaxSlab.rule_type == "FR_PAS_NEUTRAL").count() == 6
    cloned = db.query(ContributionRate).filter(ContributionRate.jurisdiction_pack_id == new_pack.id).count()
    assert cloned == db.query(ContributionRate).filter(ContributionRate.jurisdiction_pack_id == fr.pack.id).count() > 0


def test_a_source_reference_is_required_to_apply(db, fr, tmp_path):
    loader = _loader()
    _set_pack_status(db, fr.pack, "Draft")
    with pytest.raises(loader.GridError, match="--source"):
        loader.apply_grid(db, "FR-PAYROLL-2026", loader.read_grid(_csv(tmp_path, _two_windows())), "  ", None)


def test_after_loading_and_activating_a_france_preview_calculates(db, fr, tmp_path):
    """End to end: grid loaded by the script, pack activated (the Super Admin step), NEUTRAL employees calculate."""
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FrancePASRateUpsert

    loader = _loader()
    _set_pack_status(db, fr.pack, "Draft")
    loader.apply_grid(db, "FR-PAYROLL-2026", loader.read_grid(_csv(tmp_path, _two_windows())), SOURCE, None)
    _set_pack_status(db, fr.pack, "Active")
    for emp in fr.employees:
        service.ingest_france_pas_rate(db, fr.org.id, FrancePASRateUpsert(
            employeeId=emp.id, rateType="NEUTRAL", effectiveFrom=date(2026, 5, 1)), actor_id=None)
    rows = _post_preview(db, fr.org.id, [e.id for e in fr.employees]).json()["employees"]
    assert all(not r["blocked"] for r in rows), [r.get("blockedReasonCode") for r in rows]


# ── command line ────────────────────────────────────────────────────────

def test_cli_validate_only_needs_no_database(tmp_path, capsys):
    loader = _loader()
    assert loader.main(["--file", _csv(tmp_path, _two_windows()), "--validate-only"]) == 0
    assert "File is valid: 6 band(s) in 2 window(s)" in capsys.readouterr().out
    assert loader.main(["--file", _csv(tmp_path, ["10,,5,,"]), "--validate-only"]) == 1


def test_cli_without_a_database_asks_for_one(tmp_path, monkeypatch, capsys):
    loader = _loader()
    monkeypatch.delenv("PAYROLL_DATABASE_URL", raising=False)
    assert loader.main(["--file", _csv(tmp_path, _two_windows())]) == 2
