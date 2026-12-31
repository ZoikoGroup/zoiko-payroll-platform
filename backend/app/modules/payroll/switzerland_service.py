"""
modules/payroll/switzerland_service.py
--------------------------------------
Switzerland (CH spec) governed data:

* Step 4 — Quellensteuer (QST) tariff ingestion (this docstring, below).
* Step 5 — employer scheme profiles, the versioned entity profile, CH earning
  classification (TaxabilityRule) and wage floors (CollectiveAgreement); see
  the section banner further down for its transaction contract.

A canton's QST tariff is never typed in or scraped: it enters the platform
only as an authority tariff FILE, imported byte-for-byte, and moves through

    IMPORTED -> VALIDATED | REJECTED -> APPROVED -> ACTIVE -> SUPERSEDED

* import   — SHA-256 identity, an identical file is refused (never re-imported
             as a second copy); parsed by the parser registered for the file's
             format_version; rows inserted exactly as parsed.
* validate — structural checks only (bands monotonic, no gaps/overlaps per
             tariff_code + children + church_tax, rates 0..100). The report is
             stored; a structurally unsound file is REJECTED. Validation never
             invents or "corrects" a figure.
* approve  — by a Super Admin other than the importer.
* activate — by a Super Admin other than the approver. Any ACTIVE file for the
             same canton whose period overlaps becomes SUPERSEDED.

Tariff rows are never updated or deleted (enforced at the ORM layer in
models.py). A SUPERSEDED file stays readable by id so a historical payslip can
always be replayed against the exact rows it used (lookup_qst_rate).
"""

import hashlib
import logging
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.payroll.engine.countries.switzerland_content import CH_CANTON_CODES, CH_CANTONS
from app.modules.payroll.engine.jurisdictions.switzerland import qst_tariffs as _qst_tariffs
from app.modules.payroll.models import ChQstTariffFile, ChQstTariffRow

SPEC = "CH spec — QST tariff ingestion"
MAX_TARIFF_FILE_BYTES = 50 * 1024 * 1024
# Files whose rows a calculation may read: the one live now, and every file
# that was live before (replay). A file that never reached ACTIVE never
# drives a calculation.
LOOKUP_STATUSES = ("ACTIVE", "SUPERSEDED")


def _audit(db, actor_id, action, entity_id, old=None, new=None, reason=None, commit=True):
    from app.modules.payroll.service import record_tax_audit

    record_tax_audit(db, actor_id=actor_id, action=action, entity_type="ch_qst_tariff_file", entity_id=entity_id,
                     legal_reference=SPEC, old_value=old, new_value=new, reason=reason, auto_commit=commit)


# ── Parsers (selected by format_version) ────────────────────────────────

class TariffParseError(ValueError):
    pass


# ESTV Quellensteuer tariff file — fixed-width record layout, 0-based
# [start, end) slices. EVERY position below is "VERIFY AGAINST ESTV SPEC":
# it is written from the ESTV "Aufbau der Tarifdateien" record description
# as understood at build time and has NOT been checked against the current
# published ESTV specification or a real ESTV file. Do not import a real
# canton file until each position is confirmed (and the synthetic test
# fixture updated to match).
ESTV_FIXED_WIDTH_V1_LAYOUT = {
    "record_type":      (0, 2),    # VERIFY AGAINST ESTV SPEC — "00" header / "06" tariff / "99" trailer
    "transaction_type": (2, 4),    # VERIFY AGAINST ESTV SPEC — "01" = new (only full snapshots accepted)
    "canton":           (4, 6),    # VERIFY AGAINST ESTV SPEC — 2-letter canton, e.g. "ZH"
    "tariff_code":      (6, 16),   # VERIFY AGAINST ESTV SPEC — e.g. "A0N" (group, children, church Y/N)
    "valid_from":       (16, 24),  # VERIFY AGAINST ESTV SPEC — YYYYMMDD
    "income_from":      (24, 33),  # VERIFY AGAINST ESTV SPEC — taxable income from, in Rappen (CHF x 100)
    "tariff_step":      (33, 42),  # VERIFY AGAINST ESTV SPEC — band width in Rappen; 0 = open-ended top band
    "sex_code":         (42, 43),  # VERIFY AGAINST ESTV SPEC — not used
    "children":         (43, 45),  # VERIFY AGAINST ESTV SPEC — number of children
    "min_tax":          (45, 54),  # VERIFY AGAINST ESTV SPEC — minimum tax in Rappen
    "rate":             (54, 59),  # VERIFY AGAINST ESTV SPEC — tax rate in % x 100 (e.g. 00125 = 1.25 %)
}
ESTV_FIXED_WIDTH_V1_RECORD_LEN = 59  # VERIFY AGAINST ESTV SPEC — minimum tariff-record length
ESTV_HEADER, ESTV_TARIFF, ESTV_TRAILER = "00", "06", "99"  # VERIFY AGAINST ESTV SPEC


def _field(line: str, name: str) -> str:
    start, end = ESTV_FIXED_WIDTH_V1_LAYOUT[name]
    return line[start:end]


def _digits(line: str, name: str, lineno: int) -> int:
    raw = _field(line, name)
    if not raw.isdigit():
        raise TariffParseError(f"line {lineno}: {name} must be digits, got {raw!r}")
    return int(raw)


def parse_estv_fixed_width_v1(file_bytes: bytes, canton: str) -> Tuple[List[dict], dict]:
    """ESTV fixed-width tariff file -> (row dicts, parse summary). Raises
    TariffParseError on any record it cannot read; nothing is guessed."""
    text = file_bytes.decode("latin-1")  # ESTV files are single-byte; latin-1 never fails, so bad bytes surface as field errors
    canton2 = canton[3:]
    rows, valid_from_dates, record_types = [], set(), {}
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        rtype = _field(line, "record_type")
        record_types[rtype] = record_types.get(rtype, 0) + 1
        if rtype in (ESTV_HEADER, ESTV_TRAILER):
            continue
        if rtype != ESTV_TARIFF:
            raise TariffParseError(f"line {lineno}: unknown record type {rtype!r}")
        if len(line) < ESTV_FIXED_WIDTH_V1_RECORD_LEN:
            raise TariffParseError(f"line {lineno}: tariff record shorter than {ESTV_FIXED_WIDTH_V1_RECORD_LEN} chars")
        if _field(line, "transaction_type") != "01":
            raise TariffParseError(f"line {lineno}: only transaction type 01 (full snapshot) is supported")
        if _field(line, "canton") != canton2:
            raise TariffParseError(f"line {lineno}: record canton {_field(line, 'canton')!r} is not {canton2!r}")
        code = _field(line, "tariff_code").strip()
        if len(code) < 3 or not code[0].isalpha() or code[-1] not in ("Y", "N"):
            raise TariffParseError(f"line {lineno}: unreadable tariff code {code!r}")
        children = _digits(line, "children", lineno)
        code_children = code[1:-1]
        if not code_children.isdigit() or int(code_children) != children:
            raise TariffParseError(f"line {lineno}: tariff code {code!r} disagrees with children field {children}")
        try:
            valid_from = datetime.strptime(_field(line, "valid_from"), "%Y%m%d").date()
        except ValueError:
            raise TariffParseError(f"line {lineno}: unreadable valid-from date {_field(line, 'valid_from')!r}")
        valid_from_dates.add(valid_from)
        income_from = Decimal(_digits(line, "income_from", lineno)) / 100
        step = Decimal(_digits(line, "tariff_step", lineno)) / 100
        rows.append({
            "tariff_code": code[0],
            "children": children,
            "church_tax": code[-1] == "Y",
            "income_from": income_from,
            "income_to": (income_from + step) if step > 0 else None,
            "rate_pct": Decimal(_digits(line, "rate", lineno)) / 100,
            "min_tax": Decimal(_digits(line, "min_tax", lineno)) / 100,
            "raw_record": line[:200],
        })
    if not rows:
        raise TariffParseError("the file contains no tariff records")
    return rows, {
        "parser": "parse_estv_fixed_width_v1",
        "recordTypes": record_types,
        "validFromDates": sorted(d.isoformat() for d in valid_from_dates),
    }


TARIFF_PARSERS: Dict[str, Callable[[bytes, str], Tuple[List[dict], dict]]] = {
    "ESTV_FIXED_WIDTH_V1": parse_estv_fixed_width_v1,
}


# ── Lifecycle ───────────────────────────────────────────────────────────

def _iso(value):
    return value.isoformat() if value else None


def _parse_date(value, name) -> Optional[date]:
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise BadRequestException(f"{name} must be an ISO date (YYYY-MM-DD)")


def tariff_file_view(row: ChQstTariffFile) -> dict:
    return {
        "id": row.id, "canton": row.canton, "taxYear": row.tax_year, "formatVersion": row.format_version,
        "publicationDate": _iso(row.publication_date), "effectiveFrom": _iso(row.effective_from),
        "effectiveTo": _iso(row.effective_to), "sourceDocumentId": row.source_document_id,
        "fileSha256": row.file_sha256, "rowCount": row.row_count, "status": row.status,
        "supersedesId": row.supersedes_id,
        "importedById": row.imported_by_id, "importedAt": _iso(row.imported_at),
        "approvedById": row.approved_by_id, "approvedAt": _iso(row.approved_at),
        "activatedById": row.activated_by_id, "activatedAt": _iso(row.activated_at),
        "validationReport": row.validation_report,
    }


def _get(db: Session, tariff_file_id: int, lock: bool = False) -> ChQstTariffFile:
    q = db.query(ChQstTariffFile).filter(ChQstTariffFile.id == tariff_file_id)
    row = (q.with_for_update() if lock else q).first()
    if row is None:
        raise NotFoundException("QST tariff file", tariff_file_id)
    return row


def get_qst_tariff_file(db: Session, tariff_file_id: int) -> dict:
    """Any status, including SUPERSEDED — the replay path reads by id."""
    return tariff_file_view(_get(db, tariff_file_id))


def list_qst_tariff_files(db: Session, canton: Optional[str] = None, status: Optional[str] = None) -> List[dict]:
    q = db.query(ChQstTariffFile)
    if canton:
        q = q.filter(ChQstTariffFile.canton == canton)
    if status:
        q = q.filter(ChQstTariffFile.status == status)
    return [tariff_file_view(r) for r in q.order_by(ChQstTariffFile.canton, ChQstTariffFile.id.desc())]


def import_qst_tariff_file(db: Session, canton: str, file_bytes: bytes, metadata: dict,
                           actor_id: Optional[int]) -> dict:
    """Import one authority tariff file for a canton. metadata keys:
    format_version (required, selects the parser), effective_from (required),
    effective_to, tax_year, publication_date, source_document_id."""
    if canton not in CH_CANTON_CODES:
        raise BadRequestException(f"canton must be one of the CH-XX codes, got {canton!r}")
    if not file_bytes:
        raise BadRequestException("the tariff file is empty")
    if len(file_bytes) > MAX_TARIFF_FILE_BYTES:
        raise BadRequestException(f"the tariff file exceeds {MAX_TARIFF_FILE_BYTES} bytes")
    format_version = (metadata.get("format_version") or "").strip()
    parser = TARIFF_PARSERS.get(format_version)
    if parser is None:
        raise BadRequestException(f"no parser for format_version {format_version!r} "
                                  f"(known: {', '.join(sorted(TARIFF_PARSERS))})")
    effective_from = _parse_date(metadata.get("effective_from"), "effective_from")
    effective_to = _parse_date(metadata.get("effective_to"), "effective_to")
    if effective_from is None:
        raise BadRequestException("effective_from is required")
    if effective_to is not None and effective_to < effective_from:
        raise BadRequestException("effective_to is before effective_from")

    sha = hashlib.sha256(file_bytes).hexdigest()
    existing = (db.query(ChQstTariffFile)
                .filter(ChQstTariffFile.canton == canton, ChQstTariffFile.file_sha256 == sha).first())
    if existing is not None:
        raise BadRequestException(f"this exact file (sha256 {sha[:12]}…) was already imported for {canton} "
                                  f"as tariff file {existing.id} ({existing.status})")
    try:
        parsed, summary = parser(file_bytes, canton)
    except TariffParseError as e:
        raise BadRequestException(f"tariff file could not be parsed: {e}")

    row = ChQstTariffFile(
        canton=canton, tax_year=metadata.get("tax_year"), format_version=format_version,
        publication_date=_parse_date(metadata.get("publication_date"), "publication_date"),
        effective_from=effective_from, effective_to=effective_to,
        source_document_id=metadata.get("source_document_id"), file_sha256=sha, row_count=len(parsed),
        status="IMPORTED", imported_by_id=actor_id, imported_at=datetime.utcnow(),
        validation_report={"import": summary},
    )
    db.add(row)
    db.flush()
    db.bulk_insert_mappings(ChQstTariffRow, [{**r, "tariff_file_id": row.id} for r in parsed])
    _audit(db, actor_id, "import", row.id, new={"status": "IMPORTED", "canton": canton, "fileSha256": sha,
                                                 "rowCount": len(parsed), "formatVersion": format_version},
           commit=False)
    db.commit()
    return tariff_file_view(row)


def _validate_rows(tariff_file: ChQstTariffFile, rows: List[ChQstTariffRow]) -> Tuple[List[str], List[str], int]:
    errors, warnings = [], []
    groups: Dict[tuple, List[ChQstTariffRow]] = {}
    for r in rows:
        groups.setdefault((r.tariff_code, r.children, r.church_tax), []).append(r)
        if r.rate_pct is None or not (Decimal("0") <= r.rate_pct <= Decimal("100")):
            errors.append(f"row {r.id}: rate {r.rate_pct} is outside 0..100")
        if r.min_tax is not None and r.min_tax < 0:
            errors.append(f"row {r.id}: negative minimum tax {r.min_tax}")
        if r.income_from is None or r.income_from < 0:
            errors.append(f"row {r.id}: income_from {r.income_from} is missing or negative")
    for (code, children, church), bands in groups.items():
        label = f"{code}/children={children}/church={'Y' if church else 'N'}"
        bands = sorted(bands, key=lambda b: (b.income_from is None, b.income_from or 0))
        if bands[0].income_from is not None and bands[0].income_from != 0:
            errors.append(f"{label}: first band starts at {bands[0].income_from}, not 0 (gap)")
        for i, b in enumerate(bands):
            last = i == len(bands) - 1
            if b.income_to is None and not last:
                errors.append(f"{label}: open-ended band at {b.income_from} is not the top band (overlap)")
            if b.income_to is not None and b.income_from is not None and b.income_to <= b.income_from:
                errors.append(f"{label}: band {b.income_from}..{b.income_to} is not increasing")
            if last:
                break
            nxt = bands[i + 1]
            if b.income_to is None or nxt.income_from is None:
                continue
            if nxt.income_from <= b.income_from:
                errors.append(f"{label}: duplicate band start {nxt.income_from} (overlap)")
            elif nxt.income_from > b.income_to:
                errors.append(f"{label}: gap between {b.income_to} and {nxt.income_from}")
            elif nxt.income_from < b.income_to:
                errors.append(f"{label}: bands {b.income_from}..{b.income_to} and {nxt.income_from}.. overlap")
            if (b.rate_pct is not None and nxt.rate_pct is not None and nxt.rate_pct < b.rate_pct):
                warnings.append(f"{label}: rate falls from {b.rate_pct} to {nxt.rate_pct} at {nxt.income_from}")
    if not rows:
        errors.append("the file has no tariff rows")
    if tariff_file.row_count != len(rows):
        errors.append(f"row_count {tariff_file.row_count} does not match the {len(rows)} stored rows")
    dates = ((tariff_file.validation_report or {}).get("import") or {}).get("validFromDates") or []
    if tariff_file.effective_from and any(d != tariff_file.effective_from.isoformat() for d in dates):
        errors.append(f"record valid-from dates {dates} disagree with effective_from "
                      f"{tariff_file.effective_from.isoformat()}")
    return errors, warnings, len(groups)


def validate_qst_tariff_file(db: Session, tariff_file_id: int, actor_id: Optional[int]) -> dict:
    tariff_file = _get(db, tariff_file_id, lock=True)
    if tariff_file.status != "IMPORTED":
        raise BadRequestException(f"only an IMPORTED tariff file can be validated (this one is {tariff_file.status})")
    rows = db.query(ChQstTariffRow).filter(ChQstTariffRow.tariff_file_id == tariff_file.id).all()
    errors, warnings, group_count = _validate_rows(tariff_file, rows)
    outcome = "REJECTED" if errors else "VALIDATED"
    tariff_file.validation_report = {
        **(tariff_file.validation_report or {}),
        "validation": {
            "outcome": outcome, "errors": errors, "warnings": warnings, "rowCount": len(rows),
            "groupCount": group_count, "validatedById": actor_id, "validatedAt": datetime.utcnow().isoformat(),
            "checks": ["rate_0_100", "income_from_non_negative", "bands_monotonic", "no_gaps", "no_overlaps",
                       "single_open_ended_top_band", "row_count_matches", "valid_from_matches_effective_from"],
        },
    }
    tariff_file.status = outcome
    db.flush()
    _audit(db, actor_id, "validate", tariff_file.id, old={"status": "IMPORTED"},
           new={"status": outcome, "errorCount": len(errors), "warningCount": len(warnings)}, commit=False)
    db.commit()
    return tariff_file_view(tariff_file)


def approve_qst_tariff_file(db: Session, tariff_file_id: int, actor_id: Optional[int],
                            reason: Optional[str] = None) -> dict:
    tariff_file = _get(db, tariff_file_id, lock=True)
    if tariff_file.status != "VALIDATED":
        raise BadRequestException(f"only a VALIDATED tariff file can be approved (this one is {tariff_file.status})")
    if actor_id is None or actor_id == tariff_file.imported_by_id:
        raise BadRequestException("the tariff file must be approved by a Super Admin other than its importer")
    tariff_file.status, tariff_file.approved_by_id, tariff_file.approved_at = "APPROVED", actor_id, datetime.utcnow()
    db.flush()
    _audit(db, actor_id, "approve", tariff_file.id, old={"status": "VALIDATED"}, new={"status": "APPROVED"},
           reason=reason, commit=False)
    db.commit()
    return tariff_file_view(tariff_file)


def _periods_overlap(a_from, a_to, b_from, b_to) -> bool:
    return (a_to is None or b_from is None or b_from <= a_to) and (b_to is None or a_from is None or a_from <= b_to)


def activate_qst_tariff_file(db: Session, tariff_file_id: int, actor_id: Optional[int],
                             reason: Optional[str] = None) -> dict:
    # lock every file of the canton (id order) so two concurrent activations cannot both end ACTIVE
    target = _get(db, tariff_file_id)
    (db.query(ChQstTariffFile).filter(ChQstTariffFile.canton == target.canton)
     .order_by(ChQstTariffFile.id).with_for_update().all())
    db.refresh(target)
    if target.status != "APPROVED":
        raise BadRequestException(f"only an APPROVED tariff file can be activated (this one is {target.status})")
    if actor_id is None or actor_id == target.approved_by_id:
        raise BadRequestException("the tariff file must be activated by a Super Admin other than its approver")
    superseded = [
        prev for prev in db.query(ChQstTariffFile).filter(
            ChQstTariffFile.canton == target.canton, ChQstTariffFile.status == "ACTIVE",
            ChQstTariffFile.id != target.id).order_by(ChQstTariffFile.id)
        if _periods_overlap(prev.effective_from, prev.effective_to, target.effective_from, target.effective_to)
    ]
    for prev in superseded:
        prev.status = "SUPERSEDED"
        _audit(db, actor_id, "supersede", prev.id, old={"status": "ACTIVE"},
               new={"status": "SUPERSEDED", "supersededById": target.id}, reason=reason, commit=False)
    if superseded:
        target.supersedes_id = superseded[-1].id
    target.status, target.activated_by_id, target.activated_at = "ACTIVE", actor_id, datetime.utcnow()
    db.flush()
    _audit(db, actor_id, "activate", target.id, old={"status": "APPROVED"},
           new={"status": "ACTIVE", "supersededIds": [p.id for p in superseded]}, reason=reason, commit=False)
    db.commit()
    view = tariff_file_view(target)
    # Step 13: what each superseded file was used for — listed for deliberate
    # correction, never recalculated automatically
    view["supersededImpact"] = [{k: v for k, v in qst_tariff_affected_payslips(db, p.id).items()
                                 if k in ("tariffFileId", "months", "payslipCount", "autoRecalculated")}
                                for p in superseded]
    return view


# ── Lookup ──────────────────────────────────────────────────────────────

def lookup_qst_rate(db: Session, tariff_file_id: int, tariff_code: str, children: Optional[int],
                    church_tax: Optional[bool], income) -> Tuple[Decimal, Optional[Decimal], int]:
    """The band containing `income` (income_from <= income < income_to; the
    open-ended top band has no upper bound) -> (rate_pct, min_tax, row_id).
    Reads by file id, so a SUPERSEDED file replays exactly as it was."""
    tariff_file = _get(db, tariff_file_id)
    if tariff_file.status not in LOOKUP_STATUSES:
        raise BadRequestException(f"tariff file {tariff_file_id} is {tariff_file.status}; only an ACTIVE or "
                                  f"SUPERSEDED file can be used for a calculation")
    try:
        amount = Decimal(str(income))
    except InvalidOperation:
        raise BadRequestException(f"income {income!r} is not a number")
    if amount < 0:
        raise BadRequestException("income cannot be negative")
    q = db.query(ChQstTariffRow).filter(
        ChQstTariffRow.tariff_file_id == tariff_file_id, ChQstTariffRow.tariff_code == tariff_code,
        ChQstTariffRow.children == children if children is not None else ChQstTariffRow.children.is_(None),
        ChQstTariffRow.church_tax == church_tax if church_tax is not None else ChQstTariffRow.church_tax.is_(None),
        ChQstTariffRow.income_from <= amount,
        (ChQstTariffRow.income_to.is_(None)) | (ChQstTariffRow.income_to > amount),
    ).order_by(ChQstTariffRow.income_from.desc())
    row = q.first()
    if row is None:
        raise NotFoundException(f"QST band for {tariff_code}/children={children}/church={church_tax} "
                                f"at income {amount} in tariff file", tariff_file_id)
    return Decimal(row.rate_pct), (Decimal(row.min_tax) if row.min_tax is not None else None), row.id


# ════════════════════════════════════════════════════════════════════════
# CH Step 5 — employer schemes, entity profile, earning classification,
# wage floors.
#
# Transaction contract: every function below FLUSHES and never commits. The
# CH write routes commit through switzerland_http.ch_write, so the write, its
# audit entry and its idempotency record are one atomic unit.
# ════════════════════════════════════════════════════════════════════════

import json  # noqa: E402
import re  # noqa: E402
from datetime import timedelta  # noqa: E402

from pydantic import ValidationError  # noqa: E402

from app.modules.payroll.engine.countries.switzerland_content import (  # noqa: E402
    CH_AHV, CH_ALV, CH_BVG, CH_EO, CH_IV, CH_KTG, CH_LA, CH_QST, CH_UVG, CH_WAGE_FLOOR,
)
from app.modules.payroll.models import (  # noqa: E402
    ChEntityProfile, ChSchemeProfile, CollectiveAgreement, EmployeeStatutoryProfile, SourceArtifact,
    TaxabilityRule, TaxConfigurationAudit,
)
from app.modules.payroll.switzerland_schemas import validate_scheme_rules  # noqa: E402

CH_UID_RE = re.compile(r"^CHE-\d{3}\.\d{3}\.\d{3}$")
# CH_WAGE_FLOOR classifies which earnings count toward a wage floor (Step 11);
# CH_LA (Step 14) classifies which earnings land in which Lohnausweis box
# (TaxabilityRule.treatment carries the box code).
CH_TAXABILITY_COMPONENTS = (CH_AHV, CH_IV, CH_EO, CH_ALV, CH_UVG, CH_BVG, CH_KTG, CH_QST,
                            CH_WAGE_FLOOR, CH_LA)
CH_WAGE_FLOOR_TYPES = ("CH_CANTON_MINIMUM", "CH_GAV", "CH_NAV")


def _ch_audit(db, actor_id, action, entity_type, entity_id, old=None, new=None, reason=None, correlation_id=None):
    from app.modules.payroll.service import record_tax_audit

    if correlation_id:
        new = {**(new or {}), "correlationId": correlation_id}
    record_tax_audit(db, actor_id=actor_id, action=action, entity_type=entity_type, entity_id=entity_id,
                     legal_reference="CH spec — Step 5", old_value=old, new_value=new, reason=reason,
                     auto_commit=False)


def _bad_input(exc: Exception) -> BadRequestException:
    if isinstance(exc, ValidationError):
        parts = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" if e["loc"] else e["msg"] for e in exc.errors()]
        return BadRequestException("; ".join(parts))
    return BadRequestException(str(exc))


def _check_dates(effective_from, effective_to):
    if effective_to is not None and effective_from is not None and effective_to < effective_from:
        raise BadRequestException("effectiveTo is before effectiveFrom")


def _check_source(db, source_document_id):
    if source_document_id is not None and db.get(SourceArtifact, source_document_id) is None:
        raise NotFoundException("Source artifact", source_document_id)


def _authors(db, entity_type: str, entity_id: int) -> set:
    """Everyone who created or edited a governed row, from its audit trail —
    so four-eyes also excludes a later editor, not only the creator."""
    rows = (db.query(TaxConfigurationAudit.actor_id)
            .filter(TaxConfigurationAudit.entity_type == entity_type, TaxConfigurationAudit.entity_id == entity_id,
                    TaxConfigurationAudit.action.in_(("create", "update"))))
    return {r[0] for r in rows if r[0] is not None}


# ── scheme profiles ─────────────────────────────────────────────────────

