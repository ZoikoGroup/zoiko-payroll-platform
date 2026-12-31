"""
ESTV's official Quellensteuer (tax at source) wage tariffs, held in code.

Owner decision 2026-12-09: like the Netherlands wage-tax formula and Sweden's tax tables, the Swiss tariffs are part of
the code - nobody uploads a canton file and nothing calls an outside service while payroll runs.

Source: ESTV "Quellensteuertarife - Import in Lohnbuchhaltungssysteme", all-cantons file tar<YEAR>txt.zip, converted
by backend/scripts/build_switzerland_qst_tariffs.py into qst_tariffs_<YEAR>/<CANTON>.json.gz (one file per canton,
loaded only when that canton is calculated) and MANIFEST.json (each file's sha256; the manifest's own sha256 is
recorded below, so a changed file refuses to load).

Each tariff band is income_from (Rappen), step, minimum tax (Rappen) and rate (% x 100), exactly as ESTV publishes
it. A band runs from its own start up to the next band's start (cantons state the step either to the next start, as
ZH does, or to the band's last 5-Rappen value, as GE does - both give the same boundaries). The top band is open.

QSt code = tariff group + children + church tax, as ESTV writes it: "A0N", "B2Y", "H1N". Groups G, Q and V have one
tariff only, always "G9N" / "Q9N" / "V9N". The predefined categories (record type 11) are "HE", "ME", "NO", "SF" plus
Y/N. A canton that calculates only with (Y) or only without (N) church tax lists just that variant; it is used for
either answer, as ESTV's record description says.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from array import array
from bisect import bisect_right
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Optional

_HERE = Path(__file__).resolve().parent
HUNDRED = Decimal("100")

CANTONS = ("AG", "AI", "AR", "BE", "BL", "BS", "FR", "GE", "GL", "GR", "JU", "LU", "NE", "NW", "OW", "SG", "SH",
           "SO", "SZ", "TG", "TI", "UR", "VD", "VS", "ZG", "ZH")
SINGLE_TARIFF_GROUPS = ("G", "Q", "V")             # one progressive tariff: always <group>9N
CATEGORY_CODES = ("HE", "ME", "NO", "SF")          # record type 11, no children

SOURCE_DOCUMENTS = {
    2026: {
        "publisher": "ESTV (Eidgenössische Steuerverwaltung)",
        "title": "Quellensteuertarife 2026 (Löhne), alle Kantone",
        "url": "https://www.estv2.admin.ch/qst/2026/loehne/tar2026txt.zip",
        "index": "https://www.estv.admin.ch/de/quellensteuertarife-import-in-lohnbuchhaltungssysteme",
        "record_format": "https://www.estv.admin.ch/dam/de/sd-web/RstQtKFUkAUH/qst-tarife-recordformate-loehne-2027-de.pdf",
        "file": "tar2026txt.zip",
        "sha256": "619b53e364545ffcd32e01669983326f79e5dea82c520de5e158c4e9e10943d6",
        "bundled_dir": "qst_tariffs_2026",
        "bundled_bands": 2804508,
        "manifest_sha256": "2ad86b915e083026e863a5fbcd29ab8ed1a1b4cfd32700bacfa2e11d0eb99170",
    },
}


class QstTariffError(ValueError):
    """The request is outside what ESTV's published tariffs cover (year, canton or code)."""


@dataclass(frozen=True)
class QstRate:
    year: int
    canton: str                 # "CH-ZH"
    code: str                   # the ESTV QSt code actually used, e.g. "A0N"
    rate_pct: Decimal
    min_tax: Decimal            # CHF; 0.00 when the band states no minimum tax
    income_from: Decimal        # CHF
    row_id: str                 # replay identity: "ESTV:2026:ZH:A0N:801.00"
    tariff_id: str              # "ESTV:2026:CH-ZH"
    source_sha256: str


@dataclass(frozen=True)
class _Table:
    starts: array               # Rappen
    min_tax: array              # Rappen
    rates: array                # % x 100


def tariff_id(year: int, canton: str) -> str:
    return f"ESTV:{year}:{canton}"


def is_builtin_tariff_id(value) -> bool:
    return isinstance(value, str) and value.startswith("ESTV:")


def has_year(year: int) -> bool:
    return year in SOURCE_DOCUMENTS


def latest_year(on_or_before: int) -> Optional[int]:
    """The most recent tariff year held in code that is not after `on_or_before` (Group A carry-forward: a new year
    whose tariffs are not built in yet keeps using the last ones, the way an ended pack carries forward)."""
    years = [y for y in SOURCE_DOCUMENTS if y <= on_or_before]
    return max(years) if years else None


def _canton2(canton: str) -> str:
    text = (canton or "").strip().upper()
    code = text[3:] if text.startswith("CH-") else text
    if code not in CANTONS:
        raise QstTariffError(f"{canton!r} is not a Switzerland canton")
    return code


