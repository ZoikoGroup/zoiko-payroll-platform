"""Japan Super Admin pack-data entry (ZP-JP-ENG-001).

Until this module the Japan pack's authority tables (NTA withholding, year-end adjustment, SMR grades, Kyokai health
rates, minimum wage, holidays) could only be filled by a developer: the generic slab form has no `tax_column`,
`tax_table_number`, `flat_amount`, per-row `tax_regime` / `jurisdiction_state` and none of the JP_* rule types. This is
the governed way in. It never carries or invents a statutory value: every number comes from a file a Super Admin fills
from the official document, and every import names its evidence-register source (S1-S17).

  * import_table   - one table from a CSV / XLSX, checked row by row (columns, enums, JIS 01-47, dates, decimals, bands
                     contiguous and not overlapping, the template's example rows refused) BEFORE anything is written.
                     dry_run (the default of the route) writes nothing. A real import is all-or-nothing, lands in a
                     DRAFT pack only, and is audited with the importer, the source reference, the file checksum and the
                     reason.
  * set_earning_class - one of the REVIEW earning-classification rows (the rows the specification already decided stay
                     locked), with a source reference and a reason.
  * set_scalar     - a jp_* parameter row (text values only from the engine's vocabulary).
  * progress       - per table: rows present, pack approval, dates covered, whether 2027 is covered.

Governance (maker-checker) is the platform's pack approval and nothing new: every write here sets the pack's last editor,
clears an earlier approval and is returned by `statutory_editors`, so japan_service's `statutory_editors` hook makes
set_jurisdiction_pack_approver refuse anyone who made one of this version's edits. A second Super Admin approves the pack.
"""
from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Callable, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException

JP = "JP"
EXAMPLE_MARK = "EXAMPLE"
EXAMPLE_NOTE = "EXAMPLE - NOT REAL DATA - DELETE THIS ROW"
NOTE_COLUMN = "note"
AUDIT_TYPES = ("jp_statutory_table", "jp_earning_class", "jp_scalar", "tax_slab", "contribution_rate")
MAX_ROWS = 5000
MAX_BYTES = 2 * 1024 * 1024
_MONEY_LIMIT = Decimal("99999999.99")          # payroll_tax_slabs.flat_amount is NUMERIC(10, 2)
_BAND_LIMIT = Decimal("999999999999.99")       # min / max amount are NUMERIC(14, 2)
_LEGAL = "Japan statutory configuration (ZP-JP-ENG-001)"
_ZERO = Decimal("0")
_YEAR_2027 = date(2027, 1, 1)


def _content():
    from app.modules.payroll.engine.countries import japan_content

    return japan_content


# ── column validators ───────────────────────────────────────────────────────
@dataclass
class Col:
    name: str
    kind: str                      # enum | int | money | signed | rate | date | jis | text
    required: bool = False
    field: str = ""                # the TaxSlab attribute the value lands in
    values: tuple = ()
    low: int = 0
    high: int = 0
    hint: str = ""


@dataclass
class Table:
    rule_type: str
    label: str
    sources: tuple
    gate: str
    columns: list
    group: tuple = ()              # column names whose values separate independent band sets
    banded: bool = True            # rows are contiguous amount bands (band_from / band_to)
    dated: bool = True             # the engine selects rows by effective date for this table
    unique: tuple = ()             # columns that identify one row (non-band tables)
    unique_start: bool = False     # the engine takes the latest start date, so only a repeated start date conflicts
    latest_wins: bool = False      # banded, but the engine takes the row with the latest start date
    needs_value: tuple = ()        # at least one of these columns must be filled
    example: dict = field(default_factory=dict)
    note: str = ""


def _band(name_from="band_from", name_to="band_to"):
    return [Col(name_from, "money", True, "min_amount", hint="lower bound of the band (JPY, inclusive)"),
            Col(name_to, "money", False, "max_amount", hint="upper bound (exclusive); empty = open-ended last band")]


def _dates(required_from=False):
    return [Col("effective_from", "date", required_from, "effective_from", hint="YYYY-MM-DD"),
            Col("effective_to", "date", False, "effective_to", hint="YYYY-MM-DD, empty = open")]


_DECLARATION = ("PRIMARY", "SECONDARY")


