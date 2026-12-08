"""Convert Skatteverket's open-data monthly tax tables into the CSV the engine bundles.

Source (Skatteverket open data, "Allmänna tabeller", one row per income band):
  https://skatteverket.entryscape.net/rowstore/dataset/88320397-5c32-4c16-ae79-d36d95b17b95/json?år=<YEAR>
  (paged with _limit/_offset; save every page's "results" into one JSON list)

Usage (no database, no app config):
  python -I backend/scripts/build_sweden_tax_tables.py <downloaded.json> <YEAR>

Writes backend/app/modules/payroll/engine/jurisdictions/sweden/skattetabeller_<YEAR>.csv and prints the sha256 of
the source file and of the CSV, to record in tax_tables.SOURCE_DOCUMENTS.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parents[1] / "app" / "modules" / "payroll" / "engine" / "jurisdictions" / "sweden"
COLUMNS = ("1", "2", "3", "4", "5", "6")      # kolumn 7 is published empty
BASIS = {"30B": "A", "30%": "P"}              # 30B = monthly amount in SEK, 30% = percent of the monthly income


def build(source: Path, year: int) -> Path:
    raw = source.read_bytes()
    rows = json.loads(raw)
    if isinstance(rows, dict):
        rows = rows.get("results", [])
    out = []
    for r in rows:
        if str(r["år"]) != str(year):
            raise SystemExit(f"row for year {r['år']} in a {year} file")
        kind = r["antal dgr"]
        if kind not in BASIS:
            raise SystemExit(f"unexpected 'antal dgr' {kind!r}")
        values = [str(r[f"kolumn {c}"]).strip() for c in COLUMNS]
        if not all(v.isdigit() for v in values):
            raise SystemExit(f"non-numeric value in table {r['tabellnr']} from {r['inkomst fr.o.m.']}: {values}")
        out.append((int(r["tabellnr"]), int(r["inkomst fr.o.m."]),
                    str(r["inkomst t.o.m."]).strip(), BASIS[kind], *values))
    out.sort(key=lambda t: (t[0], t[1]))
    target = OUT_DIR / f"skattetabeller_{year}.csv"
    with target.open("w", newline="", encoding="ascii") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(("table", "from", "to", "basis", *(f"c{c}" for c in COLUMNS)))
        w.writerows(out)
    print("source sha256", hashlib.sha256(raw).hexdigest())
    print("csv    sha256", hashlib.sha256(target.read_bytes()).hexdigest(), target.name, len(out), "rows")
    return target


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(Path(sys.argv[1]), int(sys.argv[2]))
