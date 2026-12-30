"""
tests/test_email_branding.py
----------------------------
Organization-first email branding (email_service._apply_brand +
_base_wrapper.html):

  - an email an organization sends to its own people leads with that
    organization: its JPG logo embedded inline (cid:org-logo), or its name
    when the logo is an SVG, missing or unreadable; Zoiko Payroll then only
    appears as a small "Powered by" mark in the footer;
  - emails Zoiko itself sends (billing, security, sign-up, platform alerts)
    keep the Zoiko Payroll header, even when they concern an organization;
  - one theme: every template is a body fragment of the shared wrapper.

No database: branding and object storage are stubbed; smtplib is faked.
"""

import email
import io
import re
from datetime import datetime

import pytest

from app.services import email_service

ORG_CID = f"cid:{email_service.ORG_LOGO_CID}"
ZOIKO_CID = f"cid:{email_service.LOGO_CID}"
_IMG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)


class _WireSMTP:
    messages = []

    def __init__(self, host, port, timeout=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, username, password):
        pass

    def sendmail(self, from_addr, to_addr, message):
        _WireSMTP.messages.append(email.message_from_string(message))


@pytest.fixture()
def wire(monkeypatch, fake_smtp_transport):
    monkeypatch.setattr(email_service, "_get_smtp_settings", lambda db=None: {
        "host": "smtp.test.invalid", "port": 587, "username": "", "password": "",
        "from_email": "noreply@test.invalid", "use_tls": "true",
    })
    monkeypatch.setattr(email_service.smtplib, "SMTP", _WireSMTP)
    monkeypatch.setenv("FRONTEND_BASE_URL", "https://app.zoikopayroll.test")
    from app.config import settings

    monkeypatch.setattr(settings, "EMAIL_LOGO_URL", "")
    monkeypatch.setattr(email_service, "_default_hosted_logo_url", lambda base: None)  # these pin the inline path
    email_service._ORG_LOGO_CACHE.clear()
    _WireSMTP.messages = []
    yield _WireSMTP.messages
    email_service._ORG_LOGO_CACHE.clear()


def _jpeg(width=600, height=300):
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), (200, 30, 30)).save(out, format="JPEG")
    return out.getvalue()


@pytest.fixture()
def org(monkeypatch):
    """An organization 'Acme & Sons' whose stored logo is `state['ref']`."""
    state = {"ref": "organization_logos/acme.jpg", "bytes": _jpeg(), "fail": False}

    monkeypatch.setattr(
        email_service, "_get_org_branding",
        lambda organization_id=None, db=None: dict(
            email_service._BRANDING_DEFAULTS, company_name="Acme & Sons", support_email="hr@acme.test",
            org_found=True, logo_ref=state["ref"],
        ),
    )
    from app.core import object_storage

    def _read(ref):
        if state["fail"]:
            raise FileNotFoundError(ref)
        return state["bytes"]

    monkeypatch.setattr(object_storage, "read_bytes", _read)
    return state


def _html(msg):
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            return part.get_payload(decode=True).decode("utf-8")
    raise AssertionError("no text/html part")


def _text(msg):
    for part in msg.walk():
        if part.get_content_type() == "text/plain":
            return part.get_payload(decode=True).decode("utf-8")
    raise AssertionError("no text/plain part")


def _cid_part(msg, cid):
    return [p for p in msg.walk() if p.get("Content-ID") == f"<{cid}>"]


def _zoiko_imgs(html):
    return [t for t in _IMG_RE.findall(html) if 'alt="Zoiko Payroll"' in t]


def _send(template, organization_id=5, **context):
    return email_service.send_approval_email("e@x.test", template, {"subject": "S", **context},
                                             organization_id=organization_id)


# ── organization emails ─────────────────────────────────────────────────────

def test_org_email_leads_with_the_org_jpg_logo_and_zoiko_only_powers_it(wire, org):
    assert _send("payroll_run_created.html", pay_period="Feb 2026") is True
    (msg,) = wire
    html = _html(msg)

    # Header: the organization's logo, embedded inline, alt = its (escaped) name.
    org_tags = [t for t in _IMG_RE.findall(html) if ORG_CID in t]
    assert len(org_tags) == 1
    assert 'alt="Acme &amp; Sons"' in org_tags[0]
    (logo_part,) = _cid_part(msg, email_service.ORG_LOGO_CID)
    assert logo_part.get_content_type() == "image/jpeg"

    # Scaled for email: 2x the 40px display height, within the width cap.
    from PIL import Image

    with Image.open(io.BytesIO(logo_part.get_payload(decode=True))) as im:
        assert im.height == 2 * email_service.ORG_LOGO_HEIGHT_PX
        assert im.width <= 2 * email_service.ORG_LOGO_MAX_WIDTH_PX
    assert f'height="{email_service.ORG_LOGO_HEIGHT_PX}"' in org_tags[0]

    # Zoiko Payroll: one small "Powered by" mark in the footer, no header chip.
    (zoiko,) = _zoiko_imgs(html)
    assert f'height="{email_service.POWERED_BY_LOGO_HEIGHT_PX}"' in zoiko and ZOIKO_CID in zoiko
    assert "Powered by" in html
    assert html.index(ORG_CID) < html.index("Powered by")
    assert "Sent by Acme &amp; Sons" in html
    assert "Zoiko Payroll Inc." not in html