def _tables() -> dict:
    c = _content()
    out = {}

    def add(table: Table):
        out[table.rule_type] = table

    add(Table(
        c.JP_WHT_MONTHLY_RULE, "NTA monthly withholding table", ("S1",), "G1",
        [Col("tax_column", "enum", True, "tax_column", _DECLARATION, hint="PRIMARY (kou) or SECONDARY (otsu); the daily column is not supported"),
         Col("dependants", "int", True, "tax_table_number", low=0, high=7, hint="dependants 0-7"),
         *_band("pay_from", "pay_to"),
         Col("tax_amount", "money", True, "flat_amount", hint="withholding tax for the band (JPY)")],
        group=("tax_column", "dependants"), dated=False,
        example={"tax_column": "PRIMARY", "dependants": "0", "pay_from": "0", "pay_to": "1", "tax_amount": "0"},
        note="The engine picks this table by the pack window, not by row dates: next year's table goes into a new pack version."))
    add(Table(
        c.JP_WHT_CMP_EID_RULE, "Computer method: employment-income deduction", ("S1",), "G1",
        [*_band(), Col("amount", "signed", False, "flat_amount", hint="fixed part (JPY, may be negative)"),
         Col("rate_pct", "rate", False, "rate_pct", hint="percent of the base, e.g. 40 for 40%")],
        needs_value=("amount", "rate_pct"), dated=False,
        example={"band_from": "0", "band_to": "1", "amount": "0"},
        note="deduction = amount + base x rate_pct. Selected by the pack window, not by row dates."))
    add(Table(
        c.JP_WHT_CMP_RATE_RULE, "Computer method: tax rates", ("S1",), "G1",
        [*_band(), Col("rate_pct", "rate", True, "rate_pct", hint="percent of taxable income, e.g. 5.105"),
         Col("amount", "money", False, "flat_amount", hint="deduction subtracted from the tax (JPY)")],
        dated=False, example={"band_from": "0", "band_to": "1", "rate_pct": "0", "amount": "0"},
        note="tax = taxable x rate_pct - amount. Selected by the pack window, not by row dates."))
    add(Table(
        c.JP_WHT_BONUS_RULE, "NTA bonus rate table", ("S1",), "G1",
        [Col("tax_column", "enum", True, "tax_column", _DECLARATION, hint="PRIMARY or SECONDARY"),
         Col("dependants", "int", False, "tax_table_number", low=0, high=7,
             hint="PRIMARY: 0-7 (required). SECONDARY: leave empty"),
         *_band("prior_month_from", "prior_month_to"),
         Col("rate_pct", "rate", True, "rate_pct", hint="percent of the bonus"), *_dates()],
        group=("tax_column", "dependants"),
        example={"tax_column": "PRIMARY", "dependants": "0", "prior_month_from": "0", "prior_month_to": "1", "rate_pct": "0"}))
    ye_value = ("amount", "rate_pct")
    add(Table(
        c.JP_YEA_EID_RULE, "Year-end adjustment: employment-income deduction", ("S3",), "G1",
        [*_band("annual_pay_from", "annual_pay_to"), Col("amount", "signed", False, "flat_amount", hint="fixed part (JPY, may be negative)"),
         Col("rate_pct", "rate", False, "rate_pct", hint="percent of annual pay"), *_dates()],
        needs_value=ye_value, example={"annual_pay_from": "0", "annual_pay_to": "1", "amount": "0"}))
    add(Table(
        c.JP_YEA_BASIC_RULE, "Year-end adjustment: basic deduction", ("S3",), "G1",
        [*_band("total_income_from", "total_income_to"), Col("amount", "money", True, "flat_amount", hint="deduction (JPY)"), *_dates()],
        example={"total_income_from": "0", "total_income_to": "1", "amount": "0"}))
    add(Table(
        c.JP_YEA_SPOUSE_RULE, "Year-end adjustment: spouse deduction", ("S3",), "G1",
        [*_band("spouse_income_from", "spouse_income_to"), Col("amount", "money", True, "flat_amount", hint="deduction (JPY)"), *_dates()],
        example={"spouse_income_from": "0", "spouse_income_to": "1", "amount": "0"}))
    add(Table(
        c.JP_YEA_DEPENDANT_RULE, "Year-end adjustment: dependant deduction per category", ("S3",), "G1",
        [Col("category", "text", True, "filing_status", hint="the category code the declaration uses, e.g. GENERAL (max 30)"),
         Col("amount", "money", True, "flat_amount", hint="deduction per person (JPY)"), *_dates()],
        banded=False, unique=("category",), example={"category": "EXAMPLE_CATEGORY", "amount": "0"}))
    add(Table(
        c.JP_YEA_LIFE_INS_RULE, "Year-end adjustment: life-insurance premium deduction", ("S3",), "G1",
        [*_band("premium_from", "premium_to"), Col("amount", "signed", False, "flat_amount", hint="fixed part (JPY)"),
         Col("rate_pct", "rate", False, "rate_pct", hint="percent of the premium"), *_dates()],
        needs_value=ye_value, example={"premium_from": "0", "premium_to": "1", "amount": "0"}))
    add(Table(
        c.JP_YEA_RATE_RULE, "Year-end adjustment: annual income-tax rates", ("S3",), "G1",
        [*_band("taxable_from", "taxable_to"), Col("rate_pct", "rate", True, "rate_pct", hint="percent of taxable income"),
         Col("amount", "money", False, "flat_amount", hint="quick deduction subtracted (JPY)"), *_dates()],
        example={"taxable_from": "0", "taxable_to": "1", "rate_pct": "0", "amount": "0"}))
    add(Table(
        c.JP_SMR_GRADE_RULE, "Standard monthly remuneration (SMR) grades", ("S7",), "G3",
        [Col("scheme", "enum", True, "filing_status", ("HEALTH", "PENSION"), hint="HEALTH or PENSION: separate grade tables"),
         Col("grade", "int", True, "tax_table_number", low=1, high=999, hint="grade number"),
         *_band("remuneration_from", "remuneration_to"),
         Col("smr_amount", "money", True, "flat_amount", hint="the standard monthly remuneration (JPY)"), *_dates()],
        group=("scheme",), latest_wins=True, example={"scheme": "HEALTH", "grade": "1", "remuneration_from": "0", "remuneration_to": "1", "smr_amount": "0"}))
    add(Table(
        c.JP_HEALTH_RATE_RULE, "Health-insurance rates (insurer / prefecture)", ("S10",), "G3",
        [Col("insurer_type", "enum", True, "tax_regime", tuple(c.HEALTH_INSURER_TYPES), hint="KYOKAI_KENPO or HEALTH_INSURANCE_SOCIETY"),
         Col("prefecture_or_insurer_code", "text", True, "jurisdiction_state",
             hint="KYOKAI_KENPO: JIS prefecture 01-47. SOCIETY: the insurer code"),
         Col("rate_pct", "rate", True, "rate_pct", hint="TOTAL health rate in percent, e.g. 9.91"),
         Col("effective_from", "date", True, "effective_from", hint="YYYY-MM-DD"),
         Col("effective_to", "date", False, "effective_to", hint="YYYY-MM-DD, empty = open")],
        banded=False, unique=("insurer_type", "prefecture_or_insurer_code"), unique_start=True,
        example={"insurer_type": "KYOKAI_KENPO", "prefecture_or_insurer_code": "13", "rate_pct": "0", "effective_from": "2000-01-01"}))
    add(Table(
        c.JP_MIN_WAGE_RULE, "Prefectural minimum wages", ("S15",), "G4",
        [Col("prefecture", "jis", True, "jurisdiction_state", hint="JIS prefecture code 01-47"),
         Col("hourly_minimum", "money", True, "flat_amount", hint="hourly minimum wage (JPY)"),
         Col("effective_from", "date", True, "effective_from", hint="YYYY-MM-DD; a future rate is never used before this date"),
         Col("effective_to", "date", False, "effective_to", hint="YYYY-MM-DD, empty = open")],
        banded=False, unique=("prefecture",), unique_start=True, example={"prefecture": "13", "hourly_minimum": "0", "effective_from": "2000-01-01"}))
    add(Table(
        c.JP_HOLIDAY_RULE, "Statutory holidays", ("S14",), "G4",
        [Col("holiday_date", "date", True, "effective_from", hint="YYYY-MM-DD"),
         Col("name", "text", True, "rate_label", hint="holiday name (max 100)")],
        banded=False, unique=("holiday_date",), example={"holiday_date": "2000-01-01", "name": "EXAMPLE HOLIDAY"}))
    return out


