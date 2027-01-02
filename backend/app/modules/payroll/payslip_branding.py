"""The organisation's own identity on every payslip (2027-01-01): one rule for every jurisdiction's payslip layout.

- The masthead shows the ORGANISATION's uploaded logo (PNG / JPEG / WEBP ..., re-encoded and scaled into its box, never
  stretched). No logo, an SVG, or a missing / damaged upload -> a navy badge with the company's initials and the company
  name on one line. The logo never blocks a payslip.
- The logo is always read from the payslip's own organisation (Organization.logo_path), so one customer's logo can never
  appear on another customer's payslip.
- Zoiko Payroll appears only as the producing software: "Issued by <organisation> ... Powered by [Zoiko Payroll logo]" in
  the footer. The Zoiko Industries logo is never drawn on a customer's payslip.

Used by every payslip layout: india / uk / us_payslip_pdf.py, the shared layout in service.py (and Belgium / France
page 1), the UAE payslip and the Mexico recibo.
"""
from __future__ import annotations

import io
import logging
import re
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# A JPEG (flattened on white): reportlab embeds JPEG bytes as they are, while a PNG is re-compressed with the host's zlib, which made the
# PDF bytes differ between Windows and the Linux CI / production image.
POWERED_BY_LOGO = Path(__file__).resolve().parents[2] / "email_assets" / "zoikopayroll-logo-footer.jpg"
POWERED_BY_RATIO = 606 / 216                     # width / height of the footer logo


def organisation_logo_ref(db, organization_id: Optional[int]) -> Optional[str]:
    """The payslip's own organisation's uploaded logo (storage reference), or None."""
    if not organization_id:
        return None
    from app.modules.organizations.models import Organization
    org = db.query(Organization.logo_path).filter(Organization.id == organization_id).first()
    return (org[0] or None) if org else None


def initials(company_name: Optional[str]) -> str:
    """The badge letters when no logo is uploaded: the first letter of the first two words ("Tester-India 2" -> "TI",
    "Zoiko Industries Ltd" -> "ZI"); words that start with a digit are used only when there is no other word."""
    words = [w for w in re.split(r"[\W_]+", company_name or "") if w]
    lettered = [w for w in words if w[0].isalpha()] or words
    return "".join(w[0] for w in lettered[:2]).upper() or "?"


def fit_line(text: str, font: str, max_width: float, size: float, smallest: float):
    """(text, size) so `text` fits on one line of `max_width` points: the size shrinks to `smallest`, then the text is cut
    with "…". Never wraps."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    text = str(text or "").strip()
    while size > smallest and stringWidth(text, font, size) > max_width:
        size -= 0.5
    if stringWidth(text, font, size) <= max_width:
        return text, size
    while text and stringWidth(text + "…", font, size) > max_width:
        text = text[:-1]
    return text.rstrip() + "…", size


def logo_image(logo_ref: Optional[str], max_width: float, max_height: float):
    """The organisation's uploaded logo as a platypus Image no larger than max_width x max_height, or None (no logo, SVG,
    missing or unreadable upload). Every step - reading, decoding, sizing - is inside the guard: a logo never blocks the
    payslip. The upload is re-encoded as PNG first, so any format Pillow reads (PNG, JPEG, WEBP, CMYK JPEG...) is drawn,
    and a huge upload is shrunk. (Before 2026-12-31 an ImageReader was handed to platypus Image, which only takes a file
    name or a file object, so EVERY payslip of an organisation with a logo failed.)"""
    if not logo_ref or str(logo_ref).lower().endswith(".svg"):
        return None
    try:
        from PIL import Image as PILImage
        from reportlab.platypus import Image

        from app.core import object_storage
        with PILImage.open(io.BytesIO(object_storage.read_bytes(logo_ref))) as src:
            img = src.convert("RGBA")
        img.thumbnail((1200, 1200))
        iw, ih = img.size
        if not iw or not ih:
            return None
        png = io.BytesIO()
        img.save(png, format="PNG")
        png.seek(0)
        scale = min(max_width / iw, max_height / ih)
        flowable = Image(png, width=iw * scale, height=ih * scale)
        flowable.hAlign = "LEFT"
        return flowable
    except Exception as exc:                       # a missing or unreadable upload never blocks the payslip
        logger.warning("Payslip: organisation logo not drawn (%s)", type(exc).__name__)
        return None


def badge_class():
    """The initials badge flowable class (built on first use so reportlab is imported only when a PDF is drawn)."""
    from reportlab.lib import colors
    from reportlab.platypus import Flowable

    class Badge(Flowable):
        """A navy rounded square with the company's initials in white: the logo spot when no logo is uploaded."""

        def __init__(self, text, size, font, fill):
            super().__init__()
            self.text, self.size, self.font, self.fill = text, size, font, fill
            self.width = self.height = size

        def draw(self):
            c, s = self.canv, self.size
            c.setFillColor(self.fill)
            c.roundRect(0, 0, s, s, s * 0.18, stroke=0, fill=1)
            c.setFillColor(getattr(self, "text_fill", None) or colors.white)      # a white badge on a dark banner: navy letters
            font_size = s * (0.42 if len(self.text) > 1 else 0.5)
            c.setFont(self.font, font_size)
            c.drawCentredString(s / 2, s / 2 - font_size * 0.35, self.text)

    return Badge


