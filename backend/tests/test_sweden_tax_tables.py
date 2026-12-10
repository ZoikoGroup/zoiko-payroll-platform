"""Skatteverket's 2026 tax tables held in code (engine/jurisdictions/sweden/tax_tables)."""

from __future__ import annotations

import hashlib
import html
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from app.modules.payroll.engine.jurisdictions.sweden import tax_tables as tt
from app.modules.payroll.engine.jurisdictions.sweden.tax_tables import (
    SwedishTaxTableError, monthly_withholding, one_time_rate)

D = Decimal
JUR_DOC = Path(__file__).resolve().parents[2] / "Jur_doc" / "sweden"


def _m(income, table="32", column="1"):
    return monthly_withholding(D(income), tax_year=2026, table=table, column=column)


def test_bundled_file_is_complete_and_unchanged():
    bands = tt._monthly_bands(2026)
    assert sorted(bands, key=int) == list(tt.TABLES)
    assert sum(len(b) for b in bands.values()) == tt.SOURCE_DOCUMENTS[2026]["monthly"]["bundled_rows"]


@pytest.mark.parametrize("table", tt.TABLES)
def test_every_table_covers_every_income_once(table):
    bands = tt._monthly_bands(2026)[table]
    assert bands[0].income_from == 1
    for prev, nxt in zip(bands, bands[1:]):
        assert nxt.income_from == prev.income_to + 1
    assert bands[-1].income_to is None and bands[-1].basis == "PERCENT"
    assert all(b.basis == "AMOUNT" for b in bands if b.income_to is not None and b.income_to <= 80000)
    assert all(b.basis == "PERCENT" for b in bands if b.income_from >= 80001)


@pytest.mark.parametrize("table,expected", [("29", "5177"), ("32", "5703"), ("42", "7457")])
def test_published_amounts_at_30000(table, expected):
    r = _m("30000", table)
    assert r.basis == "AMOUNT" and r.withholding == D(expected)


def test_amount_band_edges_and_ore_use_whole_kronor():
    assert _m("2000").withholding == D("0")                 # band 1–2000
    assert _m("2001").withholding == D("150")               # band 2001–2100, column 1
    assert _m("2001", column="6").withholding == D("2")
    assert _m("2000.99").withholding == D("0")              # öre do not move the income into the next band
    assert _m("30000.50").band_to == 30000


def test_80000_is_an_amount_and_80001_is_a_percent_of_the_whole_income():
    at = _m("80000")
    assert at.basis == "AMOUNT" and at.withholding == D("25944")
    above = _m("80001")
    assert above.basis == "PERCENT" and above.published_value == D("32")
    assert above.withholding == D("80001") * D("0.32")


def test_open_ended_top_band():
    r = _m("2000000", column="4")
    assert r.band_to is None and r.published_value == D("44")
    assert r.withholding == D("880000")


def test_below_one_krona_withholds_nothing():
    r = _m("0.50")
    assert r.basis == "BELOW_TABLE" and r.withholding == D("0")


def test_unknown_year_table_or_column_is_refused():
    with pytest.raises(SwedishTaxTableError):
        monthly_withholding(D("30000"), tax_year=2027, table="32", column="1")
    with pytest.raises(SwedishTaxTableError):
        _m("30000", table="28")
    with pytest.raises(SwedishTaxTableError):
        _m("30000", column="7")
    with pytest.raises(SwedishTaxTableError):
        one_time_rate(D("300000"), tax_year=2027, column="1")
    assert tt.has_tables(2026) and not tt.has_tables(2027)


@pytest.mark.parametrize("column,income,pct", [
    ("1", "25041", 0), ("1", "25042", 10), ("1", "82800", 10), ("1", "82801", 21), ("1", "660000", 34),
    ("1", "660001", 54), ("2", "65800", 0), ("2", "65801", 26), ("2", "900000", 55), ("3", "331201", 26),
    ("4", "25042", 3), ("4", "54001", 22), ("4", "700000", 46), ("5", "32401", 29), ("5", "184801", 38),
    ("6", "25042", 29), ("6", "160801", 34), ("6", "0", 0),
])
def test_one_time_rate_band_edges(column, income, pct):
    assert one_time_rate(D(income), tax_year=2026, column=column).rate_pct == D(pct)


def test_one_time_tables_cover_every_annual_income_once():
    for column, bands in tt.ONE_TIME_TABLES[2026].items():
        assert bands[0][0] == 0 and bands[-1][1] is None, column
        for prev, nxt in zip(bands, bands[1:]):
            assert nxt[0] == prev[1] + 1, column


# ── The bundled figures equal Skatteverket's published files (runs where Jur_doc/sweden holds them;
#    Jur_doc/ is not in git, so CI skips these) ──────────────────────────────────────────────────────────

_MONTHLY_SRC = JUR_DOC / tt.SOURCE_DOCUMENTS[2026]["monthly"]["file"]
_ONE_TIME_SRC = JUR_DOC / tt.SOURCE_DOCUMENTS[2026]["one_time"]["file"]


@pytest.mark.skipif(not _MONTHLY_SRC.exists(), reason="Skatteverket open-data file not present (local only)")
def test_every_bundled_row_equals_the_open_data():
    raw = _MONTHLY_SRC.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == tt.SOURCE_DOCUMENTS[2026]["monthly"]["sha256"]
    rows = json.loads(raw)
    rows = rows["results"] if isinstance(rows, dict) else rows
    bands = {(b.table, b.income_from): b for bs in tt._monthly_bands(2026).values() for b in bs}
    assert len(rows) == len(bands)
    for r in rows:
        b = bands[(r["tabellnr"], int(r["inkomst fr.o.m."]))]
        to = str(r["inkomst t.o.m."]).strip()
        assert b.income_to == (int(to) if to else None)
        assert b.basis == {"30B": "AMOUNT", "30%": "PERCENT"}[r["antal dgr"]]
        assert b.values == tuple(int(r[f"kolumn {c}"]) for c in tt.COLUMNS)


@pytest.mark.skipif(not _ONE_TIME_SRC.exists(), reason="Skatteverket one-time page not present (local only)")
def test_one_time_tables_equal_the_published_page():
    raw = _ONE_TIME_SRC.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == tt.SOURCE_DOCUMENTS[2026]["one_time"]["sha256"]
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", raw.decode("utf-8"), flags=re.S)
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text)))
    for column, bands in tt.ONE_TIME_TABLES[2026].items():
        start = text.index(f"Engångstabell kolumn {column} för inkomståret 2026")
        ends = [i for i in (text.find("Engångstabell kolumn", start + 10), text.find("För sjömän", start)) if i > 0]
        section = text[start:min(ends)]                # the seamen's tables follow column 6
        kr = r"\d{1,3}(?: \d{3})*"                     # Swedish thousands: "477 601"
        published = re.findall(rf"({kr}) – (?:({kr}) )?(\d+) %", section)
        parsed = tuple((int(lo.replace(" ", "")), int(hi.replace(" ", "")) if hi else None, int(pct))
                       for lo, hi, pct in published)
        assert parsed == bands, column