def tables() -> dict:
    return _tables()


def table_spec(rule_type: str) -> Table:
    spec = _tables().get((rule_type or "").upper())
    if spec is None:
        raise BadRequestException(f"Unknown Japan table {rule_type!r}. Valid: {', '.join(_tables())}.")
    return spec


# ── template ────────────────────────────────────────────────────────────────
def template_headers(spec: Table) -> list:
    return [col.name for col in spec.columns] + [NOTE_COLUMN]


def template_example(spec: Table) -> list:
    return [spec.example.get(col.name, "") for col in spec.columns] + [EXAMPLE_NOTE]


def import_template(rule_type: str, fmt: str = "csv") -> tuple:
    """(filename, bytes, media type). One obviously fake example row, refused on import by its note."""
    spec = table_spec(rule_type)
    name = f"japan_{spec.rule_type.lower()}_template"
    headers, example = template_headers(spec), template_example(spec)
    if fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font

        wb = Workbook()
        ws = wb.active
        ws.title = "Instructions"
        sources = ", ".join(spec.sources)
        for line in (
                ("table", f"{spec.rule_type} - {spec.label}"),
                ("source", f"Fill ONLY from the official document ({sources}); name it on the import screen."),
                ("rows", "Delete the EXAMPLE row. A row whose note starts with EXAMPLE is refused on import."),
                ("bands", "Bands are contiguous and do not overlap: each band_to equals the next band_from." if spec.banded else "One row per key."),
                ("note", spec.note or "-")) + tuple((c.name, c.hint or "-") for c in spec.columns):
            ws.append(list(line))
        sheet = wb.create_sheet(spec.rule_type[:31])
        sheet.append(headers)
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        sheet.append(example)
        buf = io.BytesIO()
        wb.save(buf)
        return f"{name}.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(headers)
    writer.writerow(example)
    return f"{name}.csv", ("﻿" + out.getvalue()).encode("utf-8"), "text/csv"


# ── reading a file ──────────────────────────────────────────────────────────
def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return format(Decimal(repr(value)), "f")
    return str(value).strip()


def read_rows(data: bytes, filename: Optional[str], spec: Table) -> tuple:
    """(rows [(sheet row number, {header: text})], fatal problems)."""
    if not data:
        return [], ["the file is empty"]
    if len(data) > MAX_BYTES:
        return [], [f"the file is larger than {MAX_BYTES // 1024 // 1024} MB"]
    is_xlsx = data[:2] == b"PK" or (filename or "").lower().endswith(".xlsx")
    records = []
    if is_xlsx:
        try:
            from openpyxl import load_workbook

            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:                                    # openpyxl raises several unrelated types for bad files
            return [], ["the file is not a readable Excel workbook (.xlsx)"]
        names = [n for n in wb.sheetnames if n != "Instructions"]
        sheet = spec.rule_type[:31] if spec.rule_type[:31] in names else (names[0] if names else None)
        if sheet is None:
            return [], ["the workbook has no data sheet"]
        records = [[_cell_text(v) for v in row] for row in wb[sheet].iter_rows(values_only=True)]
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return [], ["the CSV is not UTF-8; save it as CSV UTF-8"]
        records = [[v.strip() for v in row] for row in csv.reader(io.StringIO(text))]
    if not records:
        return [], ["the file has no heading row"]
    headers = [h.strip() for h in records[0]]
    expected = template_headers(spec)
    missing = [h for h in expected[:-1] if h not in headers]
    extra = [h for h in headers if h and h not in expected]
    fatal = []
    if missing:
        fatal.append(f"column(s) missing from the heading row: {', '.join(missing)} (download a fresh template)")
    if extra:
        fatal.append(f"unknown column(s): {', '.join(extra)}; this table reads exactly: {', '.join(expected[:-1])}")
    if fatal:
        return [], fatal
    rows = []
    for index, values in enumerate(records[1:], start=2):
        values = list(values) + [""] * (len(headers) - len(values))
        record = {h: v for h, v in zip(headers, values) if h}
        if any(v != "" for v in record.values()):
            rows.append((index, record))
    if len(rows) > MAX_ROWS:
        return [], [f"more than {MAX_ROWS} rows; split the file"]
    return rows, []


# ── row validation ──────────────────────────────────────────────────────────
def _decimal(text: str, places: int, signed: bool, limit: Decimal) -> Decimal:
    try:
        value = Decimal(text.replace(",", ""))
    except (InvalidOperation, ValueError):
        raise ValueError("must be a number")
    if not value.is_finite():
        raise ValueError("must be a number")
    if -value.as_tuple().exponent > places:
        raise ValueError(f"has more than {places} decimal places (nothing is rounded silently)")
    if value < 0 and not signed:
        raise ValueError("cannot be negative")
    if abs(value) > limit:
        raise ValueError("is too large")
    return value


