import csv
import io
from typing import List

from app.modules.payroll.bank_export.base import IBankExporter, BankExportRow, text_rows


class CSVExporter(IBankExporter):
    """The bank-upload CSV: plain values (no Excel tricks a bank portal would
    reject), UTF-8 with a byte-order mark so Excel reads accented names
    correctly. Columns come from export_columns, shared with every format."""

    content_type = "text/csv"
    file_extension = "csv"

    def generate(self, rows: List[BankExportRow]) -> bytes:
        headers, body = text_rows(rows)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        writer.writerows(body)
        return buf.getvalue().encode("utf-8-sig")
