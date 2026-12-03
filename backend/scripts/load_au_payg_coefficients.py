"""scripts/load_au_payg_coefficients.py
------------------------------------
Loads the Australian PAYG withholding coefficients - ATO Schedule 1 (NAT 1004, AU_PAYG_COEFFICIENT rows) and Schedule 8 STSL
(NAT 3539, AU_STSL_COEFFICIENT rows) - into the Australian federal tax pack for ONE financial year.

NO ATO VALUE LIVES IN THIS SCRIPT. The rows come from a file a person prepares from the OFFICIAL ATO tables; the official
document and its publication date are required with --source and stored on every row (TaxSlab.tax_formula) and in the audit
reason, together with the sha256 of the data file. Nothing is defaulted, approximated, carried over from an earlier year or filled
with zero: an incomplete dataset is reported and refused.

Withholding is y = a*x - b, x = the weekly-equivalent earnings (engine/countries/australia.py). A row is one band:
    schedule      SCHEDULE_1 | SCHEDULE_8
    scale         Schedule 1: SCALE_1, SCALE_2, SCALE_3, SCALE_5, SCALE_6      (Scale 4 = no TFN and the working holiday
                  maker rates are flat percentages, not coefficient bands: they are parameters, never rows here)
                  Schedule 8: STSL_CLAIMED_OR_FOREIGN | STSL_NOT_CLAIMED
    min_weekly    lower bound of x (inclusive)            max_weekly   upper bound (exclusive); EMPTY on the last band
    coefficient_a, coefficient_b                          effective_from, effective_to   optional; if present they must equal
                  the financial year (the engine uses a pack's rows for its whole window; a mid-year change is a new pack version)
CSV with a header row, or JSON: a list of objects with the same keys. `--print-template` prints the header.

USAGE (where the database is reachable)
    # 1. file alone (no database):
    python -m scripts.load_au_payg_coefficients --file au_2026_27.csv --validate-only
    # 2. DRY RUN against the pack (DEFAULT; reads the database, writes nothing, shows every problem):
    python -m scripts.load_au_payg_coefficients --file au_2026_27.csv --source "<ATO document, publication date>"
    # 3. APPLY: one transaction (all rows or none). An Active pack is never edited: --new-version creates the next Draft
    #    through the governed flow. Existing rows that differ are never overwritten unless --replace-draft-rows is given
    #    (editable pack only, every replaced row audited). It never approves or activates anything.
    python -m scripts.load_au_payg_coefficients --file au_2026_27.csv --source "<...>" --apply --confirm-verified-against-ato \
        --actor-email admin@example.com [--new-version 1.1] [--replace-draft-rows]

Exit code 0 = ok, 1 = validation / governance refusal (a dry run with problems also exits 1), 2 = usage.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

COUNTRY = "AU"
DEFAULT_PACK_ID = "AU-2026-27-FED"
# A financial year is added here only after its ATO schedules have been reviewed (never inferred from the date).
SUPPORTED_FINANCIAL_YEARS = ("2026-27",)
SCHEDULES = {
    "SCHEDULE_1": ("AU_PAYG_COEFFICIENT", ("SCALE_1", "SCALE_2", "SCALE_3", "SCALE_5", "SCALE_6")),
    "SCHEDULE_8": ("AU_STSL_COEFFICIENT", ("STSL_CLAIMED_OR_FOREIGN", "STSL_NOT_CLAIMED")),
}
RULE_TO_SCHEDULE = {rule: name for name, (rule, _s) in SCHEDULES.items()}
FLAT_RATE_SCALES = {
    "SCALE_4": "Scale 4 (no TFN) is a flat percentage (parameters payg_scale4_*), not a coefficient band",
    "SCALE_WHM": "the working holiday maker withholding is a flat rate (parameters whm_*), not a coefficient band",
}
_FIELDS = ("schedule", "scale", "min_weekly", "max_weekly", "coefficient_a", "coefficient_b", "effective_from", "effective_to")
_DECIMALS = {"a": 4, "b": 4, "x": 2}     # the ATO publishes a and b to 4 decimals; the weekly thresholds are cents at most


class GridError(Exception):
    """The dataset (or its use) is not acceptable; the message is shown to the operator."""


@dataclass(frozen=True)
class Band:
    rule_type: str
    scale: str
    lo: Decimal
    hi: Optional[Decimal]
    a: Decimal
    b: Decimal
    effective_from: Optional[date] = None
    effective_to: Optional[date] = None

    @property
    def key(self):
        return (self.rule_type, self.scale)

    def label(self) -> str:
        return f"{self.lo:f}-{'inf' if self.hi is None else format(self.hi, 'f')}"

    def values(self):
        return (self.lo, self.hi, self.a, self.b)


# ── financial year ──────────────────────────────────────────────────────

def financial_year_bounds(fy: str):
    """'2026-27' -> (2026-07-01, 2027-06-30). Raises GridError for anything that is not a consecutive-year FY."""
    try:
        start, end = fy.split("-")
        y0, y1 = int(start), int(start[:2] + end) if len(end) == 2 else int(end)
    except (ValueError, AttributeError):
        raise GridError(f"financial year {fy!r} must look like 2026-27")
    if y1 != y0 + 1:
        raise GridError(f"financial year {fy!r} must span consecutive years (2026-27)")
    return date(y0, 7, 1), date(y1, 6, 30)


def financial_year_of(pay_date: date) -> str:
    y = pay_date.year if pay_date.month >= 7 else pay_date.year - 1
    return f"{y}-{str(y + 1)[2:]}"


# ── reading ───────────────────────────────────────────────────────────────

def _dec(value, field, row_no):
    if value is None or str(value).strip() == "":
        return None
    try:
        return Decimal(str(value).strip().replace(",", ""))
    except InvalidOperation:
        raise GridError(f"row {row_no}: {field} {value!r} is not a number")


def _date(value, field, row_no):
    if value is None or str(value).strip() == "":
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        raise GridError(f"row {row_no}: {field} {value!r} must be an ISO date (YYYY-MM-DD)")


def read_dataset(path: str) -> list:
    """Parse a CSV or JSON dataset into Bands exactly as supplied (nothing is defaulted). Raises GridError on a malformed file."""
    p = Path(path)
    if not p.exists():
        raise GridError(f"file not found: {path}")
    if p.suffix.lower() == ".json":
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise GridError("a JSON dataset must be a list of objects")
        records = raw
    else:
        with p.open(encoding="utf-8-sig", newline="") as handle:
            records = list(csv.DictReader(handle))
    if not records:
        raise GridError("the file has no rows: the ATO coefficient dataset is missing")
    bands = []
    for i, rec in enumerate(records, start=1):
        unknown = sorted(set(rec) - set(_FIELDS))
        if unknown:
            raise GridError(f"row {i}: unknown column(s) {', '.join(unknown)} (expected {', '.join(_FIELDS)})")
        schedule, scale = str(rec.get("schedule") or "").strip().upper(), str(rec.get("scale") or "").strip().upper()
        if schedule not in SCHEDULES:
            raise GridError(f"row {i}: schedule {schedule!r} must be one of {', '.join(SCHEDULES)}")
        lo, hi = _dec(rec.get("min_weekly"), "min_weekly", i), _dec(rec.get("max_weekly"), "max_weekly", i)
        a, b = _dec(rec.get("coefficient_a"), "coefficient_a", i), _dec(rec.get("coefficient_b"), "coefficient_b", i)
        if lo is None or a is None or b is None:
            raise GridError(f"row {i}: min_weekly, coefficient_a and coefficient_b are required (a missing value is never read as 0)")
        bands.append(Band(SCHEDULES[schedule][0], scale, lo, hi, a, b, _date(rec.get("effective_from"), "effective_from", i),
                          _date(rec.get("effective_to"), "effective_to", i)))
    return bands


def file_sha256(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ── validation (shared by the loader, the dry run and the preflight) ──────────────

def _dp(value: Decimal) -> int:
    exp = value.normalize().as_tuple().exponent
    return max(0, -exp)


def check_bands(bands: list, require_complete: bool = True) -> tuple:
    """Return (errors, warnings), every problem found (not only the first). Per (schedule, scale): bands start at 0, are
    contiguous and non-overlapping, the last is open-ended, no duplicate or conflicting band, a within 0-1 and b not negative
    (sanity ranges, not statutory values). With require_complete, every scale of both schedules must be present."""
    errors, warnings = [], []
    groups: dict = {}
    for band in bands:
        groups.setdefault(band.key, []).append(band)
    for (rule, scale), rows in sorted(groups.items()):
        schedule = RULE_TO_SCHEDULE.get(rule, rule)
        tag = f"{schedule} {scale}"
        if scale in FLAT_RATE_SCALES:
            errors.append(f"{tag}: {FLAT_RATE_SCALES[scale]}")
            continue
        if scale not in SCHEDULES.get(schedule, ("", ()))[1]:
            errors.append(f"{tag}: unsupported scale for {schedule} (supported: {', '.join(SCHEDULES[schedule][1]) if schedule in SCHEDULES else 'none'})")
            continue
        rows = sorted(rows, key=lambda r: (r.lo, r.hi is None, r.hi or Decimal(0)))
        seen: dict = {}
        for row in rows:
            if row.lo in seen:
                other = seen[row.lo]
                errors.append(f"{tag}: {'duplicate' if other.values() == row.values() else 'conflicting'} bands starting at {row.lo:f}")
            seen[row.lo] = row
        unique = [seen[k] for k in sorted(seen)]
        if unique[0].lo != 0:
            errors.append(f"{tag}: the first band must start at 0 (starts at {unique[0].lo:f})")
        for prev, nxt in zip(unique, unique[1:]):
            if prev.hi is None:
                errors.append(f"{tag}: band {prev.label()} is open-ended but is followed by {nxt.label()}")
            elif nxt.lo < prev.hi:
                errors.append(f"{tag}: bands {prev.label()} and {nxt.label()} overlap")
            elif nxt.lo > prev.hi:
                errors.append(f"{tag}: gap between {prev.label()} and {nxt.label()} - bands must be contiguous (a gap would block or under-withhold)")
        if unique[-1].hi is not None:
            errors.append(f"{tag}: the last band must be open-ended (empty max_weekly)")
        for row in unique:
            if row.hi is not None and row.hi <= row.lo:
                errors.append(f"{tag}: band {row.label()} has max_weekly not above min_weekly")
            if not (Decimal("0") <= row.a <= Decimal("1")):
                errors.append(f"{tag}: band {row.label()} has coefficient_a {row.a:f}, outside 0-1 (a is a fraction, e.g. 0.19)")
            if row.b < 0:
                errors.append(f"{tag}: band {row.label()} has a negative coefficient_b")
            for name, val, limit in (("a", row.a, _DECIMALS["a"]), ("b", row.b, _DECIMALS["b"]), ("x", row.lo, _DECIMALS["x"])):
                if _dp(val) > limit:
                    warnings.append(f"{tag}: band {row.label()} {name}={val:f} has more than {limit} decimals (check the source)")
    if require_complete:
        for schedule, (rule, scales) in SCHEDULES.items():
            present = {s for (r, s) in groups if r == rule}
            if not present:
                errors.append(f"{schedule}: no bands at all - the dataset is incomplete")
            else:
                missing = [s for s in scales if s not in present]
                if missing:
                    errors.append(f"{schedule}: missing scale(s) {', '.join(missing)} - the dataset is incomplete")
    return errors, warnings


def validate_dataset(bands: list, fy: str = "2026-27", require_complete: bool = True) -> tuple:
    """Dataset-level checks on top of check_bands: supported financial year, and any row dates equal to the FY window."""
    errors = []
    try:
        start, end = financial_year_bounds(fy)
    except GridError as exc:
        return [str(exc)], []
    if fy not in SUPPORTED_FINANCIAL_YEARS:
        errors.append(f"financial year {fy} is not supported by this loader (supported: {', '.join(SUPPORTED_FINANCIAL_YEARS)}); "
                      "a new year is added only after its ATO schedules have been reviewed")
    for band in bands:
        for name, val, want in (("effective_from", band.effective_from, start), ("effective_to", band.effective_to, end)):
            if val is not None and val != want:
                errors.append(f"{RULE_TO_SCHEDULE[band.rule_type]} {band.scale} {band.label()}: {name} {val} is not {want}; the engine uses a "
                              f"pack's rows for the whole financial year {fy}, so a mid-year change needs a new pack version")
    more_errors, warnings = check_bands(bands, require_complete)
    return list(dict.fromkeys(errors + more_errors)), warnings


def audit_stored_rows(rows: list, require_complete: bool = True) -> tuple:
    """The same checks over rows already stored (dicts with rule_type, filing_status, min_amount, max_amount, rate_pct, flat_amount).
    Used by the preflight; read-only, plain data."""
    bands = []
    for r in rows:
        if r.get("rule_type") not in RULE_TO_SCHEDULE:
            continue
        bands.append(Band(r["rule_type"], r.get("filing_status") or "?", Decimal(str(r["min_amount"])),
                          None if r.get("max_amount") is None else Decimal(str(r["max_amount"])),
                          Decimal(str(r["rate_pct"])), Decimal(str(r.get("flat_amount") or 0))))
    return check_bands(bands, require_complete)


# ── database side ──────────────────────────────────────────────────────

def column_scales(db) -> dict:
    """Decimal places the database really keeps for the columns the rows use (PostgreSQL enforces them; SQLite only declares them)."""
    from sqlalchemy import inspect

    cols = {c["name"]: c for c in inspect(db.get_bind()).get_columns("payroll_tax_slabs")}
    return {name: getattr(cols[name]["type"], "scale", None) for name in ("flat_amount", "rate_pct", "min_amount", "max_amount")}


def _find_pack(db, pack_id: str, version: Optional[str]):
    from app.modules.payroll.models import JurisdictionPack

    query = db.query(JurisdictionPack).filter(JurisdictionPack.pack_id == pack_id, JurisdictionPack.jurisdiction_country == COUNTRY,
                                              JurisdictionPack.pack_type == "tax", JurisdictionPack.jurisdiction_state.is_(None))
    if version:
        pack = query.filter(JurisdictionPack.version == version).first()
    else:
        pack = query.filter(JurisdictionPack.status == "Active").order_by(JurisdictionPack.id.desc()).first() or query.order_by(JurisdictionPack.id.desc()).first()
    if pack is None:
        raise GridError(f"no Australian federal tax pack {pack_id}{' v' + version if version else ''} exists in this database")
    return pack


def _existing(db, pack):
    from app.modules.payroll.models import TaxSlab

    return db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id, TaxSlab.organization_id.is_(None),
                                    TaxSlab.rule_type.in_(list(RULE_TO_SCHEDULE))).all()


def _row_values(s):
    return (Decimal(str(s.min_amount)), None if s.max_amount is None else Decimal(str(s.max_amount)),
            Decimal(str(s.rate_pct)), Decimal(str(s.flat_amount or 0)))


def plan(db, pack_id: str, bands: list, fy: str = "2026-27", version: Optional[str] = None, new_version: Optional[str] = None,
         replace_draft_rows: bool = False) -> dict:
    """What would be written, and every reason it must not be. Reads only. Never raises for a data problem: they come back in
    `errors` so a dry run shows all of them at once."""
    errors, warnings = validate_dataset(bands, fy)
    pack = _find_pack(db, pack_id, version)
    try:
        start, end = financial_year_bounds(fy)
    except GridError:            # already reported by validate_dataset
        start = end = None
    if pack.tax_year != fy:
        errors.append(f"pack {pack.pack_id} v{pack.version} is for tax year {pack.tax_year!r}, not {fy} (incorrect financial-year assignment)")
    if start and (pack.effective_from != start or pack.effective_to != end):
        errors.append(f"pack {pack.pack_id} v{pack.version} is effective {pack.effective_from} .. {pack.effective_to}, "
                      f"not {start} .. {end} (invalid effective dates for {fy})")
    scales = column_scales(db)
    for name, limit_key in (("coefficient_b", "flat_amount"), ("coefficient_a", "rate_pct")):
        kept = scales.get(limit_key)
        values = [(b.b if name == "coefficient_b" else b.a) for b in bands]
        if kept is not None and any(_dp(v) > kept for v in values):
            errors.append(f"the database column payroll_tax_slabs.{limit_key} keeps {kept} decimal places but the dataset has "
                          f"{name} values with more: they would be stored ROUNDED, which changes official coefficients. "
                          "Widen the column with a migration first (see the report); nothing was written.")
    for name, limit_key in (("min_weekly", "min_amount"), ("max_weekly", "max_amount")):
        kept = scales.get(limit_key)
        values = [(b.lo if name == "min_weekly" else b.hi) for b in bands if (b.lo if name == "min_weekly" else b.hi) is not None]
        if kept is not None and any(_dp(v) > kept for v in values):
            errors.append(f"the database column payroll_tax_slabs.{limit_key} keeps {kept} decimal places; {name} has more")
    existing = _existing(db, pack)
    stored: dict = {}
    for s in existing:
        stored.setdefault((s.rule_type, s.filing_status), []).append(s)
    editable = pack.status in ("Draft", "In Review", "QA", "Approved")
    mode = "in-place" if editable else ("new-version" if new_version else "refused")
    if mode == "refused":
        errors.append(f"{pack.pack_id} v{pack.version} is {pack.status}: its rows are not editable in place. Re-run with --new-version <x.y> "
                      "to create the next Draft version through the governed flow, then approve (a different Super Admin) and activate it there")
    groups: dict = {}
    for band in bands:
        groups.setdefault(band.key, []).append(band)
    new_rows, skipped, conflicts, replace = [], 0, [], []
    for key, group in groups.items():
        # a Draft created by --new-version does not exist yet: it will hold a clone of the live rows, so compare with those
        current = stored.get(key, [])
        if not current:
            new_rows.extend(group)
        elif sorted(_row_values(s) for s in current) == sorted(b.values() for b in group):
            skipped += len(group)
        elif replace_draft_rows and mode in ("in-place", "new-version"):
            replace.extend(current)
            new_rows.extend(group)
        else:
            conflicts.append(key)
            errors.append(f"{RULE_TO_SCHEDULE[key[0]]} {key[1]}: the pack already holds {len(current)} different row(s); they are never overwritten "
                          "silently (review them, or use --replace-draft-rows on an editable pack)")
    return {"pack": pack, "errors": list(dict.fromkeys(errors)), "warnings": warnings, "mode": mode, "editable": editable,
            "new_rows": new_rows, "skipped": skipped, "conflicts": conflicts, "replace": replace, "groups": groups,
            "existing": len(existing), "new_version": new_version, "fy": fy}


def apply_dataset(db, pack_id: str, bands: list, source: str, actor_id: Optional[int], fy: str = "2026-27", confirmed: bool = False,
                  sha256: str = "", version: Optional[str] = None, new_version: Optional[str] = None,
                  replace_draft_rows: bool = False) -> dict:
    """Write the dataset in ONE transaction (all rows or none). Needs an explicit confirmation, a source and an actor. Idempotent:
    identical rows already in the pack are skipped. Never changes a pack's status."""
    from app.modules.payroll import service
    from app.modules.payroll.models import TaxSlab
    from app.modules.payroll.schemas import JurisdictionPackUpsert

    if not confirmed:
        raise GridError("an import needs --confirm-verified-against-ato: the dataset must have been checked against the official ATO tables")
    if not source or not source.strip():
        raise GridError("--source (the official ATO document and its publication date) is required to apply")
    if actor_id is None:
        raise GridError("an actor (a Super Admin) is required to apply")
    info = plan(db, pack_id, bands, fy, version, new_version, replace_draft_rows)
    if info["errors"]:
        raise GridError("refused, nothing written:\n  - " + "\n  - ".join(info["errors"]))
    pack = info["pack"]
    reason = f"AU {fy} Schedule 1/8 coefficients loaded from official source: {source.strip()} (file sha256 {sha256[:16] or 'n/a'})"
    if info["mode"] == "new-version":
        created = service.upsert_jurisdiction_pack(db, JurisdictionPackUpsert(
            packId=pack.pack_id, jurisdictionCountry=COUNTRY, packType="tax", version=new_version, status="Draft",
            effectiveFrom=pack.effective_from, effectiveTo=pack.effective_to, taxYear=pack.tax_year, currency=pack.currency,
            changeSummary=f"New version for the {fy} PAYG / STSL coefficients ({source.strip()[:120]})", reason=reason), actor_id=actor_id)
        info = plan(db, pack_id, bands, fy, created.version, None, replace_draft_rows)
        if info["errors"]:
            raise GridError(f"Draft v{created.version} was created, but loading it is refused, nothing else written:\n  - "
                            + "\n  - ".join(info["errors"]))
        pack = info["pack"]
    try:
        service._require_editable_pack(pack)
        service._invalidate_pack_approval_on_edit(pack)
        for old in info["replace"]:
            service.record_tax_audit(db, actor_id=actor_id, action="delete", entity_type="tax_slab", entity_id=old.id,
                                     jurisdiction_pack_id=pack.id, tax_version=pack.version, reason=reason, auto_commit=False,
                                     old_value={"rule_type": old.rule_type, "filing_status": old.filing_status, "min_amount": str(old.min_amount),
                                                "max_amount": None if old.max_amount is None else str(old.max_amount),
                                                "rate_pct": str(old.rate_pct), "flat_amount": str(old.flat_amount)})
            db.delete(old)
        db.flush()
        for order, band in enumerate(info["new_rows"], start=1):
            row = TaxSlab(organization_id=None, jurisdiction_country=COUNTRY, jurisdiction_pack_id=pack.id, min_amount=band.lo,
                          max_amount=band.hi, rate_pct=band.a, flat_amount=band.b, rule_type=band.rule_type, filing_status=band.scale,
                          rate_label=f"{RULE_TO_SCHEDULE[band.rule_type]} {band.scale}", tax_formula=f"Source: {source.strip()}"[:150],
                          sort_order=2000 + order)
            db.add(row)
            db.flush()
            service.record_tax_audit(db, actor_id=actor_id, action="create", entity_type="tax_slab", entity_id=row.id,
                                     jurisdiction_pack_id=pack.id, tax_version=pack.version, reason=reason, auto_commit=False,
                                     new_value={"rule_type": band.rule_type, "filing_status": band.scale, "min_amount": str(band.lo),
                                                "max_amount": None if band.hi is None else str(band.hi), "rate_pct": str(band.a),
                                                "flat_amount": str(band.b)})
        db.commit()
    except Exception:
        db.rollback()
        raise
    service._invalidate_tax_config_cache_on_canonical_write()
    return {"pack": pack, "written": len(info["new_rows"]), "skipped": info["skipped"], "replaced": len(info["replace"])}