@lru_cache(maxsize=None)
def _manifest(year: int) -> dict:
    meta = SOURCE_DOCUMENTS.get(year)
    if meta is None:
        raise QstTariffError(f"no ESTV tax-at-source tariffs held for {year}")
    raw = (_HERE / meta["bundled_dir"] / "MANIFEST.json").read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != meta["manifest_sha256"]:
        raise QstTariffError(f"the {year} tariff manifest does not match its recorded checksum")
    return json.loads(raw)


@lru_cache(maxsize=64)
def _canton_tables(year: int, canton2: str) -> dict:
    manifest = _manifest(year)
    data = (_HERE / SOURCE_DOCUMENTS[year]["bundled_dir"] / f"{canton2}.json.gz").read_bytes()
    if hashlib.sha256(data).hexdigest() != manifest["files"].get(canton2):
        raise QstTariffError(f"the {year} {canton2} tariff file does not match its recorded checksum")
    decoded = json.loads(gzip.decompress(data))
    tables = {}
    for code, rows in decoded["codes"].items():
        starts, mins, rates = array("q"), array("q"), array("l")
        income, rate = 0, 0
        for d_from, _step, min_tax, d_rate in rows:          # delta-encoded by the build script
            income += d_from
            rate += d_rate
            starts.append(income)
            mins.append(min_tax)
            rates.append(rate)
        tables[code] = _Table(starts, mins, rates)
    return tables


def codes(year: int, canton: str) -> list:
    return sorted(_canton_tables(year, _canton2(canton)))


def split_qst_code(tariff_code, children, church_tax):
    """(tariff group, children, church tax) from what a worker profile holds. The employee import / bulk edit record
    the full ESTV code ("A0N": group, children, church tax Y/N) while the Switzerland panel records the group letter
    ("A") with separate children and church-tax fields (2026-12-09: an imported "A0N" blocked at calculation). A
    full code carries its own children and church tax and wins; a letter keeps the separate fields."""
    import re

    text = (tariff_code or "").strip().upper().replace(" ", "")
    m = re.fullmatch(r"([A-Z])(\d{1,2})([YN])", text)
    if m:
        group, count, church = m.groups()
        return group, int(count), church == "Y"
    return (text or None), children, church_tax


def qst_code(tariff_code: str, children: Optional[int], church_tax: Optional[bool]) -> str:
    """The ESTV QSt code for a worker's tariff group, children and church-tax answer."""
    group, children, church_tax = split_qst_code(tariff_code, children, church_tax)
    group = group or ""
    church = "Y" if church_tax else "N"
    if group in CATEGORY_CODES:
        return f"{group}{church}"
    if len(group) != 1 or not group.isalpha():
        raise QstTariffError(f"{tariff_code!r} is not an ESTV tariff group")
    if group in SINGLE_TARIFF_GROUPS:
        return f"{group}9N"
    count = int(children or 0)
    if count < 0:
        raise QstTariffError("children cannot be negative")
    return f"{group}{min(count, 9)}{church}"


def lookup(year: int, canton: str, tariff_code: str, children: Optional[int], church_tax: Optional[bool],
           income) -> QstRate:
    """The ESTV band for the worker's QSt code that contains `income` (CHF, the canton model's determination
    income). Below the first band nothing is due (rate 0)."""
    canton2 = _canton2(canton)
    tables = _canton_tables(year, canton2)
    code = qst_code(tariff_code, children, church_tax)
    table = tables.get(code)
    if table is None and code[:2] not in ("G9", "Q9", "V9"):
        other = code[:-1] + ("N" if code[-1] == "Y" else "Y")   # the canton publishes only one church-tax variant
        if other in tables:
            code, table = other, tables[other]
    if table is None:
        raise QstTariffError(f"ESTV {year} {canton2} has no tariff {code}")
    amount = Decimal(str(income))
    if amount < 0:
        raise QstTariffError("income cannot be negative")
    rappen = int((amount * HUNDRED).to_integral_value(rounding="ROUND_FLOOR"))
    index = bisect_right(table.starts, rappen) - 1
    sha = SOURCE_DOCUMENTS[year]["sha256"]
    if index < 0:
        return QstRate(year, f"CH-{canton2}", code, Decimal("0"), Decimal("0.00"), Decimal("0"),
                       f"ESTV:{year}:{canton2}:{code}:below", tariff_id(year, f"CH-{canton2}"), sha)
    start = Decimal(table.starts[index]) / HUNDRED
    return QstRate(
        year=year, canton=f"CH-{canton2}", code=code,
        rate_pct=Decimal(table.rates[index]) / HUNDRED,
        min_tax=Decimal(table.min_tax[index]) / HUNDRED,
        income_from=start,
        row_id=f"ESTV:{year}:{canton2}:{code}:{start:.2f}",
        tariff_id=tariff_id(year, f"CH-{canton2}"),
        source_sha256=sha,
    )
