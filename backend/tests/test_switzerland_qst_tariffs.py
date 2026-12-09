"""ESTV's 2026 tax-at-source wage tariffs held in code (engine/jurisdictions/switzerland/qst_tariffs)."""

from __future__ import annotations

import hashlib
import io
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest

from app.modules.payroll.engine.jurisdictions.switzerland import qst_tariffs as qt
from app.modules.payroll.engine.jurisdictions.switzerland.qst_tariffs import QstTariffError, lookup

D = Decimal
JUR_DOC = Path(__file__).resolve().parents[2] / "Jur_doc" / "switzerland" / "estv_qst_2026"


def _q(canton, code, children, church, income):
    return lookup(2026, canton, code, children, church, D(income))


def test_every_canton_is_held_and_unchanged():
    manifest = qt._manifest(2026)
    assert sorted(manifest["files"]) == list(qt.CANTONS)
    bands = sum(len(t.starts) for c in qt.CANTONS for t in qt._canton_tables(2026, c).values())
    assert bands == qt.SOURCE_DOCUMENTS[2026]["bundled_bands"]


@pytest.mark.parametrize("canton,code,children,church,income,rate,start", [
    ("CH-ZH", "A", 0, False, "5000", "5.52", "4951"),         # raw: 0601ZHA0N 20260101 000495100 000005000 ... 00552
    ("CH-BE", "B", 2, False, "6525", "4.10", "6501"),         # raw: 0601BEB2N 20260101 000650100 000005000 02 ... 00410
    ("CH-ZH", "A", 0, False, "1000000", "31.27", "100001"),   # open top band
    ("CH-ZH", "A", 0, False, "800.99", "0.25", "1"),          # ZH: 1.00 + 800.00 -> next band starts 801.00
    ("CH-ZH", "A", 0, False, "801.00", "0.24", "801"),
])
def test_published_bands(canton, code, children, church, income, rate, start):
    hit = _q(canton, code, children, church, income)
    assert (hit.rate_pct, hit.income_from) == (D(rate), D(start))
    assert hit.row_id == f"ESTV:2026:{canton[3:]}:{hit.code}:{D(start):.2f}" and hit.tariff_id == f"ESTV:2026:{canton}"


def test_geneva_inclusive_steps_have_no_gap():
    # GE states each step to the band's last 5-Rappen value: 0.00 + 2449.95, next band 2450.00.
    assert _q("CH-GE", "A", 0, False, "2449.99").income_from == D("0")
    assert _q("CH-GE", "A", 0, False, "2450.00").income_from == D("2450")


def test_codes_church_tax_single_tariff_groups_and_categories():
    assert qt.qst_code("A", 0, True) == "A0Y" and qt.qst_code("c", 12, False) == "C9N"
    assert qt.qst_code("G", 3, True) == "G9N" and _q("CH-ZH", "G", 3, True, "4000").code == "G9N"
    assert _q("CH-GE", "A", 0, True, "5000").code == "A0N"     # GE publishes only N: used for either answer
    assert _q("CH-BE", "HE", 0, False, "10000").rate_pct == D("23")   # record type 11: board members


def test_below_the_first_band_nothing_is_due():
    hit = _q("CH-ZH", "A", 0, False, "0.50")
    assert hit.rate_pct == D("0") and hit.min_tax == D("0")


def test_unknown_year_canton_or_code_is_refused():
    with pytest.raises(QstTariffError):
        lookup(2027, "CH-ZH", "A", 0, False, D("5000"))
    with pytest.raises(QstTariffError):
        _q("CH-XX", "A", 0, False, "5000")
    with pytest.raises(QstTariffError):
        _q("CH-ZH", "H", 0, False, "5000")                    # H is only published with 1-9 children
    assert qt.latest_year(2027) == 2026 and qt.latest_year(2025) is None


# ── Every bundled band equals ESTV's file (runs where Jur_doc holds it; Jur_doc/ is not in git, CI skips) ──────

_SOURCE = JUR_DOC / qt.SOURCE_DOCUMENTS[2026]["file"]


@pytest.mark.skipif(not _SOURCE.exists(), reason="ESTV tariff file not present (local only)")
def test_every_bundled_band_equals_the_estv_file():
    raw = _SOURCE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == qt.SOURCE_DOCUMENTS[2026]["sha256"]
    checked = 0
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for name in zf.namelist():
            canton = name[5:7].upper()
            tables = qt._canton_tables(2026, canton)
            position = {}
            for line in zf.read(name).decode("latin-1").splitlines():
                if line[:2] not in ("06", "11"):
                    continue
                code = line[6:16].strip()
                i = position.get(code, 0)
                position[code] = i + 1
                t = tables[code]
                assert (t.starts[i], t.min_tax[i], t.rates[i]) == (int(line[24:33]), int(line[45:54]), int(line[54:59]))
                checked += 1
    assert checked == qt.SOURCE_DOCUMENTS[2026]["bundled_bands"]


@pytest.mark.parametrize("code,children,church,expected", [
    ("A0N", None, None, ("A", 0, False)),        # import / bulk edit: the full ESTV code carries its own facts
    ("b2y", 0, False, ("B", 2, True)),           # ...and wins over separate fields
    ("A", 1, True, ("A", 1, True)),              # Switzerland panel: letter + separate fields
    ("G9N", None, None, ("G", 9, False)),
    (None, 0, False, (None, 0, False)),
])
def test_split_qst_code_accepts_the_full_code_and_the_letter(code, children, church, expected):
    assert qt.split_qst_code(code, children, church) == expected


def test_lookup_with_the_full_code_equals_the_letter_with_fields():
    assert _q("CH-ZH", "A0N", None, None, "5000").rate_pct == _q("CH-ZH", "A", 0, False, "5000").rate_pct == D("5.52")
