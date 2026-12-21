"""
modules/billing/documents.py
------------------------------
Billing document center (billing overhaul P4).

Decision D4: for card payments Stripe's invoice (its number and PDF) is the
legal document, so a Stripe invoice is only INDEXED here (source="stripe",
no Zoiko number, no stored PDF - the download goes to Stripe's link).
Documents Zoiko issues itself get a Zoiko sequential number and a stored PDF:

    ZP-INV-<year>-<n>   invoice for a manually billed subscription
    ZP-RCT-<year>-<n>   receipt
    ZP-CN-<year>-<n>    credit note
    ZP-OF-<year>-<n>    order form

Numbers are allocated per (kind, calendar year) under a row lock and are
never reused; a voided document keeps its number.

Everything here is about Zoiko's OWN subscription billing - never payroll.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Iterable, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.billing import issuing_entity
from app.modules.billing.models import (
    BillingCommercialAuditEvent,
    BillingDocument,
    BillingDocumentKind,
    BillingDocumentSequence,
)

logger = logging.getLogger("zoiko_payroll.billing.documents")

SOURCE_ZOIKO = "zoiko"
SOURCE_STRIPE = "stripe"
STATUS_ISSUED = "issued"
STATUS_VOID = "void"

PREFIX = {
    BillingDocumentKind.INVOICE.value: "ZP-INV",
    BillingDocumentKind.RECEIPT.value: "ZP-RCT",
    BillingDocumentKind.CREDIT_NOTE.value: "ZP-CN",
    BillingDocumentKind.ORDER_FORM.value: "ZP-OF",
}
KIND_TITLE = {
    BillingDocumentKind.INVOICE.value: "Invoice",
    BillingDocumentKind.RECEIPT.value: "Receipt",
    BillingDocumentKind.CREDIT_NOTE.value: "Credit note",
    BillingDocumentKind.ORDER_FORM.value: "Order form",
    # Uploaded by a Super Admin (source "upload", no Zoiko number).
    "signed_contract": "Signed contract",
}

FOOTER = "Zoiko subscription document - not a payroll document."


def _xml(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ── Numbering ────────────────────────────────────────────────────────────

def next_document_number(db: Session, kind: str, year: int) -> str:
    """Allocate the next number for (kind, year). Postgres: the sequence row
    is locked (SELECT ... FOR UPDATE) until the caller commits; SQLite
    serializes writers. Does not commit."""
    if kind not in PREFIX:
        raise ValueError(f"Unknown billing document kind: {kind!r}")
    seq = (
        db.query(BillingDocumentSequence)
        .filter(BillingDocumentSequence.kind == kind, BillingDocumentSequence.year == year)
        .with_for_update()
        .first()
    )
    if seq is None:
        seq = BillingDocumentSequence(kind=kind, year=year, last_number=0)
        db.add(seq)
        try:
            with db.begin_nested():
                db.flush()
        except IntegrityError:
            # Another transaction created it first: lock theirs.
            seq = (
                db.query(BillingDocumentSequence)
                .filter(BillingDocumentSequence.kind == kind, BillingDocumentSequence.year == year)
                .with_for_update()
                .one()
            )
    seq.last_number = (seq.last_number or 0) + 1
    db.flush()
    return f"{PREFIX[kind]}-{year}-{seq.last_number:06d}"


# ── PDF ──────────────────────────────────────────────────────────────────

def _money(amount, currency: str) -> str:
    try:
        value = Decimal(str(amount or 0))
    except (InvalidOperation, ValueError):
        value = Decimal("0")
    return f"{currency} {value:,.2f}"


def render_pdf(*, kind: str, number: str, issued_at: datetime, currency: str, organization,
               lines: list[dict], subtotal, tax_amount, total, reference: Optional[str] = None,
               note: Optional[str] = None, issuer: Optional[dict] = None,
               tax_name: Optional[str] = None, tax_rate=None, tax_note: Optional[str] = None) -> bytes:
    """A one-page A4 document. `lines` = [{"description", "quantity", "amount"}].
    `issuer` is the configured issuing entity (issuing_entity.get_entity); None
    prints the generic seller and a visible warning, never an invented entity."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm,
                            title=f"{KIND_TITLE.get(kind, kind)} {number}", author="Zoiko Payroll")
    story = [
        Paragraph(f"<b>{KIND_TITLE.get(kind, kind)}</b>", styles["Title"]),
        Paragraph(f"No. {number}", styles["Heading3"]),
        Spacer(1, 4 * mm),
    ]
    customer = [
        getattr(organization, "organization_name", None) or "-",
        f"Organization code: {getattr(organization, 'organization_code', None) or '-'}",
        getattr(organization, "address", None) or "",
        ", ".join(x for x in (getattr(organization, "city", None), getattr(organization, "country", None)) if x),
        f"Tax ID: {getattr(organization, 'tax_no', None)}" if getattr(organization, "tax_no", None) else "",
    ]
    parties = Table(
        [[Paragraph("<b>From</b>", styles["Normal"]), Paragraph("<b>Billed to</b>", styles["Normal"])],
         [Paragraph("<br/>".join(_xml(x) for x in issuing_entity.seller_lines(issuer)), styles["Normal"]),
          Paragraph("<br/>".join(x for x in customer if x), styles["Normal"])]],
        colWidths=[87 * mm, 87 * mm],
    )
    parties.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [parties, Spacer(1, 5 * mm)]
    meta = [["Issue date (UTC)", issued_at.strftime("%d %b %Y")], ["Currency", currency]]
    if reference:
        meta.append(["Reference", reference])
    meta_table = Table(meta, colWidths=[45 * mm, 129 * mm])
    meta_table.setStyle(TableStyle([("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    story += [meta_table, Spacer(1, 6 * mm)]

    rows = [["Description", "Qty", f"Amount ({currency})"]]
    for line in lines:
        rows.append([Paragraph(str(line.get("description") or "-"), styles["Normal"]),
                     str(line.get("quantity") or 1), _money(line.get("amount"), currency)])
    # Zoiko-issued documents carry no tax until tax rules are configured; say so
    # instead of printing a bare 0.00 that reads as "tax is zero".
    if tax_name:                                                    # H2: a configured rule matched (even at 0%)
        tax_label = f"Tax ({tax_name} {Decimal(str(tax_rate or 0)).normalize():f}%)" if tax_rate is not None else f"Tax ({tax_name})"
    else:
        tax_label = "Tax (not configured)" if Decimal(str(tax_amount or 0)) == 0 else "Tax"
    rows += [["", "Subtotal", _money(subtotal, currency)],
             ["", tax_label, _money(tax_amount, currency)],
             ["", "Total", _money(total, currency)]]
    table = Table(rows, colWidths=[110 * mm, 24 * mm, 40 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0b1f3a")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("LINEBELOW", (0, 0), (-1, -4), 0.25, colors.HexColor("#d0d7e2")),
        ("FONTNAME", (1, -1), (-1, -1), "Helvetica-Bold"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(table)
    if note:
        story += [Spacer(1, 6 * mm), Paragraph(note, styles["Normal"])]
    if tax_note:
        story += [Spacer(1, 3 * mm), Paragraph(_xml(tax_note), styles["Normal"])]
    if not issuer:
        story += [Spacer(1, 6 * mm), Paragraph(
            f"<font size=9 color='#b91c1c'><b>Warning: {issuing_entity.NOT_CONFIGURED_WARNING}.</b> "
            "The legal name, address and tax ID of the issuing company have not been set.</font>", styles["Normal"])]
    bank = issuing_entity.bank_lines(issuer)
    if bank and kind == "invoice":
        story += [Spacer(1, 6 * mm), Paragraph("<b>Pay by bank transfer</b><br/>" + "<br/>".join(_xml(x) for x in bank), styles["Normal"])]
    story += [Spacer(1, 10 * mm), Paragraph(f"<font size=8 color='#6b7a90'>{FOOTER}</font>", styles["Normal"])]
    doc.build(story)
    return buf.getvalue()


# ── Issuing ──────────────────────────────────────────────────────────────

def issue_document(
    db: Session, *, organization_id: int, kind: str, currency: str, lines: list[dict],
    tax_amount=Decimal("0"), issued_at: Optional[datetime] = None, reference: Optional[str] = None,
    note: Optional[str] = None, billing_invoice_id: Optional[int] = None, credit_note_id: Optional[int] = None,
    order_form_id: Optional[int] = None, actor_user_id: Optional[int] = None,
    stripe_object_id: Optional[str] = None, commit: bool = True,
    tax_name: Optional[str] = None, tax_rate=None, tax_note: Optional[str] = None,
) -> BillingDocument:
    """Issue a Zoiko document: allocate its number, render and store its PDF,
    audit BILLING_DOCUMENT_ISSUED. Commits (number + document + audit in one
    transaction). With ``commit=False`` the caller owns the transaction: the
    work is only flushed, and on failure nothing is rolled back here - the
    caller's rollback releases the number, keeping numbering gap-free."""
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    issued_at = issued_at or datetime.utcnow()
    currency = (currency or "USD").upper()
    subtotal = sum((Decimal(str(line.get("amount") or 0)) for line in lines), Decimal("0"))
    tax = Decimal(str(tax_amount or 0))
    total = subtotal + tax
    try:
        number = next_document_number(db, kind, issued_at.year)
        pdf = render_pdf(kind=kind, number=number, issued_at=issued_at, currency=currency, organization=org,
                         lines=lines, subtotal=subtotal, tax_amount=tax, total=total, reference=reference, note=note,
                         issuer=issuing_entity.get_entity(db, getattr(org, "country", None), currency),
                         tax_name=tax_name, tax_rate=tax_rate, tax_note=tax_note)
        document = BillingDocument(
            organization_id=organization_id, kind=kind, number=number, source=SOURCE_ZOIKO,
            billing_invoice_id=billing_invoice_id, credit_note_id=credit_note_id, order_form_id=order_form_id,
            stripe_object_id=stripe_object_id,
            currency=currency, subtotal=subtotal, tax_amount=tax, total=total, issued_at=issued_at,
            pdf_bytes=pdf, pdf_sha256=hashlib.sha256(pdf).hexdigest(), status=STATUS_ISSUED,
            created_by_user_id=actor_user_id,
        )
        db.add(document)
        db.flush()
        db.add(BillingCommercialAuditEvent(
            organization_id=organization_id, actor_user_id=actor_user_id, event_type="BILLING_DOCUMENT_ISSUED",
            payload={"document_id": document.id, "number": number, "kind": kind, "currency": currency,
                     "total": str(total), "subtotal": str(subtotal), "tax_amount": str(tax),
                     "tax_name": tax_name, "tax_rate": str(tax_rate) if tax_rate is not None else None},
        ))
        if commit:
            db.commit()
    except Exception:
        if commit:
            db.rollback()
        raise
    if commit:
        db.refresh(document)
    return document


def void_document(db: Session, document: BillingDocument, *, actor_user_id: Optional[int] = None,
                  reason: str = "") -> BillingDocument:
    """Mark a document void. It keeps its number (numbers are never reused)."""
    document.status = STATUS_VOID
    db.add(BillingCommercialAuditEvent(
        organization_id=document.organization_id, actor_user_id=actor_user_id, event_type="BILLING_DOCUMENT_VOIDED",
        payload={"document_id": document.id, "number": document.number, "reason": reason},
    ))
    db.commit()
    return document


def register_stripe_invoice(db: Session, invoice) -> Optional[BillingDocument]:
    """Index a Stripe card invoice (BillingInvoice row) in the document
    center. Idempotent on billing_invoice_id. Does not commit (runs inside
    the webhook's own transaction)."""
    if invoice is None or invoice.id is None:
        return None
    existing = db.query(BillingDocument).filter(BillingDocument.billing_invoice_id == invoice.id,
                                                BillingDocument.source == SOURCE_STRIPE).first()
    if existing is not None:
        return existing
    tax = Decimal(str(invoice.tax_amount or 0))
    total = Decimal(str(invoice.total or 0))
    document = BillingDocument(
        organization_id=invoice.organization_id, kind=BillingDocumentKind.INVOICE.value, number=None,
        source=SOURCE_STRIPE, billing_invoice_id=invoice.id, stripe_object_id=invoice.stripe_invoice_id,
        currency=(invoice.currency or "USD").upper(), subtotal=total - tax, tax_amount=tax, total=total,
        issued_at=invoice.issued_at or datetime.utcnow(), status=STATUS_ISSUED,
    )
    db.add(document)
    db.flush()
    return document


# ── Hooks for the issuing flows ──────────────────────────────────────────

_AMOUNT_KEY = re.compile(r"^(annual|yearly|monthly|total|amount|fee|annual_fee|monthly_fee)(?:_([a-z]{3}))?$")


def order_form_lines(price_terms: Optional[dict], contract_reference: str) -> tuple[str, list[dict]]:
    """(currency, lines) read from an order form's negotiated_price_terms:
    structured {"amount", "currency", "billing_frequency"} -> one line
    labelled by frequency, or legacy keys such as {"annual_usd": 100000}.
    When no amount can be read: one zero line pointing at the contract."""
    terms = price_terms or {}
    if terms.get("amount") is not None and terms.get("billing_frequency"):
        from app.modules.billing.enterprise_order_form import FREQUENCY_LABEL, contract_terms

        parsed = contract_terms(terms)
        if parsed["amount"] is not None:
            label = FREQUENCY_LABEL.get(parsed["frequency"], "Fee")
            return parsed["currency"], [{"description": f"{label} (per signed order form {contract_reference})",
                                         "quantity": 1, "amount": parsed["amount"]}]
    explicit = str(terms.get("currency") or "").upper() or None
    lines, currency = [], None
    for key, value in terms.items():
        match = _AMOUNT_KEY.match(str(key).lower())
        if not match or isinstance(value, bool):
            continue
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, ValueError):
            continue
        line_currency = (match.group(2) or "").upper() or explicit or "USD"
        if currency is None:
            currency = line_currency
        if line_currency != currency:
            continue  # one currency per document; other amounts stay in the contract
        label = match.group(1).replace("_", " ").capitalize()
        lines.append({"description": f"{label} (per signed order form {contract_reference})",
                      "quantity": 1, "amount": amount})
    if not lines:
        return (explicit or "USD"), [{"description": f"Per signed order form {contract_reference}",
                                      "quantity": 1, "amount": Decimal("0")}]
    return currency, lines


def issue_order_form_document(db: Session, order_form, *, actor_user_id: Optional[int] = None,
                              note_prefix: str = "") -> BillingDocument:
    currency, lines = order_form_lines(order_form.negotiated_price_terms, order_form.contract_reference)
    term = f"Term {order_form.term_start.isoformat()}" + (f" to {order_form.term_end.isoformat()}" if order_form.term_end else "")
    if note_prefix:
        term = f"{note_prefix} order form. {term}"
    return issue_document(
        db, organization_id=order_form.organization_id, kind=BillingDocumentKind.ORDER_FORM.value,
        currency=currency, lines=lines, reference=order_form.contract_reference, note=term,
        order_form_id=order_form.id, actor_user_id=actor_user_id,
    )


def issue_credit_note_document(db: Session, credit_note, invoice, *, actor_user_id: Optional[int] = None,
                               stripe_object_id: Optional[str] = None, commit: bool = True) -> BillingDocument:
    reference_doc = (
        db.query(BillingDocument).filter(BillingDocument.billing_invoice_id == invoice.id).first()
        if invoice is not None else None
    )
    reference = (reference_doc.number if reference_doc and reference_doc.number else None) or (
        f"Stripe invoice {invoice.stripe_invoice_id}" if invoice is not None and invoice.stripe_invoice_id else None)
    # H2: the credit reverses the invoice's tax in proportion (net + tax = the credited amount).
    from app.modules.billing import tax_rules
    net, tax = tax_rules.credit_split(invoice.total, invoice.tax_amount, credit_note.amount)
    return issue_document(
        db, organization_id=invoice.organization_id, kind=BillingDocumentKind.CREDIT_NOTE.value,
        currency=invoice.currency, lines=[{"description": credit_note.reason or "Credit", "quantity": 1, "amount": net}],
        tax_amount=tax, tax_name=("reversal of invoice tax" if tax > 0 else None),
        reference=reference, billing_invoice_id=invoice.id, credit_note_id=credit_note.id,
        actor_user_id=actor_user_id, stripe_object_id=stripe_object_id, commit=commit,
    )


def document_summary(document: BillingDocument, *, stripe_number: Optional[str] = None) -> dict:
    """API shape (never the PDF bytes)."""
    return {
        "id": document.id,
        "organizationId": document.organization_id,
        "kind": document.kind,
        "kindLabel": KIND_TITLE.get(document.kind, document.kind),
        "number": document.number or stripe_number,
        "source": document.source,
        "currency": document.currency,
        "subtotal": str(document.subtotal) if document.subtotal is not None else None,
        "taxAmount": str(document.tax_amount) if document.tax_amount is not None else None,
        "total": str(document.total) if document.total is not None else None,
        "issuedAt": document.issued_at.isoformat() + "Z" if document.issued_at else None,
        "status": document.status,
        "hasPdf": bool(document.pdf_bytes) or document.source == SOURCE_STRIPE,
        "billingInvoiceId": document.billing_invoice_id,
    }


def list_documents(db: Session, *, organization_id: Optional[int] = None, kind: Optional[str] = None,
                   source: Optional[str] = None, limit: int = 100, offset: int = 0) -> tuple[list, int]:
    q = db.query(BillingDocument)
    if organization_id is not None:
        q = q.filter(BillingDocument.organization_id == organization_id)
    if kind:
        q = q.filter(BillingDocument.kind == kind)
    if source:
        q = q.filter(BillingDocument.source == source)
    total = q.count()
    rows = (q.order_by(BillingDocument.issued_at.desc(), BillingDocument.id.desc())
            .offset(max(0, offset)).limit(max(1, min(limit, 500))).all())
    return rows, total


def issued_kinds() -> Iterable[str]:
    return tuple(PREFIX)