def _parse(col: Col, text: str):
    if col.kind == "enum":
        value = text.upper()
        if value not in col.values:
            raise ValueError(f"must be one of {', '.join(col.values)}")
        return value
    if col.kind == "int":
        if not text.lstrip("-").isdigit():
            raise ValueError("must be a whole number")
        number = int(text)
        if number < col.low or number > col.high:
            raise ValueError(f"must be between {col.low} and {col.high}")
        return str(number)
    if col.kind in ("money", "signed"):
        limit = _BAND_LIMIT if col.field in ("min_amount", "max_amount") else _MONEY_LIMIT
        return _decimal(text, 2, col.kind == "signed", limit)
    if col.kind == "rate":
        value = _decimal(text, 4, False, Decimal("100"))
        return value
    if col.kind == "date":
        try:
            if len(text) != 10 or text[4] != "-" or text[7] != "-":
                raise ValueError
            return date.fromisoformat(text)
        except ValueError:
            raise ValueError("must be a date written YYYY-MM-DD")
    if col.kind == "jis":
        if not (len(text) == 2 and text.isdigit() and 1 <= int(text) <= 47):
            raise ValueError("must be a two-digit JIS prefecture code 01-47")
        return text
    if col.kind == "text":
        limit = 100 if col.field == "rate_label" else 30 if col.field == "filing_status" else 100
        if len(text) > limit:
            raise ValueError(f"is longer than {limit} characters")
        return text
    return text


@dataclass
class Row:
    number: int
    values: dict                  # column name -> parsed value
    is_new: bool = True
    ref: str = ""


def _problem(errors: list, row, column, message):
    errors.append({"row": row, "column": column, "message": message})


def validate_rows(spec: Table, raw_rows: list, existing: list) -> tuple:
    """(parsed new rows, errors). `existing` are Rows already in the pack (checked against, never reported on)."""
    errors, parsed = [], []
    for number, record in raw_rows:
        note = record.get(NOTE_COLUMN, "")
        if EXAMPLE_MARK in note.upper() or any(EXAMPLE_MARK in str(v).upper() for v in record.values()):
            _problem(errors, number, NOTE_COLUMN, "this is the template's example row, not real data: delete it")
            continue
        values, row_ok = {}, True
        for col in spec.columns:
            text = record.get(col.name, "").strip()
            if text == "":
                if col.required:
                    _problem(errors, number, col.name, "is required")
                    row_ok = False
                values[col.name] = None
                continue
            try:
                values[col.name] = _parse(col, text)
            except ValueError as error:
                _problem(errors, number, col.name, str(error))
                row_ok = False
        if not row_ok:
            continue
        before = len(errors)
        _row_rules(spec, number, values, errors)
        if len(errors) == before:
            parsed.append(Row(number, values))
    errors.extend(_set_rules(spec, parsed, existing))
    return parsed, errors


def _row_rules(spec: Table, number: int, v: dict, errors: list):
    if spec.banded:
        low = next(v[c.name] for c in spec.columns if c.field == "min_amount")
        high_name = next(c.name for c in spec.columns if c.field == "max_amount")
        high = v[high_name]
        if high is not None and high <= low:
            _problem(errors, number, high_name, "must be greater than the band's lower bound")
    if spec.needs_value and all(v.get(name) is None for name in spec.needs_value):
        _problem(errors, number, spec.needs_value[0], f"fill at least one of: {', '.join(spec.needs_value)}")
    if spec.dated:
        start, end = v.get("effective_from"), v.get("effective_to")
        if start and end and end < start:
            _problem(errors, number, "effective_to", "cannot be before effective_from")
    if spec.rule_type == _content().JP_WHT_BONUS_RULE:
        if v["tax_column"] == "PRIMARY" and v["dependants"] is None:
            _problem(errors, number, "dependants", "is required for the PRIMARY column")
        if v["tax_column"] == "SECONDARY" and v["dependants"] is not None:
            _problem(errors, number, "dependants", "must be empty for the SECONDARY column (one rate per band)")
    if spec.rule_type == _content().JP_HEALTH_RATE_RULE:
        code = v["prefecture_or_insurer_code"]
        if v["insurer_type"] == "KYOKAI_KENPO" and not (len(code) == 2 and code.isdigit() and 1 <= int(code) <= 47):
            _problem(errors, number, "prefecture_or_insurer_code", "KYOKAI_KENPO needs a two-digit JIS prefecture code 01-47")


def _window(spec: Table, row: Row):
    if not spec.dated:
        return (None, None)
    if spec.rule_type == _content().JP_HOLIDAY_RULE:
        return (None, None)
    return (row.values.get("effective_from"), row.values.get("effective_to"))


def _overlap(a, b) -> bool:
    (af, at), (bf, bt) = a, b
    return (af is None or bt is None or af <= bt) and (bf is None or at is None or bf <= at)


