"""
Email service for the standalone Payroll Platform.

Templates are stored in app/email_templates/ as HTML files. SMTP settings
come from the platform's own .env (SMTP_*), with an optional per-org
override stored in PlatformSetting. The SMTP password is read only from
the environment, never from the DB.

Branding (company name, legal entity, address) resolves from the
standalone platform's own Organization table — never the old platform's
billing/HR modules.
"""

import html as _html
import logging
import os
import re
import smtplib
import ssl
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Optional
from email.mime.application import MIMEApplication
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import certifi

from app.core import outbound

logger = logging.getLogger("zoiko_payroll")

TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "email_templates")

# Fixed anti-phishing notice — single source of truth (§10 copy standard).
# Templates embed it via the {{security_advisory_block}} placeholder so the
# wording is never duplicated (or allowed to drift) across template files.
SECURITY_ADVISORY_TEXT = (
    "Zoiko Payroll will never ask you to send your password, multifactor "
    "authentication code, bank details, tax identifiers or payroll files by email."
)

# Canonical blue/white design palette (single source of truth). Every email
# is a body fragment rendered inside _base_wrapper.html, so its header, accent
# bar, details panel, links and footer all use these exact values - no
# per-file hex drift (tests/test_email_branding.py).
PALETTE = {
    "page": "#f0f6ff",
    "card": "#ffffff",
    "border": "#d6e4f7",
    "cta": "#1d4ed8",
    "cta_hover": "#1e40af",
    "heading": "#0b1f3a",
    "body": "#33455e",
    "muted": "#5b7290",
    "panel": "#eaf2ff",
    "success": "#15803d",
    "warning": "#b45309",
    "error": "#b91c1c",
    "footer_bg": "#f0f6ff",
    "footer_text": "#5b7290",
    "brand_accent": "#7dabff",
}

# Shared security advisory, restyled to the canonical palette (the wording —
# SECURITY_ADVISORY_TEXT — is fixed and must never change).
_SECURITY_ADVISORY_HTML = (
    '<table width="100%" cellpadding="0" cellspacing="0" border="0" '
    f'style="background:{PALETTE["panel"]}; border:1px solid {PALETTE["border"]}; border-radius:8px;"><tr>'
    '<td style="padding:14px 16px;">'
    f'<p style="color:{PALETTE["heading"]}; font-size:12px; font-weight:bold; margin:0 0 4px 0;">Security Advisory</p>'
    f'<p style="color:{PALETTE["muted"]}; font-size:12px; line-height:1.6; margin:0;">{SECURITY_ADVISORY_TEXT}</p>'
    "</td></tr></table>"
)

# Header logo — single source for every template (fragments get it through
# _base_wrapper.html, standalone documents embed {{logo_header_block}}
# directly). send_approval_email always fills {{logo_url}},
# {{logo_dimension_attrs}} and {{frontend_url}} (see _resolve_logo):
#   1. the organization's own logo_url, when it has an absolute http(s) one;
#   2. else settings.EMAIL_LOGO_URL, when an operator points it at a public
#      https copy of the email logo (lighter messages, remote image);
#   3. else the logo is EMBEDDED in the message as an inline CID image, so it
#      renders without depending on any server being publicly reachable.
# The bundled asset is the full-colour ZOiKO PAYROLL logo (navy+blue on
# transparent), cropped and sized at 2x its 36px display height (202x72,
# ~16KB). It is always rendered inside a white background container in the
# email header so the dark-navy/blue colours are visible against all
# header backgrounds. alt text is white/bold so the header still reads
# "Zoiko Payroll" when a client blocks images. Explicit width/height
# attributes matter: Outlook desktop ignores CSS width:auto.
LOGO_HEIGHT_PX = 36
LOGO_WIDTH_PX = 101  # display width at 36px high; asset is 202x72 (2× retina, full-colour ZOiKO PAYROLL logo)
LOGO_CID = "zoiko-payroll-logo"
EMAIL_LOGO_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "email_assets", "zoikopayroll-logo-email.png")
LOGO_HEADER_HTML = (
    '<a href="{{frontend_url}}" target="_blank" style="text-decoration:none; display:inline-block;">'
    '<img src="{{logo_url}}" alt="Zoiko Payroll"{{logo_dimension_attrs}} '
    f'style="height:{LOGO_HEIGHT_PX}px; width:auto; display:block; border:0; outline:none; '
    'text-decoration:none; color:#ffffff; font-family:Arial,Helvetica,sans-serif; '
    'font-size:18px; font-weight:bold; line-height:36px;">'
    "</a>"
)
_LOGO_HEADER_PLACEHOLDER = "{{logo_header_block}}"

# Mobile layer — single source, embedded in every template's <head> via
# {{mobile_styles}}. The templates are fluid on their own (max-width card,
# wrapping values), which is what clients that strip <style> (e.g. Gmail app
# with non-Google accounts) get; clients that honour media queries (Apple
# Mail / iOS, Gmail app, Outlook mobile, Samsung) additionally get tighter
# gutters, the header badge moved under the logo, and full-width buttons.
# Class hooks: zk-outer (page gutter), zk-px (card cell side padding),
# zk-brand / zk-badge (header row), zk-btn (primary CTA), zk-h1 (headline).
MOBILE_STYLES_HTML = (
    "<style>"
    "body,table,td,a{-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%;}"
    "@media only screen and (max-width:600px){"
    ".zk-outer{padding:12px 8px !important;}"
    ".zk-px{padding-left:20px !important;padding-right:20px !important;}"
    ".zk-brand{display:block !important;width:100% !important;}"
    ".zk-badge{display:inline-block !important;width:auto !important;margin-top:12px !important;text-align:left !important;}"
    ".zk-btn{display:block !important;text-align:center !important;}"
    ".zk-h1{font-size:20px !important;line-height:1.3 !important;}"
    "}"
    "</style>"
)
_MOBILE_STYLES_PLACEHOLDER = "{{mobile_styles}}"
_DEFAULT_LOGO_DIMENSIONS = f' width="{LOGO_WIDTH_PX}" height="{LOGO_HEIGHT_PX}"'

# ── Organization-first branding ────────────────────────────────────────────
# An email an organization sends to its own people (payslips, payroll runs,
# employees, leave, forms, jurisdiction, reports, invitations, role changes)
# leads with THAT organization: its uploaded JPG logo, or its name when the
# logo is an SVG (Gmail/Outlook do not display SVG) or missing. Zoiko Payroll
# then appears only as a small "Powered by" mark in the footer.
# Emails Zoiko itself sends keep the Zoiko Payroll header: billing, trial and
# sign-up, password/account security, organization lifecycle notices, platform
# alerts, support access and Assist. Unknown templates default to org mode
# when the send names an organization.
PLATFORM_BRANDED_TEMPLATES = frozenset({
    # Billing (Zoiko bills the organization)
    "payment_succeeded.html", "invoice_issued.html", "payment_failed.html",
    "subscription_renewal_reminder.html", "trial_ending_reminder.html",
    "order_form_issued.html", "credit_note_issued.html", "entitlement_override_granted.html",
    "contract_invoice_issued.html", "contract_expiring.html",
    # Account security
    "org_admin_password_reset.html", "password_changed.html", "password_reset_self_service.html",
    "password_reset_completed.html", "account_deactivated.html", "user_status_changed.html",
    # Sign-up and organization lifecycle notices from Zoiko
    "org_created.html", "trial_org_created.html", "registration_received.html",
    "super_admin_org_created.html", "organization_suspended.html", "organization_deleted.html",
    "organization_currency_changed.html", "organization_details_changed.html",
    # Platform support, security and Assist
    "support_access_request.html", "support_access_ready.html", "support_access_break_glass.html",
    "privileged_access_break_glass.html", "security_alert.html",
    "assist_handoff_confirmation.html", "assist_handoff_support_notification.html",
    "assist_kill_switch_alert.html",
})
ORG_LOGO_CID = "org-logo"
ORG_LOGO_HEIGHT_PX = 40        # display height in the header
ORG_LOGO_MAX_WIDTH_PX = 220    # display width cap (wide wordmarks)
_ORG_LOGO_EMAIL_EXT = (".jpg", ".jpeg")
_ORG_LOGO_CACHE: dict = {}
_ORG_LOGO_CACHE_MAX = 64
POWERED_BY_LOGO_HEIGHT_PX = 24   # was 14 (too small to read beside "Powered by", 2026-12-29); asset is 72px high
POWERED_BY_LOGO_WIDTH_PX = round(LOGO_WIDTH_PX * POWERED_BY_LOGO_HEIGHT_PX / LOGO_HEIGHT_PX)


def _org_logo_for_email(logo_ref) -> Optional[tuple]:
    """(jpeg_bytes, display_width, display_height) of an organization's
    uploaded logo, scaled for an email header (2x for high-DPI screens), or
    None when there is no usable logo: none uploaded, an SVG (email clients
    do not display SVG), or a file that cannot be read. Never raises - the
    header then shows the organization's name instead."""
    if not logo_ref or not str(logo_ref).lower().endswith(_ORG_LOGO_EMAIL_EXT):
        return None
    if logo_ref in _ORG_LOGO_CACHE:
        return _ORG_LOGO_CACHE[logo_ref]
    result = None
    try:
        import io

        from PIL import Image

        from app.core import object_storage

        raw = object_storage.read_bytes(logo_ref)
        with Image.open(io.BytesIO(raw)) as im:
            im = im.convert("RGB")
            scale = min(
                (2 * ORG_LOGO_HEIGHT_PX) / im.height,
                (2 * ORG_LOGO_MAX_WIDTH_PX) / im.width,
                1.0,
            )
            width, height = max(1, round(im.width * scale)), max(1, round(im.height * scale))
            if (width, height) != im.size:
                im = im.resize((width, height), Image.LANCZOS)
            out = io.BytesIO()
            im.save(out, format="JPEG", quality=88, optimize=True)
        result = (out.getvalue(), max(1, round(width / 2)), max(1, round(height / 2)))
    except Exception as exc:
        logger.warning(f"[email] Organization logo {logo_ref} not usable in email: {exc}")
        result = None
    if len(_ORG_LOGO_CACHE) >= _ORG_LOGO_CACHE_MAX:
        _ORG_LOGO_CACHE.clear()
    _ORG_LOGO_CACHE[logo_ref] = result
    return result


def _apply_brand(context: dict, template_name: Optional[str], organization_id) -> Optional[tuple]:
    """Fill the wrapper's brand flags in `context` (in place) and return the
    organization logo to embed (bytes, width, height), if any.

    Exactly one header flag is set: brand_platform (Zoiko Payroll header),
    brand_org_logo (organization logo) or brand_org_name (organization name
    as text). brand_org is set for both organization variants (footer)."""
    from datetime import datetime as _dt

    org_mode = bool(
        organization_id
        and context.get("org_found")
        and (template_name or "") not in PLATFORM_BRANDED_TEMPLATES
    )
    for key in ("brand_platform", "brand_org", "brand_org_logo", "brand_org_name"):
        context.pop(key, None)
    context["current_year"] = str(_dt.utcnow().year)
    context["powered_by_logo_width"] = str(POWERED_BY_LOGO_WIDTH_PX)
    context["powered_by_logo_height"] = str(POWERED_BY_LOGO_HEIGHT_PX)
    if not org_mode:
        context["brand_platform"] = True
        return None
    context["brand_org"] = True
    context["brand_org_display_name"] = _html.escape(str(context.get("company_name") or ""))
    logo = _org_logo_for_email(context.get("logo_ref"))
    if logo is None:
        context["brand_org_name"] = True
        return None
    _bytes, width, height = logo
    context["brand_org_logo"] = True
    context["org_logo_url"] = f"cid:{ORG_LOGO_CID}"
    context["org_logo_dimension_attrs"] = f' width="{width}" height="{height}"'
    return logo


# The email logo served by the web app (frontend/public), a copy of EMAIL_LOGO_PATH.
HOSTED_EMAIL_LOGO_PATH = "/zoikopayroll-logo-email.png"


def _default_hosted_logo_url(frontend_base: str):
    """The hosted logo for a publicly reachable https web app (production), else None (embed inline). 2026-12-29: an
    inline logo is listed as an attachment in Gmail whenever images are off (always in Spam), and showed as broken alt
    text beside "Powered by"; a hosted image is never an attachment."""
    base = (frontend_base or "").strip().rstrip("/")
    host = base.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
    if not base.startswith("https://") or host in ("localhost", "127.0.0.1", "0.0.0.0") or host.endswith(".local"):
        return None
    return base + HOSTED_EMAIL_LOGO_PATH


def _resolve_logo() -> tuple:
    """(logo_url, dimension_attrs, embed_inline) for the Zoiko Payroll logo
    (platform header, and the "Powered by" mark in organization emails):
    EMAIL_LOGO_URL when set, else the web app's hosted copy in production,
    else embedded inline (a local web app is not reachable from a mailbox)."""
    from app.config import settings as _cfg

    hosted = (getattr(_cfg, "EMAIL_LOGO_URL", "") or "").strip()
    if hosted.startswith(("http://", "https://")):
        return hosted, _DEFAULT_LOGO_DIMENSIONS, False
    default_hosted = _default_hosted_logo_url(_frontend_base())
    if default_hosted:
        return default_hosted, _DEFAULT_LOGO_DIMENSIONS, False
    return f"cid:{LOGO_CID}", _DEFAULT_LOGO_DIMENSIONS, True


_LOGO_BYTES = None


def _email_logo_bytes():
    global _LOGO_BYTES
    if _LOGO_BYTES is None:
        try:
            with open(EMAIL_LOGO_PATH, "rb") as f:
                _LOGO_BYTES = f.read()
        except OSError:
            logger.exception(f"[email] Email logo asset missing: {EMAIL_LOGO_PATH}")
            _LOGO_BYTES = b""
    return _LOGO_BYTES