def masthead_identity(company_name: str, logo_ref: Optional[str], width: float, bold: str, fill, *,
                      logo_width: float, logo_height: float, badge_size: float, name_size: float = 14,
                      smallest: float = 8.5):
    """The left side of a payslip masthead, `width` points wide: the organisation's logo, else the initials badge and the
    company name on one line (shrunk, then cut with "…")."""
    from xml.sax.saxutils import escape

    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Table, TableStyle

    logo = logo_image(logo_ref, logo_width, logo_height)
    if logo is not None:
        return logo
    Badge = badge_class()
    name, size = fit_line(company_name, bold, width - badge_size - 6 * mm, name_size, smallest)
    table = Table([[Badge(initials(company_name), badge_size, bold, fill),
                    Paragraph(escape(name), ParagraphStyle("cn", fontName=bold, fontSize=size, leading=size * 1.15,
                                                           textColor=fill))]],
                  colWidths=[badge_size + 3 * mm, width - badge_size - 3 * mm])
    table.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                               ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    return table


def draw_identity(canvas, company_name: str, logo_ref: Optional[str], *, x: float, y: float, height: float, max_width: float,
                  bold: str, fill, name_color=None, on_dark: bool = False, name_size: float = 14, smallest: float = 8,
                  with_name: bool = True) -> None:
    """The organisation's identity drawn straight on a canvas (layouts that are not built from flowables): its logo within
    `max_width` x `height` with the bottom-left corner at (x, y), or the initials badge (height x height) and the company
    name on one line beside it. `on_dark`: the logo sits on a white rounded panel and the badge is white with `fill`
    letters, so both read on a dark banner. `with_name=False`: the badge alone (the layout prints the name). A missing or damaged logo falls back to the badge; never blocks the payslip."""
    from reportlab.lib import colors
    from reportlab.lib.units import mm

    pad = 1.5 * mm if on_dark else 0
    logo = logo_image(logo_ref, max_width - 2 * pad, height - 2 * pad)
    canvas.saveState()
    try:
        if logo is not None:
            if on_dark:
                canvas.setFillColor(colors.white)
                canvas.roundRect(x, y, logo.drawWidth + 2 * pad, height, 1.5 * mm, stroke=0, fill=1)
            logo.drawOn(canvas, x + pad, y + (height - logo.drawHeight) / 2)
            return
        badge = height
        canvas.setFillColor(colors.white if on_dark else fill)
        canvas.roundRect(x, y, badge, badge, badge * 0.18, stroke=0, fill=1)
        letters = initials(company_name)
        letter_size = badge * (0.42 if len(letters) > 1 else 0.5)
        canvas.setFillColor(fill if on_dark else colors.white)
        canvas.setFont(bold, letter_size)
        canvas.drawCentredString(x + badge / 2, y + badge / 2 - letter_size * 0.35, letters)
        if not with_name:
            return
        name, size = fit_line(company_name, bold, max_width - badge - 3 * mm, name_size, smallest)
        canvas.setFillColor(name_color or (colors.white if on_dark else fill))
        canvas.setFont(bold, size)
        canvas.drawString(x + badge + 3 * mm, y + badge / 2 - size * 0.35, name)
    finally:
        canvas.restoreState()


def _draw_logo_file(canvas, path, x: float, y: float, width: float, height: float, name: str = "ZoikoPayrollPoweredByLogo") -> None:
    """Draw a JPEG file under a FIXED image name. reportlab's drawImage(filename) names the image after a digest of the file's full
    path, so the same payslip had different bytes on Windows and on the Linux CI / server (C:\\... vs /home/...): the IN byte pin
    failed on CI on 2027-01-01. Same steps as drawImage for a file without a mask; the JPEG bytes are embedded as they are."""
    from reportlab.pdfbase import pdfdoc

    doc = canvas._doc
    reg = doc.getXObjectName(name)
    if doc.idToObject.get(reg) is None:
        obj = pdfdoc.PDFImageXObject(name, str(path))
        obj.name = name
        canvas._setXObjects(obj)
        doc.Reference(obj, reg)
        doc.addForm(name, obj)
    canvas._currentPageHasImages = 1
    canvas.saveState()
    canvas.translate(x, y)
    canvas.scale(width, height)
    canvas._code.append(f"/{reg} Do")
    canvas.restoreState()
    canvas._formsinuse.append(name)


def draw_powered_by(canvas, text: str, *, y: float, page_width: float, max_width: float, font: str,
                    size: float = 7, smallest: float = 5.5, logo_height: float = None, right: Optional[float] = None) -> None:
    """One footer line: `text` (ending "Powered by") followed by the Zoiko Payroll logo, centred on the page (or ending at
    `right`); the text shrinks to fit `max_width`. Without the logo file the words "Zoiko Payroll" are written instead.
    The logo never blocks a payslip."""
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth

    logo_h = logo_height if logo_height is not None else 3.6 * mm
    logo_w = logo_h * POWERED_BY_RATIO if POWERED_BY_LOGO.is_file() else 0
    while size > smallest and stringWidth(text, font, size) + logo_w + 2 > max_width:
        size -= 0.25
    canvas.setFont(font, size)
    text_w = stringWidth(text, font, size)
    line_w = text_w + (logo_w + 1.5 * mm if logo_w else stringWidth(" Zoiko Payroll", font, size))
    x = (right - line_w) if right is not None else (page_width - line_w) / 2
    canvas.drawString(x, y, text if logo_w else text + " Zoiko Payroll")
    if logo_w:
        try:
            _draw_logo_file(canvas, POWERED_BY_LOGO, x + text_w + 1.5 * mm, y - 1.1 * mm, logo_w, logo_h)
        except Exception:                          # the footer logo never blocks the payslip
            pass