def _set_rules(spec: Table, new: list, existing: list) -> list:
    """Bands contiguous and not overlapping per group and window; keys unique for the non-band tables."""
    errors = []
    everything = [*existing, *new]
    if spec.banded:
        lo_name = next(c.name for c in spec.columns if c.field == "min_amount")
        hi_name = next(c.name for c in spec.columns if c.field == "max_amount")

        def key(row):
            return tuple(str(row.values.get(name)) for name in spec.group)

        by_group = {}
        for row in everything:
            by_group.setdefault(key(row), []).append(row)
        for group, rows in by_group.items():
            label = " / ".join(f"{n}={v}" for n, v in zip(spec.group, group)) or "the table"
            # contiguity inside one exact window
            windows = {}
            for row in rows:
                windows.setdefault(_window(spec, row), []).append(row)
            for window, members in windows.items():
                members.sort(key=lambda r: r.values[lo_name])
                for prev, nxt in zip(members, members[1:]):
                    high = prev.values[hi_name]
                    culprit = nxt if nxt.is_new else prev
                    if not (prev.is_new or nxt.is_new):
                        continue
                    if high is None:
                        _problem(errors, culprit.number, lo_name,
                                 f"{label}: the open-ended band starting {prev.values[lo_name]} is not the last one")
                    elif nxt.values[lo_name] < high:
                        _problem(errors, culprit.number, lo_name,
                                 f"{label}: overlaps the band {prev.values[lo_name]}-{high} (row {prev.number or 'already in the pack'})")
                    elif nxt.values[lo_name] > high:
                        _problem(errors, nxt.number if nxt.is_new else prev.number, lo_name,
                                 f"{label}: gap between {high} and {nxt.values[lo_name]}; bands must be contiguous")
            if spec.rule_type == _content().JP_SMR_GRADE_RULE:
                for window, members in windows.items():
                    seen_grades = {}
                    for row in members:
                        grade = row.values["grade"]
                        if grade in seen_grades and (row.is_new or seen_grades[grade].is_new):
                            _problem(errors, (row if row.is_new else seen_grades[grade]).number, "grade",
                                     f"{label}: grade {grade} appears twice for the same dates")
                        seen_grades.setdefault(grade, row)
            if spec.latest_wins:
                continue
            # overlap across different windows (the engine cannot choose between them)
            for index, a in enumerate(rows):
                for b in rows[index + 1:]:
                    if _window(spec, a) == _window(spec, b) or not (a.is_new or b.is_new):
                        continue
                    if not _overlap(_window(spec, a), _window(spec, b)):
                        continue
                    a_hi, b_hi = a.values[hi_name], b.values[hi_name]
                    if (b_hi is None or a.values[lo_name] < b_hi) and (a_hi is None or b.values[lo_name] < a_hi):
                        culprit = a if a.is_new else b
                        _problem(errors, culprit.number, lo_name,
                                 f"{label}: overlaps another row for the same band whose dates also overlap")
    else:
        seen = {}
        for row in everything:
            ident = tuple(str(row.values.get(name)) for name in spec.unique)
            for other in seen.setdefault(ident, []):
                if not row.is_new:
                    continue
                if spec.unique_start:
                    clash = row.values.get("effective_from") == other.values.get("effective_from")
                else:
                    clash = _overlap(_window(spec, row), _window(spec, other))
                if clash:
                    where = f"row {other.number}" if other.is_new else "already in the pack"
                    _problem(errors, row.number, spec.unique[0],
                             f"{', '.join(ident)} already has a row for these dates ({where})")
            seen[ident].append(row)
    return errors


def existing_rows(db: Session, pack, spec: Table) -> list:
    from app.modules.payroll.models import TaxSlab

    out = []
    for slab in (db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id, TaxSlab.organization_id.is_(None),
                                          TaxSlab.rule_type == spec.rule_type).all()):
        values = {}
        for col in spec.columns:
            raw = getattr(slab, col.field, None)
            if col.kind == "int" and raw is not None:
                raw = str(int(str(raw)))
            if col.field == "flat_amount" and raw is not None:
                raw = Decimal(raw)
            values[col.name] = raw
        out.append(Row(0, values, is_new=False, ref=str(slab.id)))
    return out


# ── pack / source / audit ───────────────────────────────────────────────────
def _pack(db: Session, pack_row_id: int):
    from app.modules.payroll.models import JurisdictionPack

    pack = db.get(JurisdictionPack, pack_row_id)
    if pack is None or (pack.jurisdiction_country or "").upper() != JP or pack.pack_type != "tax":
        raise NotFoundException("Japan tax pack", pack_row_id)
    return pack


def _draft(pack):
    if pack.status != "Draft":
        raise BadRequestException(
            f"Pack {pack.pack_id} v{pack.version} is {pack.status}: Japan content is entered into a Draft pack only "
            "(create a new version to change an approved or active one).")


def _source(db: Session, source_ref: str, allowed: tuple, source_document_id=None):
    from app.modules.payroll.models import SourceArtifact

    ref = (source_ref or "").strip().upper()
    if ref not in _content().SOURCE_CODES:
        raise BadRequestException(f"A source reference is required: one of the evidence register {', '.join(_content().SOURCE_CODES)}.")
    if allowed and ref not in allowed:
        raise BadRequestException(f"{ref} is not a source for this table; use {', '.join(allowed)}.")
    artifact = (db.query(SourceArtifact).filter(SourceArtifact.form_number == f"ZP-JP-ENG-001 {ref}")
                .order_by(SourceArtifact.id).first())
    if artifact is None:
        raise BadRequestException(f"The evidence register entry {ref} is not in the database; seed the Japan pack first.")
    if source_document_id not in (None, ""):
        try:
            uploaded = db.get(SourceArtifact, int(source_document_id))
        except (TypeError, ValueError):
            uploaded = None
        if uploaded is None:
            raise BadRequestException(f"Source document {source_document_id} does not exist.")
        if uploaded.superseded_by_id is not None:
            raise BadRequestException(f"Source document {uploaded.id} has been superseded; use its replacement.")
        artifact = uploaded
    return ref, artifact


def _need(text: Optional[str], what: str, limit: int = 300) -> str:
    value = (text or "").strip()
    if not value:
        raise BadRequestException(f"{what} is required.")
    return value[:limit]


def _audit(db: Session, pack, actor_id, entity_type: str, entity_id: int, action: str, old: dict, new: dict, reason: str):
    from app.modules.payroll.service import _invalidate_pack_approval_on_edit, record_tax_audit

    _invalidate_pack_approval_on_edit(pack)
    if actor_id is not None:
        pack.updated_by_id = actor_id
    db.flush()
    record_tax_audit(db, actor_id=actor_id, action=action, entity_type=entity_type, entity_id=entity_id,
                     jurisdiction_pack_id=pack.id, tax_version=pack.version, legal_reference=_LEGAL,
                     old_value=old, new_value=new, reason=reason, auto_commit=False)


def statutory_editors(db: Session, pack) -> set:
    """Super Admins who edited a statutory row of this pack version: the pack approval refuses every one of them."""
    from app.modules.payroll.models import TaxConfigurationAudit as A

    rows = (db.query(A.actor_id).filter(A.jurisdiction_pack_id == pack.id, A.entity_type.in_(AUDIT_TYPES),
                                        A.actor_id.isnot(None)).distinct().all())
    return {r[0] for r in rows}