# When set (by communications.dispatch_email), send_approval_email re-raises
# the real SMTP exception instead of swallowing it into `return False`, so the
# dispatcher can tell a transient failure (retry) from a permanent one and
# record the provider's actual response. Direct callers keep the historical
# best-effort bool contract.
_propagate_delivery_errors: ContextVar[bool] = ContextVar("email_propagate_delivery_errors", default=False)


@contextmanager
def propagate_delivery_errors():
    token = _propagate_delivery_errors.set(True)
    try:
        yield
    finally:
        _propagate_delivery_errors.reset(token)


_IF_BLOCK_RE = re.compile(r"\{\{#if (\w+)\}\}(.*?)\{\{/if\}\}", re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


def _load_template(name: str) -> str:
    path = os.path.join(TEMPLATE_DIR, name)
    if not os.path.exists(path):
        logger.warning(f"Email template not found: {path}")
        return ""
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _render_template(template: str, context: dict) -> str:
    # Expanded before substitution so the partial's own {{logo_url}} /
    # {{frontend_url}} placeholders resolve in the same pass.
    template = template.replace(_MOBILE_STYLES_PLACEHOLDER, MOBILE_STYLES_HTML)
    template = template.replace(_LOGO_HEADER_PLACEHOLDER, LOGO_HEADER_HTML).replace(
        "{{logo_dimension_attrs}}", str(context.get("logo_dimension_attrs", _DEFAULT_LOGO_DIMENSIONS)),
    )

    def _eval_if(match):
        key, inner = match.group(1), match.group(2)
        return inner if context.get(key) else ""

    result = _IF_BLOCK_RE.sub(_eval_if, template)
    for key, value in context.items():
        if value is None:
            value = ""
        result = result.replace("{{" + key + "}}", str(value))
    return result


_IMG_ALT_RE = re.compile(r'(?is)<img\b[^>]*\balt="([^"]*)"[^>]*>')


def _html_to_text(html: str) -> str:
    # A logo reads as its alt text ("Powered by Zoiko Payroll", the
    # organization's name) instead of vanishing from the plain-text part.
    # <style> (mobile CSS) and <title> are not message text.
    text = re.sub(r"(?is)<(style|title)\b[^>]*>.*?</\1>", "", html)
    text = _IMG_ALT_RE.sub(lambda m: m.group(1), text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", text)
    text = _html.unescape(_TAG_RE.sub("", text))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ── Payroll-core shared layout ─────────────────────────────────────────────
# Canonical palette above + one shared base partial (_base_wrapper.html).
# Templates that are full standalone HTML documents render unchanged; a
# body-only fragment (no leading <!doctype html>) is composed into the
# wrapper so every payroll email shares one shell — header, accent bar,
# details panel, CTA, advisory and footer. This is what makes the
# blue/white design system a single source, not N copies.

_BASE_WRAPPER_NAME = "_base_wrapper.html"


# What send_approval_email actually did with the most recent message on this
# thread/context. It returns True for "nothing to report" cases too (no SMTP
# host configured -> mock log; local/test mode -> outbound blocked), which is
# right for most callers but let a caller that reports delivery to a user
# (Send Template) claim "sent" when no email left the server.
DISPOSITION_SMTP = "smtp"
DISPOSITION_MOCKED = "mocked_no_smtp_host"
DISPOSITION_BLOCKED = "blocked_outbound"
DISPOSITION_LOCAL_SANDBOX = "local_sandbox"
_last_send_disposition: ContextVar[Optional[dict]] = ContextVar("email_last_send_disposition", default=None)


def reset_last_send_disposition() -> None:
    _last_send_disposition.set(None)


def last_send_disposition() -> Optional[dict]:
    """{"disposition": DISPOSITION_*, "redirected_to": sandbox address or None}
    for the most recent send_approval_email call, or None if none ran."""
    return _last_send_disposition.get()


def frontend_base_url() -> str:
    """Public base URL of the SPA, for links placed in emails."""
    return _frontend_base()


def _frontend_base() -> str:
    from app.config import settings as _cfg

    return (os.environ.get("FRONTEND_BASE_URL", "").rstrip("/") or _cfg.FRONTEND_URL.rstrip("/"))


def _compose_email_html(template: str, context: dict) -> str:
    """Render a template. Full standalone documents render as-is; body-only
    fragments are first rendered, then slotted into the shared wrapper."""
    if re.match(r"(?is)^\s*<!doctype\s+html", template):
        return _strip_unresolved(_render_template(template, context))
    if not any(context.get(k) for k in ("brand_platform", "brand_org")):
        # Rendered outside send_approval_email (tests, tools): Zoiko header.
        from datetime import datetime as _dt

        context = {**context, "brand_platform": True}
        context.setdefault("current_year", str(_dt.utcnow().year))
    wrapper = _load_template(_BASE_WRAPPER_NAME)
    if not wrapper:
        logger.warning(f"Shared email wrapper not found: {_BASE_WRAPPER_NAME}; rendering template body alone")
        return _render_template(template, context)
    rendered_body = _render_template(template, context)
    composed = wrapper.replace("{{body_slot}}", rendered_body)
    return _strip_unresolved(_render_template(composed, context))


# Any {{placeholder}} (or stray {{#if}}/{{/if}} marker) still present after
# rendering is a value the sender didn't supply. It must never reach an
# inbox as literal text — e.g. "{{heading}}" printed as a payroll email's
# title — so it is removed and logged for the developer to fix.
_UNRESOLVED_RE = re.compile(r"\{\{[#/]?\s*[\w .]*\}\}")


def _strip_unresolved(html: str) -> str:
    leftovers = sorted(set(_UNRESOLVED_RE.findall(html)))
    if leftovers:
        logger.warning(f"Email rendered with unresolved placeholders removed: {', '.join(leftovers)}")
        html = _UNRESOLVED_RE.sub("", html)
    return html


def _details_rows(rows) -> str:
    """Label/value detail rows for the shared details panel. `rows` is an
    iterable of (label, value) pairs. Values are HTML-escaped (they may be
    user-originated)."""
    cells = []
    for label, value in rows:
        # Label column capped at 38% and allowed to wrap (was nowrap, which
        # starved the value column on phones); values break long unbroken
        # tokens (emails, transfer tickets, IBANs) instead of overflowing.
        cells.append(
            '<tr><td width="38%" style="width:38%; color:{muted}; font-size:12px; font-weight:bold; '
            'padding:4px 12px 4px 0; vertical-align:top;">{label}</td>'
            '<td style="color:{heading}; font-size:12px; padding:4px 0; '
            'vertical-align:top; word-break:break-word; overflow-wrap:anywhere;">{value}</td></tr>'.format(
                muted=PALETTE["muted"], heading=PALETTE["heading"],
                label=_html.escape(str(label)), value=_html.escape(str(value)) if value is not None else "—",
            )
        )
    return '<table width="100%" cellpadding="0" cellspacing="0" border="0">' + "".join(cells) + "</table>"


def _change_cells(changes) -> str:
    """old → new detail rows for config-change emails. `changes` is an
    iterable of (label, old_value, new_value) triples."""
    # Two rows per change — the label spans the full width, then old → new
    # sit side by side beneath it. The previous single 4-column row left each
    # value ~60px wide on a phone; this gives old/new ~45% each at any width.
    cells = []
    for index, (label, old_value, new_value) in enumerate(changes):
        old = _html.escape(str(old_value)) if old_value is not None else "—"
        new = _html.escape(str(new_value)) if new_value is not None else "—"
        divider = "" if index == 0 else f"border-top:1px solid {PALETTE['border']}; "
        cells.append(
            '<tr><td colspan="3" style="{divider}color:{muted}; font-size:12px; font-weight:bold; '
            'padding:{top}px 0 2px 0;">{label}</td></tr>'
            '<tr><td width="46%" style="width:46%; color:{warning}; font-size:12px; padding:0 0 6px 0; '
            'vertical-align:top; word-break:break-word; overflow-wrap:anywhere;">{old}</td>'
            '<td width="8%" align="center" style="width:8%; color:{muted}; font-size:12px; padding:0 4px 6px 4px; '
            'vertical-align:top;">&rarr;</td>'
            '<td width="46%" style="width:46%; color:{heading}; font-size:12px; padding:0 0 6px 0; '
            'vertical-align:top; word-break:break-word; overflow-wrap:anywhere;">{new}</td></tr>'.format(
                divider=divider, top=4 if index == 0 else 8,
                muted=PALETTE["muted"], warning=PALETTE["warning"],
                heading=PALETTE["heading"],
                label=_html.escape(str(label)), old=old, new=new,
            )
        )
    return '<table width="100%" cellpadding="0" cellspacing="0" border="0">' + "".join(cells) + "</table>"


def _get_org_contact_email(db, organization_id):
    """Org's own notification/contact address (Organization.email) for the
    admin-facing payroll emails. None when the org has none configured."""
    if not organization_id:
        return None
    try:
        from app.modules.organizations.models import Organization

        own_session = False
        if db is None:
            from app.database import SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            org = db.query(Organization).filter(Organization.id == organization_id).first()
            return _html.unescape(org.email) if org and org.email else None
        finally:
            if own_session:
                db.close()
    except Exception as exc:
        logger.warning(f"[email] Could not resolve org contact email for org={organization_id}: {exc}")
        return None


def _get_smtp_settings(db=None) -> dict:
    from app.config import settings as _settings

    defaults = {
        "host": _settings.SMTP_HOST,
        "port": _settings.SMTP_PORT,
        "username": _settings.SMTP_USERNAME,
        "password": _settings.SMTP_PASSWORD,
        "from_email": _settings.SMTP_FROM_EMAIL,
        "use_tls": _settings.SMTP_USE_TLS,
    }
    try:
        from app.modules.super_admin.models import PlatformSetting

        own_session = False
        if db is None:
            from app.database import SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            rows = db.query(PlatformSetting).filter(
                PlatformSetting.key.like("smtp_%")
            ).all()
            mapping = {s.key: s.value for s in rows if s.value}
            return {
                "host": mapping.get("smtp_host", defaults["host"]),
                "port": mapping.get("smtp_port", defaults["port"]),
                "username": mapping.get("smtp_username", defaults["username"]),
                "password": defaults["password"],
                "from_email": mapping.get("smtp_from_email", defaults["from_email"]),
                "use_tls": mapping.get("smtp_use_tls", defaults["use_tls"]),
            }
        finally:
            if own_session:
                db.close()
    except Exception:
        # A genuinely unexpected failure (DB connectivity, a coding bug) —
        # NOT "no override configured" (that's the mapping.get(...) defaults
        # above, which never raises). Logged at error level with a full
        # traceback so a real outage here doesn't quietly blend into normal
        # "using defaults" noise. Still degrades gracefully — a failed SMTP
        # override lookup shouldn't crash whatever's trying to send an email.
        logger.exception("[email] Could not load SMTP settings from DB, using env defaults")
        return defaults


_BRANDING_DEFAULTS = {
    "company_name": "Zoiko Payroll",
    "support_email": "",
    "website": "",
    "logo_url": "",
    "invoice_footer": "",
    "legal_entity": "",
    "billing_address": "",
    "billing_phone": "",
    # Organization-first branding (see _apply_brand): the stored logo
    # reference and whether a real organization was resolved.
    "logo_ref": "",
    "org_found": False,
}


def _get_org_branding(organization_id=None, db=None) -> dict:
    """Resolve template branding from the standalone Organization table."""
    if not organization_id:
        return dict(_BRANDING_DEFAULTS)
    try:
        from app.modules.organizations.models import Organization

        own_session = False
        if db is None:
            from app.database import SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            org = db.query(Organization).filter(Organization.id == organization_id).first()
            if org is None:
                return dict(_BRANDING_DEFAULTS)
            company_name = org.organization_name or _BRANDING_DEFAULTS["company_name"]
            legal_entity = company_name
            if org.tax_no or org.registration_number:
                parts = []
                if org.registration_number:
                    parts.append(f"registration no. {org.registration_number}")
                if org.tax_no:
                    parts.append(f"tax no. {org.tax_no}")
                legal_entity = f"{company_name} — {', '.join(parts)}"
            return {
                "company_name": company_name,
                "support_email": org.email or "",
                "website": "",
                "logo_url": "",
                "invoice_footer": "",
                "legal_entity": legal_entity,
                "billing_address": org.address or "",
                "billing_phone": org.phone or "",
                "logo_ref": getattr(org, "logo_path", None) or "",
                "org_found": True,
            }
        finally:
            if own_session:
                db.close()
    except Exception:
        # The expected "org not found" case is already handled explicitly
        # above (returns early, never reaches here) — anything landing in
        # this except is a genuinely unexpected failure, logged loudly
        # rather than as a quiet warning indistinguishable from routine
        # missing-branding cases. Still returns generic branding rather
        # than crashing whatever email is being rendered.
        logger.exception(f"[email] Could not load branding for organization_id={organization_id}")
        return dict(_BRANDING_DEFAULTS)


_PREVIEW_CAPTURE: ContextVar[Optional[dict]] = ContextVar("email_preview_capture", default=None)


@contextmanager
def capture_email_preview():
    """Inside this block send_approval_email composes the email exactly as it
    would send it, stores {subject, html, recipient, template, attachments} in
    the yielded dict and returns without sending. Call a send_*_email()
    function DIRECTLY inside it (never through communications.queue_email),
    so no communication_events row is written either."""
    box: dict = {}
    token = _PREVIEW_CAPTURE.set(box)
    try:
        yield box
    finally:
        _PREVIEW_CAPTURE.reset(token)


def send_approval_email(
    email: str,
    template_name: str,
    context: dict,
    db=None,
    organization_id=None,
    attachments=None,
    from_email_override=None,
    from_display_name_override=None,
    template_body: str = None,
) -> bool:
    if template_body is not None:
        template = template_body
    else:
        template = _load_template(template_name)
    if not template:
        logger.warning(f"Cannot send email to {email}: template {template_name} not found")
        return False

    from app.config import settings as _staging_cfg

    original_recipient = email
    if _staging_cfg.STAGING_MODE and _staging_cfg.STAGING_SANDBOX_EMAIL:
        # Part 11 — staging must never let a dunning warning, invoice
        # receipt, or any other outbound billing email reach a real
        # customer address. This is the single shared dispatch primitive
        # every send_*_email() wrapper in this module ultimately calls, so
        # redirecting here covers all of them, not just billing-specific ones.
        email = _staging_cfg.STAGING_SANDBOX_EMAIL
        context = {**context, "subject": f"[STAGING → {original_recipient}] {context.get('subject', 'Zoiko Payroll — Notification')}"}

    branding = _get_org_branding(organization_id, db=db)
    full_context = {**branding, **context}
    # Who leads the email: the organization (its logo or name, Zoiko only as
    # "Powered by" in the footer) or Zoiko Payroll (platform emails).
    org_logo = _apply_brand(full_context, template_name, organization_id)
    # Zoiko Payroll logo (platform header / "Powered by" mark): inline CID by
    # default, the hosted EMAIL_LOGO_URL when set, the SPA-hosted asset when
    # the bundled file is unreadable.
    frontend_base = _frontend_base()
    logo_url, logo_dimension_attrs, embed_logo = _resolve_logo()
    if embed_logo and not _email_logo_bytes():
        # Asset unreadable: never reference a CID part that won't exist —
        # fall back to the hosted web logo (alt text covers it if unreachable).
        logo_url, embed_logo = f"{frontend_base}/zoikopayroll-logo.png", False
    full_context["logo_url"] = logo_url
    full_context["logo_dimension_attrs"] = logo_dimension_attrs
    # Header logo link target — set on every send, not only when the logo
    # falls back (an org with its own logo_url previously got an empty href).
    if not full_context.get("frontend_url"):
        full_context["frontend_url"] = frontend_base
    full_context.setdefault("security_advisory_block", _SECURITY_ADVISORY_HTML)
    # Resolve a subject's own placeholders first: the wrapper prints the
    # subject as the document <title>.
    subject = context.get("subject", "Zoiko Payroll — Notification")
    if "{{" in subject:
        subject = _render_template(subject, full_context)
    full_context["subject"] = subject
    body = _compose_email_html(template, full_context)
    smtp = _get_smtp_settings(db=db)

    # Preview (Super Admin "Preview email"): hand back exactly what would be
    # sent and stop - no SMTP, no communication_events row (the caller never
    # goes through the dispatcher).
    preview_box = _PREVIEW_CAPTURE.get()
    if preview_box is not None:
        html = body
        if embed_logo:
            html = html.replace(f"cid:{LOGO_CID}", f"{frontend_base}/zoikopayroll-logo.png")
        if org_logo is not None:
            import base64 as _b64

            html = html.replace(
                f"cid:{ORG_LOGO_CID}", "data:image/jpeg;base64," + _b64.b64encode(org_logo[0]).decode("ascii"),
            )
        preview_box.update(subject=subject, html=html, recipient=original_recipient, template=template_name,
                           attachments=[name for name, _ in (attachments or [])])
        return True

    envelope_from = smtp["from_email"]
    header_from = from_email_override or envelope_from
    sender_name = from_display_name_override or full_context.get("company_name") or "Zoiko Payroll"
    reply_to = full_context.get("support_email")

    # RFC 2046 nesting: mixed[ related[ alternative[text, html], logo ], pdf... ].
    # The inline logo lives in multipart/related beside the HTML that
    # references it, so clients render it in place instead of listing it as
    # an attachment; PDFs stay real attachments in the outer multipart/mixed.
    alternative = MIMEMultipart("alternative")
    alternative.attach(MIMEText(_html_to_text(body), "plain", "utf-8"))
    alternative.attach(MIMEText(body, "html", "utf-8"))
    content = alternative
    inline_images = []
    if embed_logo and f"cid:{LOGO_CID}" in body:
        inline_images.append((_email_logo_bytes(), "png", LOGO_CID, "zoiko-payroll-logo.png"))
    if org_logo is not None and f"cid:{ORG_LOGO_CID}" in body:
        inline_images.append((org_logo[0], "jpeg", ORG_LOGO_CID, "organization-logo.jpg"))
    if inline_images:
        content = MIMEMultipart("related")
        content.attach(alternative)
        for data, subtype, cid, filename in inline_images:
            image_part = MIMEImage(data, _subtype=subtype)
            image_part.add_header("Content-ID", f"<{cid}>")
            image_part.add_header("Content-Disposition", "inline", filename=filename)
            content.attach(image_part)
    if attachments:
        msg = MIMEMultipart("mixed")
        msg.attach(content)
        for filename, data in attachments:
            part = MIMEApplication(data, _subtype="pdf")
            part.add_header("Content-Disposition", "attachment", filename=filename)
            msg.attach(part)
    else:
        msg = content
    msg["Subject"] = subject
    msg["From"] = f"{sender_name} <{header_from}>"
    msg["To"] = email
    if reply_to:
        msg["Reply-To"] = reply_to

    redirected_to = email if email != original_recipient else None
    if not smtp["host"]:
        logger.info(f"[email] SMTP_HOST not configured. Mock sending email to {email} | subject='{subject}' | template={template_name}")
        logger.debug(f"[email] Body content:\n{_html_to_text(body)}")
        _last_send_disposition.set({"disposition": DISPOSITION_MOCKED, "redirected_to": redirected_to})
        return True

    # F-10: test and local modes never reach the configured server (whatever
    # .env or platform_settings say); only the opt-in local sandbox, if on.
    target = outbound.smtp_target(smtp)
    if target is None:
        outbound.log_blocked("email", email, f"subject='{subject}' | template={template_name}")
        _last_send_disposition.set({"disposition": DISPOSITION_BLOCKED, "redirected_to": redirected_to})
        return True
    smtp = target
    _last_send_disposition.set({
        "disposition": DISPOSITION_LOCAL_SANDBOX if smtp.get("sandbox") else DISPOSITION_SMTP,
        "redirected_to": redirected_to,
    })

    try:
        port = int(smtp["port"])
        use_tls = str(smtp.get("use_tls", "true")).strip().lower() in ("1", "true", "yes")
        context_ssl = ssl.create_default_context(cafile=certifi.where())

        if smtp.get("sandbox"):
            with smtplib.SMTP(smtp["host"], port, timeout=30) as server:
                server.sendmail(envelope_from, email, msg.as_string())
        elif use_tls and port != 465:
            with smtplib.SMTP(smtp["host"], port, timeout=30) as server:
                server.starttls(context=context_ssl)
                if smtp["username"] and smtp["password"]:
                    server.login(smtp["username"], smtp["password"])
                server.sendmail(envelope_from, email, msg.as_string())
        else:
            with smtplib.SMTP_SSL(smtp["host"], port, context=context_ssl, timeout=30) as server:
                if smtp["username"] and smtp["password"]:
                    server.login(smtp["username"], smtp["password"])
                server.sendmail(envelope_from, email, msg.as_string())

        where = " (local sandbox, not delivered to the recipient)" if smtp.get("sandbox") else ""
        logger.info(f"[email] Sent to {email}{where} | template={template_name}")
        return True
    except Exception as e:
        logger.error(f"[email] Failed to send to {email} | template={template_name} | error={e}")
        if _propagate_delivery_errors.get():
            raise
        return False


# ── Payroll module emails ───────────────────────────────────────────────────


def _resolve_payroll_send_identity(organization_id, db=None):
    """Per-org from-identity override from PayrollEmailSettings, if configured."""
    if not organization_id:
        return None, None
    try:
        from app.modules.payroll.mail.service import resolve_send_identity

        own_session = False
        if db is None:
            from app.database import SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            return resolve_send_identity(db, organization_id)
        finally:
            if own_session:
                db.close()
    except Exception as e:
        logger.warning(f"[email] Could not resolve payroll send identity for org={organization_id}: {e}")
        return None, None


def send_payslip_ready_email(
    email: str,
    employee_name: str,
    pay_period: str,
    organization_id=None,
    db=None,
    pdf_bytes: bytes = None,
    pdf_filename: str = None,
    access_url: str = None,
    access_expires: str = None,
) -> bool:
    # access_url: the employee's personal payslip link (Payslips phase 5);
    # the block is left out of the email when there is none.
    from_email, from_display_name = _resolve_payroll_send_identity(organization_id, db=db)
    attachments = [(pdf_filename or "payslip.pdf", pdf_bytes)] if pdf_bytes else None
    return send_approval_email(email, "payslip_ready.html", {
        "subject": f"Your Payslip is Ready — {pay_period} | Zoiko Payroll",
        "preheader": f"Your payslip for {pay_period} is ready.",
        "employee_name": employee_name,
        "pay_period": pay_period,
        # The copy only says "attached" when a PDF really is (generation can fail).
        "pdf_attached": bool(pdf_bytes),
        "access_url": access_url or "",
        "access_expires": access_expires or "",
    }, db=db, organization_id=organization_id, attachments=attachments,
        from_email_override=from_email, from_display_name_override=from_display_name)


def send_payslip_access_link_email(
    email: str,
    employee_name: str,
    access_url: str,
    expires_at_display: str,
    organization_id=None,
    db=None,
) -> bool:
    """A fresh personal payslip link sent by an administrator (Payslips
    phase 5). The link is never logged."""
    from_email, from_display_name = _resolve_payroll_send_identity(organization_id, db=db)
    return send_approval_email(email, "payslip_access_link.html", {
        "subject": "Your personal payslip link | Zoiko Payroll",
        "preheader": "View, download and acknowledge your payslips.",
        "heading": "Your payslips, one click away",
        "employee_name": employee_name,
        "expires_at": expires_at_display,
        "cta_url": access_url,
        "cta_label": "View my payslips",
    }, db=db, organization_id=organization_id,
        from_email_override=from_email, from_display_name_override=from_display_name)


# ── Employee payslip requests and payslip withdrawals (to the employee's own email) ──
# Every value is escaped here: names, messages and notes are typed by people,
# and _render_template substitutes values as-is.

def _employee_update_send(email: str, template: str, context: dict, rows, organization_id=None, db=None,
                          access_url: str = None, access_expires: str = None, accent: str = "") -> bool:
    if access_url:
        context.update({"cta_url": access_url, "cta_label": "View my payslips"})
        rows = list(rows) + [("Your link expires", access_expires or "")]
    context["details_panel"] = _details_rows(rows)
    return _payroll_send(email, template, context, organization_id=organization_id, db=db, accent=accent)


def send_payslip_request_received_email(
    email: str, employee_name: str, request_label: str, pay_period: str = "", message: str = "",
    organization_id=None, db=None, access_url: str = None, access_expires: str = None,
) -> bool:
    """Confirms to the employee that payroll received their payslip request."""
    rows = [("Request", request_label)]
    if pay_period:
        rows.append(("Payslip", pay_period))
    if message:
        rows.append(("Your message", message))
    return _employee_update_send(email, "payslip_request_received.html", {
        "subject": f"We received your request — {request_label} | Zoiko Payroll",
        "preheader": "Your payslip request was sent to the payroll team.",
        "heading": "Request received",
        "employee_name": _html.escape(employee_name or ""),
        "request_label": _html.escape(request_label or ""),
    }, rows, organization_id=organization_id, db=db, access_url=access_url, access_expires=access_expires)


_REQUEST_STATUS_LABELS = {"approved": "Approved", "rejected": "Rejected", "resolved": "Resolved"}


def send_payslip_request_update_email(
    email: str, employee_name: str, request_label: str, status: str, note: str = "", pay_period: str = "",
    organization_id=None, db=None, access_url: str = None, access_expires: str = None,
) -> bool:
    """Tells the employee payroll approved, rejected or resolved their request."""
    status_label = _REQUEST_STATUS_LABELS.get(status, (status or "").title())
    rows = [("Request", request_label), ("Status", status_label)]
    if pay_period:
        rows.append(("Payslip", pay_period))
    if note:
        rows.append(("Note from payroll", note))
    return _employee_update_send(email, "payslip_request_update.html", {
        "subject": f"Your request was {status_label.lower()} — {request_label} | Zoiko Payroll",
        "preheader": f"Payroll answered your request: {status_label}.",
        "heading": f"Request {status_label.lower()}",
        "employee_name": _html.escape(employee_name or ""),
        "request_label": _html.escape(request_label or ""),
        "status_label": _html.escape(status_label),
        "has_note": bool(note),
    }, rows, organization_id=organization_id, db=db, access_url=access_url, access_expires=access_expires,
        accent=PALETTE["warning"] if status == "rejected" else "")


def send_payslip_cancelled_email(
    email: str, employee_name: str, payslip_number: str, pay_period: str, reason: str,
    organization_id=None, db=None,
) -> bool:
    """Tells the employee a published payslip of theirs was withdrawn, and why.
    No link: the payslip is no longer on their page."""
    return _employee_update_send(email, "payslip_cancelled.html", {
        "subject": f"Your payslip for {pay_period} was withdrawn | Zoiko Payroll",
        "preheader": "A published payslip was withdrawn by your payroll team.",
        "heading": "Payslip withdrawn",
        "employee_name": _html.escape(employee_name or ""),
        "pay_period": _html.escape(pay_period or ""),
    }, [("Payslip number", payslip_number), ("Pay period", pay_period), ("Reason", reason)],
        organization_id=organization_id, db=db, accent=PALETTE["warning"])


def send_payroll_run_approved_email(
    email: str,
    employee_name: str,
    pay_period: str,
    organization_id=None,
    db=None,
) -> bool:
    from_email, from_display_name = _resolve_payroll_send_identity(organization_id, db=db)
    return send_approval_email(email, "payroll_run_approved.html", {
        "subject": f"Payroll Approved — {pay_period} | Zoiko Payroll",
        # Inbox preview line. No "heading" on purpose: this email opens with
        # the greeting (the shared wrapper only renders a heading if given).
        "preheader": f"Payroll for {pay_period} has been approved.",
        "employee_name": employee_name,
        "pay_period": pay_period,
        "accent_bar": PALETTE["success"],
    }, db=db, organization_id=organization_id,
        from_email_override=from_email, from_display_name_override=from_display_name)


def send_update_form_invite_email(
    email: str,
    employee_name: str,
    form_name: str,
    form_link: str,
    expires_at_display: str,
    organization_id=None,
    db=None,
) -> bool:
    from_email, from_display_name = _resolve_payroll_send_identity(organization_id, db=db)
    return send_approval_email(email, "update_form_invite.html", {
        "subject": f"{form_name} — Action Requested | Zoiko Payroll",
        "preheader": f"{form_name} needs your input.",
        "heading": "Action requested on your payroll details",
        "employee_name": employee_name,
        "form_name": form_name,
        "form_link": form_link,
        "expires_at": expires_at_display,
        "cta_url": form_link,
        "cta_label": "Fill Out Form",
    }, db=db, organization_id=organization_id,
        from_email_override=from_email, from_display_name_override=from_display_name)


_LEAVE_TYPE_LABELS = {
    "paid": "Paid Leave",
    "unpaid": "Unpaid Leave",
    "sick": "Sick Leave",
    "casual": "Casual Leave",
    "comp_off": "Compensatory Off",
    "compOff": "Compensatory Off",
    "other": "Other Leave",
}


def _send_leave_request_status_email(
    email: str,
    employee_name: str,
    status: str,
    leave_type: str,
    start_date: str,
    end_date: str,
    days: int,
    request_code: str,
    organization_id=None,
    db=None,
) -> bool:
    from_email, from_display_name = _resolve_payroll_send_identity(organization_id, db=db)
    approved = status == "approved"
    template_name = "leave_request_approved.html" if approved else "leave_request_rejected.html"
    action = "Approved" if approved else "Rejected"
    return send_approval_email(email, template_name, {
        "subject": f"Leave Request {action} — {request_code} | Zoiko Payroll",
        "preheader": f"Your leave request {request_code} has been {action.lower()}.",
        "employee_name": employee_name,
        "leave_type": _LEAVE_TYPE_LABELS.get(str(leave_type).lower(), str(leave_type) or "Leave"),
        "start_date": start_date,
        "end_date": end_date,
        "days": days,
        "plural": int(days or 0) != 1,
        "request_code": request_code,
        "accent_bar": PALETTE["success"] if approved else PALETTE["error"],
    }, db=db, organization_id=organization_id,
        from_email_override=from_email, from_display_name_override=from_display_name)


def send_leave_request_approved_email(
    email: str,
    employee_name: str,
    leave_type: str,
    start_date: str,
    end_date: str,
    days: int,
    request_code: str,
    organization_id=None,
    db=None,
) -> bool:
    return _send_leave_request_status_email(
        email, employee_name, "approved", leave_type, start_date, end_date, days, request_code,
        organization_id=organization_id, db=db,
    )


def send_leave_request_rejected_email(
    email: str,
    employee_name: str,
    leave_type: str,
    start_date: str,
    end_date: str,
    days: int,
    request_code: str,
    organization_id=None,
    db=None,
) -> bool:
    return _send_leave_request_status_email(
        email, employee_name, "rejected", leave_type, start_date, end_date, days, request_code,
        organization_id=organization_id, db=db,
    )


# ── Payroll-Core email templates (canonical blue/white, shared wrapper) ────
# All body-only fragments composed through _base_wrapper.html. Senders are
# best-effort: triggers call them inside their own try/except and log, so a
# failed notification never blocks the payroll action it reports.

def _payroll_send(
    email: str, template_name: str, context: dict, organization_id=None, db=None,
    accent: str = "",
) -> bool:
    if not email:
        return False
    from_email, from_display_name = _resolve_payroll_send_identity(organization_id, db=db)
    context.setdefault("accent_bar", accent)
    context.setdefault("support_email", "")
    return send_approval_email(email, template_name, context, db=db, organization_id=organization_id,
                               from_email_override=from_email, from_display_name_override=from_display_name)


def send_employee_created_email(
    email: str, employee_name: str, employee_code: str, department: str = "",
    designation: str = "", date_of_joining: str = "", organization_id=None, db=None,
) -> bool:
    return _payroll_send(email, "employee_created.html", {
        "subject": "Welcome to Zoiko Payroll | Zoiko Payroll",
        "preheader": "Your employee record is active in Zoiko Payroll.",
        "heading": "Welcome to Zoiko Payroll",
        "employee_name": employee_name,
        "details_panel": _details_rows([
            ("Employee code", employee_code),
            ("Department", department),
            ("Designation", designation),
            ("Date of joining", date_of_joining),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["success"])


def send_employee_deleted_email(
    email: str, employee_name: str, employee_code: str, organization_id=None, db=None,
) -> bool:
    return _payroll_send(email, "employee_deleted.html", {
        "subject": "Your payroll record was removed | Zoiko Payroll",
        "preheader": "Your employee record is no longer active in payroll.",
        "heading": "Employee record removed",
        "employee_name": employee_name,
        "details_panel": _details_rows([
            ("Employee code", employee_code),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["error"])


def send_employee_sensitive_fields_changed_email(
    email: str, employee_name: str, changes, organization_id=None, db=None,
) -> bool:
    return _payroll_send(email, "employee_sensitive_fields_changed.html", {
        "subject": "Your payroll details were updated | Zoiko Payroll",
        "preheader": "Sensitive payroll details on your employee record changed.",
        "heading": "Payroll details updated",
        "employee_name": employee_name,
        "details_panel": _change_cells(changes),
    }, organization_id=organization_id, db=db, accent=PALETTE["warning"])


def send_break_glass_access_notice_email(
    email: str, session_id: int, reason: str, starts_at: str, expires_at: str, organization_id=None, db=None,
) -> bool:
    """Immediate tenant notice of an emergency (break-glass) assisted-access
    session — sent to each active org admin when the second Super Admin
    approves it."""
    return _payroll_send(email, "privileged_access_break_glass.html", {
        "subject": "Emergency support access to your payroll workspace | Zoiko Payroll",
        "preheader": "Zoiko support was granted emergency access to your organisation.",
        "heading": "Emergency support access granted",
        "details_panel": _details_rows([
            ("Session", f"#{session_id}"),
            ("Reason given", reason),
            ("Access window (UTC)", f"{starts_at} – {expires_at}"),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["error"])


def send_payroll_run_created_email(
    org_email: str, pay_period: str, pay_date: str = "", run_code: str = "",
    employee_count: int = 0, organization_id=None, db=None,
) -> bool:
    cta = _frontend_base()
    return _payroll_send(org_email, "payroll_run_created.html", {
        "subject": f"Payroll run created — {pay_period} | Zoiko Payroll",
        "preheader": f"A new payroll run for {pay_period} was created.",
        "heading": "Payroll run created",
        "pay_period": pay_period,
        "cta_url": cta,
        "cta_label": "Review run",
        "details_panel": _details_rows([
            ("Pay period", pay_period),
            ("Pay date", pay_date),
            ("Run code", run_code),
            ("Employees", employee_count),
        ]),
    }, organization_id=organization_id, db=db)


def send_payroll_run_deleted_email(
    org_email: str, pay_period: str, run_code: str = "", organization_id=None, db=None,
) -> bool:
    return _payroll_send(org_email, "payroll_run_deleted.html", {
        "subject": f"Payroll run deleted — {pay_period} | Zoiko Payroll",
        "preheader": f"A draft payroll run for {pay_period} was deleted.",
        "heading": "Payroll run deleted",
        "pay_period": pay_period,
        "details_panel": _details_rows([
            ("Pay period", pay_period),
            ("Run code", run_code),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["warning"])


def send_payslip_deleted_email(
    email: str, employee_name: str, payslip_number: str, pay_period: str,
    organization_id=None, db=None,
) -> bool:
    return _payroll_send(email, "payslip_deleted.html", {
        "subject": f"A draft payslip was removed — {pay_period} | Zoiko Payroll",
        "preheader": "A canceled payslip on your record was removed.",
        "heading": "Draft payslip removed",
        "employee_name": employee_name,
        "pay_period": pay_period,
        "details_panel": _details_rows([
            ("Payslip number", payslip_number),
            ("Pay period", pay_period),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["warning"])


def send_leave_request_submitted_email(
    org_email: str, employee_name: str, leave_type: str, start_date: str, end_date: str,
    days: int, request_code: str, reason: str = "", organization_id=None, db=None,
) -> bool:
    cta = _frontend_base()
    leave_label = _LEAVE_TYPE_LABELS.get(str(leave_type).lower(), str(leave_type) or "Leave")
    return _payroll_send(org_email, "leave_request_submitted.html", {
        "subject": f"Leave request submitted — {request_code} | Zoiko Payroll",
        "preheader": f"{employee_name} submitted {leave_label} from {start_date} to {end_date}.",
        "heading": "Leave request submitted",
        "cta_url": cta,
        "cta_label": "Review request",
        "employee_name": employee_name,
        "leave_type": leave_label,
        "start_date": start_date,
        "end_date": end_date,
        "details_panel": _details_rows([
            ("Employee", employee_name),
            ("Leave type", leave_label),
            ("Dates", f"{start_date} to {end_date}"),
            ("Days", f"{days} day(s)"),
            ("Request code", request_code),
            ("Reason", reason or "—"),
        ]),
    }, organization_id=organization_id, db=db)


def send_elster_filing_status_email(
    org_email: str, status: str, transmission_type: str, period_start: str, period_end: str,
    blocked_reason: str = None, transferticket: str = None, organization_id=None, db=None,
) -> bool:
    """Status-accurate ELSTER notification: a QUEUED/TRANSMITTED/ACKNOWLEDGED
    row is a *submitted* filing; BLOCKED_EXTERNAL/REJECTED is a *blocked* one.
    The template variants never infer the outcome from intent — the product
    status decides which copy is true."""
    submitted = status in ("QUEUED", "TRANSMITTED", "ACKNOWLEDGED")
    template_name = "elster_filing_submitted.html" if submitted else "elster_filing_blocked.html"
    action = "submitted" if submitted else "blocked"
    context = {
        "subject": f"ELSTER filing {action} — {transmission_type} | Zoiko Payroll",
        "preheader": f"Your {transmission_type} ELSTER filing was {action}.",
        "heading": f"ELSTER filing {action}",
        "transmission_type": transmission_type,
        "period_start": period_start,
        "period_end": period_end,
        "status": status,
        "blocked_reason": blocked_reason or "",
        "transferticket": transferticket or "",
    }
    context["details_panel"] = _details_rows([
        ("Filing type", transmission_type),
        ("Period", f"{period_start} to {period_end}"),
        ("Status", status),
        ("Transfer ticket", transferticket or "—"),
        ("Reason", blocked_reason or "—"),
    ])
    accent = PALETTE["success"] if submitted else PALETTE["error"]
    return _payroll_send(org_email, template_name, context,
                         organization_id=organization_id, db=db, accent=accent)


def send_jurisdiction_pack_changed_email(
    org_email: str, pack_id: str, version: str, jurisdiction: str, changes,
    organization_id=None, db=None,
) -> bool:
    cta = _frontend_base()
    return _payroll_send(org_email, "jurisdiction_pack_changed.html", {
        "subject": f"Jurisdiction pack updated — {pack_id} v{version} | Zoiko Payroll",
        "preheader": f"Classification pack {pack_id} v{version} ({jurisdiction}) changed.",
        "heading": "Jurisdiction pack updated",
        "pack_id": pack_id,
        "version": version,
        "jurisdiction": jurisdiction,
        "cta_url": cta,
        "cta_label": "Review pack",
        "details_panel": _change_cells(changes),
    }, organization_id=organization_id, db=db, accent=PALETTE["warning"])


def send_organization_details_changed_email(
    org_email: str, changes, organization_id=None, db=None,
) -> bool:
    return _payroll_send(org_email, "organization_details_changed.html", {
        "subject": "Organization details updated | Zoiko Payroll",
        "preheader": "Registered organization details changed.",
        "heading": "Organization details updated",
        "details_panel": _change_cells(changes),
    }, organization_id=organization_id, db=db)


def send_report_generated_email(
    org_email: str, report_label: str, pay_period: str, report_id: int,
    template_version: str = "", organization_id=None, db=None,
) -> bool:
    cta = _frontend_base()
    return _payroll_send(org_email, "report_generated_ready.html", {
        "subject": f"Report ready — {report_label} | Zoiko Payroll",
        "preheader": f"{report_label} for {pay_period} was generated successfully.",
        "heading": "Report ready",
        "report_label": report_label,
        "pay_period": pay_period,
        "cta_url": cta,
        "cta_label": "View report",
        "details_panel": _details_rows([
            ("Report", report_label),
            ("Pay period", pay_period),
            ("Template version", template_version or "—"),
            ("Report ID", report_id),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["success"])


def send_report_generation_failed_email(
    org_email: str, report_label: str, pay_period: str, reason: str,
    organization_id=None, db=None,
) -> bool:
    return _payroll_send(org_email, "report_generation_failed.html", {
        "subject": f"Report generation failed — {report_label} | Zoiko Payroll",
        "preheader": f"{report_label} for {pay_period} could not be generated.",
        "heading": "Report generation failed",
        "report_label": report_label,
        "pay_period": pay_period,
        "details_panel": _details_rows([
            ("Report", report_label),
            ("Pay period", pay_period),
            ("Reason", reason or "Unknown error. Retry generation."),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["error"])


_BULK_OPERATION_WORDS = {"create": "import", "update": "update", "delete": "deletion"}


def send_bulk_employee_operation_summary_email(
    org_email: str, operation: str, succeeded_count: int, failures, employee_notice_line: str = "",
    organization_id=None, db=None,
) -> bool:
    """Catalog ID pending. One summary to the org contact address per bulk
    employee create/update/delete call (instead of N per-employee emails).
    `failures` is an iterable of (row label, reason) pairs; only the first 20
    are listed so a large failed import stays a readable email."""
    failures = list(failures or [])
    word = _BULK_OPERATION_WORDS.get(operation, operation)
    rows = [("Operation", f"Bulk employee {word}"), ("Succeeded", succeeded_count), ("Failed", len(failures))]
    rows += [(label, reason) for label, reason in failures[:20]]
    if len(failures) > 20:
        rows.append(("…", f"{len(failures) - 20} more failed row(s) not shown"))
    return _payroll_send(org_email, "bulk_employee_operation_summary.html", {
        "subject": f"Bulk employee {word} complete — {succeeded_count} succeeded, {len(failures)} failed | Zoiko Payroll",
        "preheader": f"Bulk employee {word}: {succeeded_count} succeeded, {len(failures)} failed.",
        "heading": f"Bulk employee {word} complete",
        "operation_word": word,
        "succeeded_count": succeeded_count,
        "failed_count": len(failures),
        "has_failures": bool(failures),
        "employee_notice_line": employee_notice_line or "Employees were not emailed individually for this operation.",
        "details_panel": _details_rows(rows),
    }, organization_id=organization_id, db=db,
        accent=PALETTE["warning"] if failures else PALETTE["success"])


def send_overtime_record_decision_email(
    email: str, employee_name: str, status: str, work_date: str, hours="",
    organization_id=None, db=None,
) -> bool:
    """Catalog ID pending (approval-decision family, same shape as leave
    approved/rejected). HR sign-off decision on a Germany overtime work
    record, sent to the employee whose hours were decided."""
    approved = status == "APPROVED"
    word = "approved" if approved else "not approved"
    return _payroll_send(email, "overtime_record_decision.html", {
        "subject": f"Overtime {word} — {work_date} | Zoiko Payroll",
        "preheader": f"Your recorded overtime for {work_date} was {word}.",
        "heading": f"Overtime {word}",
        "employee_name": employee_name,
        "work_date": work_date,
        "approved": approved,
        "rejected": not approved,
        "details_panel": _details_rows([
            ("Work date", work_date),
            ("Hours", hours),
            ("Decision", "Approved" if approved else "Rejected"),
        ]),
    }, organization_id=organization_id, db=db,
        accent=PALETTE["success"] if approved else PALETTE["error"])


# ── Enterprise / Policy / Forms / Organizations / Billing / Super-Admin emails ──
# Batch-2 canonical blue/white templates on the same shared wrapper. Senders are
# best-effort: triggers call them inside try/except and log, so a failed
# notification never blocks the underlying Enterprise/Policy/Form/Org action.

def _human_key(key, fallback):
    """CAPS_SNAKE or camelCase config key → a readable label. Fallback when
    empty, plus upper-CAPS -> Title casing for acronym-ish integration keys."""
    if not key:
        return fallback
    return re.sub(r"([a-z])([A-Z])", r"\1 \2", str(key).replace("_", " ")).title()


_FEATURE_LABELS = {
    "assist_seats": "Assist seats",
    "assist_ai_credits": "Assist AI credits",
    "storage_gb": "Storage",
    "api_requests": "API requests",
}


def _entitlement_feature_label(feature_key):
    if not feature_key:
        return "Requested feature"
    if feature_key in _FEATURE_LABELS:
        return _FEATURE_LABELS[feature_key]
    return _human_key(feature_key, "Requested feature")


def send_jurisdiction_added_email(org_email, country_label, country_code, organization_id=None, db=None):
    return _payroll_send(org_email, "jurisdiction_added.html", {
        "subject": f"Jurisdiction added — {country_label} | Zoiko Payroll",
        "preheader": f"{country_label} was added to Enterprise Payroll in draft.",
        "heading": "Jurisdiction added",
        "country_label": country_label,
        "details_panel": _details_rows([
            ("Country", country_label),
            ("Code", country_code),
            ("Status", "Draft"),
        ]),
    }, organization_id=organization_id, db=db)


def send_jurisdiction_config_updated_email(org_email, country_label, changes, status_note="", organization_id=None, db=None):
    return _payroll_send(org_email, "jurisdiction_config_updated.html", {
        "subject": f"Jurisdiction configuration updated — {country_label} | Zoiko Payroll",
        "preheader": f"Configuration for {country_label} changed.",
        "heading": "Configuration updated",
        "country_label": country_label,
        "status_note": status_note,
        "details_panel": _change_cells(changes),
    }, organization_id=organization_id, db=db, accent=PALETTE["cta"])


def send_jurisdiction_verified_email(org_email, country_label, active_switched=False, organization_id=None, db=None):
    return _payroll_send(org_email, "jurisdiction_verified.html", {
        "subject": f"Jurisdiction verified — {country_label} | Zoiko Payroll",
        "preheader": f"{country_label} verified and ready for production payroll.",
        "heading": "Jurisdiction verified",
        "country_label": country_label,
        "active_switched": active_switched,
        "details_panel": _details_rows([
            ("Country", country_label),
            ("Status", "Verified"),
            ("Ready for production payroll", "Yes"),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["success"])


def send_jurisdiction_removed_email(org_email, country_label, organization_id=None, db=None):
    return _payroll_send(org_email, "jurisdiction_removed.html", {
        "subject": f"Jurisdiction removed — {country_label} | Zoiko Payroll",
        "preheader": f"{country_label} was removed from Enterprise Payroll.",
        "heading": "Jurisdiction removed",
        "country_label": country_label,
        "details_panel": _details_rows([
            ("Country", country_label),
            ("Status", "Removed"),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["warning"])


def send_enterprise_activated_email(org_email, jurisdictions_label, organization_id=None, db=None):
    return _payroll_send(org_email, "enterprise_activated.html", {
        "subject": "Enterprise Payroll activated | Zoiko Payroll",
        "preheader": "Enterprise Payroll is active for your organization.",
        "heading": "Enterprise Payroll active",
        "jurisdictions_label": jurisdictions_label,
        "details_panel": _details_rows([
            ("Mode", "Enterprise"),
            ("Status", "Active"),
            ("Jurisdictions", jurisdictions_label),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["success"])


def send_enterprise_deactivated_email(org_email, organization_id=None, db=None):
    return _payroll_send(org_email, "enterprise_deactivated.html", {
        "subject": "Enterprise Payroll deactivated | Zoiko Payroll",
        "preheader": "Payroll reverted to Standard mode.",
        "heading": "Enterprise Payroll deactivated",
        "details_panel": _details_rows([
            ("Mode", "Standard"),
            ("Status", "Deactivated"),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["warning"])


def send_payroll_policy_changed_email(org_email, policy_name, changes, organization_id=None, db=None):
    return _payroll_send(org_email, "payroll_policy_changed.html", {
        "subject": f"Payroll policy changed — {policy_name} | Zoiko Payroll",
        "preheader": f"Settings on payroll policy {policy_name} changed.",
        "heading": "Payroll policy changed",
        "policy_name": policy_name,
        "details_panel": _change_cells(changes),
    }, organization_id=organization_id, db=db, accent=PALETTE["cta"])


def send_integration_status_changed_email(org_email, policy_name, provider_key, category, enabled, organization_id=None, db=None):
    provider_label = _human_key(provider_key, "Integration")
    category_label = _human_key(category, "Integration")
    return _payroll_send(org_email, "integration_status_changed.html", {
        "subject": f"Integration {'enabled' if enabled else 'disabled'} — {provider_label} | Zoiko Payroll",
        "preheader": f"{provider_label} integration was {'enabled' if enabled else 'disabled'} on {policy_name}.",
        "heading": f"Integration {'enabled' if enabled else 'disabled'}",
        "policy_name": policy_name,
        "provider_label": provider_label,
        "category_label": category_label,
        "enabled": enabled,
        "disabled": not enabled,
        "state_word": "enabled" if enabled else "disabled",
        "state_color": "15803d" if enabled else "5b7290",
        "details_panel": _details_rows([
            ("Provider", provider_label),
            ("Category", category_label),
            ("Policy", policy_name),
            ("Status", "Enabled" if enabled else "Disabled"),
        ]),
    }, organization_id=organization_id, db=db,
        accent=PALETTE["success"] if enabled else PALETTE["muted"])


def send_form_submission_approved_email(email, employee_name, form_name, organization_id=None, db=None):
    return _payroll_send(email, "form_submission_approved.html", {
        "subject": f"Submission approved — {form_name} | Zoiko Payroll",
        "preheader": f"Your {form_name} submission was approved.",
        "heading": "Submission approved",
        "employee_name": employee_name,
        "form_name": form_name,
    }, organization_id=organization_id, db=db, accent=PALETTE["success"])


def send_form_submission_rejected_email(email, employee_name, form_name, notes="", organization_id=None, db=None):
    return _payroll_send(email, "form_submission_rejected.html", {
        "subject": f"Submission rejected — {form_name} | Zoiko Payroll",
        "preheader": f"Your {form_name} submission was rejected.",
        "heading": "Submission rejected",
        "employee_name": employee_name,
        "form_name": form_name,
        "notes": notes or "",
    }, organization_id=organization_id, db=db, accent=PALETTE["error"])


def send_form_public_submission_confirmation_email(email, employee_name, form_name, organization_id=None, db=None):
    return _payroll_send(email, "form_public_submission_confirmation.html", {
        "subject": f"Form submitted — {form_name} | Zoiko Payroll",
        "preheader": f"Your response to {form_name} was submitted for review.",
        "heading": "Response submitted",
        "employee_name": employee_name,
        "form_name": form_name,
    }, organization_id=organization_id, db=db)


def send_assist_kill_switch_alert_email(enabled, toggled_by, db=None):
    """Internal ops alert for the Assist kill-switch. Recipient is resolved
    from backend settings only (the ops/support inbox or SMTP origin) — never
    a customer organization's admin — so a switch flip is announced on
    Zoiko's own channels, not any org's mailbox."""
    from app.config import settings

    recipient = settings.ASSIST_SUPPORT_EMAIL or settings.SMTP_FROM_EMAIL
    if not recipient:
        return False
    from datetime import datetime, timezone

    return send_approval_email(recipient, "assist_kill_switch_alert.html", {
        "subject": f"Assist kill-switch {'ENABLED' if enabled else 'DISABLED'} — ops alert | Zoiko Payroll",
        "preheader": f"Platform-wide Assist is {'suspended' if enabled else 'available again'}.",
        "heading": "Assist kill-switch",
        "enabled": enabled,
        "disabled": not enabled,
        "state_word": "enabled" if enabled else "disabled",
        "state_color": "b91c1c" if enabled else "15803d",
        "toggled_by": toggled_by or "a Zoiko Payroll operator",
        "timestamp": datetime.now(timezone.utc).strftime("%b %d, %Y at %H:%M UTC"),
    }, db=db, from_email_override=settings.SMTP_FROM_EMAIL,
        from_display_name_override="Zoiko Payroll Operations")


def send_organization_suspended_email(org_email, org_name, suspended, reason="", organization_id=None, db=None):
    return _payroll_send(org_email, "organization_suspended.html", {
        "subject": f"Organization {'suspended' if suspended else 'reactivated'} | Zoiko Payroll",
        "preheader": f"{org_name} is {'suspended' if suspended else 'reactivated'}.",
        "heading": f"Organization {'suspended' if suspended else 'reactivated'}",
        "org_name": org_name,
        "suspended": suspended,
        "restored": not suspended,
        "reason": reason or "",
    }, organization_id=organization_id, db=db,
        accent=PALETTE["error"] if suspended else PALETTE["success"])


def send_organization_deleted_email(org_email, org_name, organization_id=None, db=None):
    return _payroll_send(org_email, "organization_deleted.html", {
        "subject": f"Organization data deleted — {org_name} | Zoiko Payroll",
        "preheader": f"{org_name} and all of its data were deleted.",
        "heading": "Organization deleted",
        "org_name": org_name,
    }, organization_id=None, db=db, accent=PALETTE["warning"])


def send_entitlement_override_granted_email(org_email, feature_key, limit_value, reason, expires_at, organization_id=None, db=None):
    feature_label = _entitlement_feature_label(feature_key)
    limit_display = "Unlimited" if limit_value is None else str(limit_value)
    if hasattr(expires_at, "strftime"):
        expires_display = expires_at.strftime("%b %d, %Y")
    else:
        expires_display = str(expires_at or "—")
    return _payroll_send(org_email, "entitlement_override_granted.html", {
        "subject": f"Entitlement granted — {feature_label} | Zoiko Payroll",
        "preheader": f"An override for {feature_label} was granted to your organization.",
        "heading": "Entitlement granted",
        "feature_label": feature_label,
        "limit_display": limit_display,
        "details_panel": _details_rows([
            ("Feature", feature_label),
            ("Limit", limit_display),
            ("Reason", reason or "—"),
            ("Expires", expires_display),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["cta"])


def send_user_status_changed_email(email, user_name, is_active, organization_id=None, db=None):
    return _payroll_send(email, "user_status_changed.html", {
        "subject": f"Your account was {'deactivated' if not is_active else 'reactivated'} | Zoiko Payroll",
        "preheader": f"Your Zoiko Payroll account is {'deactivated' if not is_active else 'active'}.",
        "heading": "Account status changed",
        "user_name": user_name or "there",
        "deactivated": not is_active,
        "activated": is_active,
    }, organization_id=organization_id, db=db,
        accent=PALETTE["error"] if not is_active else PALETTE["success"])


def send_policy_assigned_to_organization_email(org_email, pack_label, version="", country_label="", organization_id=None, db=None):
    return _payroll_send(org_email, "policy_assigned_to_organization.html", {
        "subject": f"Compliance policy assigned — {pack_label} | Zoiko Payroll",
        "preheader": f"The compliance policy {pack_label} was assigned to your organization.",
        "heading": "Compliance policy assigned",
        "pack_label": pack_label,
        "version": version,
        "country_label": country_label,
        "details_panel": _details_rows([
            ("Policy", pack_label),
            ("Version", version or "—"),
            ("Country", country_label or "—"),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["cta"])


def send_organization_currency_changed_email(org_email, org_name, old_currency, new_currency, organization_id=None, db=None):
    return _payroll_send(org_email, "organization_currency_changed.html", {
        "subject": f"Organization currency changed — {old_currency or '—'} to {new_currency or '—'} | Zoiko Payroll",
        "preheader": f"The currency for {org_name} changed from {old_currency or '—'} to {new_currency or '—'}.",
        "heading": "Currency changed",
        "org_name": org_name,
        "old_currency": old_currency or "—",
        "new_currency": new_currency or "—",
        "details_panel": _details_rows([
            ("Organization", org_name),
            ("Previous currency", old_currency or "—"),
            ("New currency", new_currency or "—"),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["warning"])


# ── Auth / account emails ───────────────────────────────────────────────────

SECURITY_SENDER = "Zoiko Payroll Security"


def send_user_invite_email(
    email: str,
    first_name: str,
    invite_link: str,
    inviter_name: str = "",
    role_name: str = "Payroll Administrator",
    organization_name: str = "",
    expires_at_local: str = "",
    reference_id: str = "",
    organization_id=None,
    db=None,
) -> bool:
    """IAM-002 (Class P1): user invitation. organization_name/role_name/
    expires_at_local/reference_id are rendered explicitly — never relative
    expiry strings (§10)."""
    workspace = organization_name or _get_org_branding(organization_id, db=db).get("company_name", "your organization")
    return send_approval_email(email, "org_admin_invite.html", {
        "subject": "You have been invited to Zoiko Payroll",
        "preheader": f"Accept the invitation to access {workspace}.",
        "first_name": first_name,
        "inviter_name": inviter_name or "your administrator",
        "organization_name": workspace,
        "role_name": role_name,
        "expires_at_local": expires_at_local,
        "reference_id": reference_id,
        "action_url": invite_link,
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_org_admin_password_reset_email(
    email: str,
    first_name: str,
    reset_link: str,
    expires_at_local: str = "",
    reference_id: str = "",
    organization_id=None,
    db=None,
    admin_initiated: bool = False,
) -> bool:
    """IAM-007 (Class P1): password reset requested. `expires_at_local` must be
    an absolute date/time with named time zone, preformatted by the caller.

    admin_initiated=True renders the "a platform administrator reset this for
    you" copy variant (Super Admin forced reset) instead of "you requested
    this" — same template, same catalog ID, same single-use link."""
    return send_approval_email(email, "org_admin_password_reset.html", {
        "accent_bar": PALETTE["error"],
        "subject": (
            "A Zoiko Payroll administrator reset your password"
            if admin_initiated else "Reset your Zoiko Payroll password"
        ),
        "preheader": "Use the secure link only if you requested a reset.",
        "admin_initiated": admin_initiated,
        "self_requested": not admin_initiated,
        "first_name": first_name,
        "expires_at_local": expires_at_local,
        "reference_id": reference_id,
        "action_url": reset_link,
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_password_changed_email(
    email: str,
    first_name: str,
    changed_at_display: str,
    organization_id=None,
    db=None,
) -> bool:
    """IAM-008 (Class P1): self-service password changed while logged in.
    Pure notice — password is already changed, so no link/token, and per §07
    prohibited-in-email rules no old/new password and no undo link."""
    return send_approval_email(email, "password_changed.html", {
        "accent_bar": PALETTE["error"],
        "subject": "Your Zoiko Payroll password was changed",
        "preheader": "Your password was changed on your account.",
        "first_name": first_name,
        "changed_at_display": changed_at_display,
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_password_reset_self_service_email(
    email: str,
    first_name: str,
    changed_at_display: str,
    organization_id=None,
    db=None,
) -> bool:
    """Catalog ID pending — see auth/service.py governance note (Class P1):
    self-service random-password replacement. Same
    security-notice shape as IAM-008 — no link, no token."""
    return send_approval_email(email, "password_reset_self_service.html", {
        "accent_bar": PALETTE["error"],
        "subject": "Your Zoiko Payroll password was replaced",
        "preheader": "A new password was generated for your account.",
        "first_name": first_name,
        "changed_at_display": changed_at_display,
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_password_reset_completed_email(
    email: str,
    first_name: str,
    reset_at_display: str,
    organization_id=None,
    db=None,
) -> bool:
    """Catalog ID pending — see auth/service.py governance note (Class P1):
    a password reset (via reset link) just completed.
    Confirmation only — no link, contact support if this wasn't the owner."""
    return send_approval_email(email, "password_reset_completed.html", {
        "accent_bar": PALETTE["error"],
        "subject": "Your Zoiko Payroll password has been reset",
        "preheader": "Your password was successfully reset.",
        "first_name": first_name,
        "reset_at_display": reset_at_display,
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_role_changed_email(
    email: str,
    first_name: str,
    old_role_label: str,
    new_role_label: str,
    actor_name: str,
    changed_at_display: str,
    organization_id=None,
    db=None,
) -> bool:
    """Catalog ID pending — see auth/service.py governance note (Class P1):
    the affected user's role changed. Recipient is the
    affected user; broader admin-notify is a flagged follow-up, not built here."""
    return send_approval_email(email, "role_changed.html", {
        "subject": "Your Zoiko Payroll role has changed",
        "preheader": "Your access role changed.",
        "first_name": first_name,
        "old_role_label": old_role_label or "Unknown",
        "new_role_label": new_role_label or "Unknown",
        "actor_name": actor_name or "an organization administrator",
        "changed_at_display": changed_at_display,
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_account_deactivated_email(
    email: str,
    first_name: str,
    actor_name: str,
    deactivated_at_display: str,
    organization_id=None,
    db=None,
) -> bool:
    """Catalog ID pending — see auth/service.py governance note (Class P1):
    org-admin self-service deactivation notice. Sent to
    the deactivated user — their email is still a valid delivery target even
    though their account access is revoked (intended, not a bug)."""
    return send_approval_email(email, "account_deactivated.html", {
        "accent_bar": PALETTE["error"],
        "subject": "Your Zoiko Payroll account has been deactivated",
        "preheader": "Your account access was deactivated.",
        "first_name": first_name,
        "actor_name": actor_name or "an organization administrator",
        "deactivated_at_display": deactivated_at_display,
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_organization_access_added_email(
    email: str,
    first_name: str,
    organization_name: str,
    role_label: str,
    actor_name: str,
    added_at_display: str,
    organization_id=None,
    db=None,
) -> bool:
    """Catalog ID pending - see auth/service.py governance note (Class P1):
    multi-organization sign-in added an existing login to another
    organization. Notice only - no link, no password."""
    return send_approval_email(email, "organization_access_added.html", {
        "subject": f"You were added to {organization_name} on Zoiko Payroll",
        "preheader": "Your login now opens another organization.",
        "first_name": first_name,
        "organization_name": organization_name,
        "role_label": role_label or "Payroll Administrator",
        "actor_name": actor_name or "an organization administrator",
        "added_at_display": added_at_display,
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER)


def send_registration_received(email: str, org_name: str, db=None):
    return send_approval_email(email, "registration_received.html", {
        "subject": f"Registration Received — {org_name} | Zoiko Payroll",
        "organization_name": org_name,
    }, db=db)


def send_organization_created_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    reference_id: str = "",
    product_route: str = "standalone_payroll",
    plan_display_name: Optional[str] = None,
    setup_link: str = "",
    organization_id=None,
    db=None,
) -> bool:
    """COM-001 (Class P1): Organization account created notification.
    Sent only to the primary administrator upon organization creation.

    plan_display_name is the real BillingPlan.name (e.g. "Professional"),
    resolved by the caller from the plan_code the customer picked on
    RegisterPage.jsx — checkout hasn't happened yet at send time, so this
    is informational only, not a billing/entitlement source of truth.
    Previously this template received product_route ("standalone_payroll")
    and never rendered it at all — every plan's welcome email was
    byte-identical, naming no plan. None (unresolved code, or a trial/
    Enterprise path this parameter doesn't apply to) omits the line
    entirely rather than showing a blank or a raw code string."""
    from app.config import settings
    if not reference_id:
        import uuid
        reference_id = f"ORG-{uuid.uuid4().hex[:4].upper()}-INIT"
    if not setup_link:
        frontend_base = os.environ.get("ACTION_BASE_URL", "").rstrip("/") or settings.FRONTEND_URL.rstrip("/")
        setup_link = f"{frontend_base}/login"

    return send_approval_email(
        email,
        "org_created.html",
        {
            "subject": "Your Zoiko Payroll organization has been created",
            "preheader": "Complete administrative and security setup.",
            "heading": "Your Zoiko Payroll organization has been created",
            "recipient_first_name": recipient_first_name or "Admin",
            "organization_name": organization_name,
            "product_route": product_route,
            "plan_display_name": plan_display_name,
            "reference_id": reference_id,
            "cta_url": setup_link,
            "cta_label": "Begin organization setup",
        },
        db=db,
        organization_id=organization_id,
        from_display_name_override="Zoiko Payroll",
    )


def send_trial_organization_created_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    reference_id: str = "",
    evaluation_days: int = 30,
    evaluation_end_date: str = "",
    setup_link: str = "",
    organization_id=None,
    db=None,
) -> bool:
    """COM-003 (Class P1): 30-day Professional Evaluation workspace created.
    Sent only to the primary administrator upon evaluation signup
    (/auth/register-trial). States the evaluation terms explicitly."""
    from app.config import settings
    if not reference_id:
        import uuid
        reference_id = f"TRIAL-{uuid.uuid4().hex[:4].upper()}-INIT"
    if not setup_link:
        frontend_base = os.environ.get("ACTION_BASE_URL", "").rstrip("/") or settings.FRONTEND_URL.rstrip("/")
        setup_link = f"{frontend_base}/login"

    return send_approval_email(
        email,
        "trial_org_created.html",
        {
            "subject": "Your Zoiko Payroll 30-Day Evaluation has been created",
            "preheader": "Explore Zoiko Payroll free for 30 days.",
            "recipient_first_name": recipient_first_name or "Admin",
            "organization_name": organization_name,
            "evaluation_days": evaluation_days,
            "evaluation_end_date": evaluation_end_date,
            "reference_id": reference_id,
            "action_url": setup_link,
        },
        db=db,
        organization_id=organization_id,
        from_display_name_override="Zoiko Payroll",
    )


def resolve_super_admin_alert_recipients(db=None) -> list:
    """Active Super Admin addresses for platform alerts (ADM-001), falling
    back to the configured support inbox / SMTP origin when none exist."""
    from app.config import settings

    recipients = []
    if db is not None:
        try:
            from app.modules.auth.models import User, UserRole
            super_admins = db.query(User).filter(
                User.role == UserRole.SUPER_ADMIN,
                User.is_active == True,
            ).all()
            recipients = [u.email for u in super_admins if u.email]
        except Exception:
            # Genuinely unexpected (DB issue, a coding bug) — not "no Super
            # Admins exist yet" (an empty query result, handled below without
            # raising). Logged loudly so a real failure here isn't silently
            # indistinguishable from that routine case.
            logger.exception("[email] Failed querying Super Admins for notification")

    # Fallback to configured support email or SMTP from email if no Super Admins found
    if not recipients:
        fallback = settings.ASSIST_SUPPORT_EMAIL or settings.SMTP_FROM_EMAIL
        if fallback:
            recipients = [fallback]
    return recipients


def send_super_admin_org_created_notification_email(
    org: object,
    admin_user: object = None,
    reference_id: str = "",
    db=None,
    recipient_email: str = None,
) -> bool:
    """ADM-001: Operational alert sent to Super Admins whenever a new organization
    is created in the platform, containing complete organization and admin metadata.

    With recipient_email set, sends to that one address only — the audited
    path (communications.dispatch_email) fans out per recipient itself so
    every alert gets its own communication_events row. Without it, resolves
    and sends to every recipient (legacy direct-call behavior)."""
    from app.config import settings
    from datetime import datetime

    recipients = [recipient_email] if recipient_email else resolve_super_admin_alert_recipients(db)

    if not recipients:
        logger.warning("[email] No Super Admin recipients or fallback email configured; skipping org creation notification")
        return False

    if not reference_id:
        reference_id = f"ADM-ORG-{getattr(org, 'id', 0):04d}"

    frontend_base = os.environ.get("ACTION_BASE_URL", "").rstrip("/") or settings.FRONTEND_URL.rstrip("/")
    action_url = f"{frontend_base}/super-admin/organizations"

    # Format location summary
    location_parts = [p for p in [getattr(org, "city", None), getattr(org, "state", None), getattr(org, "country", None)] if p]
    location_summary = ", ".join(location_parts) if location_parts else ""

    created_at = getattr(org, "created_at", None)
    created_at_display = created_at.strftime("%d %b %Y, %H:%M UTC") if created_at else datetime.utcnow().strftime("%d %b %Y, %H:%M UTC")

    context = {
        "subject": f"Zoiko Payroll: New Organization Created — {getattr(org, 'organization_name', 'Org')}",
        "preheader": f"New organization {getattr(org, 'organization_name', '')} ({getattr(org, 'organization_code', '')}) created.",
        "organization_name": getattr(org, "organization_name", ""),
        "organization_code": getattr(org, "organization_code", ""),
        "admin_name": f"{getattr(admin_user, 'first_name', '')} {getattr(admin_user, 'last_name', '')}".strip() if admin_user else "",
        "admin_email": getattr(admin_user, "email", None) or getattr(org, "email", ""),
        "admin_phone": getattr(admin_user, "phone", None) or getattr(org, "phone", ""),
        "country": getattr(org, "country", ""),
        "industry": getattr(org, "industry", ""),
        "company_type": getattr(org, "company_type", ""),
        "tax_no": getattr(org, "tax_no", "") or getattr(org, "registration_number", ""),
        "location_summary": location_summary,
        "created_at_display": created_at_display,
        "reference_id": reference_id,
        "action_url": action_url,
    }

    success = True
    for recipient_email in recipients:
        ok = send_approval_email(
            recipient_email,
            "super_admin_org_created.html",
            context,
            db=db,
            organization_id=getattr(org, "id", None),
            from_display_name_override="Zoiko Payroll",
        )
        if not ok:
            success = False
    return success




# ── Assist handoff (support escalation) emails ──────────────────────────────

_HANDOFF_DESTINATION_LABELS = {
    "PAYROLL_SUPPORT": "Payroll Support",
    "COMPLIANCE_LOCAL_PAYROLL": "Compliance",
}


def send_handoff_confirmation_email(
    email: str,
    requester_name: str,
    case_id: str,
    summary: str,
    destination: str,
    sla_reference: str = "",
    organization_id=None,
    db=None,
) -> bool:
    """Sent to the user who escalated a chat conversation, confirming the
    case was filed and giving them a reference to follow up with."""
    from app.config import settings

    destination_label = _HANDOFF_DESTINATION_LABELS.get(destination, destination.replace("_", " ").title())
    context = {
        "subject": f"Support request received — {case_id} | Zoiko Payroll Assist",
        "preheader": "Your support case was filed and is being reviewed.",
        "heading": "Your support request was received",
        "requester_name": requester_name or "there",
        "case_id": case_id,
        "summary": summary,
        "destination_label": destination_label,
        "sla_reference": sla_reference,
    }
    # Only override the org's own branding-resolved Reply-To when a
    # dedicated support inbox is actually configured — an explicit None/""
    # here would otherwise blank out that default, not just leave it alone.
    if settings.ASSIST_SUPPORT_EMAIL:
        context["support_email"] = settings.ASSIST_SUPPORT_EMAIL
    return send_approval_email(email, "assist_handoff_confirmation.html", context, db=db, organization_id=organization_id)


def send_handoff_support_notification_email(
    requester_name: str,
    requester_email: str,
    case_id: str,
    summary: str,
    destination: str,
    reason_code: str,
    organization_id=None,
    db=None,
) -> bool:
    """Sent to the support-team inbox whenever a chat conversation is
    escalated. Falls back to SMTP_FROM_EMAIL if ASSIST_SUPPORT_EMAIL isn't
    configured, so this works as soon as SMTP is set up."""
    from app.config import settings

    support_email = settings.ASSIST_SUPPORT_EMAIL or settings.SMTP_FROM_EMAIL
    if not support_email:
        logger.warning(f"[email] No support-team inbox configured; skipping handoff notification for case {case_id}")
        return False

    destination_label = _HANDOFF_DESTINATION_LABELS.get(destination, destination.replace("_", " ").title())
    reason_label = reason_code.replace("_", " ").title() if reason_code else "Not specified"
    return send_approval_email(support_email, "assist_handoff_support_notification.html", {
        "subject": f"[Assist] New {destination_label} case — {case_id}",
        "preheader": f"New {destination_label} case {case_id} needs follow-up.",
        "requester_name": requester_name or "Unknown user",
        "requester_email": requester_email or "",
        "case_id": case_id,
        "summary": summary,
        "destination_label": destination_label,
        "reason_label": reason_label,
        "support_email": requester_email or None,
    }, db=db, organization_id=organization_id, from_display_name_override="Zoiko Payroll Assist")


def send_employee_welcome_email(
    email: str,
    employee_name: str,
    login_url: str = "",
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "welcome.html", {
        "subject": f"Welcome to {{{{company_name}}}} — Your Account Is Ready",
        "preheader": "Your Zoiko Payroll account is ready.",
        "employee_name": employee_name,
        "login_url": login_url,
    }, db=db, organization_id=organization_id)


# ── JIT Support Access (ZP-PRIV Part D) ──────────────────────────────────────
# None of these ever carries a password or a username: the operator reads the
# temporary login on their Support Access page only.

def send_support_access_request_email(
    email: str, grant_id: int, reason: str, ticket_reference: str, minutes: int, scope_label: str,
    organization_id=None, db=None,
) -> bool:
    return _payroll_send(email, "support_access_request.html", {
        "subject": "Platform support is asking for temporary access | Zoiko Payroll",
        "preheader": "Approve or decline a temporary, read-only support access request.",
        "heading": "Support access request",
        "cta_url": f"{_frontend_base()}/organization-admin/support-access?grant={grant_id}",
        "cta_label": "Approve or decline",
        "details_panel": _details_rows([
            ("Requested by", "Platform support"),
            ("Reason", reason),
            ("Ticket", ticket_reference),
            ("Duration", f"{minutes} minutes"),
            ("Scope", scope_label),
        ]),
    }, organization_id=organization_id, db=db)


def send_support_access_ready_email(email: str, grant_id: int, organization_name: str, db=None) -> bool:
    return _payroll_send(email, "support_access_ready.html", {
        "subject": "Your support access is approved — start it within 60 minutes | Zoiko Payroll",
        "preheader": "Press Start session on the Support Access page within 60 minutes.",
        "heading": "Support access approved",
        "cta_url": f"{_frontend_base()}/super-admin/support-access?tab=mine",
        "cta_label": "Open Support Access",
        "details_panel": _details_rows([
            ("Request", f"#{grant_id}"),
            ("Organization", organization_name),
        ]),
    }, db=db)


def send_support_access_break_glass_email(
    email: str, grant_id: int, incident_reference: str, reason: str, starts_at: str, expires_at: str,
    organization_id=None, db=None,
) -> bool:
    return _payroll_send(email, "support_access_break_glass.html", {
        "subject": "Emergency support access to your payroll workspace | Zoiko Payroll",
        "preheader": "Zoiko Platform Security opened emergency read-only access to your organisation.",
        "heading": "Emergency support access opened",
        "cta_url": f"{_frontend_base()}/organization-admin/support-access",
        "cta_label": "Review or revoke",
        "details_panel": _details_rows([
            ("Access", f"#{grant_id}"),
            ("Incident", incident_reference),
            ("Reason given", reason),
            ("Access window (UTC)", f"{starts_at} - {expires_at}"),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["error"])


def send_security_alert_email(email: str, rule_key: str, severity: str, summary: str, db=None) -> bool:
    """ZP-PRIV E03: security alert to the platform security mailbox. The
    summary carries ids and counts only, never personal data."""
    return _payroll_send(email, "security_alert.html", {
        "subject": f"[{severity.upper()}] Security alert: {rule_key} | Zoiko Payroll",
        "preheader": "A platform security rule fired.",
        "heading": "Security alert",
        "cta_url": f"{_frontend_base()}/super-admin/alerts",
        "cta_label": "Open Alerts",
        "details_panel": _details_rows([("Rule", rule_key), ("Severity", severity), ("Summary", summary)]),
    }, db=db, accent=PALETTE["error"])


def send_pack_expiry_alert_email(email: str, alerts: list, db=None) -> bool:
    """Internal compliance-ops digest: statutory packs inside their warning window with no Active successor. Pack and country
    names and dates only; no tenant or worker data."""
    return _payroll_send(email, "security_alert.html", {
        "subject": f"Statutory pack needs a successor: {len(alerts)} country(ies) | Zoiko Payroll",
        "preheader": "A statutory pack ends soon and no Active successor exists.",
        "heading": "Statutory pack successor needed",
        "cta_url": f"{_frontend_base()}/super-admin/compliance",
        "cta_label": "Open Compliance",
        "details_panel": _details_rows([(f"{a['countryName']} ({a['country']})", a["message"]) for a in alerts]),
    }, db=db, accent=PALETTE["error"])


# ── Billing emails (BIL-001..004) ───────────────────────────────────────────
# Subscription money is shown in the currency Stripe actually charged —
# never the organization's payroll currency.

BILLING_SENDER = "Zoiko Payroll Billing"
_INVOICE_PDF_MAX_BYTES = 10 * 1024 * 1024


def _billing_send(email: str, template_name: str, context: dict, organization_id=None, db=None,
                  accent: str = "", attachments=None) -> bool:
    if not email:
        return False
    context.setdefault("accent_bar", accent)
    context.setdefault("support_email", "")
    context.setdefault("issuer_footer", _issuer_footer(db))
    return send_approval_email(email, template_name, context, db=db, organization_id=organization_id,
                               attachments=attachments, from_display_name_override=BILLING_SENDER)


def _issuer_footer(db) -> str:
    """Billing emails' footer line: the issuing entity setting (legal name, address, tax id). Empty when not configured,
    so nothing is invented."""
    try:
        from app.modules.billing import issuing_entity

        own = db is None
        if own:
            from app.database import SessionLocal
            db = SessionLocal()
        try:
            entity = issuing_entity.get_entity(db)
        finally:
            if own:
                db.close()
        return _html.escape(" | ".join(issuing_entity.seller_lines(entity))) if entity else ""
    except Exception:  # noqa: BLE001
        logger.exception("[email] could not read the issuing entity for the footer")
        return ""


def send_billing_lifecycle_email(
    email: str, subject: str, heading: str, intro: str, rows, cta_label: str = "Open Subscription & Billing",
    accent: str = "", organization_id=None, db=None, attachments=None,
) -> bool:
    """BIL-011..BIL-018: the one template behind the billing lifecycle emails (billing_lifecycle.html)."""
    return _billing_send(email, "billing_lifecycle.html", {
        "subject": subject,
        "preheader": intro[:120],
        "heading": heading,
        "intro": _html.escape(intro),
        "cta_url": _subscription_url(),
        "cta_label": cta_label,
        "details_panel": _details_rows(rows),
    }, organization_id=organization_id, db=db, accent=PALETTE.get(accent, accent), attachments=attachments)


def _subscription_url() -> str:
    return f"{_frontend_base()}/organization-admin/subscription"


def fetch_invoice_pdf(url: str) -> Optional[bytes]:
    """Download Stripe's invoice PDF (a public, unguessable link) for
    attaching. None on any failure: the email then carries the link only."""
    if not url or not url.startswith("https://"):
        return None
    import urllib.request

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ZoikoPayroll-Billing/1.0"})
        tls = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(req, timeout=20, context=tls) as resp:
            data = resp.read(_INVOICE_PDF_MAX_BYTES + 1)
        if len(data) > _INVOICE_PDF_MAX_BYTES or not data.startswith(b"%PDF"):
            logger.warning("[email] Invoice PDF from Stripe was not a usable PDF; sending the link only")
            return None
        return data
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[email] Could not download invoice PDF ({type(exc).__name__}); sending the link only")
        return None


def send_payment_succeeded_email(
    email: str, organization_name: str, plan_name: str, amount_display: str, transaction_id: str,
    paid_at: str, invoice_number: str = "", receipt_url: str = "", organization_id=None, db=None,
    invoice_pdf_url: str = "",
) -> bool:
    """BIL-001: payment receipt (amount, currency, plan, transaction ID, date). Stripe's paid-invoice PDF is attached
    as the receipt when it downloads; the link is always there."""
    pdf = fetch_invoice_pdf(invoice_pdf_url) if invoice_pdf_url else None
    safe_number = re.sub(r"[^A-Za-z0-9_-]", "", invoice_number or "") or "receipt"
    return _billing_send(email, "payment_succeeded.html", {
        "subject": f"Payment received — {amount_display} | Zoiko Payroll",
        "preheader": f"Your {plan_name} plan payment was successful.",
        "heading": "Payment successful",
        "organization_name": organization_name,
        "plan_name": plan_name,
        "amount_display": amount_display,
        "cta_url": receipt_url or _subscription_url(),
        "cta_label": "View receipt" if receipt_url else "Open Subscription & Billing",
        "details_panel": _details_rows([
            ("Organization", organization_name),
            ("Plan", plan_name),
            ("Amount paid", amount_display),
            ("Transaction ID", transaction_id or "—"),
            ("Invoice", invoice_number or "—"),
            ("Date (UTC)", paid_at),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["success"],
        attachments=[(f"Receipt-{safe_number}.pdf", pdf)] if pdf else None)


def send_invoice_email(
    email: str, organization_name: str, plan_name: str, invoice_number: str, amount_display: str,
    issued_at: str, status_label: str = "paid", period_label: str = "", invoice_pdf_url: str = "",
    hosted_invoice_url: str = "", attach_pdf: bool = True, organization_id=None, db=None,
) -> bool:
    """BIL-002: the invoice, attached as a PDF when Stripe's copy downloads,
    and always linked."""
    pdf = fetch_invoice_pdf(invoice_pdf_url) if attach_pdf else None
    safe_number = re.sub(r"[^A-Za-z0-9_-]", "", invoice_number or "") or "invoice"
    return _billing_send(email, "invoice_issued.html", {
        "subject": f"Invoice {invoice_number} — {amount_display} | Zoiko Payroll",
        "preheader": f"Invoice {invoice_number} for your {plan_name} plan.",
        "heading": f"Invoice {invoice_number}",
        "organization_name": organization_name,
        "plan_name": plan_name,
        "invoice_number": invoice_number,
        "invoice_state": status_label,
        "pdf_attached": bool(pdf),
        "invoice_pdf_url": invoice_pdf_url,
        "cta_url": hosted_invoice_url or _subscription_url(),
        "cta_label": "View invoice online" if hosted_invoice_url else "Open Subscription & Billing",
        "details_panel": _details_rows([
            ("Invoice number", invoice_number),
            ("Organization", organization_name),
            ("Plan", plan_name),
            ("Billing period", period_label or "—"),
            ("Total", amount_display),
            ("Status", status_label.capitalize()),
            ("Issued (UTC)", issued_at),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["cta"],
        attachments=[(f"{safe_number}.pdf", pdf)] if pdf else None)


def send_payment_failed_email(
    email: str, organization_name: str, plan_name: str, amount_display: str, invoice_number: str = "",
    failure_reason: str = "", retry_url: str = "", next_attempt: str = "", organization_id=None, db=None,
) -> bool:
    """BIL-003: payment failed, with a retry link (Stripe's hosted invoice
    page, where the customer can pay or change card)."""
    return _billing_send(email, "payment_failed.html", {
        "subject": f"Payment failed — action needed for {organization_name} | Zoiko Payroll",
        "preheader": f"We could not collect {amount_display} for your {plan_name} plan.",
        "heading": "Payment failed",
        "organization_name": organization_name,
        "plan_name": plan_name,
        "amount_display": amount_display,
        "next_attempt": next_attempt,
        "cta_url": retry_url or _subscription_url(),
        "cta_label": "Retry payment",
        "details_panel": _details_rows([
            ("Organization", organization_name),
            ("Plan", plan_name),
            ("Amount due", amount_display),
            ("Invoice", invoice_number or "—"),
            ("Reason", failure_reason or "The card issuer declined the charge."),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["error"])


def send_dunning_notice_email(
    email: str, organization_name: str, plan_name: str, subject: str, heading: str, intro: str,
    consequence: str = "", organization_id=None, db=None,
) -> bool:
    """BIL-010: dunning reminder / pre-restriction warning / restriction notice."""
    from app.modules.billing import dunning_notice_copy as _copy
    return _billing_send(email, "dunning_notice.html", {
        "draft_footer": _copy.EMAIL_FOOTER_DRAFT if _copy.DRAFT else "",
        "subject": f"{subject} — {organization_name} | Zoiko Payroll",
        "preheader": intro[:120],
        "heading": heading,
        "organization_name": organization_name,
        "plan_name": plan_name,
        "intro": intro,
        "consequence": consequence,
        "cta_url": _subscription_url(),
        "cta_label": "Pay or update payment method",
        "details_panel": _details_rows([("Organization", organization_name), ("Plan", plan_name)]),
    }, organization_id=organization_id, db=db, accent=PALETTE["error"])


def send_subscription_renewal_reminder_email(
    email: str, organization_name: str, plan_name: str, amount_display: str, renewal_date: str,
    organization_id=None, db=None,
) -> bool:
    """BIL-004: upcoming renewal (Stripe invoice.upcoming)."""
    return _billing_send(email, "subscription_renewal_reminder.html", {
        "subject": f"Your {plan_name} plan renews on {renewal_date} | Zoiko Payroll",
        "preheader": f"Expected charge: {amount_display}.",
        "heading": "Upcoming renewal",
        "organization_name": organization_name,
        "plan_name": plan_name,
        "amount_display": amount_display,
        "renewal_date": renewal_date,
        "cta_url": _subscription_url(),
        "cta_label": "Manage subscription",
        "details_panel": _details_rows([
            ("Organization", organization_name),
            ("Plan", plan_name),
            ("Renewal date", renewal_date),
            ("Expected charge", amount_display),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["warning"])


def send_trial_ending_email(
    email: str, organization_name: str, effective_plan_name: str, trial_end_date: str, days_left: int,
    scheduled_plan_name: str = "", scheduled_price_display: str = "", organization_id=None, db=None,
) -> bool:
    """BIL-005: the free trial ends soon. States what the org has now (the
    effective plan, Core) and what starts at the first charge (the scheduled
    plan), both from billing/plan_resolver.py."""
    when = "tomorrow" if days_left == 1 else f"in {days_left} days"
    next_step = (
        f"Add a card before {trial_end_date} and {scheduled_plan_name} starts then"
        + (f" at {scheduled_price_display}/month." if scheduled_price_display else ".")
        if scheduled_plan_name else f"Choose a plan before {trial_end_date} to keep running payroll."
    )
    return _billing_send(email, "trial_ending_reminder.html", {
        "subject": f"Your free trial ends {when} ({trial_end_date}) | Zoiko Payroll",
        "preheader": next_step,
        "heading": "Your free trial is ending",
        "organization_name": organization_name,
        "effective_plan_name": effective_plan_name,
        "trial_end_date": trial_end_date,
        "when": when,
        "next_step": next_step,
        "cta_url": _subscription_url(),
        "cta_label": "Choose your plan",
        "details_panel": _details_rows([
            ("Organization", organization_name),
            ("During the trial", f"{effective_plan_name} features"),
            ("Trial ends (UTC)", trial_end_date),
            ("Scheduled plan", f"{scheduled_plan_name}" + (f" — {scheduled_price_display}/month" if scheduled_price_display else "")
             if scheduled_plan_name else "Not chosen yet"),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["warning"])


def send_order_form_issued_email(
    email: str, organization_name: str, document_number: str, contract_reference: str, term_label: str,
    amount_display: str, pdf_bytes: Optional[bytes] = None, organization_id=None, db=None,
) -> bool:
    """BIL-006: the Enterprise order form document (Zoiko-numbered PDF attached)."""
    return _billing_send(email, "order_form_issued.html", {
        "subject": f"Order form {document_number} — {organization_name} | Zoiko Payroll",
        "preheader": f"Your Enterprise order form {contract_reference} is on file.",
        "heading": f"Order form {document_number}",
        "organization_name": organization_name,
        "document_number": document_number,
        "contract_reference": contract_reference,
        "pdf_attached": bool(pdf_bytes),
        "cta_url": _subscription_url(),
        "cta_label": "Open Subscription & Billing",
        "details_panel": _details_rows([
            ("Document", document_number),
            ("Contract reference", contract_reference),
            ("Organization", organization_name),
            ("Term", term_label),
            ("Amount", amount_display),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["cta"],
        attachments=[(f"{document_number}.pdf", pdf_bytes)] if pdf_bytes else None)


def send_contract_invoice_email(
    email: str, organization_name: str, document_number: str, contract_reference: str, amount_display: str,
    status_label: str = "open", pdf_bytes: Optional[bytes] = None, organization_id=None, db=None,
) -> bool:
    """BIL-008: an invoice for an Enterprise contract period (ZP-INV PDF attached)."""
    return _billing_send(email, "contract_invoice_issued.html", {
        "subject": f"Invoice {document_number} — {amount_display} | Zoiko Payroll",
        "preheader": f"Invoice {document_number} for contract {contract_reference}.",
        "heading": f"Invoice {document_number}",
        "organization_name": organization_name,
        "document_number": document_number,
        "contract_reference": contract_reference,
        "amount_display": amount_display,
        "pdf_attached": bool(pdf_bytes),
        "cta_url": _subscription_url(),
        "cta_label": "Open Subscription & Billing",
        "details_panel": _details_rows([
            ("Invoice", document_number),
            ("Contract reference", contract_reference),
            ("Organization", organization_name),
            ("Amount", amount_display),
            ("Status", status_label),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["cta"],
        attachments=[(f"{document_number}.pdf", pdf_bytes)] if pdf_bytes else None)


def send_payment_receipt_email(
    email: str, organization_name: str, document_number: str, invoice_number: str, amount_display: str,
    paid_on: str = "", pdf_bytes: Optional[bytes] = None, organization_id=None, db=None,
) -> bool:
    """E7: receipt (ZP-RCT PDF attached) for an invoice a Super Admin recorded as paid."""
    return _billing_send(email, "contract_invoice_issued.html", {
        "subject": f"Receipt {document_number} — {amount_display} | Zoiko Payroll",
        "preheader": f"We received your payment for invoice {invoice_number}.",
        "heading": f"Receipt {document_number}",
        "organization_name": organization_name,
        "document_number": document_number,
        "contract_reference": invoice_number,
        "amount_display": amount_display,
        "pdf_attached": bool(pdf_bytes),
        "cta_url": _subscription_url(),
        "cta_label": "Open Subscription & Billing",
        "details_panel": _details_rows([
            ("Receipt", document_number), ("Invoice", invoice_number), ("Organization", organization_name),
            ("Amount paid", amount_display), ("Paid on", paid_on),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["cta"],
        attachments=[(f"{document_number}.pdf", pdf_bytes)] if pdf_bytes else None)


def send_contract_expiring_email(
    email: str, organization_name: str, contract_reference: str, term_end_label: str, days_left: int,
    audience: str = "customer", organization_id=None, db=None,
) -> bool:
    """BIL-009: an Enterprise contract ends in `days_left` days. The customer
    copy asks them to talk to Zoiko about renewal; the Zoiko copy (Super
    Admins) asks them to follow up and links to Order Forms."""
    when = "today" if days_left == 0 else ("tomorrow" if days_left == 1 else f"in {days_left} days")
    internal = audience == "zoiko"
    return _billing_send(email, "contract_expiring.html", {
        "subject": (f"Contract {contract_reference} for {organization_name} ends {when}"
                    if internal else f"Your Zoiko Payroll contract ends {when} ({term_end_label})")
                   + " | Zoiko Payroll",
        "preheader": f"Contract {contract_reference} ends on {term_end_label}.",
        "heading": f"Contract ends {when}",
        "organization_name": organization_name,
        "contract_reference": contract_reference,
        "term_end_label": term_end_label,
        "when": when,
        "internal": internal,
        "customer": not internal,
        "cta_url": f"{_frontend_base()}/super-admin/order-forms" if internal else _subscription_url(),
        "cta_label": "Open Order Forms" if internal else "Open Subscription & Billing",
        "details_panel": _details_rows([
            ("Organization", organization_name),
            ("Contract reference", contract_reference),
            ("Term ends", term_end_label),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["warning"])


def send_credit_note_issued_email(
    email: str, organization_name: str, document_number: str, amount_display: str, reason: str,
    reference: str = "", pdf_bytes: Optional[bytes] = None, organization_id=None, db=None,
) -> bool:
    """BIL-007: a credit note (Zoiko-numbered PDF attached)."""
    return _billing_send(email, "credit_note_issued.html", {
        "subject": f"Credit note {document_number} — {amount_display} | Zoiko Payroll",
        "preheader": f"A credit of {amount_display} was issued to {organization_name}.",
        "heading": f"Credit note {document_number}",
        "organization_name": organization_name,
        "document_number": document_number,
        "amount_display": amount_display,
        "pdf_attached": bool(pdf_bytes),
        "cta_url": _subscription_url(),
        "cta_label": "Open Subscription & Billing",
        "details_panel": _details_rows([
            ("Credit note", document_number),
            ("Organization", organization_name),
            ("Amount", amount_display),
            ("Reason", reason or "—"),
            ("Against", reference or "—"),
        ]),
    }, organization_id=organization_id, db=db, accent=PALETTE["cta"],
        attachments=[(f"{document_number}.pdf", pdf_bytes)] if pdf_bytes else None)


def email_delivery_problems(db=None) -> list:
    """Configuration problems that stop email reaching real inboxes: names
    and causes only, never values. Shown at startup and on the email logs."""
    from app.config import settings as _cfg

    problems = []
    smtp = _get_smtp_settings(db=db)
    if not str(smtp.get("host") or "").strip():
        problems.append("SMTP_HOST is not set: emails are only logged, never sent.")
    mode = outbound.delivery_mode()
    if mode != outbound.PRODUCTION_LIKE:
        problems.append(
            f"Outbound email is blocked: this server runs in {mode} mode. Set ENVIRONMENT=production "
            "in the process environment and DEBUG=false in backend/.env."
        )
    sender = str(smtp.get("from_email") or "").strip().lower()
    domain = sender.rsplit("@", 1)[-1] if "@" in sender else ""
    if not domain or domain.endswith((".example", ".invalid", ".test", ".local", "localhost")):
        problems.append(
            "SMTP_FROM_EMAIL is not on a real, verified sending domain (SPF, DKIM and DMARC "
            "records required): mail will be rejected or land in spam."
        )
    if getattr(_cfg, "STAGING_MODE", False) and getattr(_cfg, "STAGING_SANDBOX_EMAIL", ""):
        problems.append("STAGING_MODE is on: every email is redirected to STAGING_SANDBOX_EMAIL.")
    return problems
