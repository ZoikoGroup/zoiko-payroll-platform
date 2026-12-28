from typing import List

from app.modules.payroll.bank_export.base import IBankExporter, BankExportRow, text_rows


class TXTExporter(IBankExporter):
    """Pipe-delimited plain text — the common denominator format most banks'
    bulk-upload portals accept when a bank-specific fixed-width spec isn't
    already known. Same columns as every other format, headers upper-case
    with underscores."""

    content_type = "text/plain"
    file_extension = "txt"

    def generate(self, rows: List[BankExportRow]) -> bytes:
        headers, body = text_rows(rows)
        lines = ["|".join(h.upper().replace(" ", "_") for h in headers)]
        lines += ["|".join(cell.replace("|", "/") for cell in row) for row in body]
        return ("\n".join(lines) + "\n").encode("utf-8")