# ── import ──────────────────────────────────────────────────────────────────
def import_table(db: Session, pack_row_id: int, rule_type: str, data: bytes, filename: Optional[str], *, source_ref: str,
                 source_note: str, reason: str, actor_id, source_document_id=None, dry_run: bool = True) -> dict:
    spec = table_spec(rule_type)
    pack = _pack(db, pack_row_id)
    note = _need(source_note, "The page / section of the source document", 200)
    why = _need(reason, "A change reason")
    ref, artifact = _source(db, source_ref, spec.sources, source_document_id)
    if not dry_run:
        _draft(pack)
    raw, fatal = read_rows(data, filename, spec)
    errors, parsed = [], []
    if not fatal:
        if not raw:
            fatal = ["the file has no data rows"]
        else:
            parsed, errors = validate_rows(spec, raw, existing_rows(db, pack, spec))
    report = {"table": spec.rule_type, "label": spec.label, "packRowId": pack.id, "packStatus": pack.status,
              "sourceRef": ref, "fatal": fatal, "errors": errors, "rowCount": len(raw), "validRows": len(parsed),
              "dryRun": bool(dry_run), "written": 0, "importable": not fatal and not errors and bool(parsed),
              "draftOnly": pack.status == "Draft"}
    if dry_run:
        return report
    if fatal or errors or not parsed:
        raise BadRequestException(
            "Nothing was imported: " + ("; ".join(fatal) if fatal else
                                        f"{len(errors)} problem(s), the first: row {errors[0]['row']} {errors[0]['column']} "
                                        f"{errors[0]['message']}" if errors else "no valid rows") + ".")
    from app.modules.payroll.models import TaxSlab

    top = db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id).count()
    created = []
    for offset, row in enumerate(parsed, start=1):
        slab = TaxSlab(jurisdiction_pack_id=pack.id, organization_id=None, jurisdiction_country=JP, rule_type=spec.rule_type,
                       min_amount=_ZERO, max_amount=None, rate_pct=_ZERO, source_document_id=artifact.id,
                       sort_order=top + offset)
        for col in spec.columns:
            value = row.values.get(col.name)
            if value is None:
                continue
            if col.field == "rate_label":
                slab.rate_label = value[:150]
            elif col.field in ("tax_column", "tax_table_number", "filing_status", "tax_regime", "jurisdiction_state"):
                setattr(slab, col.field, str(value))
            else:
                setattr(slab, col.field, value)
        if spec.rule_type == _content().JP_HOLIDAY_RULE:
            slab.rate_label = row.values["name"][:150]
        else:
            slab.rate_label = f"{ref} {note}"[:150]
        slab.tax_formula = f"{spec.rule_type} import"[:150]
        db.add(slab)
        created.append(slab)
    db.flush()
    checksum = hashlib.sha256(data).hexdigest()
    _audit(db, pack, actor_id, "jp_statutory_table", pack.id, "import", {"table": spec.rule_type, "rows": 0},
           {"table": spec.rule_type, "rows": len(created), "ids": [s.id for s in created][:500], "sourceRef": ref,
            "sourceNote": note, "sourceDocumentId": artifact.id, "file": (filename or "")[:120], "sha256": checksum}, why)
    report.update(written=len(created), dryRun=False, importable=False, checksum=checksum)
    return report


# ── earning classification (item 2) ─────────────────────────────────────────
def _spec_treatments() -> dict:
    return {(o, comp): t for (o, t, comp, _label, _src) in _content().JP_EARNING_CLASSES}


def allowed_treatments(obligation: str, component: str) -> tuple:
    c = _content()
    out = ["INCLUDED", "EXCLUDED"]
    if component == "OVERTIME" and obligation in ("OT_BASE", "MIN_WAGE"):
        out.remove("INCLUDED")          # the engine refuses overtime inside its own premium base / the minimum-wage comparison
    if component == "BONUS" and obligation in ("OT_BASE", "MIN_WAGE"):
        out.append("BONUS_PATH")
    out.append("REVIEW")
    return tuple(t for t in out if t in c.TREATMENTS)


def earning_classes(db: Session, pack_row_id: int) -> dict:
    from app.modules.payroll.models import TaxSlab

    pack = _pack(db, pack_row_id)
    spec = _spec_treatments()
    rows = (db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id, TaxSlab.organization_id.is_(None),
                                     TaxSlab.rule_type == _content().JP_EARNING_CLASS_RULE)
            .order_by(TaxSlab.sort_order, TaxSlab.id).all())
    items = []
    for row in rows:
        decided = spec.get((row.tax_regime, row.filing_status), "REVIEW") != "REVIEW"
        items.append({"id": row.id, "obligation": row.tax_regime, "component": row.filing_status,
                      "treatment": row.assessment_basis, "label": row.rate_label, "locked": decided,
                      "lockedReason": "Decided by the specification (ZP-JP-ENG-001)." if decided else None,
                      "allowed": [] if decided else list(allowed_treatments(row.tax_regime, row.filing_status)),
                      "sourceDocumentId": row.source_document_id})
    return {"packRowId": pack.id, "status": pack.status, "rows": items,
            "reviewCount": sum(1 for i in items if i["treatment"] == "REVIEW"),
            "sources": [code for code, _ in _content().SOURCE_REFERENCES]}


