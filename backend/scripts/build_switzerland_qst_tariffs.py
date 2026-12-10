"""Convert ESTV's official Quellensteuer (tax at source) wage tariffs into the compact file the engine bundles.

Source (ESTV, "Quellensteuertarife - Import in Lohnbuchhaltungssysteme"):
  https://www.estv.admin.ch/de/quellensteuertarife-import-in-lohnbuchhaltungssysteme
  all cantons:  https://www.estv2.admin.ch/qst/<YEAR>/loehne/tar<YEAR>txt.zip   (one tar<YY><canton>.txt per canton)
Record layout: ESTV "Aufbau und Recordformate der Quellensteuer-Tarife (Loehne)" - fixed width, 1-based positions:
  01-02 record type (06 progressive tariff, 11 predefined category; 00/12/13/99 are not tariffs)
  03-04 transaction (01 = new)   05-06 canton   07-16 QSt code (e.g. A0N, G9N, HEN)   17-24 valid from (YYYYMMDD)
  25-33 taxable income from, Rappen   34-42 tariff step, Rappen   43 sex (blank)   44-45 children
  46-54 minimum tax, Rappen   55-59 rate, % x 100

Usage (no database, no app config):
  python -I backend/scripts/build_switzerland_qst_tariffs.py <tar<YEAR>txt.zip> <YEAR>

Writes backend/app/modules/payroll/engine/jurisdictions/switzerland/qst_tariffs_<YEAR>/<CANTON>.json.gz (one small
file per canton, so a server only ever loads the cantons it calculates) plus MANIFEST.json (each file's sha256), and
prints the sha256 of the source zip and of the manifest, to record in qst_tariffs.SOURCE_DOCUMENTS.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parents[1] / "app" / "modules" / "payroll" / "engine" / "jurisdictions" / "switzerland"
TARIFF_RECORDS = ("06", "11")


def parse_canton(text: str, year: int):
    canton, tables = None, {}
    for lineno, line in enumerate(text.splitlines(), start=1):
        rtype = line[:2]
        if rtype not in TARIFF_RECORDS:
            continue
        if line[2:4] != "01":
            raise SystemExit(f"line {lineno}: transaction {line[2:4]!r} - only full files (01) are supported")
        canton = canton or line[4:6]
        if line[4:6] != canton:
            raise SystemExit(f"line {lineno}: canton {line[4:6]!r} in a {canton} file")
        if line[16:20] != str(year):
            raise SystemExit(f"line {lineno}: valid-from {line[16:24]} is not in {year}")
        code = line[6:16].strip()
        fields = (line[24:33], line[33:42], line[45:54], line[54:59])
        if not all(f.isdigit() for f in fields):
            raise SystemExit(f"line {lineno}: non-numeric field in {line!r}")
        tables.setdefault(code, []).append(tuple(int(f) for f in fields))
    out = {}
    for code, rows in tables.items():
        rows.sort()
        for (a_from, a_step, _, _), (b_from, _, _, _) in zip(rows, rows[1:]):
            # Cantons state the step either up to the next band's start (ZH: 1.00 + 800.00 -> 801.00) or up to the
            # band's own last value (GE: 0.00 + 2449.95, next 2450.00). The engine uses next-start as the boundary.
            if not 0 <= b_from - (a_from + a_step) <= 5:
                raise SystemExit(f"{canton} {code}: band {a_from}+{a_step} does not meet {b_from}")
        enc, prev_from, prev_rate = [], 0, 0           # delta-encoded: [from, step, min_tax, rate]
        for income_from, step, min_tax, rate in rows:
            enc.append([income_from - prev_from, step, min_tax, rate - prev_rate])
            prev_from, prev_rate = income_from, rate
        out[code] = enc
    return canton, out


def build(source: Path, year: int) -> Path:
    raw = source.read_bytes()
    cantons = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for name in sorted(zf.namelist()):
            if not name.lower().endswith(".txt"):
                continue
            canton, tables = parse_canton(zf.read(name).decode("latin-1"), year)
            if canton:
                cantons[canton] = tables
    if len(cantons) != 26:
        raise SystemExit(f"expected 26 cantons, got {len(cantons)}: {sorted(cantons)}")
    target = OUT_DIR / f"qst_tariffs_{year}"
    target.mkdir(exist_ok=True)
    manifest, size = {"year": year, "source_sha256": hashlib.sha256(raw).hexdigest(), "files": {}}, 0
    for canton, tables in sorted(cantons.items()):
        payload = json.dumps({"year": year, "canton": canton, "codes": tables},
                             separators=(",", ":"), sort_keys=True).encode("ascii")
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0) as gz:   # mtime 0: reproducible bytes
            gz.write(payload)
        data = buf.getvalue()
        (target / f"{canton}.json.gz").write_bytes(data)
        manifest["files"][canton] = hashlib.sha256(data).hexdigest()
        size += len(data)
    manifest_bytes = (json.dumps(manifest, indent=1, sort_keys=True) + "\n").encode("ascii")
    (target / "MANIFEST.json").write_bytes(manifest_bytes)
    rows = sum(len(t) for c in cantons.values() for t in c.values())
    print("source   sha256", manifest["source_sha256"])
    print("manifest sha256", hashlib.sha256(manifest_bytes).hexdigest(), rows, "bands", round(size / 1e6, 2), "MB")
    return target


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(Path(sys.argv[1]), int(sys.argv[2]))