def _rules_sha256(rules: dict) -> str:
    return hashlib.sha256(json.dumps(rules, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def scheme_view(row: ChSchemeProfile) -> dict:
    return {
        "id": row.id, "organizationId": row.organization_id, "catalog": row.organization_id is None,
        "schemeType": row.scheme_type, "schemeCode": row.scheme_code, "name": row.name,
        "authorityIdentifier": row.authority_identifier, "canton": row.canton, "rules": row.rules,
        "rulesSha256": row.rules_sha256, "version": row.version, "status": row.status,
        "effectiveFrom": _iso(row.effective_from), "effectiveTo": _iso(row.effective_to),
        "previousVersionId": row.previous_version_id, "sourceDocumentId": row.source_document_id,
        "createdById": row.created_by_id, "approvedById": row.approved_by_id, "activatedById": row.activated_by_id,
    }


def _in_scope(query, organization_id):
    return query.filter(ChSchemeProfile.organization_id.is_(None) if organization_id is None
                        else ChSchemeProfile.organization_id == organization_id)


def list_schemes(db: Session, organization_id: Optional[int], include_catalog: bool = True,
                 scheme_type: Optional[str] = None, status: Optional[str] = None) -> List[dict]:
    """An org sees its own assignments plus the platform catalog; the
    platform (organization_id None) sees the catalog only."""
    q = db.query(ChSchemeProfile)
    if organization_id is None:
        q = q.filter(ChSchemeProfile.organization_id.is_(None))
    elif include_catalog:
        q = q.filter((ChSchemeProfile.organization_id == organization_id) | ChSchemeProfile.organization_id.is_(None))
    else:
        q = q.filter(ChSchemeProfile.organization_id == organization_id)
    if scheme_type:
        q = q.filter(ChSchemeProfile.scheme_type == scheme_type)
    if status:
        q = q.filter(ChSchemeProfile.status == status)
    return [scheme_view(r) for r in q.order_by(ChSchemeProfile.scheme_type, ChSchemeProfile.scheme_code,
                                               ChSchemeProfile.id)]


def _visible_scheme(db, scheme_id, organization_id) -> ChSchemeProfile:
    row = db.get(ChSchemeProfile, scheme_id)
    if row is None or row.organization_id not in (None, organization_id):
        raise NotFoundException("CH scheme profile", scheme_id)
    return row


def _writable_scheme(db, scheme_id, organization_id) -> ChSchemeProfile:
    # an org can never write a catalog row and the platform never writes an org's row
    row = db.get(ChSchemeProfile, scheme_id)
    if row is None or row.organization_id != organization_id:
        raise NotFoundException("CH scheme profile", scheme_id)
    return row


def get_scheme(db: Session, scheme_id: int, organization_id: Optional[int]) -> dict:
    return scheme_view(_visible_scheme(db, scheme_id, organization_id))


def create_scheme(db: Session, organization_id: Optional[int], data, actor_id: Optional[int],
                  correlation_id: Optional[str] = None) -> dict:
    try:
        rules = validate_scheme_rules(data.schemeType, data.rules)
    except (ValueError, ValidationError) as e:
        raise _bad_input(e)
    _check_dates(data.effectiveFrom, data.effectiveTo)
    _check_source(db, data.sourceDocumentId)
    same_code = _in_scope(db.query(ChSchemeProfile), organization_id).filter(
        ChSchemeProfile.scheme_type == data.schemeType, ChSchemeProfile.scheme_code == data.schemeCode)
    if same_code.filter(ChSchemeProfile.version == data.version).first() is not None:
        raise BadRequestException(f"{data.schemeType} {data.schemeCode} version {data.version} already exists; "
                                  "use a new version number")
    previous = same_code.order_by(ChSchemeProfile.id.desc()).first()
    row = ChSchemeProfile(
        organization_id=organization_id, scheme_type=data.schemeType, scheme_code=data.schemeCode, name=data.name,
        authority_identifier=data.authorityIdentifier, canton=data.canton, rules=rules,
        rules_sha256=_rules_sha256(rules), version=data.version, status="DRAFT",
        effective_from=data.effectiveFrom, effective_to=data.effectiveTo,
        previous_version_id=previous.id if previous else None, source_document_id=data.sourceDocumentId,
        created_by_id=actor_id,
    )
    db.add(row)
    db.flush()
    _ch_audit(db, actor_id, "create", "ch_scheme_profile", row.id,
              new={"status": "DRAFT", "schemeType": row.scheme_type, "schemeCode": row.scheme_code,
                   "version": row.version, "rulesSha256": row.rules_sha256}, reason=data.reason,
              correlation_id=correlation_id)
    # Owner decision 2026-12-09 (like Sweden): a saved scheme is LIVE at once - no second person to approve and a
    # third to activate. Versions, retiring an overlapping LIVE version and the audit trail are unchanged.
    row.status, row.approved_by_id = "APPROVED", actor_id
    _activate_scheme_row(db, row, organization_id, actor_id, data.reason, correlation_id)
    return scheme_view(row)


def update_scheme(db: Session, scheme_id: int, organization_id: Optional[int], data, actor_id: Optional[int],
                  correlation_id: Optional[str] = None) -> dict:
    row = _writable_scheme(db, scheme_id, organization_id)
    if row.status != "DRAFT":
        raise BadRequestException(f"scheme {row.id} is {row.status}; only a DRAFT can be edited — create a new "
                                  "version instead")
    fields = data.model_fields_set - {"reason"}
    old = {"rulesSha256": row.rules_sha256, "effectiveFrom": _iso(row.effective_from),
           "effectiveTo": _iso(row.effective_to)}
    if "rules" in fields:
        try:
            row.rules = validate_scheme_rules(row.scheme_type, data.rules)
        except (ValueError, ValidationError) as e:
            raise _bad_input(e)
        row.rules_sha256 = _rules_sha256(row.rules)
    for attr, col in (("name", "name"), ("authorityIdentifier", "authority_identifier"), ("canton", "canton"),
                      ("effectiveFrom", "effective_from"), ("effectiveTo", "effective_to"),
                      ("sourceDocumentId", "source_document_id")):
        if attr in fields:
            if attr in ("name", "effectiveFrom") and getattr(data, attr) is None:
                raise BadRequestException(f"{attr} cannot be empty")
            setattr(row, col, getattr(data, attr))
    _check_dates(row.effective_from, row.effective_to)
    _check_source(db, row.source_document_id)
    db.flush()
    _ch_audit(db, actor_id, "update", "ch_scheme_profile", row.id, old=old,
              new={"rulesSha256": row.rules_sha256, "effectiveFrom": _iso(row.effective_from),
                   "effectiveTo": _iso(row.effective_to), "fields": sorted(fields)},
              reason=data.reason, correlation_id=correlation_id)
    return scheme_view(row)


def delete_scheme(db: Session, scheme_id: int, organization_id: Optional[int], actor_id: Optional[int],
                  reason: Optional[str] = None, correlation_id: Optional[str] = None) -> dict:
    row = _writable_scheme(db, scheme_id, organization_id)
    if row.status != "DRAFT":
        raise BadRequestException(f"scheme {row.id} is {row.status}; only a DRAFT can be deleted")
    referenced = (
        db.query(ChEntityProfile).filter((ChEntityProfile.compensation_office_scheme_id == row.id)
                                         | (ChEntityProfile.fak_scheme_id == row.id)).first()
        or db.query(EmployeeStatutoryProfile).filter(
            (EmployeeStatutoryProfile.ch_bvg_plan_scheme_id == row.id)
            | (EmployeeStatutoryProfile.ch_uvg_policy_scheme_id == row.id)
            | (EmployeeStatutoryProfile.ch_ktg_policy_scheme_id == row.id)).first()
        or db.query(ChSchemeProfile).filter(ChSchemeProfile.previous_version_id == row.id).first()
    )
    if referenced is not None:
        raise BadRequestException(f"scheme {row.id} is referenced ({type(referenced).__name__} {referenced.id}) "
                                  "and cannot be deleted")
    view = scheme_view(row)
    _ch_audit(db, actor_id, "delete", "ch_scheme_profile", row.id,
              old={"status": row.status, "rulesSha256": row.rules_sha256}, reason=reason,
              correlation_id=correlation_id)
    db.delete(row)
    db.flush()
    return {**view, "deleted": True}


def approve_scheme(db: Session, scheme_id: int, organization_id: Optional[int], actor_id: Optional[int],
                   reason: Optional[str] = None, correlation_id: Optional[str] = None) -> dict:
    """A DRAFT saved before 2026-12-09: one person approves it and it goes LIVE (no separate activation)."""
    row = _writable_scheme(db, scheme_id, organization_id)
    if row.status == "LIVE":
        return scheme_view(row)                          # already in force since it was saved
    if row.status != "DRAFT":
        raise BadRequestException(f"only a DRAFT scheme can be approved (this one is {row.status})")
    if actor_id is None:
        raise BadRequestException("approving a scheme needs an approver")
    row.status, row.approved_by_id = "APPROVED", actor_id
    db.flush()
    _ch_audit(db, actor_id, "approve", "ch_scheme_profile", row.id, old={"status": "DRAFT"},
              new={"status": "APPROVED", "rulesSha256": row.rules_sha256}, reason=reason,
              correlation_id=correlation_id)
    _activate_scheme_row(db, row, organization_id, actor_id, reason, correlation_id)
    return scheme_view(row)


def activate_scheme(db: Session, scheme_id: int, organization_id: Optional[int], actor_id: Optional[int],
                    reason: Optional[str] = None, correlation_id: Optional[str] = None) -> dict:
    row = _writable_scheme(db, scheme_id, organization_id)
    # lock every version of this scheme code so two activations cannot both end LIVE
    _in_scope(db.query(ChSchemeProfile), organization_id).filter(
        ChSchemeProfile.scheme_type == row.scheme_type, ChSchemeProfile.scheme_code == row.scheme_code,
    ).order_by(ChSchemeProfile.id).with_for_update().all()
    if row.status == "LIVE":
        return scheme_view(row)
    if row.status != "APPROVED":
        raise BadRequestException(f"only an APPROVED scheme can be activated (this one is {row.status})")
    if actor_id is None:
        raise BadRequestException("activating a scheme needs a user")
    _activate_scheme_row(db, row, organization_id, actor_id, reason, correlation_id)
    return scheme_view(row)


def _activate_scheme_row(db: Session, row: ChSchemeProfile, organization_id: Optional[int], actor_id,
                         reason=None, correlation_id=None) -> None:
    """APPROVED -> LIVE, retiring an overlapping LIVE version of the same scheme code (one person, 2026-12-09)."""
    retired = [
        prev for prev in _in_scope(db.query(ChSchemeProfile), organization_id).filter(
            ChSchemeProfile.scheme_type == row.scheme_type, ChSchemeProfile.scheme_code == row.scheme_code,
            ChSchemeProfile.status == "LIVE", ChSchemeProfile.id != row.id).order_by(ChSchemeProfile.id)
        if _periods_overlap(prev.effective_from, prev.effective_to, row.effective_from, row.effective_to)
    ]
    for prev in retired:
        prev.status = "RETIRED"
        _ch_audit(db, actor_id, "retire", "ch_scheme_profile", prev.id, old={"status": "LIVE"},
                  new={"status": "RETIRED", "replacedById": row.id}, reason=reason, correlation_id=correlation_id)
    row.status, row.activated_by_id = "LIVE", actor_id
    db.flush()
    _ch_audit(db, actor_id, "activate", "ch_scheme_profile", row.id, old={"status": "APPROVED"},
              new={"status": "LIVE", "retiredIds": [p.id for p in retired]}, reason=reason,
              correlation_id=correlation_id)


# ── entity profile (versioned) ──────────────────────────────────────────

def _profile_view(row: ChEntityProfile) -> dict:
    return {
        "id": row.id, "organizationId": row.organization_id, "uid": row.uid, "seatCanton": row.seat_canton,
        "cantonRegistrations": row.canton_registrations or [],
        "compensationOfficeSchemeId": row.compensation_office_scheme_id, "fakSchemeId": row.fak_scheme_id,
        "effectiveFrom": _iso(row.effective_from), "effectiveTo": _iso(row.effective_to),
        "previousVersionId": row.previous_version_id, "readinessStatus": row.readiness_status,
        "readinessEvidence": row.readiness_evidence, "createdById": row.created_by_id,
    }


def _scheme_check(db, key, label, scheme_id, scheme_type, on: date) -> dict:
    if scheme_id is None:
        return {"key": key, "passed": False, "detail": f"no {label} assigned"}
    s = db.get(ChSchemeProfile, scheme_id)
    if s is None or s.scheme_type != scheme_type:
        return {"key": key, "passed": False, "detail": f"{label} {scheme_id} is not a {scheme_type} scheme"}
    if s.status != "LIVE":
        return {"key": key, "passed": False, "detail": f"{label} {s.scheme_code} v{s.version} is {s.status}, not LIVE"}
    if not (s.effective_from <= on and (s.effective_to is None or on <= s.effective_to)):
        return {"key": key, "passed": False, "detail": f"{label} {s.scheme_code} is not in force on {on.isoformat()}"}
    return {"key": key, "passed": True, "detail": f"{label} {s.scheme_code} v{s.version} LIVE"}


def compute_entity_readiness(db: Session, profile: ChEntityProfile, on: Optional[date] = None) -> Tuple[str, list]:
    """Derived only from stored facts — a client can never set readiness.
    READY or NOT_READY; LIVE is a go-live decision this path never makes."""
    on = on or profile.effective_from
    registered = {r.get("canton") for r in (profile.canton_registrations or [])}
    seat_registered = bool(profile.seat_canton) and profile.seat_canton in registered
    checks = [
        {"key": "uid", "passed": bool(profile.uid and CH_UID_RE.match(profile.uid)),
         "detail": "UID present (CHE-nnn.nnn.nnn)" if profile.uid else "UID missing"},
        {"key": "seat_canton", "passed": bool(profile.seat_canton),
         "detail": profile.seat_canton or "seat canton missing"},
        {"key": "seat_canton_registered", "passed": seat_registered,
         "detail": "seat canton has a canton registration" if seat_registered
         else "no canton registration for the seat canton"},
        _scheme_check(db, "compensation_office", "compensation office", profile.compensation_office_scheme_id,
                      "COMPENSATION_OFFICE", on),
        _scheme_check(db, "fak", "FAK fund", profile.fak_scheme_id, "FAK", on),
    ]
    return ("READY" if all(c["passed"] for c in checks) else "NOT_READY"), checks


def _profile_in_force(db, organization_id, on: date) -> Optional[ChEntityProfile]:
    return (db.query(ChEntityProfile)
            .filter(ChEntityProfile.organization_id == organization_id, ChEntityProfile.effective_from <= on,
                    (ChEntityProfile.effective_to.is_(None)) | (ChEntityProfile.effective_to >= on))
            .order_by(ChEntityProfile.effective_from.desc()).first())


def get_entity_profile(db: Session, organization_id: int, on: Optional[date] = None) -> dict:
    """The version in force on `on` (default today) with its readiness
    re-derived now (not persisted — a GET never writes), plus every version."""
    on = on or date.today()
    versions = (db.query(ChEntityProfile).filter(ChEntityProfile.organization_id == organization_id)
                .order_by(ChEntityProfile.effective_from).all())
    current = _profile_in_force(db, organization_id, on)
    live = None
    if current is not None:
        status, checks = compute_entity_readiness(db, current, on)
        live = {"status": status, "checks": checks, "asOf": on.isoformat()}
    return {"current": _profile_view(current) if current else None, "readinessNow": live,
            "versions": [_profile_view(v) for v in versions]}


def _assignable_scheme(db, scheme_id, organization_id, scheme_type, label):
    if scheme_id is None:
        return
    s = db.get(ChSchemeProfile, scheme_id)
    if s is None or s.organization_id not in (None, organization_id):
        raise NotFoundException(f"{label} scheme", scheme_id)
    if s.scheme_type != scheme_type:
        raise BadRequestException(f"{label} must be a {scheme_type} scheme (scheme {scheme_id} is {s.scheme_type})")
    if s.status == "RETIRED":
        raise BadRequestException(f"{label} scheme {scheme_id} is RETIRED and cannot be assigned")


def save_entity_profile(db: Session, organization_id: int, data, actor_id: Optional[int],
                        correlation_id: Optional[str] = None) -> dict:
    """A new profile version starting data.effectiveFrom. The previous
    version is closed the day before; no version is ever rewritten."""
    if data.uid is not None and not CH_UID_RE.match(data.uid):
        raise BadRequestException("uid must look like CHE-123.456.789")
    _assignable_scheme(db, data.compensationOfficeSchemeId, organization_id, "COMPENSATION_OFFICE",
                       "compensation office")
    _assignable_scheme(db, data.fakSchemeId, organization_id, "FAK", "FAK fund")
    versions = (db.query(ChEntityProfile).filter(ChEntityProfile.organization_id == organization_id)
                .order_by(ChEntityProfile.effective_from.desc()).with_for_update().all())
    latest = versions[0] if versions else None
    if latest is not None and data.effectiveFrom <= latest.effective_from:
        raise BadRequestException(f"a new version must start after the latest version's start "
                                  f"({latest.effective_from.isoformat()}); versions are never rewritten")
    row = ChEntityProfile(
        organization_id=organization_id, uid=data.uid, seat_canton=data.seatCanton,
        canton_registrations=[r.model_dump(exclude_none=True) for r in data.cantonRegistrations],
        compensation_office_scheme_id=data.compensationOfficeSchemeId, fak_scheme_id=data.fakSchemeId,
        effective_from=data.effectiveFrom, previous_version_id=latest.id if latest else None,
        created_by_id=actor_id,
    )
    # readiness is set BEFORE the insert: a stored version is never updated afterwards
    row.readiness_status, checks = compute_entity_readiness(db, row)
    row.readiness_evidence = {"checks": checks, "computedAt": datetime.utcnow().isoformat()}
    closed_from = None
    if latest is not None and (latest.effective_to is None or latest.effective_to >= data.effectiveFrom):
        closed_from = latest.effective_to
        latest.effective_to = data.effectiveFrom - timedelta(days=1)
    db.add(row)
    db.flush()
    if latest is not None and latest.effective_to != closed_from:
        _ch_audit(db, actor_id, "close", "ch_entity_profile", latest.id, old={"effectiveTo": _iso(closed_from)},
                  new={"effectiveTo": _iso(latest.effective_to), "replacedById": row.id},
                  reason=data.reason, correlation_id=correlation_id)
    _ch_audit(db, actor_id, "create", "ch_entity_profile", row.id,
              new={"effectiveFrom": _iso(row.effective_from), "readinessStatus": row.readiness_status,
                   "previousVersionId": row.previous_version_id}, reason=data.reason, correlation_id=correlation_id)
    return _profile_view(row)


# ── earning classification (TaxabilityRule, CH) ─────────────────────────
# Platform statutory classification (organization_id NULL). A CH rule only
# takes effect once Approved (service.get_taxability_classification filters
# CH reads on status == "Approved"); legacy rows of every other country are
# untouched. A changed classification is a new row; approving it closes the
# previous Approved row for the same scope the day before.

def _rule_view(row: TaxabilityRule) -> dict:
    return {
        "id": row.id, "jurisdictionCountry": row.jurisdiction_country, "jurisdictionState": row.jurisdiction_state,
        "earningType": row.earning_type, "taxComponent": row.tax_component, "isTaxable": row.is_taxable,
        "treatment": row.treatment, "status": row.status, "effectiveFrom": _iso(row.effective_from),
        "effectiveTo": _iso(row.effective_to), "sourceDocumentId": row.source_document_id,
        "createdById": row.created_by_id, "approvedById": row.approved_by_id,
    }


def list_ch_taxability_rules(db: Session, status: Optional[str] = None) -> List[dict]:
    q = db.query(TaxabilityRule).filter(TaxabilityRule.jurisdiction_country == "CH",
                                        TaxabilityRule.organization_id.is_(None))
    if status:
        q = q.filter(TaxabilityRule.status == status)
    return [_rule_view(r) for r in q.order_by(TaxabilityRule.tax_component, TaxabilityRule.earning_type,
                                              TaxabilityRule.effective_from)]


def create_ch_taxability_rule(db: Session, data, actor_id: Optional[int],
                              correlation_id: Optional[str] = None) -> dict:
    """One Super Admin saves a rule and it governs at once (2026-12-03:
    simplified - no separate approver and no source document). Saving still
    closes the previous Approved rule for the same scope the day before, so
    history replays unchanged."""
    if data.taxComponent not in CH_TAXABILITY_COMPONENTS:
        raise BadRequestException(f"taxComponent must be one of {list(CH_TAXABILITY_COMPONENTS)}")
    _check_dates(data.effectiveFrom, data.effectiveTo)
    source_id = getattr(data, "sourceDocumentId", None)
    _check_source(db, source_id)
    row = TaxabilityRule(
        jurisdiction_country="CH", jurisdiction_state=data.jurisdictionState, earning_type=data.earningType,
        tax_component=data.taxComponent, is_taxable=data.isTaxable, treatment=data.treatment,
        effective_from=data.effectiveFrom, effective_to=data.effectiveTo, organization_id=None,
        status="Draft", source_document_id=source_id, created_by_id=actor_id,
    )
    db.add(row)
    db.flush()
    _ch_audit(db, actor_id, "create", "taxability_rule", row.id,
              new={"status": "Draft", "earningType": row.earning_type, "taxComponent": row.tax_component,
                   "isTaxable": row.is_taxable, "treatment": row.treatment}, reason=data.reason,
              correlation_id=correlation_id)
    _approve_rule(db, row, actor_id, data.reason, correlation_id)
    return _rule_view(row)


def _approve_rule(db: Session, row: TaxabilityRule, actor_id: Optional[int], reason: Optional[str],
                  correlation_id: Optional[str]) -> None:
    """Make a Draft rule govern: close the overlapping Approved rule for the
    same scope the day before, then mark this one Approved (audited)."""
    previous = (db.query(TaxabilityRule).filter(
        TaxabilityRule.jurisdiction_country == "CH", TaxabilityRule.organization_id.is_(None),
        TaxabilityRule.status == "Approved", TaxabilityRule.earning_type == row.earning_type,
        TaxabilityRule.tax_component == row.tax_component,
        TaxabilityRule.jurisdiction_state.is_(None) if row.jurisdiction_state is None
        else TaxabilityRule.jurisdiction_state == row.jurisdiction_state,
        TaxabilityRule.id != row.id,
    ).with_for_update().all())
    to_close = []
    for prev in previous:
        if not _periods_overlap(prev.effective_from, prev.effective_to, row.effective_from, row.effective_to):
            continue
        if prev.effective_from is None or prev.effective_from >= row.effective_from:
            raise BadRequestException(f"approved rule {prev.id} already governs from "
                                      f"{_iso(prev.effective_from)}; a replacement must start later")
        to_close.append(prev)
    for prev in to_close:
        old_to = prev.effective_to
        prev.effective_to = row.effective_from - timedelta(days=1)
        _ch_audit(db, actor_id, "close", "taxability_rule", prev.id, old={"effectiveTo": _iso(old_to)},
                  new={"effectiveTo": _iso(prev.effective_to), "replacedById": row.id}, reason=reason,
                  correlation_id=correlation_id)
    row.status, row.approved_by_id = "Approved", actor_id
    db.flush()
    _ch_audit(db, actor_id, "approve", "taxability_rule", row.id, old={"status": "Draft"},
              new={"status": "Approved", "closedIds": [p.id for p in to_close]}, reason=reason,
              correlation_id=correlation_id)


def approve_ch_taxability_rule(db: Session, rule_id: int, actor_id: Optional[int], reason: Optional[str] = None,
                               correlation_id: Optional[str] = None) -> dict:
    """Approve an older Draft rule (rules saved since 2026-12-03 are Approved
    on save). Any Super Admin; no source document needed."""
    row = db.get(TaxabilityRule, rule_id)
    if row is None or row.jurisdiction_country != "CH" or row.organization_id is not None:
        raise NotFoundException("CH taxability rule", rule_id)
    if row.status != "Draft":
        raise BadRequestException(f"only a Draft rule can be approved (this one is {row.status})")
    _approve_rule(db, row, actor_id, reason, correlation_id)
    return _rule_view(row)


# Standard Swiss classification (2026-12-03): every regular pay item counts
# toward every Swiss contribution and the withholding tax - the AHV
# "massgebender Lohn" includes salary, allowances, overtime and bonuses, and
# ALV / UVG / BVG / KTG / QST follow the same wage. QST also needs PERIODIC
# vs APERIODIC: one-off extras (bonus / rewards) are APERIODIC, everything
# else PERIODIC. `named_allowances` covers every org-defined allowance key
# (see _apply_named_allowance_fallback). The minimum-wage check and the
# Lohnausweis boxes are not contributions and keep their own rules.
CH_STANDARD_OBLIGATIONS = (CH_AHV, CH_IV, CH_EO, CH_ALV, CH_UVG, CH_BVG, CH_KTG, CH_QST)
CH_STANDARD_EARNING_TYPES = ("base_salary", "hra", "special_allowance", "overtime", "additional_compensation",
                             "named_allowances")
CH_STANDARD_APERIODIC = frozenset({"additional_compensation"})
CH_STANDARD_EFFECTIVE_FROM = date(2026, 1, 1)
CH_NAMED_ALLOWANCES = "named_allowances"
CH_STANDARD_REASON = "standard Switzerland classification"


def apply_standard_ch_classification(db: Session, actor_id: Optional[int], reason: Optional[str] = None,
                                     correlation_id: Optional[str] = None) -> dict:
    """One click: an Approved CH-wide rule for every standard pay item under
    every Swiss obligation. A pair that already has an Approved CH-wide rule
    in force is left exactly as it is (a Super Admin's own rule wins), so
    running it again creates nothing."""
    existing = {
        (r.tax_component, r.earning_type)
        for r in db.query(TaxabilityRule).filter(
            TaxabilityRule.jurisdiction_country == "CH", TaxabilityRule.organization_id.is_(None),
            TaxabilityRule.jurisdiction_state.is_(None), TaxabilityRule.status == "Approved",
            (TaxabilityRule.effective_to.is_(None)) | (TaxabilityRule.effective_to >= CH_STANDARD_EFFECTIVE_FROM),
        )
    }
    created = skipped = 0
    for component in CH_STANDARD_OBLIGATIONS:
        for earning_type in CH_STANDARD_EARNING_TYPES:
            if (component, earning_type) in existing:
                skipped += 1
                continue
            treatment = None
            if component == CH_QST:
                treatment = "APERIODIC" if earning_type in CH_STANDARD_APERIODIC else "PERIODIC"
            row = TaxabilityRule(
                jurisdiction_country="CH", jurisdiction_state=None, earning_type=earning_type,
                tax_component=component, is_taxable=True, treatment=treatment,
                effective_from=CH_STANDARD_EFFECTIVE_FROM, effective_to=None, organization_id=None,
                status="Draft", source_document_id=None, created_by_id=actor_id,
            )
            db.add(row)
            db.flush()
            _ch_audit(db, actor_id, "create", "taxability_rule", row.id,
                      new={"status": "Draft", "earningType": earning_type, "taxComponent": component,
                           "isTaxable": True, "treatment": treatment, "standard": True},
                      reason=reason or CH_STANDARD_REASON, correlation_id=correlation_id)
            _approve_rule(db, row, actor_id, reason or CH_STANDARD_REASON, correlation_id)
            created += 1
    return {"created": created, "skipped": skipped}


def _apply_named_allowance_fallback(taxability: dict, qst_treatment: dict, earnings: dict) -> tuple:
    """Org-defined allowances reach the engine under their own keys
    ("transport", "medical", ...). A key with no rule of its own takes the
    `named_allowances` rule of each obligation (and its QST treatment), so
    the standard set covers every organisation's allowance names."""
    named = [k for k in (earnings or {}) if k not in CH_STANDARD_EARNING_TYPES]
    if not named:
        return taxability, qst_treatment
    taxability = {obl: dict(rules or {}) for obl, rules in (taxability or {}).items()}
    qst_treatment = dict(qst_treatment or {})
    for rules in taxability.values():
        if CH_NAMED_ALLOWANCES in rules:
            for key in named:
                rules.setdefault(key, rules[CH_NAMED_ALLOWANCES])
    if CH_NAMED_ALLOWANCES in qst_treatment:
        for key in named:
            qst_treatment.setdefault(key, qst_treatment[CH_NAMED_ALLOWANCES])
    return taxability, qst_treatment


# ── wage floors (CollectiveAgreement, CH) ───────────────────────────────

def _floor_view(row: CollectiveAgreement) -> dict:
    return {
        "id": row.id, "agreementType": row.agreement_type, "agreementCode": row.agreement_code, "name": row.name,
        "version": row.version, "jurisdictionState": row.jurisdiction_state, "employerScope": row.employer_scope,
        "employeeGroup": row.employee_group, "wageFloor": (row.modules or {}).get("wage_floor"),
        "status": row.status, "effectiveFrom": _iso(row.effective_from), "effectiveTo": _iso(row.effective_to),
        "sourceDocumentId": row.source_document_id, "previousVersionId": row.previous_version_id,
        "createdById": row.created_by_id, "approvedById": row.approved_by_id,
    }


def list_ch_wage_floors(db: Session, canton: Optional[str] = None, status: Optional[str] = None) -> List[dict]:
    q = db.query(CollectiveAgreement).filter(CollectiveAgreement.jurisdiction_country == "CH",
                                             CollectiveAgreement.agreement_type.in_(CH_WAGE_FLOOR_TYPES))
    if canton:
        q = q.filter(CollectiveAgreement.jurisdiction_state == canton)
    if status:
        q = q.filter(CollectiveAgreement.status == status)
    return [_floor_view(r) for r in q.order_by(CollectiveAgreement.agreement_code, CollectiveAgreement.id)]


def create_ch_wage_floor(db: Session, data, actor_id: Optional[int], correlation_id: Optional[str] = None) -> dict:
    _check_source(db, data.sourceDocumentId)
    if (db.query(CollectiveAgreement).filter(CollectiveAgreement.agreement_code == data.agreementCode,
                                             CollectiveAgreement.version == data.version).first()) is not None:
        raise BadRequestException(f"agreement {data.agreementCode} v{data.version} already exists")
    previous = (db.query(CollectiveAgreement).filter(CollectiveAgreement.agreement_code == data.agreementCode)
                .order_by(CollectiveAgreement.id.desc()).first())
    if previous is not None and previous.jurisdiction_country != "CH":
        raise BadRequestException(f"agreement code {data.agreementCode} belongs to {previous.jurisdiction_country}")
    row = CollectiveAgreement(
        organization_id=None, jurisdiction_country="CH", jurisdiction_state=data.jurisdictionState,
        agreement_code=data.agreementCode, name=data.name, agreement_type=data.agreementType,
        employer_scope=data.employerScope, employee_group=data.employeeGroup, version=data.version,
        effective_from=data.effectiveFrom, effective_to=data.effectiveTo, status="Draft",
        modules={"wage_floor": data.wageFloor.model_dump(mode="json", exclude_none=True)},
        source_document_id=data.sourceDocumentId, previous_version_id=previous.id if previous else None,
        created_by_id=actor_id, updated_by_id=actor_id,
    )
    db.add(row)
    db.flush()
    _ch_audit(db, actor_id, "create", "collective_agreement", row.id,
              new={"status": "Draft", "agreementType": row.agreement_type, "code": row.agreement_code,
                   "version": row.version, "canton": row.jurisdiction_state}, reason=data.reason,
              correlation_id=correlation_id)
    return _floor_view(row)


def _ch_floor(db, agreement_id) -> CollectiveAgreement:
    row = db.get(CollectiveAgreement, agreement_id)
    if row is None or row.jurisdiction_country != "CH" or row.agreement_type not in CH_WAGE_FLOOR_TYPES:
        raise NotFoundException("CH wage floor", agreement_id)
    return row


def approve_ch_wage_floor(db: Session, agreement_id: int, actor_id: Optional[int], reason: Optional[str] = None,
                          correlation_id: Optional[str] = None) -> dict:
    row = _ch_floor(db, agreement_id)
    if row.status != "Draft":
        raise BadRequestException(f"only a Draft wage floor can be approved (this one is {row.status})")
    if actor_id is None or actor_id in (row.created_by_id, row.updated_by_id):
        raise BadRequestException("the wage floor must be approved by a Super Admin other than its author")
    row.status, row.approved_by_id = "Approved", actor_id
    db.flush()
    _ch_audit(db, actor_id, "approve", "collective_agreement", row.id, old={"status": "Draft"},
              new={"status": "Approved"}, reason=reason, correlation_id=correlation_id)
    return _floor_view(row)


def activate_ch_wage_floor(db: Session, agreement_id: int, actor_id: Optional[int], reason: Optional[str] = None,
                           correlation_id: Optional[str] = None) -> dict:
    row = _ch_floor(db, agreement_id)
    if row.status != "Approved":
        raise BadRequestException(f"only an Approved wage floor can be activated (this one is {row.status})")
    if actor_id is None or actor_id == row.approved_by_id:
        raise BadRequestException("the wage floor must be activated by a Super Admin other than its approver")
    if row.source_document_id is None:
        raise BadRequestException("a wage floor needs a source document before it can go Active")
    superseded = (db.query(CollectiveAgreement)
                  .filter(CollectiveAgreement.agreement_code == row.agreement_code, CollectiveAgreement.id != row.id,
                          CollectiveAgreement.status == "Active").all())
    for prev in superseded:
        prev.status = "Superseded"
        _ch_audit(db, actor_id, "supersede", "collective_agreement", prev.id, old={"status": "Active"},
                  new={"status": "Superseded", "replacedById": row.id}, reason=reason, correlation_id=correlation_id)
    row.status = "Active"
    db.flush()
    _ch_audit(db, actor_id, "activate", "collective_agreement", row.id, old={"status": "Approved"},
              new={"status": "Active", "supersededIds": [p.id for p in superseded]}, reason=reason,
              correlation_id=correlation_id)
    return _floor_view(row)


# ════════════════════════════════════════════════════════════════════════
# CH Step 6 — calculation-input resolver (read-only).
#
# resolve_ch_calc_inputs gathers every fact a Swiss payslip needs, in the
# order the CH plan fixes, and FAILS CLOSED: each missing or ungoverned item
# becomes a structured {key, reason} entry in `blocked` instead of a default.
# All blocks are collected (the resolver does not stop at the first), so one
# call tells an operator everything that must be fixed. Cantons come ONLY
# from the explicit ch_* profile fields — work_state, addresses and the
# entity's seat canton are never used to infer a worker's canton.
# ════════════════════════════════════════════════════════════════════════

from app.modules.payroll.engine.countries.switzerland_content import (  # noqa: E402
    CH_QST_ANNUAL_MODEL_CANTONS, CH_QST_MODELS, CH_YTD_COMPONENTS,
)
from app.modules.payroll.models import (  # noqa: E402
    ChAbsenceBenefitEvent, ChFamilyAllowanceEntitlement, ContributionRate, JurisdictionPack, PayrollYtdAccumulator,
)

CH_QST_SUBJECT_VALUES = ("YES", "NO", "REVIEW_REQUIRED")
CH_MARRIED_STATUSES = ("MARRIED", "REGISTERED_PARTNERSHIP")
# Residence countries with a cross-border taxation agreement that can move
# the taxing right away from Swiss source tax — VERIFY AGAINST ESTV / the
# agreements before relying on this list; it only ever yields REVIEW_REQUIRED.
CH_CROSS_BORDER_AGREEMENT_COUNTRIES = ("FR", "IT", "DE", "AT")
ZERO_CHF = Decimal("0")


def ch_tax_year_key(year: int) -> str:
    """PayrollYtdAccumulator.tax_year for a Swiss calendar year (the
    "IT-CY-2026" / "US-CY-2026" convention)."""
    return f"CH-CY-{year}"


def _in_force(row_from, row_to, on: date) -> bool:
    return (row_from is None or row_from <= on) and (row_to is None or on <= row_to)


def _latest_ended_tariff(candidates, on: date):
    """The ACTIVE tariff file of a canton that ended most recently before `on` (Group A carry-forward)."""
    ended = [t for t in candidates if t.effective_to is not None and t.effective_to < on]
    if not ended:
        return None
    chosen = max(ended, key=lambda t: (t.effective_to, t.id))
    logging.getLogger("zoiko").warning("[ch-carry-forward] QST tariff file %s (%s) ended %s, used on %s",
                                       chosen.id, chosen.canton, chosen.effective_to, on)
    return chosen


def _active_pack(db: Session, canton: Optional[str], on: date) -> Optional[JurisdictionPack]:
    """The Active CH pack in force on `on` for exactly this canton (None =
    the federal pack). Never falls back from a canton to the federal pack.

    With no pack in force on `on` (a new year's pack not loaded yet), the most
    recent Active pack of the same canton (or federal) that has already ended is
    carried forward, logged as [pack-carry-forward] (Group A, 2026-12-04)."""
    from app.modules.payroll.engine.tax_resolver import find_latest_ended_pack

    q = db.query(JurisdictionPack).filter(
        JurisdictionPack.jurisdiction_country == "CH", JurisdictionPack.status == "Active",
        JurisdictionPack.jurisdiction_locality.is_(None),
        JurisdictionPack.jurisdiction_state.is_(None) if canton is None
        else JurisdictionPack.jurisdiction_state == canton,
        (JurisdictionPack.effective_from.is_(None)) | (JurisdictionPack.effective_from <= on),
        (JurisdictionPack.effective_to.is_(None)) | (JurisdictionPack.effective_to >= on),
    )
    pack = q.order_by(JurisdictionPack.effective_from.desc(), JurisdictionPack.id.desc()).first()
    if pack is None:
        pack = find_latest_ended_pack(db, "CH", canton, on, locality_must_be_null=True)
    return pack


def _pack_params(db: Session, pack: Optional[JurisdictionPack], on: date) -> Dict[str, ContributionRate]:
    if pack is None:
        return {}
    if pack.effective_to is not None and on > pack.effective_to:
        on = pack.effective_to          # carried-forward pack: its last day's values
    rows = db.query(ContributionRate).filter(ContributionRate.jurisdiction_pack_id == pack.id).all()
    return {r.component_key: r for r in rows if _in_force(r.effective_from, r.effective_to, on)}


def _param_view(row: ContributionRate) -> dict:
    return {"employeePct": row.employee_rate_pct, "employerPct": row.employer_rate_pct,
            "amount": row.flat_amount, "text": row.text_value}


def _pack_summary(db: Session, pack: Optional[JurisdictionPack], on: date) -> Optional[dict]:
    if pack is None:
        return None
    return {"id": pack.id, "packId": pack.pack_id, "version": pack.version, "canton": pack.jurisdiction_state,
            "effectiveFrom": _iso(pack.effective_from), "effectiveTo": _iso(pack.effective_to),
            "parameters": {k: _param_view(r) for k, r in sorted(_pack_params(db, pack, on).items())}}


def _live_scheme(db: Session, scheme_id: Optional[int], organization_id: int, scheme_type: str,
                 on: date) -> Tuple[Optional[ChSchemeProfile], Optional[str]]:
    if scheme_id is None:
        return None, "not assigned"
    s = db.get(ChSchemeProfile, scheme_id)
    if s is None or s.organization_id not in (None, organization_id):
        return None, f"scheme {scheme_id} does not exist for this employer"
    if s.scheme_type != scheme_type:
        return None, f"scheme {scheme_id} is a {s.scheme_type}, not a {scheme_type}"
    if s.status != "LIVE":
        return None, f"{s.scheme_code} v{s.version} is {s.status}, not LIVE"
    if not _in_force(s.effective_from, s.effective_to, on):
        if s.effective_from is not None and on < s.effective_from:
            return None, f"{s.scheme_code} v{s.version} is not in force on {on.isoformat()}"
        return _scheme_carried_forward(db, s, on), None
    return s, None


def _scheme_carried_forward(db: Session, s: ChSchemeProfile, on: date) -> ChSchemeProfile:
    """Group A carry-forward (owner decision 2026-12-09): the assigned scheme version has ended (e.g. an annual
    insurer contract dated to 31 December). A LIVE version of the same scheme in force on `on` is used when there
    is one; otherwise the most recent LIVE version that has ended keeps applying, instead of blocking."""
    versions = db.query(ChSchemeProfile).filter(
        ChSchemeProfile.scheme_type == s.scheme_type, ChSchemeProfile.scheme_code == s.scheme_code,
        ChSchemeProfile.status == "LIVE",
        (ChSchemeProfile.organization_id.is_(None) if s.organization_id is None
         else ChSchemeProfile.organization_id == s.organization_id),
    ).all()
    current = [v for v in versions if _in_force(v.effective_from, v.effective_to, on)]
    if current:
        return max(current, key=lambda v: (v.effective_from or date.min, v.id))
    ended = [v for v in versions if v.effective_to is not None and v.effective_to < on]
    chosen = max(ended, key=lambda v: (v.effective_to, v.id)) if ended else s
    logging.getLogger("zoiko").warning("[ch-carry-forward] scheme %s %s ended %s; v%s used on %s",
                                       s.scheme_type, s.scheme_code, s.effective_to, chosen.version, on)
    return chosen


def _only_live_scheme_id(db: Session, organization_id: int, scheme_type: str, on: date) -> Optional[int]:
    """The employer's single LIVE scheme of this type in force on `on` (its own first, else the catalog's), or None
    when there is none or more than one (2026-12-09 default for an employee with no assignment)."""
    for scope in (organization_id, None):
        rows = [r for r in db.query(ChSchemeProfile).filter(
            ChSchemeProfile.scheme_type == scheme_type, ChSchemeProfile.status == "LIVE",
            ChSchemeProfile.organization_id.is_(None) if scope is None else ChSchemeProfile.organization_id == scope).all()
            if _in_force(r.effective_from, r.effective_to, on)]
        if rows:
            return rows[0].id if len(rows) == 1 else None
    return None


def _active_floor(db: Session, agreement_id: int, on: date) -> Tuple[Optional[CollectiveAgreement], Optional[str]]:
    a = db.get(CollectiveAgreement, agreement_id)
    if a is None or a.jurisdiction_country != "CH" or a.agreement_type not in CH_WAGE_FLOOR_TYPES:
        return None, f"agreement {agreement_id} is not a CH wage floor"
    if a.status != "Active":
        return None, f"{a.agreement_code} v{a.version} is {a.status}, not Active"
    if not _in_force(a.effective_from, a.effective_to, on):
        if a.effective_from is not None and on < a.effective_from:
            return None, f"{a.agreement_code} v{a.version} is not in force on {on.isoformat()}"
        # Group A carry-forward (2026-12-09): an ended agreement keeps applying until a newer Active version of the
        # same agreement covers the date (that version is used when it exists).
        versions = db.query(CollectiveAgreement).filter(
            CollectiveAgreement.jurisdiction_country == "CH", CollectiveAgreement.agreement_code == a.agreement_code,
            CollectiveAgreement.agreement_type == a.agreement_type, CollectiveAgreement.status == "Active").all()
        current = [v for v in versions if _in_force(v.effective_from, v.effective_to, on)]
        if current:
            return max(current, key=lambda v: (v.effective_from or date.min, v.id)), None
        ended = [v for v in versions if v.effective_to is not None and v.effective_to < on]
        return (max(ended, key=lambda v: (v.effective_to, v.id)) if ended else a), None
    return a, None


def _floor_fact(a: CollectiveAgreement, assigned: bool) -> dict:
    return {"id": a.id, "agreement_type": a.agreement_type, "agreement_code": a.agreement_code,
            "version": a.version, "canton": a.jurisdiction_state, "assigned": assigned,
            "wage_floor": (a.modules or {}).get("wage_floor")}


def _canton_minimums(db: Session, canton: str, on: date) -> List[CollectiveAgreement]:
    rows = db.query(CollectiveAgreement).filter(
        CollectiveAgreement.jurisdiction_country == "CH", CollectiveAgreement.agreement_type == "CH_CANTON_MINIMUM",
        CollectiveAgreement.jurisdiction_state == canton, CollectiveAgreement.status == "Active").all()
    return [r for r in rows if _in_force(r.effective_from, r.effective_to, on)]


def _ytd(db: Session, employee_id: int, year: int) -> dict:
    """Running totals per CH component; a component with no row has had no
    CH payroll this year at this employer, so its total is a true zero."""
    rows = {r.tax_component: r for r in db.query(PayrollYtdAccumulator).filter(
        PayrollYtdAccumulator.employee_id == employee_id,
        PayrollYtdAccumulator.tax_year == ch_tax_year_key(year)).all()}
    out = {}
    for component in CH_YTD_COMPONENTS:
        row = rows.get(component)
        out[component] = {
            "wages": Decimal(str(row.ytd_taxable_wages)) if row is not None else ZERO_CHF,
            "withheld": Decimal(str(row.ytd_tax_withheld)) if row is not None else ZERO_CHF,
            "recorded": row is not None,
        }
    return out


def _bvg_eligibility(employee, federal_params: dict, on: date, blocked: list) -> Optional[bool]:
    """BVG mandatory insurance: annual salary at or above the entry threshold
    and from 1 January after the 17th birthday (BVG Art. 2 / 7 — VERIFY the
    age rule against the G1 statutory review). None = cannot be determined
    (blocked)."""
    threshold_row = federal_params.get("ch_bvg_entry_threshold")
    threshold = threshold_row.flat_amount if threshold_row is not None else None
    dob = getattr(employee, "date_of_birth", None)
    annual = getattr(employee, "ctc", None)
    if threshold is None:
        _block(blocked, "ch_bvg_entry_threshold", "the Active federal pack has no BVG entry threshold")
    if dob is None:
        _block(blocked, "ch_date_of_birth", "date of birth is needed to decide BVG insurance")
    if annual is None or Decimal(str(annual)) <= 0:
        _block(blocked, "ch_annual_salary", "annual salary (ctc) is needed to decide BVG insurance")
    if threshold is None or dob is None or annual is None or Decimal(str(annual)) <= 0:
        return None
    return Decimal(str(annual)) >= Decimal(str(threshold)) and on.year - dob.year > 17


def _block(blocked: list, key: str, reason: str) -> None:
    blocked.append({"key": key, "reason": reason})


def _valid_canton(value) -> bool:
    return value in CH_CANTON_CODES


# ── Worker CH profile write path (CH-004 / CH-E1) ────────────────────────────
# The ch_* facts resolve_ch_calc_inputs reads. Without a write path every real
# Swiss employee blocked on ch_work_canton / ch_qst_subject / ch_uvg_policy.
# The AHV number is not among them: it lives once, in compliance_fields.
CH_PROFILE_FIELDS = (
    "ch_work_canton", "ch_residence_canton", "ch_qst_canton", "ch_residence_country", "ch_nationality",
    "ch_permit_type", "ch_cross_border", "ch_ahv_status", "ch_alv_subject", "ch_weekly_hours",
    "ch_multiple_employment", "ch_other_employment_pct", "ch_qst_subject", "ch_qst_tariff_code",
    "ch_marital_status", "ch_spouse_employed", "ch_children_count", "ch_church_tax",
    "ch_bvg_plan_scheme_id", "ch_uvg_policy_scheme_id", "ch_ktg_policy_scheme_id", "ch_uvg_risk_class",
    "ch_contract_end", "ch_wage_floor_agreement_id", "ch_occupation", "ch_grade", "ch_experience_years",
    "ch_evidence_document_id",
)
_CH_PROFILE_SCHEMES = {"ch_bvg_plan_scheme_id": "BVG_PLAN", "ch_uvg_policy_scheme_id": "UVG_POLICY",
                       "ch_ktg_policy_scheme_id": "KTG_POLICY"}
_UPPER = ("ch_work_canton", "ch_residence_canton", "ch_qst_canton", "ch_residence_country", "ch_nationality",
          "ch_qst_subject", "ch_qst_tariff_code", "ch_marital_status", "ch_permit_type", "ch_uvg_risk_class")


def ch_statutory_profile_errors(data) -> list:
    """Shape errors for the ch_* facts SENT in this request (the resolver's own
    vocabularies, so the two can never drift). Completeness is the resolver's
    job at calculation time — a draft profile may be filled in over time."""
    sent = getattr(data, "model_fields_set", set())
    get = lambda k: getattr(data, k, None) if k in sent else None  # noqa: E731
    errors = []
    for key in ("ch_work_canton", "ch_residence_canton", "ch_qst_canton"):
        value = get(key)
        if value is not None and not _valid_canton(str(value).upper()):
            errors.append(f"{key} must be a CH-XX canton code (got {value!r}).")
    for key in ("ch_residence_country", "ch_nationality"):
        value = get(key)
        if value is not None and not re.fullmatch(r"[A-Za-z]{2}", str(value)):
            errors.append(f"{key} must be a 2-letter ISO country code (got {value!r}).")
    subject = get("ch_qst_subject")
    if subject is not None and str(subject).upper() not in CH_QST_SUBJECT_VALUES:
        errors.append(f"ch_qst_subject must be one of {list(CH_QST_SUBJECT_VALUES)} (got {subject!r}).")
    hours = get("ch_weekly_hours")
    if hours is not None and not (Decimal("0") < Decimal(str(hours)) <= Decimal("168")):
        errors.append("ch_weekly_hours must be more than 0 and at most 168.")
    pct = get("ch_other_employment_pct")
    if pct is not None and not (Decimal("0") <= Decimal(str(pct)) <= Decimal("100")):
        errors.append("ch_other_employment_pct must be between 0 and 100.")
    for key in ("ch_children_count", "ch_experience_years"):
        value = get(key)
        if value is not None and Decimal(str(value)) < 0:
            errors.append(f"{key} cannot be negative.")
    end = get("ch_contract_end")
    if end is not None and getattr(data, "effective_from", None) and end < data.effective_from:
        errors.append("ch_contract_end cannot be before the profile's effective date.")
    return errors


def ch_statutory_profile_values(db: Session, employee, data, latest) -> dict:
    """The ch_* column values of a new CH profile version: each field sent in
    this request, else carried forward from the previous version. Scheme ids
    must name a scheme of the right type that belongs to the employee's
    organisation (or is platform-wide)."""
    from app.modules.payroll.models import ChSchemeProfile

    sent = getattr(data, "model_fields_set", set())
    values = {}
    for key in CH_PROFILE_FIELDS:
        if key in sent:
            value = getattr(data, key, None)
            values[key] = str(value).upper() if (value is not None and key in _UPPER) else value
        else:
            values[key] = getattr(latest, key, None) if latest is not None else None
    for key, scheme_type in _CH_PROFILE_SCHEMES.items():
        if key not in sent or values[key] is None:
            continue
        scheme = db.get(ChSchemeProfile, values[key])
        if (scheme is None or scheme.scheme_type != scheme_type
                or scheme.organization_id not in (None, getattr(employee, "organization_id", None))):
            raise BadRequestException(f"{key} {values[key]} is not a {scheme_type} scheme of this organisation.")
    return values


# ── Skip-and-continue (owner decisions 2026-12-10, like SA / NL / IE) ──────────
# An employee with no CH profile in force is calculated on the facts recorded on the employee record (compliance_fields,
# the same ch_* names the import / form declare), and a missing fact takes a documented fallback. Every fallback is a
# derived note kept in the payslip's frozen snapshot; no warning is shown.
CH_DEFAULT_QST_TARIFF = "A0N"        # ESTV: single, no children, no church tax


def _recorded_value(key: str, value):
    if value in (None, ""):
        return None
    if key in _UPPER:
        return str(value).strip().upper()
    if key in ("ch_church_tax", "ch_multiple_employment", "ch_cross_border", "ch_spouse_employed"):
        return str(value).strip().upper() in ("YES", "Y", "TRUE", "1") if not isinstance(value, bool) else value
    if key in ("ch_children_count", "ch_experience_years"):
        try:
            return int(str(value).strip())
        except ValueError:
            return None
    if key in ("ch_weekly_hours", "ch_other_employment_pct"):
        try:
            return Decimal(str(value).strip())
        except (InvalidOperation, ValueError):
            return None
    return value


def ch_canton_from_text(value) -> Optional[str]:
    """A canton code from free text: "CH-ZH", "ZH" or the canton's name ("Zurich"); None when it is not one."""
    text = str(value or "").strip()
    if not text:
        return None
    upper = text.upper()
    if upper in CH_CANTON_CODES:
        return upper
    if f"CH-{upper}" in CH_CANTON_CODES:
        return f"CH-{upper}"
    folded = text.casefold()
    return next((code for code, name in CH_CANTONS if name.casefold() == folded), None)


def ch_default_work_canton(db: Session) -> Optional[str]:
    """Last resort for the work canton (owner decision 2026-12-10: nothing blocks on the employer profile) when
    neither the employee nor the employer profile names one: Zurich when its pack is Active, otherwise the first
    canton (by code) with an Active pack. None only when no canton pack is Active at all."""
    rows = (db.query(JurisdictionPack.jurisdiction_state)
            .filter(JurisdictionPack.jurisdiction_country == "CH", JurisdictionPack.status == "Active",
                    JurisdictionPack.jurisdiction_locality.is_(None), JurisdictionPack.jurisdiction_state.isnot(None))
            .distinct().all())
    cantons = sorted({r[0] for r in rows if r[0] in CH_CANTON_CODES})
    if not cantons:
        return None
    return "CH-ZH" if "CH-ZH" in cantons else cantons[0]


def ch_qst_subject_by_rule(nationality, permit) -> str:
    """Owner decision 2026-12-10: Swiss nationals and C-permit holders are not taxed at source; other foreign workers
    are; nationality not recorded -> not taxed at source."""
    nationality, permit = (nationality or "").strip().upper(), (permit or "").strip().upper()
    if not nationality or nationality == "CH" or permit == "C":
        return "NO"
    return "YES"


def ch_effective_facts(profile, employee, entity, notes: list, default_canton=None) -> dict:
    """The ch_* facts the calculation uses: the profile's, else (no profile) the employee record's, then the
    documented fallbacks for the facts the calculation cannot do without. Pure apart from reading its arguments."""
    recorded = getattr(employee, "compliance_fields", None) or {}
    recorded = recorded if isinstance(recorded, dict) else {}
    facts = {}
    for key in CH_PROFILE_FIELDS:
        value = getattr(profile, key, None) if profile is not None else _recorded_value(key, recorded.get(key))
        facts[key] = value
    if profile is None:
        notes.append("No Switzerland statutory profile in force: calculated from the employee record.")

    if not _valid_canton(facts["ch_work_canton"]):
        seat = (getattr(entity, "seat_canton", None) or "").strip().upper() if entity is not None else ""
        if _valid_canton(seat):
            facts["ch_work_canton"] = seat
            notes.append(f"Work canton not recorded: the employer's seat canton {seat} used.")
    if not _valid_canton(facts["ch_work_canton"]):
        own = ch_canton_from_text(getattr(employee, "work_state", None))
        if own:
            facts["ch_work_canton"] = own
            notes.append(f"Work canton not recorded: the employee's work location {own} used.")
    if not _valid_canton(facts["ch_work_canton"]):
        fallback = default_canton() if callable(default_canton) else default_canton
        if _valid_canton(fallback):
            facts["ch_work_canton"] = fallback
            notes.append(f"Work canton not recorded on the employee or an employer profile: {fallback} used "
                         "(the default canton with an Active pack).")
    if not facts["ch_residence_country"]:
        facts["ch_residence_country"] = "CH"
        notes.append("Residence country not recorded: Switzerland used.")
    if facts["ch_residence_country"] == "CH" and not _valid_canton(facts["ch_residence_canton"]) \
            and _valid_canton(facts["ch_work_canton"]):
        facts["ch_residence_canton"] = facts["ch_work_canton"]
        notes.append(f"Residence canton not recorded: the work canton {facts['ch_work_canton']} used.")
    if facts["ch_qst_subject"] not in CH_QST_SUBJECT_VALUES:
        facts["ch_qst_subject"] = ch_qst_subject_by_rule(facts["ch_nationality"], facts["ch_permit_type"])
        notes.append(f"Tax at source not recorded: {'taxed' if facts['ch_qst_subject'] == 'YES' else 'not taxed'} at "
                     "source by nationality / permit (Swiss or C permit: not taxed; other foreign workers: taxed).")
    if facts["ch_qst_subject"] == "YES":
        if not _valid_canton(facts["ch_qst_canton"]):
            canton = facts["ch_residence_canton"] if facts["ch_residence_country"] == "CH" else facts["ch_work_canton"]
            if _valid_canton(canton):
                facts["ch_qst_canton"] = canton
                notes.append(f"Tax-at-source canton not recorded: {canton} used.")
        if not facts["ch_qst_tariff_code"]:
            facts["ch_qst_tariff_code"] = CH_DEFAULT_QST_TARIFF
            notes.append(f"Tax-at-source tariff not recorded: {CH_DEFAULT_QST_TARIFF} used "
                         "(single, no children, no church tax).")
        group, children, church = _qst_tariffs.split_qst_code(
            facts["ch_qst_tariff_code"], facts["ch_children_count"], facts["ch_church_tax"])
        if children is None:
            facts["ch_children_count"] = 0
            notes.append("Children not recorded: 0 used for the tax-at-source tariff.")
        if church is None:
            facts["ch_church_tax"] = False
            notes.append("Church tax not recorded: no church tax used for the tax-at-source tariff.")
    return facts


def resolve_ch_calc_inputs(db: Session, organization_id: int, employee, payroll_date: date,
                           period_start: Optional[date] = None, period_end: Optional[date] = None) -> dict:
    """{"ready", "blocked": [{key, reason}], "inputs"} for one CH employee on
    `payroll_date`. Read-only — never writes. Missing facts take the documented
    fallbacks (ch_effective_facts, 2026-12-10); BVG / UVG with no plan / policy on
    file, the compensation-office admin cost and the FAK contribution with no
    employer profile are skipped and listed. What still blocks: a missing federal
    or canton pack, a QST liability under review, no work canton at all, a
    missing earning classification and non-monthly pay."""
    from app.modules.payroll.service import get_taxability_classification, resolve_employee_statutory_profile

    on = payroll_date
    period_start = period_start or on.replace(day=1)
    period_end = period_end or on
    blocked: list = []
    inputs: dict = {"employeeId": employee.id, "payrollDate": on.isoformat(),
                    "periodStart": period_start.isoformat(), "periodEnd": period_end.isoformat()}

    notes = inputs.setdefault("derivedNotes", [])

    # 1. entity profile — optional since 2026-12-10: without one, the compensation-office admin cost and the FAK
    #    contribution (both employer-only) are not calculated and listed.
    entity = _profile_in_force(db, organization_id, on)
    if entity is None:
        notes.append("No Switzerland employer profile in force: compensation-office admin cost and family-allowance fund "
                     "contribution not calculated.")
    inputs["entityProfileId"] = entity.id if entity else None

    # 2. worker facts: the profile, else the employee record, then the documented fallbacks
    profile = resolve_employee_statutory_profile(db, employee.id, organization_id, as_of=on)
    if profile is None or profile.country_code != "CH":
        profile = None
    facts = ch_effective_facts(profile, employee, entity, notes, default_canton=lambda: ch_default_work_canton(db))
    get = facts.get
    inputs["workerProfileId"] = profile.id if profile else None
    inputs["effectiveFacts"] = facts
    # The tariff group with its children / church tax, whether the profile holds the full ESTV code ("A0N", from the
    # import / bulk edit) or the group letter with separate fields (the Switzerland panel) - 2026-12-09.
    qst_group, qst_children, qst_church = _qst_tariffs.split_qst_code(
        get("ch_qst_tariff_code"), get("ch_children_count"), get("ch_church_tax"))

    # 3. cantons — the effective facts (recorded, else the documented fallbacks above)
    work, residence, residence_country = get("ch_work_canton"), get("ch_residence_canton"), get("ch_residence_country")
    qst_subject, qst_canton = get("ch_qst_subject"), get("ch_qst_canton")
    if not _valid_canton(work):
        _block(blocked, "ch_work_canton", "no Switzerland canton pack is Active, so no work canton can be used (CH-XX)")
    if not residence_country:
        _block(blocked, "ch_residence_country", "residence country is missing")
    elif residence_country == "CH" and not _valid_canton(residence):
        _block(blocked, "ch_residence_canton", "a Swiss resident needs a CH-XX residence canton")
    elif residence_country != "CH" and residence is not None:
        _block(blocked, "ch_residence_canton",
               f"a residence canton is set although the residence country is {residence_country}")
    if qst_subject is None or qst_subject not in CH_QST_SUBJECT_VALUES:
        _block(blocked, "ch_qst_subject", "QST liability (YES / NO / REVIEW_REQUIRED) is not recorded")
    elif qst_subject == "REVIEW_REQUIRED":
        _block(blocked, "ch_qst_subject_review", "QST liability is under review — it is never inferred")
    if qst_subject == "YES":
        if not _valid_canton(qst_canton):
            _block(blocked, "ch_qst_canton", "a QST-liable worker needs a CH-XX QST canton")
        if not qst_group:
            _block(blocked, "ch_qst_tariff_code", "a QST-liable worker needs a tariff code")
        if qst_children is None:
            _block(blocked, "ch_children_count", "children count is needed for the QST tariff")
        if qst_church is None:
            _block(blocked, "ch_church_tax", "church-tax liability is needed for the QST tariff")
    inputs["cantons"] = {"work": work, "residence": residence, "residenceCountry": residence_country,
                         "qst": qst_canton if qst_subject == "YES" else None}
    inputs["qstSubject"] = qst_subject

    # 4. federal pack
    federal = _active_pack(db, None, on)
    if federal is None:
        _block(blocked, "ch_federal_pack", f"no Active federal CH pack is in force on {on.isoformat()}")
    federal_params = _pack_params(db, federal, on)
    inputs["federalPack"] = _pack_summary(db, federal, on)

    # 5. work-canton pack (FAK, floor)
    work_pack = None
    if _valid_canton(work):
        work_pack = _active_pack(db, work, on)
        if work_pack is None:
            _block(blocked, "ch_work_canton_pack", f"no Active {work} pack is in force on {on.isoformat()}")
    inputs["workCantonPack"] = _pack_summary(db, work_pack, on)

    # 6. QST-canton pack + its ACTIVE tariff file
    inputs["qst"] = None
    if qst_subject == "YES" and _valid_canton(qst_canton):
        qst_pack = _active_pack(db, qst_canton, on)
        if qst_pack is None:
            _block(blocked, "ch_qst_canton_pack", f"no Active {qst_canton} pack is in force on {on.isoformat()}")
        else:
            params = _pack_params(db, qst_pack, on)
            model_row, file_row = params.get("ch_qst_model"), params.get("ch_qst_tariff_file_id")
            model = (model_row.text_value or "").strip().upper() if model_row is not None else ""
            if not model:
                # Owner decision 2026-12-05: an empty canton pack takes the model the
                # content document gives (S9: FR/GE/TI/VD/VS annual, the rest monthly).
                model = "ANNUAL" if qst_canton in CH_QST_ANNUAL_MODEL_CANTONS else "MONTHLY"
                inputs.setdefault("derivedNotes", []).append(
                    f"Tax at source: the {qst_canton} pack has no QST model; {model} used (content document S9).")
            if model not in CH_QST_MODELS:
                _block(blocked, "ch_qst_model", f"the {qst_canton} pack does not set the QST model (MONTHLY | ANNUAL)")
            raw_id = (file_row.text_value or "").strip() if file_row is not None else ""
            tariff = db.get(ChQstTariffFile, int(raw_id)) if raw_id.isdigit() else None
            if tariff is None and not raw_id:
                # The canton pack does not name a tariff file: use the ACTIVE imported
                # tariff file of that canton in force on the date, if Zoiko imported one.
                candidates = (db.query(ChQstTariffFile)
                              .filter(ChQstTariffFile.canton == qst_canton, ChQstTariffFile.status == "ACTIVE")
                              .order_by(ChQstTariffFile.effective_from.desc(), ChQstTariffFile.id.desc())
                              .all())
                tariff = next((t for t in candidates if _in_force(t.effective_from, t.effective_to, on)), None)
                if tariff is None:
                    tariff = _latest_ended_tariff(candidates, on)
                if tariff is not None:
                    inputs.setdefault("derivedNotes", []).append(
                        f"Tax at source: the {qst_canton} pack names no tariff file; ACTIVE tariff file {tariff.id} used.")
            reason = None
            if tariff is None:
                reason = f"the {qst_canton} pack does not point to a QST tariff file"
            elif tariff.canton != qst_canton:
                reason = f"tariff file {tariff.id} belongs to {tariff.canton}, not {qst_canton}"
            elif tariff.status != "ACTIVE":
                reason = f"tariff file {tariff.id} is {tariff.status}, not ACTIVE"
            elif not _in_force(tariff.effective_from, tariff.effective_to, on):
                # Group A carry-forward (2026-12-09): the canton's tariff file for the new year is not loaded yet.
                # An ACTIVE file of the canton in force on the date wins; otherwise the latest ended one applies.
                candidates = (db.query(ChQstTariffFile)
                              .filter(ChQstTariffFile.canton == qst_canton, ChQstTariffFile.status == "ACTIVE")
                              .all())
                current = [t for t in candidates if _in_force(t.effective_from, t.effective_to, on)]
                if current:
                    tariff = max(current, key=lambda t: (t.effective_from or date.min, t.id))
                elif tariff.effective_from is not None and on < tariff.effective_from:
                    reason = f"tariff file {tariff.id} is not in force on {on.isoformat()}"
                else:
                    tariff = _latest_ended_tariff(candidates, on) or tariff
            # ESTV's official tariffs held in code (owner decision 2026-12-09, like the Netherlands formula and
            # Sweden's tables): used whenever no imported ACTIVE file of the canton is in force on the date, so a
            # worker taxed at source never waits for a file upload. A later year without built-in tariffs keeps the
            # latest built-in year (Group A carry-forward).
            builtin = None
            db_in_force = (tariff is not None and not reason and tariff.canton == qst_canton
                           and tariff.status == "ACTIVE" and _in_force(tariff.effective_from, tariff.effective_to, on))
            builtin_year = _qst_tariffs.latest_year(on.year)
            if not db_in_force and builtin_year is not None:
                builtin, reason = _qst_tariffs.tariff_id(builtin_year, qst_canton), None
            if reason:
                _block(blocked, "ch_qst_tariff_file", reason)
            inputs["qst"] = {"packId": qst_pack.id, "model": model or None,
                             "tariffFileId": tariff.id if tariff is not None and not reason and not builtin else None,
                             "builtinTariff": builtin,
                             "tariffCode": qst_group, "children": qst_children, "churchTax": qst_church}

    # 7. schemes LIVE on the date
    schemes: dict = {}
    if entity is not None:
        for key, attr, scheme_type, label in (
                ("ch_compensation_office", "compensation_office_scheme_id", "COMPENSATION_OFFICE", "compensation office"),
                ("ch_fak_scheme", "fak_scheme_id", "FAK", "FAK fund")):
            s, why = _live_scheme(db, getattr(entity, attr), organization_id, scheme_type, on)
            if s is None:
                # Component skip (2026-12-06 FAK; 2026-12-10 compensation office): both are employer-only costs;
                # without a live scheme they are not calculated (listed), the rest is.
                what = ("Family-allowance fund contribution" if scheme_type == "FAK"
                        else "Compensation-office admin cost")
                notes.append(f"{what} not calculated: {label}: {why}.")
            schemes[scheme_type] = s.id if s else None
    bvg_skip = uvg_skip = None
    if federal is not None and getattr(employee, "date_of_birth", None) is None:
        # Owner decision 2026-12-10: BVG insurance cannot be decided without the date of birth -> BVG skipped, listed.
        bvg_eligible, bvg_skip = None, "date of birth not recorded: BVG insurance cannot be decided"
    else:
        bvg_eligible = _bvg_eligibility(employee, federal_params, on, blocked) if federal is not None else None
    inputs["bvgEligible"] = bvg_eligible
    inputs["uvgRiskClass"] = get("ch_uvg_risk_class")
    # Owner decision 2026-12-09 (like the Netherlands' documented defaults): an employee with no BVG plan / UVG
    # policy assigned uses the employer's ONLY live one of that type; a missing risk class uses the policy's
    # ONLY risk class. With several to choose from, nothing is guessed and it still blocks.
    if bvg_eligible:
        s, why = _live_scheme(db, get("ch_bvg_plan_scheme_id") or _only_live_scheme_id(db, organization_id, "BVG_PLAN", on),
                              organization_id, "BVG_PLAN", on)
        if s is None:
            # Owner decision 2026-12-10: no BVG plan on file -> BVG 0 and listed (plan rates are the insurer's).
            bvg_skip = f"BVG plan: {why}"
        schemes["BVG_PLAN"] = s.id if s else None
    s, why = _live_scheme(db, get("ch_uvg_policy_scheme_id") or _only_live_scheme_id(db, organization_id, "UVG_POLICY", on),
                          organization_id, "UVG_POLICY", on)
    if s is None:
        # Owner decision 2026-12-10: no UVG policy on file -> UVG 0 and listed (rates are the insurer's).
        uvg_skip = f"UVG policy: {why}"
    else:
        classes = [rc.get("code") for rc in (s.rules or {}).get("risk_classes", []) if rc.get("code")]
        risk = get("ch_uvg_risk_class") or (classes[0] if len(classes) == 1 else None)
        inputs["uvgRiskClass"] = risk
        if risk not in classes:
            uvg_skip = f"risk class {risk!r} is not in UVG policy {s.scheme_code}"
    schemes["UVG_POLICY"] = s.id if s else None
    if get("ch_ktg_policy_scheme_id") is not None:
        s, why = _live_scheme(db, get("ch_ktg_policy_scheme_id"), organization_id, "KTG_POLICY", on)
        if s is None:
            # Component skip (2026-12-06): KTG is optional insurance; not calculated, shown on the row.
            inputs.setdefault("derivedNotes", []).append(f"Sickness allowance insurance (KTG) not calculated: {why}.")
        schemes["KTG_POLICY"] = s.id if s else None
    inputs["schemes"] = schemes
    inputs["bvgSkipReason"], inputs["uvgSkipReason"] = bvg_skip, uvg_skip
    if bvg_skip:
        notes.append(f"BVG not calculated: {bvg_skip}.")
    if uvg_skip:
        notes.append(f"UVG not calculated: {uvg_skip}.")

    # 8. wage floors — the assigned GAV / NAV (must be Active) plus every
    #    Active canton minimum of the work canton; the engine applies each only
    #    within its scope and reports NO_MANDATORY_FLOOR when none applies.
    floors = []
    floor_id = get("ch_wage_floor_agreement_id")
    if floor_id is not None:
        floor, why = _active_floor(db, floor_id, on)
        if floor is None:
            _block(blocked, "ch_wage_floor", f"assigned wage floor: {why}")
        else:
            floors.append(_floor_fact(floor, assigned=True))
        inputs["wageFloorAgreementId"] = floor.id if floor else None
    minimums = _canton_minimums(db, work, on) if _valid_canton(work) else []
    inputs["cantonMinimumIds"] = [a.id for a in minimums]
    floors += [_floor_fact(a, assigned=False) for a in minimums if a.id != floor_id]
    inputs["wageFloorAgreements"] = floors
    inputs["workerFloorFacts"] = {"occupation": get("ch_occupation"), "grade": get("ch_grade"),
                                  "experienceYears": get("ch_experience_years")}

    # 10. approved FAK entitlements overlapping the period, and the canton
    #     packs whose amounts pay them (resolved before the classification
    #     step because absence earnings need classifying too)
    entitlements = [e for e in db.query(ChFamilyAllowanceEntitlement).filter(
        ChFamilyAllowanceEntitlement.employee_id == employee.id,
        ChFamilyAllowanceEntitlement.organization_id == organization_id,
        ChFamilyAllowanceEntitlement.status == "APPROVED").order_by(ChFamilyAllowanceEntitlement.id)
        if (e.period_from is None or e.period_from <= period_end)
        and (e.period_to is None or e.period_to >= period_start)]
    inputs["fakEntitlementIds"] = [e.id for e in entitlements]
    inputs["fakEntitlements"] = [{
        "id": e.id, "allowance_type": e.allowance_type, "entitlement_basis": e.entitlement_basis,
        "canton": e.canton or work, "primary_amount": (e.precedence_evidence or {}).get("primary_amount"),
    } for e in entitlements]
    fak_cantons = {}
    for canton in sorted({e["canton"] for e in inputs["fakEntitlements"] if e["canton"]}):
        canton_pack = work_pack if canton == work else _active_pack(db, canton, on)
        if canton_pack is None:
            _block(blocked, f"ch_fak_canton_pack:{canton}",
                   f"an approved entitlement is paid from {canton}, which has no Active pack on {on.isoformat()}")
        fak_cantons[canton] = _pack_summary(db, canton_pack, on)
    inputs["fakCantonPacks"] = fak_cantons

    # 11. absence-benefit events in the period -> this period's allowance /
    #     top-up amounts (each becomes its own earning type in the engine)
    events = db.query(ChAbsenceBenefitEvent).filter(
        ChAbsenceBenefitEvent.employee_id == employee.id, ChAbsenceBenefitEvent.organization_id == organization_id,
        ChAbsenceBenefitEvent.period_from <= period_end,
        (ChAbsenceBenefitEvent.period_to.is_(None)) | (ChAbsenceBenefitEvent.period_to >= period_start)
    ).order_by(ChAbsenceBenefitEvent.period_from, ChAbsenceBenefitEvent.id).all()
    inputs["absenceEventIds"] = [e.id for e in events]
    absence = [a for a in (absence_period_amounts(e, period_start, period_end, blocked) for e in events) if a]
    inputs["absenceEarnings"] = absence
    absence_earning_types = sorted(
        {CH_ABSENCE_ALLOWANCE_EARNING[a["event_type"]] for a in absence if a["allowance"] > 0}
        | ({CH_EARNING_EMPLOYER_TOPUP} if any(a["topup"] > 0 for a in absence) else set()))

    # 9. CH earning classification (Approved rules only)
    needed = [CH_AHV, CH_IV, CH_EO, CH_ALV, CH_UVG]
    if bvg_eligible and not bvg_skip:
        needed.append(CH_BVG)
    if get("ch_ktg_policy_scheme_id") is not None:
        needed.append(CH_KTG)
    if qst_subject == "YES":
        needed.append(CH_QST)
    if floors:
        needed.append(CH_WAGE_FLOOR)
    classification = {}
    for component in needed:
        classification[component] = get_taxability_classification(db, "CH", component, organization_id, as_of=on)
        if not classification[component]:
            _block(blocked, f"ch_taxability:{component}", f"no Approved CH earning classification for {component}")
            continue
        for earning_type in absence_earning_types:
            if earning_type not in classification[component]:
                _block(blocked, f"ch_taxability:{component}:{earning_type}",
                       f"{earning_type} (absence earning) has no Approved {component} classification")
    inputs["taxability"] = classification

    # 12. YTD accumulators
    inputs["ytd"] = _ytd(db, employee.id, on.year)

    # 13. pay frequency
    frequency = getattr(employee, "pay_frequency", None)
    if frequency != "Monthly":
        _block(blocked, "ch_pay_frequency", f"Switzerland payroll runs Monthly only (this employee is {frequency!r})")
    return {"ready": not blocked, "blocked": blocked, "inputs": inputs}


# ── QST applicability (read-only, advisory) ─────────────────────────────

def qst_resolve(db: Session, organization_id: int, facts: dict) -> dict:
    """What the facts say about Swiss source tax for one worker — ADVISORY.
    The authoritative value stays the profile's ch_qst_subject, which is
    recorded by a person and never inferred. Writes nothing.

    Applicability (VERIFY AGAINST ESTV before relying on it):
      * Swiss nationals — NOT_SUBJECT (ordinary assessment);
      * resident in CH with a C permit — NOT_SUBJECT;
      * resident in CH, foreign, married to a Swiss national / C-permit
        holder — NOT_SUBJECT (spouse status unknown -> REVIEW_REQUIRED);
      * other foreign residents in CH — SUBJECT;
      * resident abroad — SUBJECT, or REVIEW_REQUIRED where a cross-border
        agreement may move the taxing right.
    """
    on = facts.get("on_date") or date.today()
    nationality, residence_country = facts.get("nationality"), facts.get("residence_country")
    permit, marital = facts.get("permit_type"), facts.get("marital_status")
    missing: list = []
    for key in ("nationality", "residence_country"):
        if not facts.get(key):
            missing.append(key)

    applicability, reason = "UNDETERMINED", "facts missing"
    if not missing:
        if nationality == "CH":
            applicability, reason = "NOT_SUBJECT", "Swiss nationals are taxed by ordinary assessment"
        elif residence_country == "CH":
            if not permit:
                missing.append("permit_type")
            elif permit == "C":
                applicability, reason = "NOT_SUBJECT", "C-permit holders resident in Switzerland are not taxed at source"
            elif marital in CH_MARRIED_STATUSES and facts.get("spouse_swiss_or_permit_c") is True:
                applicability, reason = "NOT_SUBJECT", "married to a Swiss national or C-permit holder"
            elif marital in CH_MARRIED_STATUSES and facts.get("spouse_swiss_or_permit_c") is None:
                applicability, reason = "REVIEW_REQUIRED", "married — the spouse's nationality / permit decides"
                missing.append("spouse_swiss_or_permit_c")
            else:
                applicability, reason = "SUBJECT", f"foreign resident with a {permit} permit"
        elif residence_country in CH_CROSS_BORDER_AGREEMENT_COUNTRIES:
            applicability, reason = "REVIEW_REQUIRED", (f"resident in {residence_country}: a cross-border agreement "
                                                        "may change who taxes this income")
        else:
            applicability, reason = "SUBJECT", f"resident abroad ({residence_country})"

    required = []
    if applicability in ("SUBJECT", "REVIEW_REQUIRED"):
        required = ["qst_canton", "marital_status", "children_count", "church_tax"]
        if marital in CH_MARRIED_STATUSES:
            required.append("spouse_employed")
        missing += [k for k in required if facts.get(k) is None and k not in missing]

    canton = facts.get("qst_canton")
    model = None
    if canton is not None and not _valid_canton(canton):
        missing.append("qst_canton")
        canton = None
    if canton:
        reference = "ANNUAL" if canton in CH_QST_ANNUAL_MODEL_CANTONS else "MONTHLY"
        pack = _active_pack(db, canton, on)
        row = _pack_params(db, pack, on).get("ch_qst_model") if pack else None
        configured = (row.text_value or "").strip().upper() if row is not None and row.text_value else None
        model = {"value": configured or reference,
                 "source": f"{pack.pack_id} v{pack.version}" if configured else "reference list (S9) — no Active "
                                                                             "canton pack sets it",
                 "authoritative": bool(configured),
                 "conflict": bool(configured and configured != reference)}
    return {"applicability": applicability, "reason": reason, "advisory": True, "model": model,
            "requiredTariffFacts": required, "missingFacts": sorted(set(missing)), "onDate": on.isoformat()}


# ── what is in force (read-only) ────────────────────────────────────────

def rules_effective(db: Session, organization_id: int, on: Optional[date] = None,
                    canton: Optional[str] = None) -> dict:
    """Everything governed that is in force on `on` for this employer and a
    canton (default: the seat canton of the entity profile in force)."""
    from app.modules.payroll.service import get_taxability_classification

    on = on or date.today()
    entity = _profile_in_force(db, organization_id, on)
    if canton is not None and not _valid_canton(canton):
        raise BadRequestException(f"canton must be one of the CH-XX codes, got {canton!r}")
    canton = canton or (entity.seat_canton if entity else None)
    tariffs = []
    if canton:
        tariffs = [tariff_file_view(t) for t in db.query(ChQstTariffFile).filter(
            ChQstTariffFile.canton == canton, ChQstTariffFile.status == "ACTIVE").order_by(ChQstTariffFile.id)
            if _in_force(t.effective_from, t.effective_to, on)]
    schemes = [scheme_view(s) for s in db.query(ChSchemeProfile).filter(
        (ChSchemeProfile.organization_id == organization_id) | ChSchemeProfile.organization_id.is_(None),
        ChSchemeProfile.status == "LIVE").order_by(ChSchemeProfile.scheme_type, ChSchemeProfile.id)
        if _in_force(s.effective_from, s.effective_to, on)]
    floors = [_floor_view(a) for a in db.query(CollectiveAgreement).filter(
        CollectiveAgreement.jurisdiction_country == "CH", CollectiveAgreement.agreement_type.in_(CH_WAGE_FLOOR_TYPES),
        CollectiveAgreement.status == "Active").order_by(CollectiveAgreement.id)
        if _in_force(a.effective_from, a.effective_to, on)
        and (a.jurisdiction_state is None or a.jurisdiction_state == canton)]
    return {
        "onDate": on.isoformat(), "canton": canton,
        "entityProfile": _profile_view(entity) if entity else None,
        "federalPack": _pack_summary(db, _active_pack(db, None, on), on),
        "cantonPack": _pack_summary(db, _active_pack(db, canton, on), on) if canton else None,
        "qstTariffFiles": tariffs,
        "schemes": schemes,
        "taxability": {c: get_taxability_classification(db, "CH", c, organization_id, as_of=on)
                       for c in CH_TAXABILITY_COMPONENTS},
        "wageFloors": floors,
    }


# ════════════════════════════════════════════════════════════════════════
# CH Step 11 — family-allowance entitlements and absence-benefit events.
# Same transaction contract as Step 5: flush only; the routes commit through
# switzerland_http.ch_write (write + audit + idempotency record together).
# ════════════════════════════════════════════════════════════════════════

from app.modules.payroll.engine.countries.switzerland_content import (  # noqa: E402
    CH_ABSENCE_ALLOWANCE_EARNING, CH_ABSENCE_EVENT_TYPES, CH_EARNING_EMPLOYER_TOPUP,
)
from app.modules.payroll.models import PayrollEmployee  # noqa: E402


def _org_employee(db: Session, organization_id: int, employee_id: int) -> PayrollEmployee:
    employee = db.get(PayrollEmployee, employee_id)
    if employee is None or employee.organization_id != organization_id:
        raise NotFoundException("Employee", employee_id)
    return employee


def _entitlement_view(row: ChFamilyAllowanceEntitlement) -> dict:
    evidence = row.precedence_evidence or {}
    return {
        "id": row.id, "employeeId": row.employee_id, "allowanceType": row.allowance_type,
        "childReference": row.child_reference, "childBirthDate": _iso(row.child_birth_date),
        "trainingStatus": row.training_status, "entitlementBasis": row.entitlement_basis,
        "primaryFundAmount": evidence.get("primary_amount"), "primaryFundReference": evidence.get("primary_reference"),
        "canton": row.canton, "fakSchemeId": row.fak_scheme_id, "periodFrom": _iso(row.period_from),
        "periodTo": _iso(row.period_to), "status": row.status, "fundDecisionReference": row.fund_decision_reference,
        "approvedById": row.approved_by_id, "sourceDocumentId": row.source_document_id,
    }


def _entitlement(db: Session, organization_id: int, entitlement_id: int) -> ChFamilyAllowanceEntitlement:
    row = db.get(ChFamilyAllowanceEntitlement, entitlement_id)
    if row is None or row.organization_id != organization_id:
        raise NotFoundException("Family allowance entitlement", entitlement_id)
    return row


def _check_fak_scheme(db, organization_id, scheme_id):
    if scheme_id is None:
        return
    s = db.get(ChSchemeProfile, scheme_id)
    if s is None or s.organization_id not in (None, organization_id):
        raise NotFoundException("FAK scheme", scheme_id)
    if s.scheme_type != "FAK":
        raise BadRequestException(f"scheme {scheme_id} is a {s.scheme_type}, not a FAK scheme")


def list_family_allowances(db: Session, organization_id: int, employee_id: Optional[int] = None,
                           status: Optional[str] = None) -> List[dict]:
    q = db.query(ChFamilyAllowanceEntitlement).filter(ChFamilyAllowanceEntitlement.organization_id == organization_id)
    if employee_id is not None:
        q = q.filter(ChFamilyAllowanceEntitlement.employee_id == employee_id)
    if status:
        q = q.filter(ChFamilyAllowanceEntitlement.status == status)
    return [_entitlement_view(r) for r in q.order_by(ChFamilyAllowanceEntitlement.id)]


def get_family_allowance(db: Session, organization_id: int, entitlement_id: int) -> dict:
    return _entitlement_view(_entitlement(db, organization_id, entitlement_id))


def create_family_allowance(db: Session, organization_id: int, data, actor_id: Optional[int],
                            correlation_id: Optional[str] = None) -> dict:
    _org_employee(db, organization_id, data.employeeId)
    _check_fak_scheme(db, organization_id, data.fakSchemeId)
    _check_source(db, data.sourceDocumentId)
    evidence = None
    if data.entitlementBasis == "DIFFERENTIAL":
        evidence = {"primary_amount": str(data.primaryFundAmount), "primary_reference": data.primaryFundReference}
    row = ChFamilyAllowanceEntitlement(
        organization_id=organization_id, employee_id=data.employeeId, allowance_type=data.allowanceType,
        child_reference=data.childReference, child_birth_date=data.childBirthDate,
        training_status=data.trainingStatus, entitlement_basis=data.entitlementBasis,
        precedence_evidence=evidence, canton=data.canton, fak_scheme_id=data.fakSchemeId,
        period_from=data.periodFrom, period_to=data.periodTo, status="REQUESTED",
        fund_decision_reference=data.fundDecisionReference, source_document_id=data.sourceDocumentId,
    )
    db.add(row)
    db.flush()
    _ch_audit(db, actor_id, "create", "ch_family_allowance_entitlement", row.id,
              new={"status": "REQUESTED", "allowanceType": row.allowance_type, "basis": row.entitlement_basis,
                   "employeeId": row.employee_id}, reason=data.reason, correlation_id=correlation_id)
    return _entitlement_view(row)


def update_family_allowance(db: Session, organization_id: int, entitlement_id: int, data, actor_id: Optional[int],
                            correlation_id: Optional[str] = None) -> dict:
    row = _entitlement(db, organization_id, entitlement_id)
    if row.status != "REQUESTED":
        raise BadRequestException(f"entitlement {row.id} is {row.status}; only a REQUESTED one can be edited")
    fields = data.model_fields_set - {"reason"}
    for attr, col in (("childReference", "child_reference"), ("childBirthDate", "child_birth_date"),
                      ("trainingStatus", "training_status"), ("canton", "canton"), ("fakSchemeId", "fak_scheme_id"),
                      ("periodFrom", "period_from"), ("periodTo", "period_to"),
                      ("fundDecisionReference", "fund_decision_reference"), ("sourceDocumentId", "source_document_id")):
        if attr in fields:
            if attr == "periodFrom" and data.periodFrom is None:
                raise BadRequestException("periodFrom cannot be empty")
            setattr(row, col, getattr(data, attr))
    if fields & {"primaryFundAmount", "primaryFundReference"}:
        if row.entitlement_basis != "DIFFERENTIAL":
            raise BadRequestException("primaryFundAmount / primaryFundReference apply only to a DIFFERENTIAL entitlement")
        evidence = dict(row.precedence_evidence or {})
        if "primaryFundAmount" in fields:
            if data.primaryFundAmount is None:
                raise BadRequestException("a DIFFERENTIAL entitlement needs primaryFundAmount")
            evidence["primary_amount"] = str(data.primaryFundAmount)
        if "primaryFundReference" in fields:
            evidence["primary_reference"] = data.primaryFundReference
        row.precedence_evidence = evidence
    if row.period_to is not None and row.period_to < row.period_from:
        raise BadRequestException("periodTo is before periodFrom")
    _check_fak_scheme(db, organization_id, row.fak_scheme_id)
    _check_source(db, row.source_document_id)
    db.flush()
    _ch_audit(db, actor_id, "update", "ch_family_allowance_entitlement", row.id, new={"fields": sorted(fields)},
              reason=data.reason, correlation_id=correlation_id)
    return _entitlement_view(row)


def delete_family_allowance(db: Session, organization_id: int, entitlement_id: int, actor_id: Optional[int],
                            correlation_id: Optional[str] = None) -> dict:
    row = _entitlement(db, organization_id, entitlement_id)
    if row.status != "REQUESTED":
        raise BadRequestException(f"entitlement {row.id} is {row.status}; only a REQUESTED one can be deleted")
    view = _entitlement_view(row)
    _ch_audit(db, actor_id, "delete", "ch_family_allowance_entitlement", row.id, old={"status": row.status},
              correlation_id=correlation_id)
    db.delete(row)
    db.flush()
    return {**view, "deleted": True}


def approve_family_allowance(db: Session, organization_id: int, entitlement_id: int, actor_id: Optional[int],
                             reason: Optional[str] = None, correlation_id: Optional[str] = None) -> dict:
    """One person approves (owner decision 2026-12-09, no four-eyes). Approval records the family-allowance fund's
    decision, so its reference is required."""
    row = _entitlement(db, organization_id, entitlement_id)
    if row.status != "REQUESTED":
        raise BadRequestException(f"only a REQUESTED entitlement can be approved (this one is {row.status})")
    if actor_id is None:
        raise BadRequestException("approving an entitlement needs an approver")
    if not row.fund_decision_reference:
        raise BadRequestException("approval records the fund's decision: fundDecisionReference is required")
    if row.entitlement_basis == "DIFFERENTIAL" and (row.precedence_evidence or {}).get("primary_amount") is None:
        raise BadRequestException("a DIFFERENTIAL entitlement needs the primary fund's amount before approval")
    row.status, row.approved_by_id = "APPROVED", actor_id
    db.flush()
    _ch_audit(db, actor_id, "approve", "ch_family_allowance_entitlement", row.id, old={"status": "REQUESTED"},
              new={"status": "APPROVED", "fundDecisionReference": row.fund_decision_reference}, reason=reason,
              correlation_id=correlation_id)
    return _entitlement_view(row)


# ── absence-benefit events ───────────────────────────────────────────────

_EVENT_FIELDS = (("periodTo", "period_to"), ("dailyAllowanceRate", "daily_allowance_rate"),
                 ("insuredSalaryBasis", "insured_salary_basis"), ("insurerClaimReference", "insurer_claim_reference"),
                 ("benefitAmountExpected", "benefit_amount_expected"),
                 ("benefitAmountReceived", "benefit_amount_received"),
                 ("employerTopupAmount", "employer_topup_amount"), ("evidenceDocumentId", "evidence_document_id"),
                 ("status", "status"))


def _event_view(row: ChAbsenceBenefitEvent) -> dict:
    def num(v):
        return str(v) if v is not None else None
    return {
        "id": row.id, "employeeId": row.employee_id, "eventType": row.event_type,
        "periodFrom": _iso(row.period_from), "periodTo": _iso(row.period_to),
        "dailyAllowanceRate": num(row.daily_allowance_rate), "insuredSalaryBasis": num(row.insured_salary_basis),
        "insurerClaimReference": row.insurer_claim_reference,
        "benefitAmountExpected": num(row.benefit_amount_expected),
        "benefitAmountReceived": num(row.benefit_amount_received),
        "employerTopupAmount": num(row.employer_topup_amount), "status": row.status,
        "evidenceDocumentId": row.evidence_document_id,
        "allowanceEarningType": CH_ABSENCE_ALLOWANCE_EARNING.get(row.event_type),
    }


def _event(db: Session, organization_id: int, event_id: int) -> ChAbsenceBenefitEvent:
    row = db.get(ChAbsenceBenefitEvent, event_id)
    if row is None or row.organization_id != organization_id:
        raise NotFoundException("Absence benefit event", event_id)
    return row


def list_absence_events(db: Session, organization_id: int, employee_id: Optional[int] = None) -> List[dict]:
    q = db.query(ChAbsenceBenefitEvent).filter(ChAbsenceBenefitEvent.organization_id == organization_id)
    if employee_id is not None:
        q = q.filter(ChAbsenceBenefitEvent.employee_id == employee_id)
    return [_event_view(r) for r in q.order_by(ChAbsenceBenefitEvent.period_from, ChAbsenceBenefitEvent.id)]


def get_absence_event(db: Session, organization_id: int, event_id: int) -> dict:
    return _event_view(_event(db, organization_id, event_id))


def create_absence_event(db: Session, organization_id: int, data, actor_id: Optional[int],
                         correlation_id: Optional[str] = None) -> dict:
    _org_employee(db, organization_id, data.employeeId)
    _check_source(db, data.evidenceDocumentId)
    row = ChAbsenceBenefitEvent(
        organization_id=organization_id, employee_id=data.employeeId, event_type=data.eventType,
        period_from=data.periodFrom, period_to=data.periodTo, daily_allowance_rate=data.dailyAllowanceRate,
        insured_salary_basis=data.insuredSalaryBasis, insurer_claim_reference=data.insurerClaimReference,
        benefit_amount_expected=data.benefitAmountExpected, benefit_amount_received=data.benefitAmountReceived,
        employer_topup_amount=data.employerTopupAmount, evidence_document_id=data.evidenceDocumentId, status="OPEN",
    )
    db.add(row)
    db.flush()
    _ch_audit(db, actor_id, "create", "ch_absence_benefit_event", row.id,
              new={"eventType": row.event_type, "employeeId": row.employee_id,
                   "periodFrom": _iso(row.period_from), "periodTo": _iso(row.period_to)},
              reason=data.reason, correlation_id=correlation_id)
    return _event_view(row)


def update_absence_event(db: Session, organization_id: int, event_id: int, data, actor_id: Optional[int],
                         correlation_id: Optional[str] = None) -> dict:
    row = _event(db, organization_id, event_id)
    if row.status != "OPEN":
        raise BadRequestException(f"absence event {row.id} is {row.status}; only an OPEN event can be edited")
    fields = data.model_fields_set - {"reason"}
    for attr, col in _EVENT_FIELDS:
        if attr in fields:
            if attr == "status" and data.status is None:
                raise BadRequestException("status cannot be empty")
            setattr(row, col, getattr(data, attr))
    if row.period_to is not None and row.period_to < row.period_from:
        raise BadRequestException("periodTo is before periodFrom")
    if CH_ABSENCE_ALLOWANCE_EARNING.get(row.event_type) is None and row.daily_allowance_rate is not None:
        raise BadRequestException(f"{row.event_type} carries no insurer daily allowance")
    _check_source(db, row.evidence_document_id)
    db.flush()
    _ch_audit(db, actor_id, "update", "ch_absence_benefit_event", row.id,
              new={"fields": sorted(fields), "status": row.status}, reason=data.reason, correlation_id=correlation_id)
    return _event_view(row)


def delete_absence_event(db: Session, organization_id: int, event_id: int, actor_id: Optional[int],
                         correlation_id: Optional[str] = None) -> dict:
    row = _event(db, organization_id, event_id)
    if row.status != "OPEN":
        raise BadRequestException(f"absence event {row.id} is {row.status}; only an OPEN event can be deleted")
    view = _event_view(row)
    _ch_audit(db, actor_id, "delete", "ch_absence_benefit_event", row.id, old={"eventType": row.event_type},
              correlation_id=correlation_id)
    db.delete(row)
    db.flush()
    return {**view, "deleted": True}


def absence_period_amounts(event: ChAbsenceBenefitEvent, period_start: date, period_end: date,
                           blocked: list) -> Optional[dict]:
    """The event's allowance and top-up for THIS period. Daily allowances are
    paid per calendar day of the event inside the period; the event's total
    employer top-up is apportioned by those days (so it needs a known end)."""
    start, end = max(period_start, event.period_from), min(period_end, event.period_to or period_end)
    if end < start:
        return None
    days = (end - start).days + 1
    allowance = ZERO_CHF
    if CH_ABSENCE_ALLOWANCE_EARNING.get(event.event_type) is not None:
        if event.daily_allowance_rate is None:
            _block(blocked, f"ch_absence_event:{event.id}",
                   f"{event.event_type} event has no daily allowance rate")
            return None
        allowance = Decimal(str(event.daily_allowance_rate)) * days
    topup = ZERO_CHF
    if event.employer_topup_amount:
        if event.period_to is None:
            _block(blocked, f"ch_absence_event:{event.id}",
                   "an employer top-up can only be apportioned once the event has an end date")
            return None
        event_days = (event.period_to - event.period_from).days + 1
        topup = (Decimal(str(event.employer_topup_amount)) * days / event_days).quantize(Decimal("0.01"))
    return {"event_id": event.id, "event_type": event.event_type, "days": days,
            "allowance": allowance, "topup": topup}


# ════════════════════════════════════════════════════════════════════════
# CH Step 12 — service wiring: rate map, calculation context, payslip
# snapshot, YTD posting, run-approval preflight + fingerprint, readiness
# gates and the Super Admin calculation preview.
# ════════════════════════════════════════════════════════════════════════

from types import SimpleNamespace  # noqa: E402

from app.modules.payroll.engine.countries.switzerland_content import (  # noqa: E402
    CH_ALV_PRORATION_RULE, CH_CANTONS,
)
from app.modules.payroll.models import (  # noqa: E402
    EmployeeStatutoryProfile, PayslipItem, SourceArtifact, TestCertificationRun,
)

# Flipped to True only once every ESTV_FIXED_WIDTH_V1_LAYOUT position is
# confirmed against the published ESTV specification (readiness gate G4).
ESTV_FIXED_WIDTH_V1_VERIFIED = False
CH_APPROVAL_ENTITY = "ch_run_approval"


def ch_rate_map(canonical_rates) -> dict:
    """The CH engine's rate_map: FEDERAL-pack rows only, keyed by
    component_key. Canton rows (jurisdiction_state set) never enter it —
    they reach the engine per canton through ch_canton_rate_maps."""
    return {r.component_key: r for r in canonical_rates or [] if r.jurisdiction_state is None}


def ch_earnings(basic, hra, special, overtime, additional_compensation, allowance_items=None) -> dict:
    """The payslip's salary components as CH earning types. Each must carry
    an Approved CH classification per obligation (the engine blocks
    otherwise); zero components are ignored by the engine."""
    earnings = {"base_salary": basic, "hra": hra, "special_allowance": special, "overtime": overtime,
                "additional_compensation": additional_compensation}
    for item in allowance_items or []:
        key = item["key"] if isinstance(item, dict) else getattr(item, "key")
        amount = item["amount"] if isinstance(item, dict) else getattr(item, "amount")
        earnings[key] = earnings.get(key, ZERO_CHF) + Decimal(str(amount))
    return {k: Decimal(str(v or 0)) for k, v in earnings.items()}


def _qst_treatments(db: Session, organization_id: int, on: date) -> dict:
    """{earning_type: PERIODIC | APERIODIC} from the Approved CH_QST rules in
    force (an org-specific rule wins over the platform one)."""
    rows = db.query(TaxabilityRule).filter(
        TaxabilityRule.jurisdiction_country == "CH", TaxabilityRule.tax_component == CH_QST,
        TaxabilityRule.status == "Approved",
        (TaxabilityRule.organization_id.is_(None)) | (TaxabilityRule.organization_id == organization_id),
        (TaxabilityRule.effective_from.is_(None)) | (TaxabilityRule.effective_from <= on),
        (TaxabilityRule.effective_to.is_(None)) | (TaxabilityRule.effective_to >= on)).all()
    out = {}
    for row in sorted(rows, key=lambda r: r.organization_id is None):
        if row.treatment:
            out.setdefault(row.earning_type, row.treatment)
    return out


def _blocked_error(key, reason, organization_id):
    from app.modules.payroll.engine.countries.switzerland import SwitzerlandCalculationBlockedError

    return SwitzerlandCalculationBlockedError(key, reason, organization_id)


def ch_calc_context(db: Session, organization_id: int, employee, payroll_date: date,
                    period_start: Optional[date], period_end: Optional[date], earnings: dict) -> dict:
    """Every ch_* context attribute the engine reads, for one payslip. A
    blocked resolver result RAISES SwitzerlandCalculationBlockedError (the
    MissingComplianceConfigurationError the run / preview already surface,
    same as Italy's blocks) — never a partial context."""
    from app.modules.payroll.engine.countries.switzerland import qst_lookup_incomes

    resolved = resolve_ch_calc_inputs(db, organization_id, employee, payroll_date, period_start, period_end)
    if resolved["blocked"]:
        blocks = resolved["blocked"]
        raise _blocked_error(blocks[0]["key"], "; ".join(f"{b['key']}: {b['reason']}" for b in blocks),
                             organization_id)
    i = resolved["inputs"]
    # The facts the resolver used: the profile's, else the employee record's, then the fallbacks (2026-12-10).
    profile = SimpleNamespace(**i["effectiveFacts"])
    schemes = i["schemes"]

    def scheme_rules(scheme_type):
        sid = schemes.get(scheme_type)
        return db.get(ChSchemeProfile, sid).rules if sid else None

    canton_maps = {}
    work = i["cantons"]["work"]
    pack_ids = {work: (i["workCantonPack"] or {}).get("id")}
    pack_ids.update({c: (p or {}).get("id") for c, p in i["fakCantonPacks"].items()})
    for canton, pack_id in pack_ids.items():
        if pack_id is not None:
            canton_maps[canton] = _pack_params(db, db.get(JurisdictionPack, pack_id), payroll_date)
    other_pct = profile.ch_other_employment_pct
    # Org-defined allowance keys fall back to the `named_allowances` rule.
    classification, qst_treatment = _apply_named_allowance_fallback(
        i["taxability"], _qst_treatments(db, organization_id, payroll_date), earnings)
    attrs = {
        "organization_id": organization_id, "payroll_date": payroll_date, "earnings": earnings, "ytd": i["ytd"],
        "ch_classification": classification, "ch_qst_treatment": qst_treatment,
        "ch_federal_pack_id": i["federalPack"]["id"], "ch_federal_pack_version": i["federalPack"]["version"],
        "ch_alv_proration_rule": CH_ALV_PRORATION_RULE,
        "ch_work_canton": work, "ch_canton_rate_maps": canton_maps,
        "ch_scheme_rules": scheme_rules("COMPENSATION_OFFICE"),
        "ch_fak_scheme_id": schemes.get("FAK"), "ch_fak_scheme_rules": scheme_rules("FAK"),
        "ch_bvg_plan_scheme_id": schemes.get("BVG_PLAN"), "ch_bvg_scheme_rules": scheme_rules("BVG_PLAN"),
        "ch_uvg_policy_scheme_id": schemes.get("UVG_POLICY"), "ch_uvg_scheme_rules": scheme_rules("UVG_POLICY"),
        "ch_uvg_risk_class": i.get("uvgRiskClass") or profile.ch_uvg_risk_class, "ch_weekly_hours": profile.ch_weekly_hours,
        "ch_annual_salary": getattr(employee, "ctc", None), "ch_date_of_birth": getattr(employee, "date_of_birth", None),
        # the profile stores a PERCENT (content convention); the engine wants a share 0..1
        "ch_multiple_employment": bool(profile.ch_multiple_employment),
        "ch_other_employment_pct": (Decimal(str(other_pct)) / 100) if other_pct is not None else None,
        "ch_occupation": profile.ch_occupation, "ch_grade": profile.ch_grade,
        "ch_experience_years": profile.ch_experience_years,
        "ch_wage_floor_agreements": i["wageFloorAgreements"],
        "ch_fak_entitlements": i["fakEntitlements"], "ch_absence_earnings": i["absenceEarnings"],
        "ch_children_count": profile.ch_children_count,
        "ch_qst_subject": i["qstSubject"],
        "ch_bvg_skip_reason": i.get("bvgSkipReason"), "ch_uvg_skip_reason": i.get("uvgSkipReason"),
        # Values taken from the content document because the canton pack had none
        # (2026-12-05); the engine returns them as ch_warnings on the row.
        "ch_derived_notes": list(i.get("derivedNotes") or []),
    }
    if schemes.get("KTG_POLICY"):
        attrs.update(ch_ktg_policy_scheme_id=schemes["KTG_POLICY"], ch_ktg_scheme_rules=scheme_rules("KTG_POLICY"))
    qst = i.get("qst")
    if i["qstSubject"] == "YES" and qst:
        if qst.get("builtinTariff"):
            file_id, file_sha = qst["builtinTariff"], _builtin_tariff_sha(qst["builtinTariff"])
        else:
            tariff = db.get(ChQstTariffFile, qst["tariffFileId"])
            file_id, file_sha = tariff.id, tariff.file_sha256
        attrs.update(ch_qst_canton=i["cantons"]["qst"], ch_qst_model=qst["model"],
                     ch_qst_tariff_code=qst["tariffCode"], ch_qst_tariff_file_id=file_id,
                     ch_qst_tariff_file_sha256=file_sha, ch_qst_children=qst["children"],
                     ch_qst_church_tax=qst["churchTax"])
        incomes = qst_lookup_incomes(SimpleNamespace(rate_map={}, **attrs))
        for attr, income in (("ch_qst_rate", incomes["periodic"]), ("ch_qst_aperiodic_rate", incomes["aperiodic"])):
            if income is None:
                continue
            try:
                rate, min_tax, row_id = _qst_rate_from(db, file_id, qst["tariffCode"], qst["children"],
                                                       qst["churchTax"], income)
            except (NotFoundException, BadRequestException, _qst_tariffs.QstTariffError) as exc:
                raise _blocked_error(attr, f"QST tariff lookup: {getattr(exc, 'detail', exc)}", organization_id)
            attrs[attr] = {"rate_pct": rate, "min_tax": min_tax, "row_id": row_id}
    return attrs


def _builtin_tariff_sha(builtin_id: str) -> str:
    return _qst_tariffs.SOURCE_DOCUMENTS[int(builtin_id.split(":")[1])]["sha256"]


def _qst_rate_from(db: Session, file_id, tariff_code, children, church_tax, income):
    """(rate_pct, min_tax, row_id) from an imported tariff file (by id) or ESTV's tariffs held in code
    ("ESTV:<year>:CH-XX") - the same answer shape either way, so payslips replay identically."""
    if _qst_tariffs.is_builtin_tariff_id(file_id):
        _, year, canton = str(file_id).split(":")
        hit = _qst_tariffs.lookup(int(year), canton, tariff_code, children, church_tax, income)
        return hit.rate_pct, hit.min_tax, hit.row_id
    return lookup_qst_rate(db, int(file_id), tariff_code, children, church_tax, income)


def apply_ch_context(ctx, attrs: dict) -> None:
    """Sets the resolved ch_* facts on a built PayrollContext (the same
    post-construction setattr pattern _compute_payslip_values already uses
    for Singapore's statutory month facts)."""
    for key, value in attrs.items():
        setattr(ctx, key, value)


def _json_safe(obj):
    return json.loads(json.dumps(obj, default=str))


def ch_payslip_snapshot(result, frozen: Optional[dict] = None) -> Optional[dict]:
    """PayslipItem.ch_calculation_snapshot for a Swiss result (None for every
    other country): the totals a report reads, every per-obligation amount
    (totalsAll, what a correction diffs against), the engine trace verbatim
    and — for a persisted payslip — the frozen calculation context a
    correction replays (Step 13)."""
    r = getattr(result, "ch_result", None)
    if not r:
        return None
    keys = ("ch_employee_total", "ch_employer_total", "ch_family_allowance_total", "ch_absence_earnings_total",
            "ch_qst_total", "ch_bvg_employee", "ch_bvg_employer", "ch_fak_employer", "ch_fak_employee")
    snap = {"totals": {k: r.get(k) for k in keys}, "totalsAll": _ch_totals_all(r),
            "trace": r.get("ch_calculation_trace")}
    if frozen is not None:
        snap["frozenContext"] = frozen
    return _json_safe(snap)


def post_ch_payslip_ytd(db: Session, employee_id: int, result, year: int, payslip_id: Optional[int]) -> None:
    """Persist exactly the running totals the engine reported (never a
    recomputation): ABSOLUTE writes to PayrollYtdAccumulator, so the shared
    ytdPostings lifecycle records them and reverses them if the payslip is
    regenerated or deleted — a regenerate re-posts, it never adds twice."""
    after = (((getattr(result, "ch_result", None) or {}).get("ch_calculation_trace") or {})
             .get("accumulators_after") or {})
    key = ch_tax_year_key(year)
    for component, totals in after.items():
        row = (db.query(PayrollYtdAccumulator)
               .filter(PayrollYtdAccumulator.employee_id == employee_id, PayrollYtdAccumulator.tax_year == key,
                       PayrollYtdAccumulator.tax_component == component).first())
        if row is None:
            row = PayrollYtdAccumulator(employee_id=employee_id, tax_year=key, tax_component=component,
                                        ytd_taxable_wages=ZERO_CHF, ytd_tax_withheld=ZERO_CHF)
            db.add(row)
        row.ytd_taxable_wages = Decimal(str(totals["wages"]))
        row.ytd_tax_withheld = Decimal(str(totals["withheld"]))
        row.last_updated_payslip_id = payslip_id
    db.flush()


# ── run approval: preflight + fingerprint ────────────────────────────────

def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def ch_run_items(db: Session, run) -> list:
    return (db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id, PayslipItem.country_code == "CH")
            .order_by(PayslipItem.id).all())


def ch_run_preflight(db: Session, run) -> list:
    """Every resolver check for every CH payslip of the run, re-run now:
    [{employeeId, key, reason}] — empty means approvable."""
    blocks = []
    for item in ch_run_items(db, run):
        employee = db.get(PayrollEmployee, item.employee_id)
        out = resolve_ch_calc_inputs(db, run.organization_id, employee, run.pay_date, run.period_start, run.period_end)
        blocks += [{"employeeId": item.employee_id, **b} for b in out["blocked"]]
    return blocks


def ch_approval_fingerprint(db: Session, run) -> dict:
    """What a CH approval is bound to: the resolved inputs (YTD excluded — it
    legitimately moves when a LATER period posts; this run's own before/after
    figures are inside its payslip snapshots), the engine rule hashes, the
    scheme versions applied, and the payslip values."""
    inputs, rule_hashes, scheme_versions, payslips = [], [], [], []
    for item in ch_run_items(db, run):
        employee = db.get(PayrollEmployee, item.employee_id)
        out = resolve_ch_calc_inputs(db, run.organization_id, employee, run.pay_date, run.period_start, run.period_end)
        inputs.append([item.employee_id, out["blocked"], {k: v for k, v in out["inputs"].items() if k != "ytd"}])
        for scheme_id in sorted(v for v in out["inputs"]["schemes"].values() if v):
            s = db.get(ChSchemeProfile, scheme_id)
            scheme_versions.append([item.employee_id, s.id, s.scheme_code, s.version, s.status, s.rules_sha256])
        trace = (item.ch_calculation_snapshot or {}).get("trace") or {}
        rule_hashes.append([item.id, trace.get("input_hash"), trace.get("rule_hash")])
        payslips.append([item.id, item.employee_id, item.gross_pay, item.net_pay, item.total_deductions,
                         item.ch_calculation_snapshot])
    components = {"inputs": _digest(inputs), "ruleHashes": _digest(rule_hashes),
                  "schemeVersions": _digest(scheme_versions), "payslips": _digest(payslips)}
    return {"fingerprint": _digest(components), "components": components}


def ch_stored_approval(db: Session, run) -> Optional[dict]:
    row = (db.query(TaxConfigurationAudit)
           .filter(TaxConfigurationAudit.entity_type == CH_APPROVAL_ENTITY, TaxConfigurationAudit.entity_id == run.id)
           .order_by(TaxConfigurationAudit.id.desc()).first())
    return None if row is None or row.action != "create" else row.new_value


# ── Super Admin: readiness gates + calculation preview ──────────────────

def _canton_status(db: Session, canton: str, name: str, on: date, federal_params: dict) -> dict:
    pack = _active_pack(db, canton, on)
    params = _pack_params(db, pack, on)

    def amount(key):
        row = params.get(key)
        return row.flat_amount if row is not None else None

    def text(key):
        row = params.get(key)
        return (row.text_value or "").strip() or None if row is not None else None

    model, file_id = text("ch_qst_model"), text("ch_qst_tariff_file_id")
    tariff = db.get(ChQstTariffFile, int(file_id)) if file_id and file_id.isdigit() else None
    fak = {}
    for allowance, (canton_key, min_key) in (("child", ("ch_fak_child", "ch_fak_child_min")),
                                             ("education", ("ch_fak_education", "ch_fak_education_min"))):
        value, minimum = amount(canton_key), federal_params.get(min_key)
        minimum = minimum.flat_amount if minimum is not None else None
        fak[allowance] = {"amount": value, "federalMinimum": minimum,
                          "aboveMinimum": value is not None and minimum is not None and value >= minimum}
    file_in_force = (tariff is not None and tariff.canton == canton and tariff.status == "ACTIVE"
                     and _in_force(tariff.effective_from, tariff.effective_to, on))
    builtin_year = None if file_in_force else _qst_tariffs.latest_year(on.year)   # ESTV tariffs held in code
    tariff_ok = file_in_force or builtin_year is not None
    # The payroll resolver takes the model from the content document when the canton pack has none (2026-12-05).
    model = model or ("ANNUAL" if canton in CH_QST_ANNUAL_MODEL_CANTONS else "MONTHLY")
    ready = (pack is not None and model in CH_QST_MODELS and tariff_ok
             and all(f["aboveMinimum"] for f in fak.values()))
    return {"canton": canton, "name": name, "packId": pack.id if pack else None,
            "packVersion": pack.version if pack else None, "qstModel": model,
            "annualModel": canton in CH_QST_ANNUAL_MODEL_CANTONS,
            "tariffFileId": tariff.id if tariff else None, "tariffFileStatus": tariff.status if tariff else None,
            "builtinTariffYear": builtin_year,
            "fak": fak, "ready": ready}


CH_GATES = {
    "G1": "Statutory content — a Switzerland payroll specialist signs off every federal value (needs_g1), the QST "
          "annual-model arithmetic and the earning classification",
    "G2": "Authority data — the published ESTV QST tariff files (on a verified ESTV record layout) and the "
          "canton data (FAK amounts, QST model) for every canton in scope",
    "G3": "Employer scheme evidence — compensation office, FAK fund, BVG plan, UVG and KTG policy documents "
          "for each launch employer",
    "G4": "Interface certification — required ELM domains validated against the current receiver / certification-body requirements; no certification is claimed unless actually obtained",
    "G5": "Parallel payroll — representative parallel runs reconciled with no unexplained variance",
    "G6": "Security / privacy — encryption, RBAC and retention reviewed and approved",
    "G7": "Operations — filing / payment responsibilities, maker-checker, reconciliation and runbooks approved",
}


def ch_gate_state(db: Session, gate: str) -> str:
    """EVIDENCE_REQUIRED / SUBMITTED / PASS for a CH-GATE-Gn source artifact —
    the Hong Kong convention: PASS only when a DIFFERENT Super Admin reviewed an
    uploaded document that has not been superseded."""
    rows = (db.query(SourceArtifact).filter(SourceArtifact.form_number == f"CH-GATE-{gate}",
                                            SourceArtifact.superseded_by_id.is_(None)).all())
    if not rows:
        return "EVIDENCE_REQUIRED"
    for r in rows:
        if r.reviewer_id and r.file_path and r.created_by_id and r.reviewer_id != r.created_by_id:
            return "PASS"
    return "SUBMITTED"


def get_ch_readiness(db: Session, on: Optional[date] = None) -> dict:
    """Super Admin release gates G1-G7 for Switzerland plus the per-canton
    status — read-only, re-derived from the database on every call.

    A gate passes ONLY on reviewed evidence (a CH-GATE-Gn source artifact
    reviewed by a second Super Admin) AND, where the platform can check it,
    its automated checks. Nothing the platform produces itself — content
    rows, synthetic golden cases, a certification run — can pass a gate:
    Switzerland is never ready because content merely exists."""
    from app.modules.payroll.service import _check_missing_required_keys

    on = on or date.today()
    federal = _active_pack(db, None, on)
    candidate = federal or (db.query(JurisdictionPack).filter(
        JurisdictionPack.jurisdiction_country == "CH", JurisdictionPack.jurisdiction_state.is_(None))
        .order_by(JurisdictionPack.effective_from.desc(), JurisdictionPack.id.desc()).first())
    source = db.get(SourceArtifact, candidate.source_document_id) if candidate and candidate.source_document_id else None
    federal_params = _pack_params(db, federal, on)
    missing = [m["key"] for m in _check_missing_required_keys(federal_params, [], "CH")] if federal else []
    cantons = [_canton_status(db, code, name, on, federal_params) for code, name in CH_CANTONS]
    not_ready = [c["canton"] for c in cantons if not c["ready"]]
    annual_in_use = sorted(c["canton"] for c in cantons if c["qstModel"] == "ANNUAL")
    unclassified = [c for c in CH_TAXABILITY_COMPONENTS if c != CH_WAGE_FLOOR
                    and not db.query(TaxabilityRule).filter(
                        TaxabilityRule.jurisdiction_country == "CH", TaxabilityRule.tax_component == c,
                        TaxabilityRule.organization_id.is_(None), TaxabilityRule.status == "Approved").first()]
    latest_cert = (db.query(TestCertificationRun).filter(TestCertificationRun.jurisdiction_country == "CH")
                   .order_by(TestCertificationRun.run_at.desc(), TestCertificationRun.id.desc()).first())

    def check(key, passed, detail):
        return {"key": key, "passed": bool(passed), "detail": detail}

    checks = {
        "G1": [
            check("federal_source_reviewed", source is not None and source.reviewer_approved_at,
                  "Federal pack source evidence reviewed." if source and source.reviewer_approved_at else
                  "The federal pack's source evidence is not linked / reviewed (every value is needs_g1)."),
            check("classification_coverage", not unclassified,
                  "Every CH obligation has an Approved classification." if not unclassified else
                  "No Approved classification for: " + ", ".join(unclassified)),
            check("annual_qst_model_signed", False, "Annual-model QST arithmetic is PENDING G1 SIGN-OFF."),
        ],
        "G2": [
            check("estv_layout_verified", ESTV_FIXED_WIDTH_V1_VERIFIED,
                  "ESTV layout verified." if ESTV_FIXED_WIDTH_V1_VERIFIED else
                  "ESTV_FIXED_WIDTH_V1 field positions are unverified (VERIFY AGAINST ESTV SPEC)."),
            check("federal_pack_active", federal is not None and not missing,
                  "No Active federal pack in force." if federal is None else
                  ("Missing: " + ", ".join(missing)) if missing else f"{federal.pack_id} v{federal.version} Active."),
            check("cantons_ready", not not_ready,
                  "All 26 cantons ready." if not not_ready else f"Not ready: {', '.join(not_ready)}"),
        ],
        "G4": [check("certified_channel", False, "No certified ELM transmission channel exists; transmission is gated off.")],
        "G5": [check("golden_certification", latest_cert is not None and latest_cert.status == "PASS",
                     (f"Latest CH certification run #{latest_cert.id}: {latest_cert.status} (synthetic golden cases — "
                      "supporting evidence only, never a substitute for parallel runs)") if latest_cert else
                     "No CH certification run recorded.")],
    }
    gates = []
    for key, label in CH_GATES.items():
        state = ch_gate_state(db, key)
        gate_checks = checks.get(key, [])
        complete = state == "PASS" and all(c["passed"] for c in gate_checks if key in ("G1", "G2", "G4"))
        detail = {"EVIDENCE_REQUIRED": f"No reviewed CH-GATE-{key} evidence has been uploaded.",
                  "SUBMITTED": f"CH-GATE-{key} evidence uploaded; awaiting review by a second Super Admin.",
                  "PASS": f"CH-GATE-{key} evidence reviewed."}[state]
        failing = [c["detail"] for c in gate_checks if not c["passed"]]
        if failing and key in ("G1", "G2", "G4"):
            detail += " " + " ".join(failing)
        gates.append({"key": key, "label": f"{key} — {label}", "complete": complete, "state": state,
                      "evidenceTag": f"CH-GATE-{key}", "detail": detail, "checks": gate_checks})
    blockers = [f"{g['label']}: {g['detail']}" for g in gates if not g["complete"]]
    return {"onDate": on.isoformat(), "ready": not blockers, "gates": gates, "cantons": cantons,
            "blockers": blockers}


def preview_ch_calculation(db: Session, data) -> dict:
    """Read-only Super Admin simulation for one real CH employee: the SAME
    resolver and production engine a payroll run uses. Writes nothing; a
    blocked calculation returns its reason, never a figure."""
    from app.modules.payroll.engine.base import PayrollContext
    from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError
    from app.modules.payroll.engine.resolver import calculate_payroll

    employee = db.get(PayrollEmployee, data.employeeId)
    if employee is None or employee.organization_id != data.organizationId:
        raise NotFoundException("Employee", data.employeeId)
    on = data.payDate
    period_start, period_end = data.periodStart or on.replace(day=1), data.periodEnd or on
    earnings = ({k: Decimal(str(v)) for k, v in data.earnings.items()} if data.earnings else
                {"base_salary": (Decimal(str(employee.ctc or 0)) / 12).quantize(Decimal("0.01"))})
    federal = _active_pack(db, None, on)
    base = {"employeeId": employee.id, "payDate": on.isoformat(), "readOnly": True,
            "federalPack": {"id": federal.id, "packId": federal.pack_id, "version": federal.version} if federal else None}
    try:
        if federal is None:
            raise _blocked_error("ch_federal_pack", f"no Active federal CH pack is in force on {on.isoformat()}",
                                 data.organizationId)
        attrs = ch_calc_context(db, data.organizationId, employee, on, period_start, period_end, earnings)
        gross = sum(earnings.values(), ZERO_CHF)
        ctx = PayrollContext(gross=gross, basic=earnings.get("base_salary", ZERO_CHF), country="CH",
                             pay_frequency="Monthly", pay_date=on, rate_map=_pack_params(db, federal, on), slabs=[])
        apply_ch_context(ctx, attrs)
        result = calculate_payroll(ctx, "standard")
    except MissingComplianceConfigurationError as exc:
        return {**base, "blocked": True, "blockedKey": exc.key, "blockedReason": getattr(exc, "reason", None) or str(exc)}
    return {**base, "blocked": False,
            "result": {"gross": str(result.gross), "totalDeductions": str(result.total_deductions),
                       "netPay": str(result.net_pay)},
            "switzerland": ch_payslip_snapshot(result)}


# ════════════════════════════════════════════════════════════════════════
# CH Step 13 — corrections (append-only) and QST tariff-correction impact.
#
# Every CH payslip freezes the COMPLETE calculation context it was computed
# from (frozenContext in ch_calculation_snapshot: federal and canton rows,
# schemes, classification, YTD before, the tariff rows, the earnings). A
# correction replays that frozen context — never a pack, tariff or scheme
# resolved today — so content published later (a 2027 pack, a corrected
# tariff file) can never leak into a 2026 calculation. The original payslip
# is never modified: the correction is a delta payslip in its own run.
# ════════════════════════════════════════════════════════════════════════

CH_CORRECTION_MARKER = "[CH-CORRECTION]"
_CH_FINALIZED_RUN_STATUSES = ("Approved", "Authorized", "Paid", "Closed")
_CH_DATE_KEYS = ("payroll_date", "pay_date", "ch_date_of_birth")
_CH_CTX_SCALARS = ("gross", "basic", "hra", "special_allowance", "overtime", "additional_compensation")
_CH_CTX_INTS = ("unpaid_leave_days", "payroll_days", "calendar_days")
# Inputs a correction may restate. Anything else is refused: rules, rates and
# scheme content are never "corrected" through a payslip correction.
CH_CORRECTABLE_INPUTS = (
    "earnings", "ch_weekly_hours", "ch_uvg_risk_class", "ch_annual_salary", "ch_date_of_birth",
    "ch_multiple_employment", "ch_other_employment_pct", "ch_occupation", "ch_grade", "ch_experience_years",
    "ch_fak_entitlements", "ch_absence_earnings", "ch_qst_subject", "ch_qst_tariff_code", "ch_qst_children",
    "ch_qst_church_tax", "ch_qst_tariff_file_id", "ch_period_hours",
)
_CH_QST_LOOKUP_INPUTS = ("earnings", "ch_qst_tariff_code", "ch_qst_children", "ch_qst_church_tax",
                         "ch_qst_tariff_file_id", "ch_multiple_employment", "ch_other_employment_pct",
                         "ch_absence_earnings")
# obligation -> the engine result keys that carry it (employee / employer)
CH_CORRECTION_OBLIGATIONS = {
    "ch_ahv": ("ch_ahv_employee", "ch_ahv_employer"),
    "ch_iv": ("ch_iv_employee", "ch_iv_employer"),
    "ch_eo": ("ch_eo_employee", "ch_eo_employer"),
    "ch_alv": ("ch_alv_employee", "ch_alv_employer"),
    "ch_bvg": ("ch_bvg_employee", "ch_bvg_employer"),
    "ch_uvg": ("ch_uvg_employee", "ch_uvg_employer"),
    "ch_ktg": ("ch_ktg_employee", "ch_ktg_employer"),
    "ch_qst": ("ch_qst_total", None),
    "ch_fak": ("ch_fak_employee", "ch_fak_employer"),
    "ch_admin": (None, "ch_admin_cost_employer"),
    "ch_family_allowance": ("ch_family_allowance_total", None),
    "ch_absence": ("ch_absence_earnings_total", None),
}
_CH_DELTA_COLUMNS = ("gross_pay", "total_deductions", "net_pay")
# ELM domain an obligation is declared under (the Step 14 builder groups each
# domain by receiver; see CH_ELM_DOMAIN_KEYS / CH_ELM_DOMAINS further down).
_CH_ELM_DOMAINS = {"ch_ahv": "AHV", "ch_iv": "AHV", "ch_eo": "AHV", "ch_alv": "AHV", "ch_qst": "QST",
                   "ch_fak": "FAK", "ch_family_allowance": "FAK", "ch_uvg": "UVG", "ch_ktg": "KTG"}


def _row_freeze(row) -> dict:
    return {k: (str(getattr(row, k)) if getattr(row, k, None) is not None else None)
            for k in ("employee_rate_pct", "employer_rate_pct", "flat_amount", "text_value")}


def _row_thaw(view: dict):
    def dec(v):
        return Decimal(v) if v is not None else None
    return SimpleNamespace(employee_rate_pct=dec(view.get("employee_rate_pct")),
                           employer_rate_pct=dec(view.get("employer_rate_pct")),
                           flat_amount=dec(view.get("flat_amount")), text_value=view.get("text_value"))


def ch_freeze_context(ctx, attrs: dict, calculation_mode: str = "standard") -> dict:
    """JSON-safe, COMPLETE calculation context of one CH payslip — enough to
    replay it later with no database lookup of packs, tariffs or schemes."""
    frozen_attrs = dict(attrs)
    frozen_attrs["ch_canton_rate_maps"] = {c: {k: _row_freeze(r) for k, r in m.items()}
                                           for c, m in (attrs.get("ch_canton_rate_maps") or {}).items()}
    return _json_safe({
        "version": 1, "calculationMode": calculation_mode,
        "ctx": {**{k: getattr(ctx, k, None) for k in _CH_CTX_SCALARS + _CH_CTX_INTS},
                "pay_frequency": getattr(ctx, "pay_frequency", None), "pay_date": getattr(ctx, "pay_date", None)},
        "rateMap": {k: _row_freeze(r) for k, r in (getattr(ctx, "rate_map", None) or {}).items()},
        "attrs": frozen_attrs,
    })


def _thaw_value(key, value):
    if key in _CH_DATE_KEYS and isinstance(value, str):
        return date.fromisoformat(value[:10])
    return value


def ch_thaw_context(frozen: dict):
    """A PayrollContext rebuilt from a frozen context (see ch_freeze_context)."""
    from app.modules.payroll.engine.base import PayrollContext

    c = frozen["ctx"]
    ctx = PayrollContext(
        gross=Decimal(c["gross"]), basic=Decimal(c["basic"]), country="CH",
        rate_map={k: _row_thaw(v) for k, v in frozen["rateMap"].items()}, slabs=[],
        pay_frequency=c.get("pay_frequency") or "Monthly", pay_date=_thaw_value("pay_date", c.get("pay_date")))
    for k in _CH_CTX_SCALARS[2:]:
        setattr(ctx, k, Decimal(c[k]) if c.get(k) is not None else ZERO_CHF)
    for k in _CH_CTX_INTS:
        if c.get(k) is not None:
            # unpaid_leave_days can hold a half day (1.5): read it exactly; the day counts stay whole.
            setattr(ctx, k, (Decimal(str(c[k])) if Decimal(str(c[k])) % 1 else int(Decimal(str(c[k]))))
                    if k == "unpaid_leave_days" else int(c[k]))
    attrs = {k: _thaw_value(k, v) for k, v in frozen["attrs"].items()}
    attrs["ch_canton_rate_maps"] = {cn: {k: _row_thaw(v) for k, v in m.items()}
                                    for cn, m in (attrs.get("ch_canton_rate_maps") or {}).items()}
    attrs["earnings"] = {k: Decimal(str(v)) for k, v in (attrs.get("earnings") or {}).items()}
    apply_ch_context(ctx, attrs)
    return ctx


def ch_replay(frozen: dict):
    """Re-run the production engine on a frozen context (no DB reads)."""
    from app.modules.payroll.engine.resolver import calculate_payroll

    return calculate_payroll(ch_thaw_context(frozen), frozen.get("calculationMode") or "standard")


def _ch_metrics(r: dict) -> dict:
    out = {}
    for obligation, (ee_key, er_key) in CH_CORRECTION_OBLIGATIONS.items():
        out[obligation] = {"employee": Decimal(str(r.get(ee_key) or 0)) if ee_key else ZERO_CHF,
                           "employer": Decimal(str(r.get(er_key) or 0)) if er_key else ZERO_CHF}
    return out


def _ch_accumulators(snapshot: dict) -> dict:
    after = ((snapshot or {}).get("trace") or {}).get("accumulators_after") or {}
    return {c: {"wages": Decimal(str(v["wages"])), "withheld": Decimal(str(v["withheld"]))} for c, v in after.items()}


def _ch_correction_chain(db: Session, original: PayslipItem) -> list:
    return [i for i in db.query(PayslipItem).filter(PayslipItem.employee_id == original.employee_id,
                                                    PayslipItem.country_code == "CH").order_by(PayslipItem.id).all()
            if ((i.ch_calculation_snapshot or {}).get("correction") or {}).get("originalPayslipId") == original.id]


def is_ch_correction_run(run) -> bool:
    return bool(run is not None and (run.notes or "").startswith(CH_CORRECTION_MARKER))


def _apply_corrected_inputs(db: Session, frozen: dict, corrected: dict, organization_id: int) -> dict:
    unknown = sorted(set(corrected) - set(CH_CORRECTABLE_INPUTS))
    if unknown:
        raise BadRequestException(f"not correctable through a payslip correction: {unknown} "
                                  f"(allowed: {list(CH_CORRECTABLE_INPUTS)})")
    new = json.loads(json.dumps(frozen))
    for key, value in corrected.items():
        if key == "earnings":
            if not isinstance(value, dict):
                raise BadRequestException("earnings must be {earning_type: amount}")
            new["attrs"]["earnings"] = {**new["attrs"].get("earnings", {}),
                                        **{k: str(Decimal(str(v))) for k, v in value.items()}}
            new["ctx"]["gross"] = str(sum((Decimal(str(v)) for v in new["attrs"]["earnings"].values()), ZERO_CHF))
            if "base_salary" in value:
                new["ctx"]["basic"] = str(Decimal(str(value["base_salary"])))
        else:
            new["attrs"][key] = _json_safe(value)
    attrs = new["attrs"]
    if attrs.get("ch_qst_subject") == "YES" and set(corrected) & set(_CH_QST_LOOKUP_INPUTS):
        # the tariff row follows the restated facts — looked up on the FILE the
        # payslip names (an ACTIVE or a SUPERSEDED one, replayable by id)
        from app.modules.payroll.engine.countries.switzerland import qst_lookup_incomes

        ctx = ch_thaw_context(new)
        incomes = qst_lookup_incomes(ctx)
        file_id = attrs.get("ch_qst_tariff_file_id")
        if _qst_tariffs.is_builtin_tariff_id(file_id):
            if str(file_id).split(":")[2] != attrs.get("ch_qst_canton"):
                raise BadRequestException(f"QST tariff {file_id} is not a tariff of {attrs.get('ch_qst_canton')}")
            attrs["ch_qst_tariff_file_sha256"] = _builtin_tariff_sha(file_id)
        else:
            tariff = db.get(ChQstTariffFile, int(file_id)) if file_id is not None else None
            if tariff is None or tariff.canton != attrs.get("ch_qst_canton"):
                raise BadRequestException(f"QST tariff file {file_id} is not a file of {attrs.get('ch_qst_canton')}")
            attrs["ch_qst_tariff_file_sha256"] = tariff.file_sha256
        for attr, income in (("ch_qst_rate", incomes["periodic"]), ("ch_qst_aperiodic_rate", incomes["aperiodic"])):
            attrs.pop(attr, None)
            if income is None:
                continue
            try:
                rate, min_tax, row_id = _qst_rate_from(db, file_id, attrs.get("ch_qst_tariff_code"),
                                                       attrs.get("ch_qst_children"), attrs.get("ch_qst_church_tax"),
                                                       income)
            except _qst_tariffs.QstTariffError as exc:
                raise BadRequestException(f"QST tariff lookup: {exc}")
            attrs[attr] = _json_safe({"rate_pct": rate, "min_tax": min_tax, "row_id": row_id})
    return new


def create_ch_correction(db: Session, organization_id: int, original_payslip_id: int, reason: str,
                         affected_obligations: list, corrected_inputs: Optional[dict], actor_id: Optional[int],
                         idempotency_key: Optional[str] = None, correlation_id: Optional[str] = None) -> dict:
    """Append-only correction of a finalized CH payslip: replay its frozen
    context with the restated inputs, book the per-obligation delta as a new
    payslip in a correction run, post the YTD deltas, link ELM corrections.
    Flushes only; the route commits through ch_write."""
    from app.modules.payroll.models import ChElmSubmission, PayrollRun, PayslipStatus
    from app.modules.payroll.service import _ytd_capture_state, _ytd_record_postings

    if not (reason or "").strip():
        raise BadRequestException("A correction needs a reason.")
    obligations = sorted(set(affected_obligations or []))
    if not obligations or set(obligations) - set(CH_CORRECTION_OBLIGATIONS):
        raise BadRequestException(f"affectedObligations must name one or more of {sorted(CH_CORRECTION_OBLIGATIONS)}")
    item = db.query(PayslipItem).filter(PayslipItem.id == original_payslip_id,
                                        PayslipItem.organization_id == organization_id).first()
    if item is None:
        raise NotFoundException("Payslip", original_payslip_id)
    if (item.country_code or "").upper() != "CH":
        raise BadRequestException("CH corrections apply to Switzerland payslips only.")
    snapshot = item.ch_calculation_snapshot or {}
    if snapshot.get("correction"):
        raise BadRequestException("Correct the original payslip, not a correction delta.")
    run = db.query(PayrollRun).filter(PayrollRun.id == item.payroll_run_id).with_for_update().one()
    if str(getattr(run.status, "value", run.status)) not in _CH_FINALIZED_RUN_STATUSES:
        raise BadRequestException("This payslip's run is not finalized — recalculate it in place instead.")
    frozen = snapshot.get("frozenContext")
    if not frozen:
        raise BadRequestException("This payslip has no frozen calculation context, so it cannot be replayed exactly.")

    # 1. integrity: the frozen context must reproduce the original exactly
    original_trace = snapshot.get("trace") or {}
    replay = (ch_replay(frozen).ch_result or {}).get("ch_calculation_trace") or {}
    if (replay.get("input_hash"), replay.get("rule_hash")) != (original_trace.get("input_hash"),
                                                              original_trace.get("rule_hash")):
        raise BadRequestException("Replaying the frozen context does not reproduce the original payslip — refusing "
                                  "to correct on a drifted basis.")

    # 2. restate on the LATEST basis of the chain (earlier corrections stay applied)
    chain = _ch_correction_chain(db, item)
    basis = (chain[-1].ch_calculation_snapshot or {}).get("frozenContext") if chain else frozen
    new_frozen = _apply_corrected_inputs(db, basis, corrected_inputs or {}, organization_id)
    result = ch_replay(new_frozen)
    new_r = result.ch_result
    new_trace = new_r.get("ch_calculation_trace") or {}

    # 3. per-obligation delta against the effective position: each link of the
    #    chain stores its FULL corrected totals (totalsAll), so the effective
    #    totals are the latest link's; its columns / YTD carry deltas, summed.
    base_totals = ((chain[-1].ch_calculation_snapshot or {}) if chain else snapshot).get("totalsAll") or {}
    effective = _ch_metrics(base_totals)
    effective_cols = {c: Decimal(str(getattr(item, c) or 0)) for c in _CH_DELTA_COLUMNS}
    effective_acc = _ch_accumulators(snapshot)
    for c in chain:
        cs = c.ch_calculation_snapshot or {}
        for col in _CH_DELTA_COLUMNS:
            effective_cols[col] += Decimal(str(getattr(c, col) or 0))
        for comp, v in ((cs.get("correction") or {}).get("ytdDelta") or {}).items():
            acc = effective_acc.setdefault(comp, {"wages": ZERO_CHF, "withheld": ZERO_CHF})
            acc["wages"] += Decimal(v["wages"])
            acc["withheld"] += Decimal(v["withheld"])
    after = _ch_metrics(new_r)
    delta = {ob: {side: after[ob][side] - effective[ob][side] for side in ("employee", "employer")}
             for ob in CH_CORRECTION_OBLIGATIONS}
    changed = sorted(ob for ob, sides in delta.items() if any(sides.values()))
    if not changed:
        raise BadRequestException("The corrected inputs produce no change — nothing to correct.")
    undeclared = sorted(set(changed) - set(obligations))
    if undeclared:
        raise BadRequestException(f"The correction also changes {undeclared}, which affectedObligations does not "
                                  "declare — declare every affected obligation.")
    new_cols = {"gross_pay": result.gross, "total_deductions": result.total_deductions, "net_pay": result.net_pay}
    col_delta = {c: Decimal(str(new_cols[c])) - effective_cols[c] for c in _CH_DELTA_COLUMNS}
    new_acc = _ch_accumulators({"trace": new_trace})
    ytd_delta = {comp: {"wages": new_acc[comp]["wages"] - effective_acc.get(comp, {}).get("wages", ZERO_CHF),
                        "withheld": new_acc[comp]["withheld"] - effective_acc.get(comp, {}).get("withheld", ZERO_CHF)}
                 for comp in new_acc}
    ytd_delta = {c: v for c, v in ytd_delta.items() if v["wages"] or v["withheld"]}

    fmt = lambda d: {ob: {s: str(v) for s, v in sides.items()} for ob, sides in d.items()}  # noqa: E731
    correction = {
        "originalPayslipId": item.id, "originalRunId": run.id, "sequence": len(chain) + 1,
        "reason": reason.strip(), "obligations": obligations, "changedObligations": changed,
        "originalRuleHash": original_trace.get("rule_hash"), "newRuleHash": new_trace.get("rule_hash"),
        "originalInputHash": original_trace.get("input_hash"), "newInputHash": new_trace.get("input_hash"),
        "correctedInputs": _json_safe(corrected_inputs or {}),
        "before": fmt(effective), "after": fmt(after), "delta": fmt(delta),
        "columnDelta": {c: str(v) for c, v in col_delta.items()},
        "ytdDelta": {c: {"wages": str(v["wages"]), "withheld": str(v["withheld"])} for c, v in ytd_delta.items()},
        "actorId": actor_id, "idempotencyKey": idempotency_key, "correlationId": correlation_id,
        "at": datetime.utcnow().replace(microsecond=0).isoformat(),
    }
    delta_totals = {key: str(Decimal(str(new_r.get(key) or 0)) - Decimal(str(base_totals.get(key) or 0)))
                    for key in base_totals}
    corr_run = PayrollRun(organization_id=organization_id,
                          period_label=f"Correction {correction['sequence']} of {run.period_label}"[:50],
                          period_start=run.period_start, period_end=run.period_end, pay_date=run.pay_date,
                          notes=f"{CH_CORRECTION_MARKER} original run {run.id}, payslip {item.id}: {reason.strip()}"[:2000],
                          created_by=actor_id, calculation_mode=run.calculation_mode)
    db.add(corr_run)
    db.flush()
    delta_item = PayslipItem(
        payroll_run_id=corr_run.id, employee_id=item.employee_id, organization_id=organization_id,
        employee_name=item.employee_name, country_code="CH", status=PayslipStatus.PENDING,
        compliance_fields=item.compliance_fields, tax_policy_version=item.tax_policy_version,
        tax_rule_snapshot=item.tax_rule_snapshot, notes=f"Correction delta of payslip {item.id}",
        ch_calculation_snapshot=_json_safe({"correction": correction, "totals": delta_totals,
                                            "totalsAll": _ch_totals_all(new_r), "trace": new_trace,
                                            "frozenContext": new_frozen}),
        **col_delta,
    )
    pre = _ytd_capture_state(db, item.employee_id, organization_id)
    db.add(delta_item)
    db.flush()
    _post_ch_ytd_delta(db, item.employee_id, run.pay_date.year, ytd_delta, delta_item.id)
    _ytd_record_postings(db, delta_item, pre)

    # 4. ELM: a correction envelope for every submission of the affected domains
    domains = sorted({_CH_ELM_DOMAINS[ob] for ob in changed if ob in _CH_ELM_DOMAINS})
    period_key = run.period_start.strftime("%Y-%m") if run.period_start else None
    elm_links = []
    for original_sub in (db.query(ChElmSubmission).filter(
            ChElmSubmission.organization_id == organization_id, ChElmSubmission.period_key == period_key,
            ChElmSubmission.domain.in_(domains or ["-"]), ChElmSubmission.correction_of_id.is_(None))
            .order_by(ChElmSubmission.id)):
        sub = ChElmSubmission(
            organization_id=organization_id, domain=original_sub.domain, receiver_id=original_sub.receiver_id,
            canton=original_sub.canton, schema_version=original_sub.schema_version, period_key=period_key,
            transport_status="NOT_SENT", correction_of_id=original_sub.id,
            idempotency_key=hashlib.sha256(f"ch-correction:{delta_item.id}:{original_sub.id}".encode()).hexdigest(),
            actor_id=actor_id, correlation_id=correlation_id)
        db.add(sub)
        db.flush()
        elm_links.append({"submissionId": sub.id, "correctionOfId": original_sub.id, "domain": sub.domain})

    later = [p.id for p in db.query(PayslipItem).join(PayrollRun, PayrollRun.id == PayslipItem.payroll_run_id).filter(
        PayslipItem.employee_id == item.employee_id, PayslipItem.country_code == "CH",
        PayrollRun.pay_date > run.pay_date, PayrollRun.pay_date <= date(run.pay_date.year, 12, 31)).all()
        if not (p.ch_calculation_snapshot or {}).get("correction")]
    _ch_audit(db, actor_id, "create", "ch_payslip_correction", delta_item.id,
              old={"originalPayslipId": item.id, "before": correction["before"]},
              new={"after": correction["after"], "delta": correction["delta"], "elm": elm_links},
              reason=reason.strip(), correlation_id=correlation_id)
    return {"correctionRunId": corr_run.id, "deltaPayslipId": delta_item.id, "originalPayslipId": item.id,
            "sequence": correction["sequence"], "delta": correction["delta"], "changedObligations": changed,
            "columnDelta": correction["columnDelta"], "ytdDelta": correction["ytdDelta"],
            "originalRuleHash": correction["originalRuleHash"], "newRuleHash": correction["newRuleHash"],
            "elmCorrections": elm_links,
            # later payslips of the year built on the corrected YTD: listed, never auto-recalculated
            "laterPayslipsNotRecalculated": later}


def _ch_totals_all(r: dict) -> dict:
    keys = {k for keys in CH_CORRECTION_OBLIGATIONS.values() for k in keys if k} | {"ch_employee_total",
                                                                                      "ch_employer_total"}
    return {k: str(r.get(k) or 0) for k in sorted(keys)}


def _post_ch_ytd_delta(db: Session, employee_id: int, year: int, ytd_delta: dict, payslip_id: int) -> None:
    """ADDITIVE: a correction changes a period that later periods may already
    have built on, so the delta is added to today's totals (never an absolute
    overwrite). Recorded as this delta payslip's own postings."""
    key = ch_tax_year_key(year)
    for component, d in ytd_delta.items():
        row = (db.query(PayrollYtdAccumulator)
               .filter(PayrollYtdAccumulator.employee_id == employee_id, PayrollYtdAccumulator.tax_year == key,
                       PayrollYtdAccumulator.tax_component == component).first())
        if row is None:
            row = PayrollYtdAccumulator(employee_id=employee_id, tax_year=key, tax_component=component,
                                        ytd_taxable_wages=ZERO_CHF, ytd_tax_withheld=ZERO_CHF)
            db.add(row)
        row.ytd_taxable_wages = Decimal(str(row.ytd_taxable_wages or 0)) + d["wages"]
        row.ytd_tax_withheld = Decimal(str(row.ytd_tax_withheld or 0)) + d["withheld"]
        row.last_updated_payslip_id = payslip_id
    db.flush()


def list_ch_corrections(db: Session, organization_id: int, payslip_id: int) -> list:
    item = db.query(PayslipItem).filter(PayslipItem.id == payslip_id,
                                        PayslipItem.organization_id == organization_id).first()
    if item is None:
        raise NotFoundException("Payslip", payslip_id)
    return [{"deltaPayslipId": c.id, "correctionRunId": c.payroll_run_id,
             **{k: v for k, v in ((c.ch_calculation_snapshot or {}).get("correction") or {}).items()
                if k not in ("idempotencyKey",)}}
            for c in _ch_correction_chain(db, item)]


# ── QST tariff correction: list what it affects, never recalculate ───────

def qst_tariff_affected_payslips(db: Session, tariff_file_id: int) -> dict:
    """Every CH payslip calculated on this tariff file, grouped into the
    months a correction would concern. Read-only: nothing is recalculated —
    each affected payslip is corrected deliberately (create_ch_correction)."""
    from app.modules.payroll.models import PayrollRun

    tariff = _get(db, tariff_file_id)
    affected = []
    rows = (db.query(PayslipItem, PayrollRun).join(PayrollRun, PayrollRun.id == PayslipItem.payroll_run_id)
            .filter(PayslipItem.country_code == "CH").order_by(PayrollRun.pay_date, PayslipItem.id).all())
    for item, run in rows:
        qst = (((item.ch_calculation_snapshot or {}).get("trace") or {}).get("qst") or {})
        if qst.get("tariff_file_id") != tariff.id:
            continue
        affected.append({"organizationId": item.organization_id, "payrollRunId": run.id,
                         "month": run.period_start.strftime("%Y-%m") if run.period_start else None,
                         "payslipId": item.id, "employeeId": item.employee_id, "rowId": qst.get("row_id"),
                         "isCorrection": bool((item.ch_calculation_snapshot or {}).get("correction"))})
    return {"tariffFileId": tariff.id, "canton": tariff.canton, "status": tariff.status,
            "months": sorted({a["month"] for a in affected if a["month"]}), "payslipCount": len(affected),
            "affected": affected, "autoRecalculated": False}


# ═══════════════════════════════════════════════════════════════════════
# CH Step 14 — Reporting: Lohnausweis + ELM
#
# The Lohnausweis is a per-employee, per-calendar-year income certificate: a
# ReportTemplate (report_type CH_LOHNAUSWEIS, only the Active version may
# generate) whose boxes come from the Approved CH_LA earning classification
# (TaxabilityRule.treatment holds the box code) and from the obligation totals
# of every COMMITTED (Approved/Authorized/Paid/Closed) CH payslip of the year.
# Values are stored exact (Decimal strings); the whole-franc rounding shown to
# the employee happens only at render time. Regenerating supersedes the
# previous version of the same scope (supersede_live_reports — the exact
# function the Singapore/Hong Kong generators use) and links the corrections
# the new issue absorbed, never replaying them.
#
# ELM is the Swiss universal-statements exchange: one envelope per
# (domain, receiver, period), built ONLY from committed payslips and kept on
# ChElmSubmission under its four authority statuses (transport, receiver
# validation, authority ack, settlement). The payload XML is validated against
# the XSD registered as the CH-ELM:<domain> SourceArtifact when one is
# registered (mirror of the HK-IRD-SCHEMA hook); without one the envelope is
# SCHEMA_UNAVAILABLE, never blindly "valid". Transmitting is gated behind
# CH_ELM_TRANSMIT_ENABLED = False, so this module NEVER opens a network
# connection to any authority, and receipt/rejection are manual records of
# authority state — a REJECTION never changes a single payroll figure, so the
# committed correction path stays exactly as it was.
# ═════════════════════════════════════════════════════════════════════════

CH_LOHNAUSWEIS_REPORT_TYPE = "CH_LOHNAUSWEIS"
CH_LOHNAUSWEIS_TEMPLATE_KEY = "CH-LOHNAUSWEIS"
CH_LA_SCOPE_KEY = "EMPLOYEE:{}:{}"          # EMPLOYEE:<payroll_employee_id>:<calendar year>
CH_ELM_SCHEMA_VERSION = "ZOIKO-ELM-ENVELOPE-1"
CH_ELM_TRANSMIT_ENABLED = False

# Domains a Step 14 builder can produce an envelope for (a subset of the
# ChElmSubmission domain vocabulary). BFS is the federal statistics headcount
# statement and needs no obligation totals at all.
CH_ELM_DOMAINS = ("AHV", "QST", "FAK", "UVG", "KTG", "BFS")
# domain -> the engine result keys aggregated into the envelope (BFS = headcount).
CH_ELM_DOMAIN_KEYS = {
    "AHV": ("ch_ahv_employee", "ch_ahv_employer", "ch_iv_employee", "ch_iv_employer",
            "ch_eo_employee", "ch_eo_employer", "ch_alv_employee", "ch_alv_employer"),
    "QST": ("ch_qst_total",),
    "FAK": ("ch_fak_employee", "ch_fak_employer", "ch_family_allowance_total"),
    "UVG": ("ch_uvg_employee", "ch_uvg_employer"),
    "KTG": ("ch_ktg_employee", "ch_ktg_employer"),
    "BFS": (),
}

# Official Lohnausweis / certificat de salaire (Form 11, 2026) — the employee
# side only; employer contributions are NOT on the form (CH-R1):
#   Ziffer 1-7  income (salary, fringe benefits 2.1-2.3, irregular, capital,
#               equity, board fees, other) — from the CH_LA earning rules
#   Ziffer 8    gross total = sum of 1-7                       (computed)
#   Ziffer 9    employee AHV/IV/EO/ALV/NBUV contributions
#   Ziffer 10.1 employee BVG ordinary contributions (10.2 buy-ins: not paid via payroll)
#   Ziffer 11   net salary = 8 - 9 - 10                         (computed)
#   Ziffer 12   source tax (Quellensteuer) deducted
#   Ziffer 13-15 expenses / other fringe benefits / remarks — from the CH_LA rules
# Keys are the engine's totalsAll keys (ch_uvg_employee is the NBU employee share).
CH_LA_CONTRIBUTION_BOXES = (
    ("ch_ahv_employee", "BOX_9", "Employee AHV contribution"),
    ("ch_iv_employee", "BOX_9", "Employee IV contribution"),
    ("ch_eo_employee", "BOX_9", "Employee EO contribution"),
    ("ch_alv_employee", "BOX_9", "Employee ALV contribution"),
    ("ch_uvg_employee", "BOX_9", "Employee NBU (non-occupational accident) contribution"),
    ("ch_bvg_employee", "BOX_10_1", "Employee BVG ordinary contribution"),
    ("ch_qst_total", "BOX_12", "Source tax (Quellensteuer) deducted"),
)
CH_LA_INCOME_BOXES = ("BOX_1", "BOX_2_1", "BOX_2_2", "BOX_2_3", "BOX_3", "BOX_4", "BOX_5", "BOX_6", "BOX_7")
CH_LA_BOX_LABELS = {
    "BOX_1": "Ziffer 1 — Lohn / Salaire",
    "BOX_2_1": "Ziffer 2.1 — Verpflegung, Unterkunft / Pension, logement",
    "BOX_2_2": "Ziffer 2.2 — Privatanteil Geschäftsfahrzeug / Part privée voiture de service",
    "BOX_2_3": "Ziffer 2.3 — Andere Gehaltsnebenleistungen / Autres prestations",
    "BOX_3": "Ziffer 3 — Unregelmässige Leistungen / Prestations non périodiques",
    "BOX_4": "Ziffer 4 — Kapitalleistungen / Prestations en capital",
    "BOX_5": "Ziffer 5 — Beteiligungsrechte / Droits de participation",
    "BOX_6": "Ziffer 6 — Verwaltungsratsentschädigungen / Indemnités des membres de l'administration",
    "BOX_7": "Ziffer 7 — Andere Leistungen / Autres prestations",
    "BOX_8": "Ziffer 8 — Bruttolohn total / Salaire brut total",
    "BOX_9": "Ziffer 9 — Beiträge AHV/IV/EO/ALV/NBUV / Cotisations AVS/AI/APG/AC/AANP",
    "BOX_10_1": "Ziffer 10.1 — Berufliche Vorsorge, ordentliche Beiträge / Prévoyance professionnelle",
    "BOX_10_2": "Ziffer 10.2 — Berufliche Vorsorge, Einkauf / Rachat",
    "BOX_11": "Ziffer 11 — Nettolohn / Salaire net",
    "BOX_12": "Ziffer 12 — Quellensteuerabzug / Retenue de l'impôt à la source",
    "BOX_13_1": "Ziffer 13.1 — Effektive Spesen / Frais effectifs",
    "BOX_13_2": "Ziffer 13.2 — Pauschalspesen / Frais forfaitaires",
    "BOX_13_3": "Ziffer 13.3 — Beiträge an Weiterbildung / Contributions au perfectionnement",
    "BOX_14": "Ziffer 14 — Weitere Gehaltsnebenleistungen / Autres prestations salariales accessoires",
    "BOX_15": "Ziffer 15 — Bemerkungen / Observations",
}

_ELM_MAX_XML_BYTES = 20 * 1024 * 1024        # resource guard, same discipline as HK
_ELM_AGENCY = "CH-ELM"


def _ch14_audit(db, actor_id, action, entity_type, entity_id, old=None, new=None, reason=None,
               correlation_id=None):
    from app.modules.payroll.service import record_tax_audit

    if correlation_id:
        new = {**(new or {}), "correlationId": correlation_id}
    record_tax_audit(db, actor_id=actor_id, action=action, entity_type=entity_type, entity_id=entity_id,
                     legal_reference="CH spec — Step 14", old_value=old, new_value=new, reason=reason,
                     auto_commit=False)


def _exact(value) -> str:
    return format(Decimal(str(value or 0)), "f")


def _francs(value) -> int:
    from decimal import ROUND_HALF_UP

    dec = Decimal(str(value or 0))
    return int(dec.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _ch_committed_rows(db: Session, organization_id: int, employee_id: Optional[int] = None,
                       year: Optional[int] = None) -> list:
    """(item, run) pairs of CH payslips whose run is FINAL (Approved/Authorized/
    Paid/Closed) and — when year is given — paid during that year. ELM and the
    Lohnausweis read ONLY these; a Draft/Review run never contributes."""
    from app.modules.payroll.models import PayrollRun, PayslipItem

    q = (db.query(PayslipItem, PayrollRun).join(PayrollRun, PayrollRun.id == PayslipItem.payroll_run_id)
         .filter(PayslipItem.organization_id == organization_id, PayslipItem.country_code == "CH",
                 PayrollRun.status.in_(_CH_FINALIZED_RUN_STATUSES)))
    if employee_id is not None:
        q = q.filter(PayslipItem.employee_id == employee_id)
    if year is not None:
        q = q.filter(PayrollRun.pay_date >= date(year, 1, 1), PayrollRun.pay_date <= date(year, 12, 31))
    return q.order_by(PayrollRun.pay_date, PayrollRun.id, PayslipItem.id).all()


def _ch_effective_periods(rows: list) -> list:
    """Latest-wins snapshot per (employee, period): a period with correction
    deltas takes the LAST delta's snapshot (its totalsAll and frozenContext
    earnings are absolute AFTER the correction) and the original is carried for
    metadata only; without deltas the original stands. Originals and deltas are
    never summed, so a correction can never double-count a period."""
    latest: dict = {}
    for item, run in rows:
        if run.period_start is None:
            continue
        snapshot = item.ch_calculation_snapshot or {}
        corr = (snapshot or {}).get("correction") or {}
        seq = corr.get("sequence") or 0
        key = (item.employee_id, run.period_start.isoformat())
        if key not in latest or seq > latest[key][0]:
            latest[key] = (seq, item, run, snapshot, bool(corr))
    out = []
    for (employee_id, period_start), (seq, item, run, snapshot, is_corr) in sorted(
            latest.items(), key=lambda kv: kv[0]):
        out.append({"employeeId": employee_id, "periodStart": period_start, "item": item, "run": run,
                    "snapshot": snapshot, "isCorrection": is_corr,
                    "sequence": seq if is_corr else None})
    return out


def _ch_year_effective(db: Session, organization_id: int, employee_id: int, year: int) -> list:
    return _ch_effective_periods(_ch_committed_rows(db, organization_id, employee_id, year))


def _ch_snapshot_earnings(snapshot: dict) -> dict:
    attrs = ((snapshot or {}).get("frozenContext") or {}).get("attrs") or {}
    earnings = attrs.get("earnings") or {}
    return {k: Decimal(str(v)) for k, v in earnings.items()}


def _ch_snapshot_totals(snapshot: dict) -> dict:
    return {k: Decimal(str(v)) for k, v in ((snapshot or {}).get("totalsAll") or {}).items()}


# ── Lohnausweis ─────────────────────────────────────────────────────────

def ch_lohnausweis_box_map(db: Session, on: Optional[date] = None) -> dict:
    """Approved CH_LA earning classification -> box code (treatment) governing on
    `on`. Canonical rows only (organization_id NULL) — the same discipline G5
    applies to every other CH duty, never an unapproved draft."""
    on = on or date.today()
    rows = (db.query(TaxabilityRule).filter(
        TaxabilityRule.jurisdiction_country == "CH", TaxabilityRule.organization_id.is_(None),
        TaxabilityRule.tax_component == CH_LA, TaxabilityRule.status == "Approved",
        (TaxabilityRule.effective_from.is_(None)) | (TaxabilityRule.effective_from <= on),
        (TaxabilityRule.effective_to.is_(None)) | (TaxabilityRule.effective_to >= on),
    ).order_by(TaxabilityRule.effective_from.desc()).all())
    return {r.earning_type: r.treatment for r in rows if r.earning_type and r.treatment}


def generate_ch_lohnausweis(db: Session, organization_id: int, template_id: Optional[int],
                            employee_id: int, year: int, actor_id: Optional[int],
                            correlation_id: Optional[str] = None) -> dict:
    """Generate the year's Lohnausweis for one employee from committed payslips
    only. The Active template is resolved when template_id is None. Values are
    stored EXACT; rendering to whole francs happens in the certificate view."""
    from app.modules.organizations.models import Organization
    from app.modules.payroll.models import GeneratedReport, PayrollEmployee, ReportTemplate
    from app.modules.payroll.service import get_applicable_report_template, supersede_live_reports

    if not (2000 <= year <= 2100):
        raise BadRequestException("A Lohnausweis is generated for a single calendar year.")
    if template_id is None:
        template = get_applicable_report_template(db, "CH", None, str(year), CH_LOHNAUSWEIS_REPORT_TYPE)
        if template is None:
            raise BadRequestException("No Active CH Lohnausweis template covers this year yet "
                                      "(publish and activate one first).")
    else:
        template = db.get(ReportTemplate, template_id)
        if template is None:
            raise NotFoundException("ReportTemplate", template_id)
    if (template.jurisdiction_country or "").upper() != "CH" or template.report_type != CH_LOHNAUSWEIS_REPORT_TYPE:
        raise BadRequestException("The template is not a Switzerland Lohnausweis template.")
    if template.status != "Active":
        raise BadRequestException(f"A Lohnausweis is generated only from the Active template version "
                                  f"({template.template_key} v{template.version} is {template.status}).")

    employee = db.get(PayrollEmployee, employee_id)
    if employee is None or employee.organization_id != organization_id:
        raise NotFoundException("PayrollEmployee", employee_id)

    effective = _ch_year_effective(db, organization_id, employee_id, year)
    if not effective:
        raise BadRequestException("No committed Switzerland payslips for this employee in the given year — "
                                  "approve the payroll runs before generating the certificate.")

    box_map = ch_lohnausweis_box_map(db, date(year, 12, 31))
    earning_totals: dict = {}
    unmapped: dict = {}
    for e in effective:
        for name, amount in _ch_snapshot_earnings(e["snapshot"]).items():
            box = box_map.get(name)
            if box:
                earning_totals[box] = earning_totals.get(box, ZERO_CHF) + amount
            elif amount:
                unmapped[name] = unmapped.get(name, ZERO_CHF) + amount
    contribution_totals: dict = {}
    for e in effective:
        total = _ch_snapshot_totals(e["snapshot"])
        for key, box, _label in CH_LA_CONTRIBUTION_BOXES:
            value = total.get(key, ZERO_CHF)
            if value:
                contribution_totals[box] = contribution_totals.get(box, ZERO_CHF) + value
    # Ziffer 8 = gross total (income boxes 1-7); Ziffer 11 = net = 8 - 9 - 10.
    gross_total = sum((earning_totals.get(b, ZERO_CHF) for b in CH_LA_INCOME_BOXES), ZERO_CHF)
    if gross_total:
        contribution_totals["BOX_8"] = gross_total
        contribution_totals["BOX_11"] = (gross_total - contribution_totals.get("BOX_9", ZERO_CHF)
                                         - contribution_totals.get("BOX_10_1", ZERO_CHF)
                                         - earning_totals.get("BOX_10_2", ZERO_CHF))
    all_boxes: dict = dict(earning_totals)
    for box, value in contribution_totals.items():
        all_boxes[box] = all_boxes.get(box, ZERO_CHF) + value
    boxes = [{"boxCode": box, "label": CH_LA_BOX_LABELS.get(box, box), "valueExact": _exact(value)}
             for box, value in sorted(all_boxes.items())]

    corrections = []
    for e in effective:
        corr = (e["snapshot"] or {}).get("correction") or {}
        if corr:
            corrections.append({
                "periodStart": e["periodStart"], "correctionPayslipId": e["item"].id,
                "correctionRunId": e["run"].id, "sequence": corr.get("sequence"),
                "originalPayslipId": corr.get("originalPayslipId"), "reason": corr.get("reason")})

    org = db.get(Organization, organization_id)
    worker_profile = _ch_worker_profile(db, employee_id, organization_id, date(year, 12, 31))
    canton = None
    if worker_profile is not None:
        canton = getattr(worker_profile, "ch_residence_canton", None) or getattr(worker_profile, "ch_qst_canton", None)
    employee_snapshot = {
        "id": employee_id,
        "name": effective[0]["item"].employee_name or employee.name,
        "canton": canton,
        # Box C: the AHV number — on the statutory profile, else the validated
        # compliance field (PayrollEmployee has no ch_ahv_number column).
        "registrationNumber": (getattr(worker_profile, "ch_ahv_number", None)
                               or (employee.compliance_fields or {}).get("ahv_number")),
    }
    scope_key = CH_LA_SCOPE_KEY.format(employee_id, year)
    superseded = supersede_live_reports(db, organization_id, CH_LOHNAUSWEIS_REPORT_TYPE, scope_key=scope_key,
                                        jurisdiction_country="CH", reporting_year=str(year))
    rendered_data = _json_safe({
        "certificateKind": "LOHNAUSWEIS", "templateKey": template.template_key,
        "templateVersion": template.version, "templateId": template.id,
        "jurisdictionCountry": "CH", "jurisdictionState": None,
        "year": year, "periodLabel": f"CH Lohnausweis {year}",
        "employer": {"organizationId": organization_id,
                     "name": (getattr(org, "name", None) or getattr(org, "organization_name", None))},
        "employee": employee_snapshot,
        "configurationLineage": {
            "templateId": template.id, "templateVersion": template.version,
            "templateStatus": template.status, "schemaVersion": CH_ELM_SCHEMA_VERSION,
            "taxabilityRules": [{"earningType": etype, "boxCode": box}
                                for etype, box in sorted(box_map.items())]},
        "monthsDeclared": [e["periodStart"] for e in effective],
        "payslipCount": len(effective),
        "boxes": boxes,
        "unmappedEarnings": {k: _exact(v) for k, v in sorted(unmapped.items())},
        "corrections": corrections,
        "supersedesReportIds": superseded,
        "amendments": [],
    })
    row = GeneratedReport(
        organization_id=organization_id, report_template_id=template.id, template_version=template.version,
        report_type=CH_LOHNAUSWEIS_REPORT_TYPE, payroll_run_id=None, employee_id=employee_id,
        scope_key=scope_key, jurisdiction_country="CH", jurisdiction_state=None,
        reporting_year=str(year), reporting_period=str(year), status="Generated",
        generated_by_id=actor_id, rendered_data=rendered_data,
    )
    db.add(row)
    db.flush()
    _ch14_audit(db, actor_id, "create", "generated_report", row.id,
                old={"supersedesReportIds": superseded} if superseded else None,
                new={"reportType": row.report_type, "templateKey": template.template_key,
                     "templateVersion": row.template_version, "scopeKey": scope_key,
                     "employeeId": employee_id, "year": year, "boxCount": len(boxes)},
                reason=f"Generated {template.template_key} v{template.version} for {year}",
                correlation_id=correlation_id)
    return _ch_lohnausweis_view(db, row)


def _ch_lohnausweis_view(db: Session, row) -> dict:
    """Certificate view: whole-franc rendering of the exact stored boxes.
    Amendments (recorded by amend_ch_lohnausweis) overlay a box's exact value
    at render time; the stored history is never rewritten."""
    data = row.rendered_data or {}
    overrides = {}
    for am in data.get("amendments") or []:
        # a later amendment for the same box REPLACES only the fields it
        # carries: a note-only change keeps the value a prior amendment set
        for change in am.get("changes") or []:
            entry = overrides.setdefault(change["boxCode"], {})
            if change.get("value") is not None:
                entry["value"] = change["value"]
            if "note" in change and change.get("note") is not None:
                entry["note"] = change["note"]
    boxes = []
    for box in data.get("boxes") or []:
        override = overrides.get(box["boxCode"])
        exact = (override.get("value") if (override and override.get("value") is not None)
                 else box.get("valueExact"))
        note = override.get("note") if (override and "note" in override) else box.get("note")
        entry = {"boxCode": box["boxCode"], "label": box.get("label", box["boxCode"]),
                 "valueExact": _exact(exact)}
        if note:
            entry["note"] = note
        entry["valueFrancs"] = _francs(entry["valueExact"])
        boxes.append(entry)
    employee = data.get("employee") or {}
    return {
        "reportId": row.id, "status": row.status, "reportType": row.report_type,
        "templateKey": data.get("templateKey"), "templateVersion": data.get("templateVersion"),
        "reportingYear": row.reporting_year, "reportingPeriod": row.reporting_period,
        "organizationId": row.organization_id, "employeeId": employee.get("id"),
        "employeeName": employee.get("name"), "employeeCanton": employee.get("canton"),
        "monthsDeclared": data.get("monthsDeclared") or [], "payslipCount": data.get("payslipCount") or 0,
        "boxes": boxes,
        "unmappedEarnings": data.get("unmappedEarnings") or {},
        "corrections": data.get("corrections") or [],
        "supersedesReportIds": data.get("supersedesReportIds") or [],
        "amendments": data.get("amendments") or [],
        "configurationLineage": data.get("configurationLineage") or {},
        "generatedAt": _iso(row.generated_at.date()) if row.generated_at else None,
    }


def ch_lohnausweis_certificate(db: Session, organization_id: int, report_id: int) -> dict:
    from app.modules.payroll.models import GeneratedReport

    row = db.get(GeneratedReport, report_id)
    if row is None or row.organization_id != organization_id or row.report_type != CH_LOHNAUSWEIS_REPORT_TYPE:
        raise NotFoundException("GeneratedReport", report_id)
    return _ch_lohnausweis_view(db, row)


def list_ch_lohnausweis(db: Session, organization_id: int, year: Optional[int] = None,
                        employee_id: Optional[int] = None, include_superseded: bool = True) -> list:
    from app.modules.payroll.models import GeneratedReport

    q = (db.query(GeneratedReport).filter(
        GeneratedReport.organization_id == organization_id, GeneratedReport.jurisdiction_country == "CH",
        GeneratedReport.report_type == CH_LOHNAUSWEIS_REPORT_TYPE))
    if year is not None:
        q = q.filter(GeneratedReport.reporting_year == str(year))
    if employee_id is not None:
        q = q.filter(GeneratedReport.employee_id == employee_id)
    if not include_superseded:
        q = q.filter(GeneratedReport.status == "Generated")
    return [_ch_lohnausweis_view(db, row) for row in q.order_by(GeneratedReport.id.desc()).all()]


def amend_ch_lohnausweis(db: Session, organization_id: int, report_id: int, amendments: list, reason: str,
                         actor_id: Optional[int], second_approver_id: Optional[int],
                         correlation_id: Optional[str] = None) -> dict:
    """Manual amendment of a generated certificate = a RE-ISSUE that supersedes
    the previous version (exactly like regeneration) and carries the recorded
    justification + second approver. GeneratedReport stays immutable: the
    amended copy is a NEW row whose rendered_data links the superseded ids."""
    from app.modules.auth.models import User
    from app.modules.payroll.models import GeneratedReport
    from app.modules.payroll.service import supersede_live_reports

    row = db.get(GeneratedReport, report_id)
    if row is None or row.organization_id != organization_id or row.report_type != CH_LOHNAUSWEIS_REPORT_TYPE:
        raise NotFoundException("GeneratedReport", report_id)
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise BadRequestException("A manual amendment needs a written reason.")
    if second_approver_id is None:
        second_approver_id = actor_id                # one person may amend (owner decision 2026-12-09)
    approver = db.get(User, second_approver_id)
    if approver is None or not getattr(approver, "is_active", True):
        raise BadRequestException("The second approver is not an active user.")
    if not amendments:
        raise BadRequestException("An amendment needs at least one box change.")

    declared = {b["boxCode"] for b in (row.rendered_data or {}).get("boxes") or []}
    changes = []
    for item in amendments:
        box = (item.boxCode or "").strip().upper()
        if box not in declared:
            raise BadRequestException(f"boxCode {box!r} is not a declared Lohnausweis box.")
        if item.value is None and not (item.note or "").strip():
            raise BadRequestException(f"box {box}: amend with a value or a note.")
        changes.append({"boxCode": box,
                        "value": _exact(item.value) if item.value is not None else None,
                        "note": (item.note or "").strip() or None})

    superseded = supersede_live_reports(db, organization_id, row.report_type, scope_key=row.scope_key,
                                        jurisdiction_country="CH", reporting_year=row.reporting_year)
    data = _json_safe(row.rendered_data or {})
    data["amendments"] = list(data.get("amendments") or []) + [{
        "at": datetime.utcnow().replace(microsecond=0).isoformat(), "by": actor_id,
        "secondApproverId": second_approver_id, "reason": reason, "changes": changes}]
    data["amendedBy"] = actor_id
    data["amendmentReason"] = reason
    data["secondApproverId"] = second_approver_id
    data["supersedesReportIds"] = sorted(set(superseded or ()) | set(data.get("supersedesReportIds") or ()))
    new_row = GeneratedReport(
        organization_id=organization_id, report_template_id=row.report_template_id,
        template_version=row.template_version, report_type=row.report_type, payroll_run_id=None,
        employee_id=row.employee_id, scope_key=row.scope_key, jurisdiction_country=row.jurisdiction_country,
        jurisdiction_state=row.jurisdiction_state, reporting_year=row.reporting_year,
        reporting_period=row.reporting_period, applicable_tax_pack_id=row.applicable_tax_pack_id,
        applicable_tax_pack_version=row.applicable_tax_pack_version, status="Generated",
        generated_by_id=actor_id, rendered_data=data, notes=f"Manual amendment: {reason[:500]}")
    db.add(new_row)
    db.flush()
    _ch14_audit(db, actor_id, "amend", "generated_report", new_row.id,
                old={"supersedesReportIds": superseded}, new={"reportType": row.report_type,
                                                              "scopeKey": row.scope_key,
                                                              "reason": reason,
                                                              "secondApproverId": second_approver_id,
                                                              "changes": changes},
                reason=reason, correlation_id=correlation_id)
    return _ch_lohnausweis_view(db, new_row)


# ── ELM ──────────────────────────────────────────────────────────────────

def _ch_elm_form_number(domain: str) -> str:
    return f"CH-ELM:{domain.upper()}"


def ch_elm_registered_schema(db: Session, domain: str):
    """The CH-ELM:<domain> XSD SourceArtifact currently in force (unsuperseded)."""
    from app.modules.payroll.models import SourceArtifact

    return (db.query(SourceArtifact)
            .filter(SourceArtifact.form_number == _ch_elm_form_number(domain),
                    SourceArtifact.superseded_by_id.is_(None))
            .order_by(SourceArtifact.id.desc()).first())


def register_ch_elm_xsd(db: Session, domain: str, path: str, actor_id: Optional[int] = None) -> dict:
    """Register the authority XSD for one ELM domain as a preserved source
    artifact (CH-ELM:<domain>). A re-registration with the same digest is
    idempotent; a different file supersedes the previous artifact. Flushes
    only — the CH write route commits."""
    from pathlib import Path

    from app.modules.payroll.models import SourceArtifact

    domain = (domain or "").upper()
    if domain not in CH_ELM_DOMAINS:
        raise BadRequestException(f"unknown ELM domain {domain!r} (expected one of {', '.join(CH_ELM_DOMAINS)})")
    file = Path(path)
    if not file.is_file():
        raise BadRequestException(f"schema file not found: {path}")
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    current = ch_elm_registered_schema(db, domain)
    if current is not None and current.checksum_sha256 == digest:
        return {"artifactId": current.id, "formNumber": current.form_number, "domain": domain,
                "registered": True, "supersedesId": None}
    artifact = SourceArtifact(agency=_ELM_AGENCY, title=f"ELM {domain} XSD (registered, unreviewed)",
                              form_number=_ch_elm_form_number(domain), checksum_sha256=digest,
                              file_path=str(file), original_filename=file.name, created_by_id=actor_id)
    db.add(artifact)
    db.flush()
    supersedes_id = None
    if current is not None:
        current.superseded_by_id = artifact.id
        supersedes_id = current.id
    _ch14_audit(db, actor_id, "create", "source_artifact", artifact.id,
                old={"supersedesId": supersedes_id} if supersedes_id else None,
                new={"formNumber": artifact.form_number, "domain": domain, "checksumSha256": digest,
                     "title": artifact.title})
    return {"artifactId": artifact.id, "formNumber": artifact.form_number, "domain": domain,
            "registered": True, "supersedesId": supersedes_id}


def _ch_elm_xml_parser():
    from lxml import etree

    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)


def _ch_validate_elm_xml(xml_bytes: bytes, schema_path: str) -> list:
    """Validation errors of an ELM payload against its XSD ([] = valid). Mirrors
    the HK IRD schema hook incl. its hardened parser: no DOCTYPE / entities."""
    from lxml import etree

    if len(xml_bytes or b"") > _ELM_MAX_XML_BYTES:
        return [f"document exceeds the {_ELM_MAX_XML_BYTES // (1024 * 1024)} MB limit — refused before parsing"]
    parser = _ch_elm_xml_parser()
    schema = etree.XMLSchema(etree.parse(schema_path, parser))
    try:
        doc = etree.fromstring(xml_bytes, parser)
    except etree.XMLSyntaxError as exc:
        return [f"not well-formed XML: {exc}"]
    docinfo = doc.getroottree().docinfo
    if docinfo.internalDTD is not None or docinfo.doctype:
        return ["a DOCTYPE / entity declaration is not accepted in an ELM submission"]
    try:
        if schema.validate(doc):
            return []
    except etree.XMLSchemaValidateError as exc:
        return [f"schema validation failed: {exc}"]
    return [f"line {e.line}: {e.message}" for e in schema.error_log]


def _ch_validate_elm_payload(db: Session, domain: str, xml_text: str) -> tuple:
    """(receiver_validation_status, [errors]). The XSD is the registered
    CH-ELM:<domain> SourceArtifact's preserved file; without one the envelope
    is SCHEMA_UNAVAILABLE — never assumed valid."""
    from pathlib import Path

    art = ch_elm_registered_schema(db, domain)
    if art is None or not art.file_path:
        return "SCHEMA_UNAVAILABLE", []
    path = Path(art.file_path)
    if not path.is_file():
        return "SCHEMA_UNAVAILABLE", ["registered XSD file is missing"]
    errors = _ch_validate_elm_xml(xml_text.encode("utf-8"), str(path))
    return ("VALID" if not errors else "INVALID"), errors


def _xml_escape(value) -> str:
    return (str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


def _ch_elm_scheme_code(db: Session, scheme_id: Optional[int]) -> Optional[str]:
    if scheme_id is None:
        return None
    scheme = db.get(ChSchemeProfile, scheme_id)
    return scheme.scheme_code if scheme is not None else None


def _ch_entity_profile_row(db: Session, organization_id: int, on: Optional[date] = None):
    from app.modules.payroll.models import ChEntityProfile

    on = on or date.today()
    return (db.query(ChEntityProfile)
            .filter(ChEntityProfile.organization_id == organization_id, ChEntityProfile.effective_from <= on,
                    (ChEntityProfile.effective_to.is_(None)) | (ChEntityProfile.effective_to >= on))
            .order_by(ChEntityProfile.effective_from.desc()).first())


def _ch_worker_profile(db: Session, employee_id: int, organization_id: int, on: Optional[date] = None):
    """The in-force CH EmployeeStatutoryProfile — the same source the engine's
    resolve_ch_calc_inputs reads (cantons, QST tariff, policy schemes)."""
    from app.modules.payroll.service import resolve_employee_statutory_profile

    on = on or date.today()
    return resolve_employee_statutory_profile(db, employee_id, organization_id, as_of=on)


def _ch_elm_receiver(db: Session, organization_id: int, entity_profile, worker_profile, domain: str) -> str:
    """The receiver (authority office) an employee's domain contributions go to.
    QST groups by the worker's canton, AHV/FAK by the employer's assigned
    scheme, UVG/KTG by the worker policy scheme; BFS is the single federal
    statistics receiver."""
    from app.modules.payroll.models import ChFamilyAllowanceEntitlement

    if domain == "QST":
        canton = (getattr(worker_profile or object(), "ch_qst_canton", None)
                  or getattr(worker_profile or object(), "ch_residence_canton", None))
        if not canton:
            raise BadRequestException(
                f"Employee {getattr(worker_profile, 'employee_id', '?')}: no QST or residence canton on the "
                "worker profile — a source-tax declaration cannot be addressed to an unknown canton.")
        return f"CANTON:{canton.upper()}"
    if domain == "AHV":
        scheme_id = entity_profile.compensation_office_scheme_id if entity_profile else None
        return _ch_elm_scheme_code(db, scheme_id) or f"ORG:{organization_id}:AHV"
    if domain == "FAK":
        employee_id = getattr(worker_profile, "employee_id", None)
        entitlement = None
        if employee_id is not None:
            entitlement = (db.query(ChFamilyAllowanceEntitlement)
                           .filter(ChFamilyAllowanceEntitlement.employee_id == employee_id,
                                   ChFamilyAllowanceEntitlement.status == "APPROVED",
                                   ChFamilyAllowanceEntitlement.fak_scheme_id.isnot(None))
                           .order_by(ChFamilyAllowanceEntitlement.id.desc()).first())
        if entitlement is not None:
            return _ch_elm_scheme_code(db, entitlement.fak_scheme_id) or f"FAK:{entitlement.id}"
        scheme_id = entity_profile.fak_scheme_id if entity_profile else None
        return _ch_elm_scheme_code(db, scheme_id) or f"ORG:{organization_id}:FAK"
    if domain in ("UVG", "KTG"):
        attribute = "ch_uvg_policy_scheme_id" if domain == "UVG" else "ch_ktg_policy_scheme_id"
        scheme_id = getattr(worker_profile or object(), attribute, None)
        return _ch_elm_scheme_code(db, scheme_id) or f"EMP:{getattr(worker_profile, 'employee_id', organization_id)}:{domain}"
    return "CH-BFS"


def _ch_elm_groups(db: Session, organization_id: int, profile, effective: list, domain: str) -> dict:
    """Per-receiver aggregation of the effective period rows for one domain."""
    from app.modules.payroll.models import PayrollEmployee

    employee_ids = sorted({e["employeeId"] for e in effective})
    employees = {e.id: e for e in db.query(PayrollEmployee).filter(PayrollEmployee.id.in_(employee_ids)).all()}
    groups: dict = {}
    for e in effective:
        emp = employees.get(e["employeeId"])
        if emp is None:
            continue
        worker_profile = _ch_worker_profile(db, e["employeeId"], organization_id, e["run"].pay_date)
        receiver = _ch_elm_receiver(db, organization_id, profile, worker_profile, domain)
        group = groups.setdefault(receiver, {"employees": {}, "totals": {}, "headcount": 0, "canton": None})
        # QST is declared to the QST canton (the receiver's own key); other
        # domains carry the residence canton.
        first, second = (("ch_qst_canton", "ch_residence_canton") if domain == "QST"
                         else ("ch_residence_canton", "ch_qst_canton"))
        canton = (getattr(worker_profile or object(), first, None)
                  or getattr(worker_profile or object(), second, None) or None)
        # An annual build (month=None) sees one row per period: every period of
        # the employee is summed, the employee counted once.
        row_emp = group["employees"].get(e["employeeId"])
        if row_emp is None:
            row_emp = {"employeeId": e["item"].employee_id, "name": e["item"].employee_name or emp.name,
                       "canton": canton, "amounts": {}}
            group["employees"][e["employeeId"]] = row_emp
            group["headcount"] += 1
        totals = _ch_snapshot_totals(e["snapshot"])
        if domain == "BFS":
            # BFS wage statistics are WAGES (gross), never employee deductions.
            gross = Decimal(str(e["item"].gross_pay or 0))
            group["totals"]["wages"] = group["totals"].get("wages", ZERO_CHF) + gross
        else:
            for key in CH_ELM_DOMAIN_KEYS[domain]:
                value = totals.get(key, ZERO_CHF)
                if value:
                    row_emp["amounts"][key] = row_emp["amounts"].get(key, ZERO_CHF) + value
                    group["totals"][key] = group["totals"].get(key, ZERO_CHF) + value
        if group["canton"] is None:
            group["canton"] = canton
    return groups


def _ch_elm_payload_xml(organization_id: int, domain: str, receiver: str, period_key: str,
                        group: dict) -> str:
    lines = [f'<?xml version="1.0" encoding="utf-8"?>',
             f'<ELMSubmission schemaVersion="{CH_ELM_SCHEMA_VERSION}" domain="{domain}" '
             f'period="{period_key}" employerId="{organization_id}" receptor="{_xml_escape(receiver)}">']
    for employee_id in sorted(group["employees"]):
        emp = group["employees"][employee_id]
        attrs = [f'employeeId="{emp["employeeId"]}" name="{_xml_escape(emp["name"])}"']
        if emp.get("canton"):
            attrs.append(f'canton="{_xml_escape(emp["canton"])}"')
        for key, value in sorted(emp["amounts"].items()):
            attrs.append(f'{key}="{_exact(value)}"')
        lines.append("  <EmployeeELM " + " ".join(attrs) + "/>")
    totals = ["  <Totals"]
    for key, value in sorted(group["totals"].items()):
        totals.append(f'{key}="{_exact(value)}"')
    totals.append(f'headcount="{group["headcount"]}"/>')
    lines.append(" ".join(totals))
    lines.append("</ELMSubmission>")
    return "\n".join(lines)


def _ch_elm_statutory_filing(db: Session, organization_id: int, domain: str, period_key: str,
                             authority_ack_status: str, requeue_rejected: bool = False):
    from app.modules.payroll.models import StatutoryFiling

    filing_type, label = f"ELM:{domain}", f"CH ELM {domain} — {period_key}"
    row = (db.query(StatutoryFiling)
           .filter(StatutoryFiling.organization_id == organization_id, StatutoryFiling.jurisdiction == "CH",
                   StatutoryFiling.filing_type == filing_type, StatutoryFiling.period_label == label)
           .order_by(StatutoryFiling.id.desc()).first())
    if row is not None:
        if requeue_rejected and row.submission_status == "REJECTED":
            row.status, row.submission_status = "IN_PROGRESS", "PENDING"
            row.blocked_reason = None
        return row
    row = StatutoryFiling(organization_id=organization_id, jurisdiction="CH", filing_type=filing_type,
                          period_label=label, status="IN_PROGRESS", submission_status=authority_ack_status,
                          schema_version=CH_ELM_SCHEMA_VERSION, validation_status="SCHEMA_UNAVAILABLE")
    db.add(row)
    db.flush()
    return row


def _ch_elm_view(sub) -> dict:
    return {
        "submissionId": sub.id, "organizationId": sub.organization_id,
        "statutoryFilingId": sub.statutory_filing_id, "domain": sub.domain,
        "receiverId": sub.receiver_id, "canton": sub.canton, "schemaVersion": sub.schema_version,
        "periodKey": sub.period_key, "payloadSha256": sub.payload_sha256,
        "payloadRef": sub.payload_ref, "payload": sub.payload_xml,
        "transportStatus": sub.transport_status,
        "receiverValidationStatus": sub.receiver_validation_status,
        "authorityAckStatus": sub.authority_ack_status,
        "settlementStatus": sub.settlement_status, "receiptReference": sub.receipt_reference,
        "rejectionDetail": sub.rejection_detail, "correctionOfId": sub.correction_of_id,
        "idempotencyKey": sub.idempotency_key, "correlationId": sub.correlation_id,
        "createdAt": _iso(sub.created_at.date()) if sub.created_at else None,
    }


def build_ch_elm_submissions(db: Session, organization_id: int, year: int, month: Optional[int] = None,
                             domain_filter: Optional[str] = None, actor_id: Optional[int] = None,
                             correlation_id: Optional[str] = None) -> dict:
    """Build the ELM envelopes for a period from COMMITTED payslips only. One
    submission per (domain, receiver, period_key); building again is idempotent
    (the live original is returned, never a duplicate) unless the authority
    rejected it, in which case a correction_of_id-linked envelope is created.
    No network is ever opened: transport stays NOT_SENT until transmit_ch_elm_
    submission is called, and that refuses while CH_ELM_TRANSMIT_ENABLED=False."""
    from calendar import monthrange

    from app.modules.payroll.models import ChElmSubmission

    if not (2000 <= year <= 2100):
        raise BadRequestException("ELM submissions are built for a single calendar year.")
    if month is None:
        period_key, on_from, on_to = str(year), date(year, 1, 1), date(year, 12, 31)
    else:
        if not 1 <= month <= 12:
            raise BadRequestException("month must be between 1 and 12.")
        last_day = monthrange(year, month)[1]
        period_key = f"{year}-{month:02d}"
        on_from, on_to = date(year, month, 1), date(year, month, last_day)
    if domain_filter is not None and domain_filter.upper() not in CH_ELM_DOMAINS:
        raise BadRequestException(f"unknown ELM domain {domain_filter!r} "
                                  f"(expected one of {', '.join(CH_ELM_DOMAINS)})")

    rows = [(item, run) for item, run in _ch_committed_rows(db, organization_id, year=year)
            if on_from <= (run.pay_date or on_from) <= on_to]
    effective = _ch_effective_periods(rows)
    if not effective:
        raise BadRequestException("No committed Switzerland payslips in this period — nothing to file yet. "
                                  "Draft/Review runs are deliberately excluded.")
    profile = _ch_entity_profile_row(db, organization_id)
    emissions = []
    for domain in CH_ELM_DOMAINS:
        if domain_filter is not None and domain != domain_filter.upper():
            continue
        groups = _ch_elm_groups(db, organization_id, profile, effective, domain)
        if not groups:
            continue
        if domain != "BFS":
            # a domain with no obligation totals at all (e.g. an uninsured KTG
            # employee) gets no envelope — never a misleading all-zero filing
            groups = {receiver: g for receiver, g in groups.items()
                      if any(v for v in g["totals"].values())}
            if not groups:
                continue
        for receiver, group in sorted(groups.items()):
            payload_xml = _ch_elm_payload_xml(organization_id, domain, receiver, period_key, group)
            digest = hashlib.sha256(payload_xml.encode("utf-8")).hexdigest()
            idem_salt = f"ch-elm:{organization_id}:{domain}:{receiver}:{period_key}"
            existing = (db.query(ChElmSubmission)
                        .filter(ChElmSubmission.organization_id == organization_id,
                                ChElmSubmission.domain == domain, ChElmSubmission.period_key == period_key,
                                ChElmSubmission.receiver_id == receiver,
                                ChElmSubmission.correction_of_id.is_(None))
                        .order_by(ChElmSubmission.id.desc()).first())
            if existing is not None and existing.authority_ack_status != "REJECTED":
                from pathlib import Path

                registered = ch_elm_registered_schema(db, domain)
                schema_now_available = (registered is not None and bool(registered.file_path)
                                        and Path(registered.file_path).is_file())
                changed = (existing.payload_xml != payload_xml or existing.payload_sha256 != digest
                           or not existing.payload_xml
                           or (schema_now_available and existing.receiver_validation_status == "SCHEMA_UNAVAILABLE"))
                if changed:
                    existing.payload_xml = payload_xml
                    existing.payload_sha256 = digest
                    existing.payload_ref = f"ch-elm:{domain}:{period_key}"
                    existing.schema_version = CH_ELM_SCHEMA_VERSION
                    validation_status, _errors = _ch_validate_elm_payload(db, domain, payload_xml)
                    existing.receiver_validation_status = validation_status
                    _ch14_audit(db, actor_id, "rebuild", "ch_elm_submission", existing.id,
                                new={"payloadSha256": digest, "receiverValidationStatus": validation_status},
                                reason=f"ELM {domain} {period_key} rebuilt", correlation_id=correlation_id)
                emissions.append(existing)
                continue

            validation_status, validation_errors = _ch_validate_elm_payload(db, domain, payload_xml)
            filing = _ch_elm_statutory_filing(db, organization_id, domain, period_key,
                                              authority_ack_status="PENDING", requeue_rejected=True)
            idem = hashlib.sha256((idem_salt + (f":{existing.id}" if existing is not None else "")).encode()).hexdigest()
            sub = ChElmSubmission(
                organization_id=organization_id, statutory_filing_id=filing.id, domain=domain,
                receiver_id=receiver, canton=group["canton"], schema_version=CH_ELM_SCHEMA_VERSION,
                period_key=period_key, payload_xml=payload_xml, payload_sha256=digest,
                payload_ref=f"ch-elm:{domain}:{period_key}", transport_status="NOT_SENT",
                receiver_validation_status=validation_status, authority_ack_status="PENDING",
                settlement_status="NOT_SETTLED", correction_of_id=existing.id if existing is not None else None,
                idempotency_key=idem, actor_id=actor_id, correlation_id=correlation_id)
            db.add(sub)
            db.flush()
            _ch14_audit(db, actor_id, "create", "ch_elm_submission", sub.id,
                        old={"correctionOfId": existing.id} if existing is not None else None,
                        new={"domain": domain, "receiverId": receiver, "periodKey": period_key,
                             "payloadSha256": digest, "headcount": group["headcount"],
                             "receiverValidationStatus": validation_status,
                             "authorityAckStatus": "PENDING", "settlementStatus": "NOT_SETTLED",
                             "schemaVersion": CH_ELM_SCHEMA_VERSION,
                             "validationErrors": validation_errors or None},
                        reason=f"ELM {domain} {period_key} envelope for {receiver}",
                        correlation_id=correlation_id)
            emissions.append(sub)
    return {"organizationId": organization_id, "periodKey": period_key, "year": year, "month": month,
            "submissions": [_ch_elm_view(s) for s in emissions], "transmitEnabled": CH_ELM_TRANSMIT_ENABLED}


def ch_domain_breakdown(db: Session, organization_id: int, year: int, month: Optional[int], domain: str) -> dict:
    """Report view of one ELM domain for a month (or, month=None, the year): the same committed payslips, latest-wins
    correction rule and receiver grouping as build_ch_elm_submissions, plus each receiver's ELM submission status.
    Unlike the envelope builder it never refuses: only employees with an amount in the domain are grouped (a worker
    not subject to QST never needs a QST canton), and an employee whose receiver is not mapped is reported as such.
    Returns {"receivers": [...], "corrections": [...], "periodKey": ...}."""
    from calendar import monthrange

    from app.modules.payroll.models import ChElmSubmission

    if month is None:
        period_key, on_from, on_to = str(year), date(year, 1, 1), date(year, 12, 31)
    else:
        period_key, on_from, on_to = f"{year}-{month:02d}", date(year, month, 1), date(year, month, monthrange(year, month)[1])
    rows = [(item, run) for item, run in _ch_committed_rows(db, organization_id, year=year)
            if on_from <= (run.pay_date or on_from) <= on_to]
    keys = CH_ELM_DOMAIN_KEYS[domain]
    effective = [e for e in _ch_effective_periods(rows)
                 if any(_ch_snapshot_totals(e["snapshot"]).get(k) for k in keys)]
    profile = _ch_entity_profile_row(db, organization_id)
    groups = _ch_elm_groups(db, organization_id, profile, effective, domain) if effective else {}
    corrections = []
    for e in effective:
        if e["isCorrection"]:
            attrs = ((e["snapshot"] or {}).get("frozenContext") or {}).get("attrs") or {}
            corrections.append({"employeeId": e["employeeId"], "name": e["item"].employee_name,
                                "originalPeriodStart": e["periodStart"], "correctionSequence": e["sequence"],
                                "qstTariffCode": attrs.get("ch_qst_tariff_code"),
                                "qstTariffFileId": attrs.get("ch_qst_tariff_file_id")})
    tariffs: dict = {}
    if domain == "QST":
        for e in effective:
            attrs = ((e["snapshot"] or {}).get("frozenContext") or {}).get("attrs") or {}
            tariffs[e["employeeId"]] = {"tariffCode": attrs.get("ch_qst_tariff_code"),
                                        "tariffFileId": attrs.get("ch_qst_tariff_file_id")}
    receivers = []
    for receiver, group in sorted(groups.items()):
        sub = (db.query(ChElmSubmission)
               .filter(ChElmSubmission.organization_id == organization_id, ChElmSubmission.domain == domain,
                       ChElmSubmission.period_key == period_key, ChElmSubmission.receiver_id == receiver)
               .order_by(ChElmSubmission.id.desc()).first())
        employees = []
        for employee_id in sorted(group["employees"]):
            emp = group["employees"][employee_id]
            employees.append({"employeeId": emp["employeeId"], "name": emp["name"], "canton": emp.get("canton"),
                              **({"qst": tariffs.get(employee_id)} if domain == "QST" else {}),
                              "amounts": {k: _exact(v) for k, v in sorted(emp["amounts"].items())}})
        receivers.append({
            "receiver": receiver, "canton": group["canton"], "headcount": group["headcount"],
            # a receiver key the builder falls back to (no scheme mapped) is flagged, never presented as an office
            "mapped": not receiver.startswith(("EMP:", "ORG:", "FAK:")),
            "totals": {k: _exact(v) for k, v in sorted(group["totals"].items())},
            "employees": employees,
            "elm": None if sub is None else {
                "submissionId": sub.id, "transportStatus": sub.transport_status,
                "receiverValidationStatus": sub.receiver_validation_status,
                "authorityAckStatus": sub.authority_ack_status, "settlementStatus": sub.settlement_status,
                "receiptReference": sub.receipt_reference, "correctionOfId": sub.correction_of_id},
        })
    return {"periodKey": period_key, "receivers": receivers, "corrections": corrections}


def list_ch_elm_submissions(db: Session, organization_id: int, domain: Optional[str] = None,
                            period_key: Optional[str] = None, receiver_id: Optional[str] = None) -> list:
    from app.modules.payroll.models import ChElmSubmission

    q = db.query(ChElmSubmission).filter(ChElmSubmission.organization_id == organization_id)
    if domain:
        q = q.filter(ChElmSubmission.domain == domain.upper())
    if period_key:
        q = q.filter(ChElmSubmission.period_key == period_key)
    if receiver_id:
        q = q.filter(ChElmSubmission.receiver_id == receiver_id)
    return [_ch_elm_view(s) for s in q.order_by(ChElmSubmission.id.desc()).all()]


def transition_ch_elm_submission(db: Session, organization_id: int, submission_id: int, action: str,
                                 reason: Optional[str] = None, receipt_reference: Optional[str] = None,
                                 actor_id: Optional[int] = None,
                                 correlation_id: Optional[str] = None) -> dict:
    """Manual receipt/rejection of an ELM submission. RECEIVE marks the envelope
    received + settlement DUE (refusing a duplicate settlement for the domain/
    period); REJECT records rejection_detail WITHOUT touching payroll — a
    rejection never adjusts a payslip/YTD figure, the committed correction path
    (create_ch_correction / correction envelopes) is the only way back."""
    from app.modules.payroll.models import ChElmSubmission

    sub = (db.query(ChElmSubmission)
           .filter(ChElmSubmission.id == submission_id, ChElmSubmission.organization_id == organization_id)
           .with_for_update().first())
    if sub is None:
        raise NotFoundException("ChElmSubmission", submission_id)
    action = (action or "").upper()
    if action not in ("RECEIVE", "REJECT"):
        raise BadRequestException("action must be RECEIVE or REJECT.")
    previous = sub.authority_ack_status
    if (action == "RECEIVE" and previous == "RECEIVED") or (action == "REJECT" and previous == "REJECTED"):
        already = "RECEIVED" if action == "RECEIVE" else "REJECTED"
        raise BadRequestException(f"This submission is already {already}.")
    if action == "RECEIVE":
        if previous == "REJECTED":
            raise BadRequestException("A rejected submission cannot be received — build a corrected envelope.")
        duplicate = (db.query(ChElmSubmission)
                     .filter(ChElmSubmission.organization_id == organization_id,
                             ChElmSubmission.domain == sub.domain, ChElmSubmission.period_key == sub.period_key,
                             ChElmSubmission.receiver_id == sub.receiver_id,
                             ChElmSubmission.id != sub.id, ChElmSubmission.authority_ack_status == "RECEIVED")
                     .first())
        if duplicate is not None:
            raise BadRequestException(f"No duplicate settlement: domain {sub.domain} period {sub.period_key} "
                                      f"receiver {sub.receiver_id} is already RECEIVED (submission {duplicate.id}).")
        sub.authority_ack_status, sub.settlement_status = "RECEIVED", "DUE"
        sub.receipt_reference = (receipt_reference or "").strip() or None
        _ch_elm_update_filing(db, sub, incoming="RECEIVED", receipt=sub.receipt_reference)
        _ch14_audit(db, actor_id, "receive", "ch_elm_submission", sub.id,
                    old={"authorityAckStatus": previous}, new={"authorityAckStatus": "RECEIVED",
                                                               "settlementStatus": "DUE",
                                                               "receiptReference": sub.receipt_reference},
                    reason=reason, correlation_id=correlation_id)
    else:
        sub.authority_ack_status, sub.settlement_status = "REJECTED", "NOT_SETTLED"
        sub.rejection_detail = {"reason": (reason or "").strip() or None,
                                "receiptReference": receipt_reference or None,
                                "actorId": actor_id, "at": datetime.utcnow().replace(microsecond=0).isoformat()}
        sub.receipt_reference = None
        _ch_elm_update_filing(db, sub, incoming="REJECTED", reason=reason)
        _ch14_audit(db, actor_id, "reject", "ch_elm_submission", sub.id,
                    old={"authorityAckStatus": previous},
                    new={"authorityAckStatus": "REJECTED", "settlementStatus": "NOT_SETTLED",
                         "rejectionDetail": sub.rejection_detail},
                    reason=reason, correlation_id=correlation_id)
    return _ch_elm_view(sub)


def _ch_elm_update_filing(db: Session, sub, incoming: str, receipt: Optional[str] = None,
                          reason: Optional[str] = None) -> None:
    from app.modules.payroll.models import StatutoryFiling

    if sub.statutory_filing_id is None:
        return
    filing = db.get(StatutoryFiling, sub.statutory_filing_id)
    if filing is None:
        return
    if incoming == "RECEIVED":
        filing.status, filing.submission_status = "FILED", "RECEIVED"
        filing.receipt_id = receipt
        filing.validation_status = (filing.validation_status or sub.receiver_validation_status
                                    or "SCHEMA_UNAVAILABLE")
    else:
        filing.status, filing.submission_status = "BLOCKED", "REJECTED"
        filing.blocked_reason = (reason or sub.rejection_detail.get("reason") or "Submission rejected").strip()[:300]
    db.add(filing)


def transmit_ch_elm_submission(db: Session, organization_id: int, submission_id: int,
                               actor_id: Optional[int] = None, correlation_id: Optional[str] = None) -> dict:
    """Transmission is deliberately a NO-OP stub: there is no certified authority
    channel in this codebase, and the platform must never claim one. Gated
    behind CH_ELM_TRANSMIT_ENABLED (False) so the production default is safe."""
    from app.modules.payroll.models import ChElmSubmission

    sub = (db.query(ChElmSubmission)
           .filter(ChElmSubmission.id == submission_id, ChElmSubmission.organization_id == organization_id)
           .first())
    if sub is None:
        raise NotFoundException("ChElmSubmission", submission_id)
    if not CH_ELM_TRANSMIT_ENABLED:
        raise BadRequestException("ELM transmission is disabled (CH_ELM_TRANSMIT_ENABLED is False). The "
                                  "platform opens no network connection to any Switzerland authority; file through "
                                  "the authority's own channel and record RECEIVE/REJECT manually.")
    raise BadRequestException("No ELM transmitter implementation is wired yet — leave CH_ELM_TRANSMIT_ENABLED "
                              "False.")