def set_earning_class(db: Session, row_id: int, data: dict, actor_id) -> dict:
    from app.modules.payroll.models import TaxSlab

    row = db.get(TaxSlab, row_id)
    c = _content()
    if row is None or row.rule_type != c.JP_EARNING_CLASS_RULE or row.organization_id is not None:
        raise NotFoundException("Japan earning classification row", row_id)
    pack = _pack(db, row.jurisdiction_pack_id)
    _draft(pack)
    if _spec_treatments().get((row.tax_regime, row.filing_status), "REVIEW") != "REVIEW":
        raise BadRequestException(f"{row.tax_regime} / {row.filing_status} is decided by the specification and cannot be changed.")
    treatment = str(data.get("treatment") or "").strip().upper()
    if treatment not in allowed_treatments(row.tax_regime, row.filing_status):
        raise BadRequestException(
            f"{treatment or 'That value'} is not allowed for {row.tax_regime} / {row.filing_status}; "
            f"use {', '.join(allowed_treatments(row.tax_regime, row.filing_status))}.")
    ref, artifact = _source(db, data.get("sourceRef"), (), data.get("sourceDocumentId"))
    why = _need(data.get("reason"), "A change reason")
    old = {"treatment": row.assessment_basis, "sourceDocumentId": row.source_document_id}
    row.assessment_basis = treatment
    row.tax_formula = f"{row.tax_regime}: {row.filing_status} {treatment}"[:150]
    row.source_document_id = artifact.id
    _audit(db, pack, actor_id, "jp_earning_class", row.id, "update", old,
           {"treatment": treatment, "obligation": row.tax_regime, "component": row.filing_status, "sourceRef": ref,
            "sourceDocumentId": artifact.id}, why)
    return {"id": row.id, "obligation": row.tax_regime, "component": row.filing_status, "treatment": treatment}


# ── scalar parameters (item 3) ──────────────────────────────────────────────
NOT_SUPPORTED = "NOT_SUPPORTED"


def scalar_vocabulary() -> dict:
    """text key -> the values the engine understands. A policy with no engine vocabulary can only be recorded as
    NOT_SUPPORTED; free text would never be read by anything."""
    c = _content()
    vocab = {"jp_withholding_method": tuple(v for v in c.WITHHOLDING_METHODS if v != c.PENDING),
             "jp_correction_policy": tuple(v for v in c.CORRECTION_POLICIES if v != c.PENDING),
             "jp_premium_combination_rule": tuple(v for v in c.PREMIUM_COMBINATION_RULES if v != c.PENDING),
             "jp_supported_pay_frequencies": tuple(c.PAY_FREQUENCIES_SUPPORTED)}
    for key, kind in c.JP_PARAMETER_KEYS.items():
        if kind != "text" or key in vocab:
            continue
        if key.endswith("_split_rule"):
            vocab[key] = tuple(v for v in c.SPLIT_RULES if v != c.PENDING)
        elif key.endswith("rounding"):
            vocab[key] = tuple(v for v in c.ROUNDING_RULES if v != c.PENDING)
    # The withholding and standard-bonus-amount rounders read DOWN_<unit> (and the plain modes), never the 50-sen
    # HALF_DOWN rule of the insurance shares: offering HALF_DOWN there would save a value that blocks every calculation.
    for key in ("jp_wht_rounding", "jp_sba_rounding"):
        vocab[key] = tuple(v for v in vocab[key] if v.startswith("DOWN_"))
    return vocab


_FREE_TEXT = ("jp_night_window", "jp_smr_determination_months", "jp_smr_report_month", "jp_smr_application_months",
              "jp_resident_tax_collection_months", "jp_si_remittance_due", "jp_statutory_reports_due",
              "jp_yea_earliest_month")


def _text_problem(key: str, text: str) -> Optional[str]:
    vocab = scalar_vocabulary().get(key)
    if vocab is not None:
        return None if text in vocab else f"must be one of: {', '.join(vocab)}"
    if key in _FREE_TEXT:
        return None if 0 < len(text) <= 100 else "must be 1-100 characters"
    return None if text == NOT_SUPPORTED else (
        f"{key} has no engine vocabulary yet, so the only value that can be recorded is {NOT_SUPPORTED}")


def set_scalar(db: Session, row_id: int, data: dict, actor_id) -> dict:
    from app.modules.payroll.models import ContributionRate

    c = _content()
    row = db.get(ContributionRate, row_id)
    if row is None or row.organization_id is not None or row.component_key not in c.JP_PARAMETER_KEYS:
        raise NotFoundException("Japan pack parameter", row_id)
    pack = _pack(db, row.jurisdiction_pack_id)
    _draft(pack)
    kind = c.JP_PARAMETER_KEYS[row.component_key]
    ref, artifact = _source(db, data.get("sourceRef"), (), data.get("sourceDocumentId"))
    why = _need(data.get("reason"), "A change reason")
    old = {"textValue": row.text_value, "flatAmount": str(row.flat_amount) if row.flat_amount is not None else None,
           "employeeRatePct": str(row.employee_rate_pct) if row.employee_rate_pct is not None else None,
           "employerRatePct": str(row.employer_rate_pct) if row.employer_rate_pct is not None else None}
    problems = []
    if kind == "text":
        text = str(data.get("textValue") or "").strip().upper() if row.component_key in scalar_vocabulary() \
            or row.component_key not in _FREE_TEXT else str(data.get("textValue") or "").strip()
        problem = _text_problem(row.component_key, text)
        if problem:
            raise BadRequestException(f"{row.component_key}: {problem}.")
        row.text_value = text
        row.total = text[:50]
    elif kind in ("amount", "pct_total"):
        try:
            value = _decimal(str(data.get("flatAmount", "")).strip(), 4 if kind == "pct_total" else 2, False, _MONEY_LIMIT)
        except ValueError as error:
            raise BadRequestException(f"{row.component_key}: flatAmount {error}.")
        if kind == "pct_total" and value > 100:
            raise BadRequestException(f"{row.component_key}: a total rate cannot exceed 100 percent.")
        row.flat_amount = value
        row.total = (f"{value}% total" if kind == "pct_total" else str(value))[:50]
    else:                                                                # pct_pair
        values = {}
        for field_name, label in (("employeeRatePct", "employee"), ("employerRatePct", "employer")):
            try:
                values[label] = _decimal(str(data.get(field_name, "")).strip(), 4, False, Decimal("100"))
            except ValueError as error:
                problems.append(f"{field_name} {error}")
        if problems:
            raise BadRequestException(f"{row.component_key}: " + "; ".join(problems) + ".")
        row.employee_rate_pct, row.employer_rate_pct = values["employee"], values["employer"]
        row.employee_share, row.employer_share = f"{values['employee']}%"[:50], f"{values['employer']}%"[:50]
        row.total = f"{values['employee']}% / {values['employer']}%"[:50]
    row.source_document_id = artifact.id
    _audit(db, pack, actor_id, "jp_scalar", row.id, "update", old,
           {"key": row.component_key, "textValue": row.text_value,
            "flatAmount": str(row.flat_amount) if row.flat_amount is not None else None,
            "employeeRatePct": str(row.employee_rate_pct) if row.employee_rate_pct is not None else None,
            "employerRatePct": str(row.employer_rate_pct) if row.employer_rate_pct is not None else None,
            "sourceRef": ref, "sourceDocumentId": artifact.id}, why)
    return {"id": row.id, "key": row.component_key, "kind": kind}