# ── command line ───────────────────────────────────────────────────────

def _print_dataset(bands: list) -> None:
    counts: dict = {}
    for b in bands:
        counts[b.key] = counts.get(b.key, 0) + 1
    for schedule, (rule, scales) in SCHEDULES.items():
        print(f"  {schedule}:")
        for scale in scales:
            n = counts.get((rule, scale), 0)
            print(f"    {scale:<26} {n} band(s)" if n else f"    {scale:<26} MISSING")


def _print_plan(info: dict) -> None:
    pack = info["pack"]
    print(f"Pack: {pack.pack_id} v{pack.version} [{pack.status}] tax year {pack.tax_year}, effective {pack.effective_from} .. {pack.effective_to}")
    print(f"Existing Schedule 1/8 rows in this pack: {info['existing']}")
    print(f"Rows to write: {len(info['new_rows'])}; already present (identical): {info['skipped']}; to replace: {len(info['replace'])}; "
          f"conflicts: {len(info['conflicts'])}")
    modes = {"in-place": "edit this pack in place", "new-version": f"create Draft v{info['new_version']} then load it",
             "refused": f"REFUSED: the pack is {pack.status}"}
    print(f"Mode: {modes[info['mode']]}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", help="CSV or JSON dataset")
    ap.add_argument("--print-template", action="store_true", help="print the CSV header and exit")
    ap.add_argument("--source", default="", help="official source: ATO document and publication date")
    ap.add_argument("--financial-year", default="2026-27")
    ap.add_argument("--pack-id", default=DEFAULT_PACK_ID)
    ap.add_argument("--pack-version", help="pack version to target (default: the Active one, else the newest)")
    ap.add_argument("--new-version", help="create this Draft version from an Active pack, then load into it")
    ap.add_argument("--replace-draft-rows", action="store_true", help="replace differing Schedule 1/8 rows in an editable pack (audited)")
    ap.add_argument("--validate-only", action="store_true", help="validate the file; no database")
    ap.add_argument("--apply", action="store_true", help="write (default is a dry run)")
    ap.add_argument("--confirm-verified-against-ato", action="store_true", help="required with --apply")
    ap.add_argument("--actor-email", help="the Super Admin the change is recorded under (required with --apply)")
    ap.add_argument("--database-url", default=os.environ.get("PAYROLL_DATABASE_URL"))
    args = ap.parse_args(argv)
    if args.print_template:
        print(",".join(_FIELDS))
        return 0
    if not args.file:
        print("REFUSED: no dataset supplied. The official ATO Schedule 1 and Schedule 8 coefficients are not in this repository; "
              "prepare the file from the ATO tables (see --print-template) and pass --file.", file=sys.stderr)
        return 1
    try:
        bands = read_dataset(args.file)
        errors, warnings = validate_dataset(bands, args.financial_year)
        print(f"Dataset {args.file}: {len(bands)} band(s)")
        _print_dataset(bands)
        for w in warnings:
            print(f"WARNING: {w}")
        if args.validate_only:
            for e in errors:
                print(f"PROBLEM: {e}", file=sys.stderr)
            print("File is valid. Nothing was read or written." if not errors else f"{len(errors)} problem(s). Nothing was read or written.")
            return 1 if errors else 0
        if not args.database_url:
            print("A database is required (--database-url or PAYROLL_DATABASE_URL); use --validate-only for the file alone.", file=sys.stderr)
            return 2
        os.environ["PAYROLL_DATABASE_URL"] = args.database_url
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            info = plan(db, args.pack_id, bands, args.financial_year, args.pack_version, args.new_version, args.replace_draft_rows)
            _print_plan(info)
            for e in info["errors"]:
                print(f"PROBLEM: {e}", file=sys.stderr)
            if not args.apply:
                db.rollback()
                print("\nDRY RUN: nothing was written." + (" Fix the problems above before applying." if info["errors"]
                      else " Re-run with --apply --confirm-verified-against-ato --actor-email <super admin> to write."))
                return 1 if info["errors"] else 0
            if not args.actor_email:
                raise GridError("--actor-email (a Super Admin) is required with --apply")
            from app.modules.auth.models import User, UserRole

            actor = db.query(User).filter(User.email == args.actor_email).first()
            if actor is None or actor.role != UserRole.SUPER_ADMIN or not actor.is_active:
                raise GridError(f"{args.actor_email} is not an active Super Admin")
            result = apply_dataset(db, args.pack_id, bands, args.source, actor.id, args.financial_year, args.confirm_verified_against_ato,
                                   file_sha256(args.file), args.pack_version, args.new_version, args.replace_draft_rows)
            print(f"\nWrote {result['written']} row(s) into {result['pack'].pack_id} v{result['pack'].version} [{result['pack'].status}]; "
                  f"{result['skipped']} already present, {result['replaced']} replaced. The pack was NOT approved or activated: approve it "
                  "(a different Super Admin) and activate it in Super Admin > Compliance > Australia after the official-data sign-off.")
            return 0
        finally:
            db.close()
    except GridError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