def test_org_email_with_svg_logo_shows_the_org_name(wire, org):
    org["ref"] = "organization_logos/acme.svg"  # email clients do not display SVG
    _send("payslip_ready.html", employee_name="Asha", pay_period="Feb 2026")
    (msg,) = wire
    html = _html(msg)
    assert ORG_CID not in html and _cid_part(msg, email_service.ORG_LOGO_CID) == []
    assert re.search(r'font-size:22px[^>]*>Acme &amp; Sons</p>', html)
    assert "Powered by" in html


def test_org_email_without_logo_or_with_unreadable_file_still_sends(wire, org):
    org["ref"] = ""
    assert _send("leave_request_submitted.html", employee_name="Asha") is True
    org["ref"], org["fail"] = "organization_logos/gone.jpg", True
    assert _send("leave_request_submitted.html", employee_name="Asha") is True
    for msg in wire:
        html = _html(msg)
        assert ORG_CID not in html
        assert ">Acme &amp; Sons</p>" in html


def test_org_email_plain_text_names_org_and_platform(wire, org):
    _send("payroll_run_created.html", pay_period="Feb 2026")
    (msg,) = wire
    text = _text(msg)
    assert "Acme & Sons" in text
    assert "Powered by" in text and "Zoiko Payroll" in text


# ── Zoiko (platform) emails ─────────────────────────────────────────────────

@pytest.mark.parametrize("template", [
    "invoice_issued.html", "password_changed.html", "super_admin_org_created.html", "trial_org_created.html",
])
def test_platform_emails_keep_the_zoiko_header_for_an_org(wire, org, template):
    _send(template)
    (msg,) = wire
    html = _html(msg)
    (zoiko,) = _zoiko_imgs(html)
    assert f'height="{email_service.LOGO_HEIGHT_PX}"' in zoiko  # full-size header logo
    assert ORG_CID not in html and "Powered by" not in html
    assert f"&copy; {datetime.utcnow().year} Zoiko Payroll Inc." in html


def test_org_template_without_an_organization_is_zoiko_branded(wire, org):
    _send("payroll_run_created.html", organization_id=None)
    (msg,) = wire
    html = _html(msg)
    assert len(_zoiko_imgs(html)) == 1 and "Powered by" not in html


def test_every_platform_branded_template_exists():
    import os

    for name in email_service.PLATFORM_BRANDED_TEMPLATES:
        assert os.path.exists(os.path.join(email_service.TEMPLATE_DIR, name)), name


def test_footer_year_is_not_hard_coded():
    wrapper = email_service._load_template(email_service._BASE_WRAPPER_NAME)
    assert "&copy; 2026" not in wrapper and "{{current_year}}" in wrapper


# ── preview, sign-up sender name, payslip copy ──────────────────────────────

def test_preview_inlines_the_org_logo_as_a_data_uri(wire, org):
    with email_service.capture_email_preview() as box:
        _send("payroll_run_created.html", pay_period="Feb 2026")
    assert wire == []  # nothing sent
    assert "data:image/jpeg;base64," in box["html"] and ORG_CID not in box["html"]


def test_signup_emails_come_from_zoiko_payroll(monkeypatch):
    calls = []
    monkeypatch.setattr(
        email_service, "send_approval_email",
        lambda email, template_name, context, **kw: calls.append(kw["from_display_name_override"]) or True,
    )
    email_service.send_organization_created_email("a@x.test", "A", "Org")
    email_service.send_trial_organization_created_email("a@x.test", "A", "Org")
    assert calls == ["Zoiko Payroll", "Zoiko Payroll"]


@pytest.mark.parametrize("pdf, attached", [(b"%PDF-1.4 x", True), (None, False)])
def test_payslip_ready_says_attached_only_with_a_pdf(wire, org, pdf, attached):
    email_service.send_payslip_ready_email("e@x.test", "Asha", "Feb 2026", organization_id=5,
                                           pdf_bytes=pdf, pdf_filename="PS.pdf")
    (msg,) = wire
    assert ("is attached to this email" in _html(msg)) is attached