def scalar_rows(db: Session, pack_row_id: int) -> dict:
    from app.modules.payroll.models import ContributionRate

    pack = _pack(db, pack_row_id)
    c = _content()
    rows = (db.query(ContributionRate).filter(ContributionRate.jurisdiction_pack_id == pack.id,
                                              ContributionRate.organization_id.is_(None))
            .order_by(ContributionRate.sort_order, ContributionRate.id).all())
    vocab = scalar_vocabulary()
    items = []
    for row in rows:
        kind = c.JP_PARAMETER_KEYS.get(row.component_key)
        if kind is None:
            continue
        pending = (row.text_value in (None, "", c.PENDING) if kind == "text"
                   else row.flat_amount is None if kind in ("amount", "pct_total")
                   else row.employee_rate_pct is None and row.employer_rate_pct is None)
        items.append({"id": row.id, "key": row.component_key, "label": row.label, "kind": kind, "notConfigured": pending,
                      "textValue": row.text_value, "flatAmount": str(row.flat_amount) if row.flat_amount is not None else None,
                      "employeeRatePct": str(row.employee_rate_pct) if row.employee_rate_pct is not None else None,
                      "employerRatePct": str(row.employer_rate_pct) if row.employer_rate_pct is not None else None,
                      "vocabulary": list(vocab.get(row.component_key, ())) if kind == "text" else [],
                      "onlyNotSupported": kind == "text" and row.component_key not in vocab and row.component_key not in _FREE_TEXT})
    return {"packRowId": pack.id, "status": pack.status, "rows": items,
            "sources": [code for code, _ in c.SOURCE_REFERENCES]}


# ── progress (item 4) ───────────────────────────────────────────────────────
def _pack_covers(pack, as_of: date) -> bool:
    return ((pack.effective_from is None or pack.effective_from <= as_of)
            and (pack.effective_to is None or pack.effective_to >= as_of))


def _covers(row, pack, as_of: date, dated: bool) -> bool:
    """Would the engine use this row on `as_of`? The pack is chosen by its own window first, then (for the tables the
    engine dates by row) the row's dates. The tables the engine selects by pack window alone count only inside a pack
    that itself starts in the new year: their values are one year's table, never carried into the next."""
    if not _pack_covers(pack, as_of):
        return False
    if not dated:
        return pack.effective_from is not None and pack.effective_from >= date(as_of.year, 1, 1)
    return ((row.effective_from is None or row.effective_from <= as_of)
            and (row.effective_to is None or row.effective_to >= as_of))


def progress(db: Session, pack_row_id: int) -> dict:
    from app.modules.payroll.models import ContributionRate, TaxSlab

    pack = _pack(db, pack_row_id)
    approved = pack.approved_by_id is not None and pack.status in ("Approved", "Active")
    slabs = db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id, TaxSlab.organization_id.is_(None)).all()
    c = _content()
    out = []
    for spec in _tables().values():
        rows = [s for s in slabs if s.rule_type == spec.rule_type]
        starts = [s.effective_from for s in rows if spec.dated and s.effective_from]
        ends = [s.effective_to for s in rows if spec.dated and s.effective_to]
        covers = bool(rows) and any(_covers(s, pack, _YEAR_2027, spec.dated) for s in rows)
        out.append({"table": spec.rule_type, "label": spec.label, "gate": spec.gate, "sources": list(spec.sources),
                    "rows": len(rows), "approved": bool(rows) and approved,
                    "coveredFrom": (min(starts).isoformat() if starts else (pack.effective_from.isoformat() if rows and pack.effective_from else None)),
                    "coveredTo": ("open" if rows and any(not s.effective_to for s in rows) and spec.dated and not ends
                                  else (max(ends).isoformat() if ends else (pack.effective_to.isoformat() if rows and pack.effective_to else None))),
                    "covers2027": covers,
                    "datedByRow": spec.dated,
                    "next": (None if covers or not rows else
                             f"the pack window ends {pack.effective_to}: 2027 needs a 2027 pack version" if not _pack_covers(pack, _YEAR_2027)
                             else "load the 2027 rows with their own effective dates" if spec.dated
                             else "needs a 2027 pack version: the engine selects this table by the pack window")})
    review = (db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id, TaxSlab.organization_id.is_(None),
                                       TaxSlab.rule_type == c.JP_EARNING_CLASS_RULE,
                                       TaxSlab.assessment_basis == "REVIEW").count())
    scalar_missing = [r["key"] for r in scalar_rows(db, pack.id)["rows"] if r["notConfigured"]]
    return {"packRowId": pack.id, "packId": pack.pack_id, "version": pack.version, "status": pack.status,
            "approved": approved, "approvedById": pack.approved_by_id, "lastEditorId": pack.updated_by_id,
            "window": {"from": pack.effective_from.isoformat() if pack.effective_from else None,
                       "to": pack.effective_to.isoformat() if pack.effective_to else None},
            "tables": out, "earningClassesInReview": review, "scalarsNotConfigured": scalar_missing,
            "editors": sorted(statutory_editors(db, pack)),
            "note": "Approval is the whole pack's: a second Super Admin (not an editor of this version) approves it."}
