import io
from datetime import datetime, timezone
from typing import List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.modules.payroll.bank_export.base import (
    IBankExporter, BankExportRow, amount_places, export_columns)

_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
_TEXT = "@"          # Excel "Text": account numbers, IBANs, codes keep every digit and leading zero


def _amount_format(currency: str) -> str:
    return "#,##0" if amount_places(currency) == 0 else "#,##0.00"


class ExcelExporter(IBankExporter):
    """Sheet "Bank Transfer" carries the same columns as the CSV. Codes and
    numbers (account, IBAN, sort code, IDs, references) are written as text
    with the Text format, so Excel never shows them in scientific notation
    or drops leading zeros; the amount is a real number. Sheet "Summary"
    holds the batch totals."""

    content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    file_extension = "xlsx"

    def generate(self, rows: List[BankExportRow]) -> bytes:
        cols = export_columns(rows)
        currency = rows[0].currency if rows else ""
        wb = Workbook()
        ws = wb.active
        ws.title = "Bank Transfer"
        ws.append([c.header for c in cols])
        for cell in ws[1]:
            cell.font, cell.fill = _HEADER_FONT, _HEADER_FILL
            cell.alignment = Alignment(vertical="center")

        widths = [len(c.header) for c in cols]
        for r_index, r in enumerate(rows, start=2):
            for c_index, col in enumerate(cols, start=1):
                cell = ws.cell(row=r_index, column=c_index)
                if col.kind == "amount":
                    cell.value = round(float(r.amount or 0), amount_places(r.currency))
                    cell.number_format = _amount_format(r.currency)
                    shown = f"{cell.value:,.{amount_places(r.currency)}f}"
                else:
                    cell.value = str(col.value(r))
                    cell.number_format = _TEXT
                    shown = cell.value
                widths[c_index - 1] = max(widths[c_index - 1], len(shown))
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = min(max(w + 2, 10), 48)
        ws.freeze_panes = "A2"
        if rows:
            ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(rows) + 1}"

        total = round(sum(float(r.amount or 0) for r in rows), amount_places(currency))
        summary = wb.create_sheet("Summary")
        for label, value in (
            ("Company", rows[0].company_name if rows else ""),
            ("Payment date", rows[0].payment_date if rows else ""),
            ("Currency", currency),
            ("Employees", len(rows)),
            ("Total amount", total),
            ("Generated", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")),
        ):
            summary.append([label, value])
        for cell in summary["A"]:
            cell.font = Font(bold=True)
        summary["B5"].number_format = _amount_format(currency)
        summary.column_dimensions["A"].width = 16
        summary.column_dimensions["B"].width = 40

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
