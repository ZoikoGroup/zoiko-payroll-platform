"""
modules/payroll/bank_export/base.py
------------------------------------
IBankExporter interface + the row shape every exporter consumes.

This module is intentionally decoupled from PayrollRun/PayslipItem — the
router/service layer assembles BankExportRow objects from already-computed
payroll data and hands them to an exporter. Adding a new format (or, later,
a real BankAPIExporter that calls out to a bank's API instead of returning
bytes) only means adding one class here and registering it in factory.py —
no changes to payroll calculation or run-approval logic.

export_columns() is the one column list every format writes, so CSV, XLSX,
TXT and PDF always carry the same data.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from app.modules.payroll.money_format import WHOLE_UNIT_CURRENCIES


@dataclass
class BankExportRow:
    employee_name: str
    employee_id: str
    bank_name: str
    account_number: str
    ifsc: str
    branch: Optional[str]
    amount: float
    reference_number: str
    narration: str
    payment_date: str
    currency: str
    company_name: str
    # Multi-jurisdiction routing (ZP-MJR-2026-001): `ifsc` above stays
    # populated for India (backward compatibility), while `routing_label`/
    # `routing_value` carry the jurisdiction-correct BTF column for every
    # country. Exporters fall back to the ifsc slot when the routing fields
    # are unset, so a row built without them (India, or any other legacy
    # caller) still renders exactly as before.
    routing_label: str = "IFSC"
    routing_value: Optional[str] = None
    # One (header, value) per routing code of the row's country
    # (bank_routing.btf_routing_columns): Germany IBAN + BIC, Canada Transit
    # No. + Institution No., none for a country with no routing code. None =
    # a row built without it: the single routing_label/routing_value column.
    routing_columns: Optional[List[Tuple[str, str]]] = None


def _routing_pairs(r: BankExportRow) -> List[Tuple[str, str]]:
    if r.routing_columns is not None:
        return list(r.routing_columns)
    value = r.routing_value if r.routing_value is not None else (r.ifsc or "")
    return [(r.routing_label, value)]


def amount_places(currency: Optional[str]) -> int:
    """Decimal places of a bank-file amount: none for whole-unit currencies (yen)."""
    return 0 if (currency or "").upper() in WHOLE_UNIT_CURRENCIES else 2


def amount_text(r: BankExportRow) -> str:
    """The amount as a bank upload expects it: plain digits, '.' decimal, no grouping."""
    return f"{float(r.amount or 0):.{amount_places(r.currency)}f}"


@dataclass
class ExportColumn:
    header: str
    value: Callable[[BankExportRow], object]
    kind: str               # "text" | "id" (codes and numbers, always kept as text) | "amount"
    per_row: bool = True    # False: the same on every row (the PDF shows it once, in its header)


def _routing_getter(index: int) -> Callable[[BankExportRow], str]:
    def get(r: BankExportRow) -> str:
        pairs = _routing_pairs(r)
        return (pairs[index][1] if index < len(pairs) else "") or ""
    return get


def export_columns(rows: List[BankExportRow]) -> List[ExportColumn]:
    """The one column list every bank file format writes. A file holds one
    country only, so the first row's routing columns are every row's."""
    headers = [h for h, _ in _routing_pairs(rows[0])] if rows else ["IFSC"]
    routing = [ExportColumn(h, _routing_getter(i), "id") for i, h in enumerate(headers)]
    return [
        ExportColumn("Employee Name", lambda r: r.employee_name or "", "text"),
        ExportColumn("Employee ID", lambda r: r.employee_id or "", "id"),
        ExportColumn("Bank Name", lambda r: r.bank_name or "", "text"),
        ExportColumn("Account Number", lambda r: r.account_number or "", "id"),
        *routing,
        ExportColumn("Branch", lambda r: r.branch or "", "text"),
        ExportColumn("Amount", lambda r: r.amount, "amount"),
        ExportColumn("Reference Number", lambda r: r.reference_number or "", "id"),
        ExportColumn("Narration", lambda r: r.narration or "", "text"),
        ExportColumn("Payment Date", lambda r: r.payment_date or "", "id", per_row=False),
        ExportColumn("Currency", lambda r: r.currency or "", "id", per_row=False),
        ExportColumn("Company Name", lambda r: r.company_name or "", "text", per_row=False),
    ]


def text_rows(rows: List[BankExportRow]) -> Tuple[List[str], List[List[str]]]:
    """Headers and every cell as text (CSV / TXT)."""
    cols = export_columns(rows)
    body = [[amount_text(r) if c.kind == "amount" else str(c.value(r)) for c in cols] for r in rows]
    return [c.header for c in cols], body


class IBankExporter(ABC):
    """Every exporter generates file bytes for a full bank transfer batch
    plus declares the content-type/extension the router needs for the
    download response."""

    content_type: str
    file_extension: str

    @abstractmethod
    def generate(self, rows: List[BankExportRow]) -> bytes:
        """Render the batch as bytes. No watermark in any format, free trial
        or not (the evaluation watermark was removed 2026-12-02)."""
        ...
