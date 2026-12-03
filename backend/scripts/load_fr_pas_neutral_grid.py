"""scripts/load_fr_pas_neutral_grid.py
------------------------------------
Loads the France PAS NEUTRAL (non-personalised) rate grid - FR_PAS_NEUTRAL TaxSlab rows - into a France tax pack, through
the SAME governed service path Super Admin > Compliance uses (service.upsert_canonical_tax_slab), never raw SQL.

NO grid values live in this script. The rows come from a file a person prepares from the OFFICIAL source (the DGFiP /
BOFiP publication of the barème de taux neutre for each period) and the official document id and date are required with
--source and stored on every row (TaxSlab.tax_formula) and in the audit reason. The grid applies to the monthly PAS base
(ZP-FR-ENG-001 §4, FR-009); the engine picks the band by the pay date through each row's effective dates, so a grid that
changes on 1 May 2026 is two windows in the file.

FILE (CSV with a header row, or JSON: a list of objects with the same keys)
    min_amount   monthly base, lower bound of the band (inclusive)
    max_amount   upper bound (exclusive); EMPTY for the last, open-ended band
    rate_pct     the band's rate as a percentage number (e.g. 4.3 for 4.3 %)
    effective_from, effective_to   optional ISO dates; blank = the pack's own window

USAGE (where the database is reachable - see docs/FRANCE_PAS_DATA_RUNBOOK.md)
    # 1. validate the file shape alone (no database):
    python -m scripts.load_fr_pas_neutral_grid --file grid.csv --source "<BOFiP id, date>" --validate-only
    # 2. dry-run against the pack (DEFAULT; reads the database, writes nothing):
    python -m scripts.load_fr_pas_neutral_grid --file grid.csv --source "<BOFiP id, date>"
    # 3. apply: a Draft / In Review / QA / Approved pack is edited in place; an ACTIVE pack is never touched - pass
    #    --new-version to create the next Draft version through the governed flow (it clones the live rows) and load the
    #    grid into that. Approval (a different Super Admin) and activation stay manual in Super Admin.
    python -m scripts.load_fr_pas_neutral_grid --file grid.csv --source "<...>" --apply --actor-email admin@example.com \
        [--new-version 1.1]

The database comes from --database-url or PAYROLL_DATABASE_URL. Exit code 0 = ok, 1 = validation / governance refusal.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

RULE_TYPE = "FR_PAS_NEUTRAL"
COUNTRY = "FR"
DEFAULT_PACK_ID = "FR-PAYROLL-2026"
_FIELDS = ("min_amount", "max_amount", "rate_pct", "effective_from", "effective_to")


class GridError(Exception):
    """The grid file (or its use) is not acceptable; the message is shown to the operator."""


@dataclass(frozen=True)
class Band:
    min_amount: Decimal
    max_amount: Optional[Decimal]
    rate_pct: Decimal
    effective_from: Optional[date]
    effective_to: Optional[date]

    def label(self) -> str:
        top = "∞" if self.max_amount is None else f"{self.max_amount:f}"
        return f"{self.min_amount:f}-{top}"


# ── reading the file ────────────────────────────────────────────────────

def _dec(value, field: str, row_no: int) -> Optional[Decimal]:
    if value is None or str(value).strip() == "":
        return None
    try:
        return Decimal(str(value).strip().replace(",", ""))
    except InvalidOperation:
        raise GridError(f"row {row_no}: {field} {value!r} is not a number")


def _date(value, field: str, row_no: int) -> Optional[date]:
    if value is None or str(value).strip() == "":
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        raise GridError(f"row {row_no}: {field} {value!r} must be an ISO date (YYYY-MM-DD)")


def read_grid(path: str) -> list:
    """Parse a CSV or JSON grid file into Band rows (values exactly as supplied; nothing is defaulted)."""
    p = Path(path)
    if not p.exists():
        raise GridError(f"file not found: {path}")
    if p.suffix.lower() == ".json":
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise GridError("a JSON grid must be a list of objects")
        records = raw
    else:
        with p.open(encoding="utf-8-sig", newline="") as handle:
            records = list(csv.DictReader(handle))
    if not records:
        raise GridError("the file has no rows")
    bands = []
    for i, rec in enumerate(records, start=1):
        unknown = sorted(set(rec) - set(_FIELDS))
        if unknown:
            raise GridError(f"row {i}: unknown column(s) {', '.join(unknown)} (expected {', '.join(_FIELDS)})")
        lo, hi, rate = (_dec(rec.get("min_amount"), "min_amount", i), _dec(rec.get("max_amount"), "max_amount", i),
                        _dec(rec.get("rate_pct"), "rate_pct", i))
        if lo is None or rate is None:
            raise GridError(f"row {i}: min_amount and rate_pct are required")
        bands.append(Band(lo, hi, rate, _date(rec.get("effective_from"), "effective_from", i),
                          _date(rec.get("effective_to"), "effective_to", i)))
    return bands


# ── validation ──────────────────────────────────────────────────────────

def validate_grid(bands: list, pack_from: Optional[date] = None, pack_to: Optional[date] = None) -> list:
    """Return the windows [(from, to, [Band...])] after checking the grid. Raises GridError on the first problem.

    Per window (rows sharing the same effective dates): bands start at 0, are contiguous and non-overlapping, and the last
    band is open-ended (covers 0 to infinity); every rate is within 0-100 (a sanity range, not a statutory value). Windows
    sit inside the pack's own dates and do not overlap each other. A blank date means the pack's own bound."""
    windows: dict = {}
    for band in bands:
        wf, wt = band.effective_from or pack_from, band.effective_to or pack_to
        windows.setdefault((wf, wt), []).append(band)
    for (wf, wt), rows in windows.items():
        tag = f"window {wf or 'pack start'} .. {wt or 'pack end'}"
        if wf and wt and wt < wf:
            raise GridError(f"{tag}: effective_to is before effective_from")
        if pack_from and wf and wf < pack_from:
            raise GridError(f"{tag}: starts before the pack ({pack_from})")
        if pack_to and wt and wt > pack_to:
            raise GridError(f"{tag}: ends after the pack ({pack_to})")
        rows.sort(key=lambda b: b.min_amount)
        if rows[0].min_amount != 0:
            raise GridError(f"{tag}: the first band must start at 0 (starts at {rows[0].min_amount:f})")
        for prev, nxt in zip(rows, rows[1:]):
            if prev.max_amount is None:
                raise GridError(f"{tag}: band {prev.label()} is open-ended but is followed by {nxt.label()}")
            if nxt.min_amount < prev.max_amount:
                raise GridError(f"{tag}: bands {prev.label()} and {nxt.label()} overlap")
            if nxt.min_amount > prev.max_amount:
                raise GridError(f"{tag}: gap between {prev.label()} and {nxt.label()} - bands must be contiguous")
        if rows[-1].max_amount is not None:
            raise GridError(f"{tag}: the last band must be open-ended (empty max_amount) so every base is covered")
        for band in rows:
            if band.max_amount is not None and band.max_amount <= band.min_amount:
                raise GridError(f"{tag}: band {band.label()} has max_amount not above min_amount")
            if not (Decimal("0") <= band.rate_pct <= Decimal("100")):
                raise GridError(f"{tag}: band {band.label()} has rate_pct {band.rate_pct:f}, outside 0-100")
    ordered = sorted(windows, key=lambda w: (w[0] or date.min))
    for a, b in zip(ordered, ordered[1:]):
        a_end = a[1] or date.max
        if (b[0] or date.min) <= a_end:
            raise GridError(f"windows {a[0]}..{a[1]} and {b[0]}..{b[1]} overlap")
    return [(w[0], w[1], windows[w]) for w in ordered]


# ── applying through the governed service path ─────────────────────────────

def _find_pack(db, pack_id: str, version: Optional[str]):
    from app.modules.payroll.models import JurisdictionPack

    query = db.query(JurisdictionPack).filter(JurisdictionPack.pack_id == pack_id,
                                              JurisdictionPack.jurisdiction_country == COUNTRY,
                                              JurisdictionPack.pack_type == "tax")
    if version:
        pack = query.filter(JurisdictionPack.version == version).first()
    else:   # the version in force, else the newest
        pack = (query.filter(JurisdictionPack.status == "Active").order_by(JurisdictionPack.id.desc()).first()
                or query.order_by(JurisdictionPack.id.desc()).first())
    if pack is None:
        raise GridError(f"no France tax pack {pack_id}{' v' + version if version else ''} exists in this database")
    return pack


def _existing_grid(db, pack):
    from app.modules.payroll.models import TaxSlab

    return db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id, TaxSlab.rule_type == RULE_TYPE,
                                    TaxSlab.organization_id.is_(None)).all()


def plan(db, pack_id: str, bands: list, version: Optional[str] = None, new_version: Optional[str] = None) -> dict:
    """What would be written. Reads only."""
    pack = _find_pack(db, pack_id, version)
    windows = validate_grid(bands, pack.effective_from, pack.effective_to)
    existing = _existing_grid(db, pack)
    same = {(Decimal(str(s.min_amount)), None if s.max_amount is None else Decimal(str(s.max_amount)),
             Decimal(str(s.rate_pct)), s.effective_from, s.effective_to) for s in existing}
    rows = [(w_from, w_to, b) for w_from, w_to, group in windows for b in group]
    new_rows = [(wf, wt, b) for wf, wt, b in rows if (b.min_amount, b.max_amount, b.rate_pct, wf, wt) not in same]
    editable = pack.status in ("Draft", "In Review", "QA", "Approved")
    mode = "in-place" if editable else ("new-version" if new_version else "refused")
    return {"pack": pack, "windows": windows, "rows": rows, "new_rows": new_rows, "existing": len(existing),
            "mode": mode, "editable": editable, "new_version": new_version}


def apply_grid(db, pack_id: str, bands: list, source: str, actor_id: int, version: Optional[str] = None,
               new_version: Optional[str] = None) -> dict:
    """Write the grid through service.upsert_canonical_tax_slab. Refuses an Active (or otherwise non-editable) pack unless
    new_version asks the governed 'New Version' flow to create the next Draft first. Idempotent: identical rows already in
    the target pack are skipped."""
    from app.modules.payroll import service
    from app.modules.payroll.schemas import CanonicalTaxSlabUpsert, JurisdictionPackUpsert

    if not source or not source.strip():
        raise GridError("--source (the official document id and date) is required to apply")
    info = plan(db, pack_id, bands, version, new_version)
    pack = info["pack"]
    if info["mode"] == "refused":
        raise GridError(f"{pack.pack_id} v{pack.version} is {pack.status}: its rows are not editable in place. Re-run with "
                        "--new-version <x.y> to create the next Draft version through the governed flow, then load the grid "
                        "into that; approve (a different Super Admin) and activate it in Super Admin afterwards.")
    reason = f"France PAS neutral grid loaded from official source: {source.strip()}"
    if info["mode"] == "new-version":
        created = service.upsert_jurisdiction_pack(db, JurisdictionPackUpsert(
            packId=pack.pack_id, jurisdictionCountry=COUNTRY, packType="tax", version=new_version, status="Draft",
            effectiveFrom=pack.effective_from, effectiveTo=pack.effective_to, taxYear=pack.tax_year, currency=pack.currency,
            changeSummary=f"New version to add the PAS neutral grid ({source.strip()[:120]})", reason=reason), actor_id=actor_id)
        info = plan(db, pack_id, bands, created.version)
        pack = info["pack"]
    written = 0
    for order, (wf, wt, band) in enumerate(info["new_rows"], start=1):
        service.upsert_canonical_tax_slab(db, CanonicalTaxSlabUpsert(
            jurisdictionPackId=pack.id, jurisdictionCountry=COUNTRY, minAmount=band.min_amount, maxAmount=band.max_amount,
            ratePct=band.rate_pct, rateLabel=f"{band.rate_pct.normalize():f}%", taxFormula=f"Source: {source.strip()}"[:150],
            ruleType=RULE_TYPE, effectiveFrom=wf, effectiveTo=wt, sortOrder=1000 + order, reason=reason), actor_id=actor_id)
        written += 1
    return {"pack": pack, "written": written, "skipped": len(info["rows"]) - len(info["new_rows"])}


# ── command line ───────────────────────────────────────────────────────

def _print_plan(info: dict) -> None:
    pack = info["pack"]
    print(f"Pack: {pack.pack_id} v{pack.version} [{pack.status}] effective {pack.effective_from} .. {pack.effective_to}")
    print(f"Existing FR_PAS_NEUTRAL rows in this pack: {info['existing']}")
    for wf, wt, group in info["windows"]:
        print(f"  window {wf or 'pack start'} .. {wt or 'pack end'}:")
        for b in group:
            print(f"    {b.label():>22}  {b.rate_pct.normalize():f}%")
    print(f"Rows to write: {len(info['new_rows'])} (already present: {len(info['rows']) - len(info['new_rows'])})")
    modes = {"in-place": "edit this pack in place", "new-version": f"create Draft v{info['new_version']} then load it",
             "refused": f"REFUSED: the pack is {pack.status}; pass --new-version <x.y>"}
    print(f"Mode: {modes[info['mode']]}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", required=True, help="CSV or JSON grid file")
    ap.add_argument("--source", default="", help="official source: BOFiP / DGFiP document id and date")
    ap.add_argument("--pack-id", default=DEFAULT_PACK_ID)
    ap.add_argument("--pack-version", help="pack version to target (default: the Active one, else the newest)")
    ap.add_argument("--new-version", help="create this Draft version from an Active pack, then load the grid into it")
    ap.add_argument("--validate-only", action="store_true", help="validate the file shape; no database")
    ap.add_argument("--apply", action="store_true", help="write (default is a dry run)")
    ap.add_argument("--actor-email", help="the Super Admin the change is recorded under (required with --apply)")
    ap.add_argument("--database-url", default=os.environ.get("PAYROLL_DATABASE_URL"))
    args = ap.parse_args(argv)
    try:
        bands = read_grid(args.file)
        if args.validate_only:
            windows = validate_grid(bands)
            print(f"File is valid: {len(bands)} band(s) in {len(windows)} window(s). Nothing was read or written.")
            return 0
        if not args.database_url:
            print("A database is required (--database-url or PAYROLL_DATABASE_URL); use --validate-only for the file alone.",
                  file=sys.stderr)
            return 2
        os.environ["PAYROLL_DATABASE_URL"] = args.database_url
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            info = plan(db, args.pack_id, bands, args.pack_version, args.new_version)
            _print_plan(info)
            if not args.apply:
                db.rollback()
                print("\nDRY RUN: nothing was written. Re-run with --apply --actor-email <super admin> to write.")
                return 0
            if not args.actor_email:
                raise GridError("--actor-email (a Super Admin) is required with --apply")
            from app.modules.auth.models import User, UserRole

            actor = db.query(User).filter(User.email == args.actor_email).first()
            if actor is None or actor.role != UserRole.SUPER_ADMIN or not actor.is_active:
                raise GridError(f"{args.actor_email} is not an active Super Admin")
            result = apply_grid(db, args.pack_id, bands, args.source, actor.id, args.pack_version, args.new_version)
            print(f"\nWrote {result['written']} row(s) into {result['pack'].pack_id} v{result['pack'].version} "
                  f"[{result['pack'].status}]; {result['skipped']} already present. Approve it (a different Super Admin) and "
                  "activate it in Super Admin > Compliance > France.")
            return 0
        finally:
            db.close()
    except GridError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
