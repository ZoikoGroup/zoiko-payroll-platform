"""
Bank transfer file as a printable PDF.

Landscape A4 table built with reportlab platypus: every cell is a Paragraph,
so a long name, IBAN or narration wraps inside its own column instead of
running into the next one. The header row repeats on every page and each
page is numbered "Page X of Y". The columns are export_columns' (the same
as CSV / XLSX / TXT); the three that are identical on every row (payment
date, currency, company) are printed once in the header block.
"""
import io
from datetime import datetime, timezone
from typing import List
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.modules.payroll.bank_export.base import (
    IBankExporter, BankExportRow, amount_places, amount_text, export_columns)

_MARGIN = 12 * mm
_NAVY = colors.HexColor("#1F3A5F")
_ZEBRA = colors.HexColor("#F3F6FA")
_GRID = colors.HexColor("#C9D3DF")
# Relative column widths by header; any other (routing) column gets _CODE_WEIGHT.
_WEIGHTS = {
    "Employee Name": 3.0, "Employee ID": 1.5, "Bank Name": 2.4, "Account Number": 2.6,
    "Branch": 1.3, "Amount": 1.7, "Reference Number": 2.2, "Narration": 2.4,
    "IBAN": 3.2,
}
_CODE_WEIGHT = 1.9


def _numbered_canvas(font: str):
    """A canvas that writes "Page X of Y" once the page count is known."""
    class NumberedCanvas(pdf_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved = []

        def showPage(self):
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved)
            for state in self._saved:
                self.__dict__.update(state)
                width, _ = self._pagesize
                self.setFont(font, 7)
                self.setFillColor(colors.grey)
                self.drawRightString(width - _MARGIN, 7 * mm, f"Page {self._pageNumber} of {total}")
                super().showPage()
            super().save()
    return NumberedCanvas


class PDFExporter(IBankExporter):
    content_type = "application/pdf"
    file_extension = "pdf"

    def generate(self, rows: List[BankExportRow]) -> bytes:
        from app.core.exceptions import BadRequestException
        from app.modules.payroll.pdf_fonts import needs_unicode, unicode_font

        cols = export_columns(rows)
        table_cols = [c for c in cols if c.per_row]

        # PL-023: Polish (and any non-cp1252) names need a Unicode TrueType
        # font; without one the PDF is refused rather than printed wrongly.
        fonts = unicode_font()
        if fonts is None:
            texts = [rows[0].company_name if rows else ""]
            for r in rows:
                texts += [str(c.value(r)) for c in table_cols if c.kind != "amount"]
            if needs_unicode(texts):
                raise BadRequestException("BANK_PDF_UNICODE_FONT_MISSING: the bank file contains characters the "
                                          "built-in PDF font cannot print and no Unicode font is installed; use "
                                          "the CSV / XML export or install a Unicode font (e.g. DejaVu Sans).")
            fonts = ("Helvetica", "Helvetica-Bold")
        regular, bold = fonts

        # wordWrap="CJK" lets an unbroken code (IBAN, account number) wrap
        # inside its cell instead of overflowing into the next column.
        cell = ParagraphStyle("cell", fontName=regular, fontSize=7, leading=8.6, wordWrap="CJK")
        cell_right = ParagraphStyle("cellR", parent=cell, alignment=TA_RIGHT)
        head = ParagraphStyle("head", parent=cell, fontName=bold, textColor=colors.white)
        head_right = ParagraphStyle("headR", parent=head, alignment=TA_RIGHT)
        title = ParagraphStyle("title", fontName=bold, fontSize=14, leading=17, textColor=_NAVY)
        meta = ParagraphStyle("meta", fontName=regular, fontSize=8, leading=11)
        total_style = ParagraphStyle("total", fontName=bold, fontSize=8.5, leading=11)

        currency = rows[0].currency if rows else ""
        total = sum(float(r.amount or 0) for r in rows)
        places = amount_places(currency)
        first = rows[0] if rows else None

        def meta_line(label: str, value: str) -> str:
            return f"<b>{escape(label)}:</b> {escape(value or '-')}"

        story = [
            Paragraph("Bank Transfer File", title),
            Spacer(1, 2 * mm),
            Paragraph("&nbsp;&nbsp;&nbsp;&nbsp;".join([
                meta_line("Company", first.company_name if first else ""),
                meta_line("Payment date", first.payment_date if first else ""),
                meta_line("Currency", currency),
                meta_line("Employees", str(len(rows))),
            ]), meta),
            Paragraph(meta_line("Generated", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")), meta),
            Spacer(1, 4 * mm),
        ]

        header = [Paragraph(escape(c.header), head_right if c.kind == "amount" else head) for c in table_cols]
        data = [header]
        for r in rows:
            data.append([
                Paragraph(amount_text(r), cell_right) if c.kind == "amount" else Paragraph(escape(str(c.value(r))), cell)
                for c in table_cols
            ])

        usable = landscape(A4)[0] - 2 * _MARGIN
        weights = [_WEIGHTS.get(c.header, _CODE_WEIGHT) for c in table_cols]
        widths = [usable * w / sum(weights) for w in weights]
        table = Table(data, colWidths=widths, repeatRows=1)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), _NAVY),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("GRID", (0, 0), (-1, -1), 0.4, _GRID),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]
        for i in range(2, len(data), 2):
            style.append(("BACKGROUND", (0, i), (-1, i), _ZEBRA))
        table.setStyle(TableStyle(style))
        story += [
            table,
            Spacer(1, 4 * mm),
            Paragraph(f"Total employees: {len(rows)}&nbsp;&nbsp;&nbsp;&nbsp;Total amount: "
                      f"{escape(currency)} {total:,.{places}f}", total_style),
        ]

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=_MARGIN, rightMargin=_MARGIN,
                                topMargin=_MARGIN, bottomMargin=14 * mm, title="Bank Transfer File")
        doc.build(story, canvasmaker=_numbered_canvas(regular))
        return buf.getvalue()
