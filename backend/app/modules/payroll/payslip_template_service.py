"""
modules/payroll/payslip_template_service.py
-------------------------------------------
Organisation-owned payslip templates: how a payslip LOOKS, never what it says.

  * Starters — built-in layouts that live in code (STARTERS). An organisation
    copies one into its own template; nothing is shared between tenants.
  * Templates / versions — a Draft is edited in place; publishing makes it
    Active and archives the previous Active. Active/Archived are never edited.
  * Assignments — which Active version the org's payslips use, per country or
    for every country ('ALL'). No assignment = the standard statutory payslip.
  * Freezing — when a run is approved, each payslip keeps the version it was
    issued with (PayslipItem.template_version_id).

Amounts come only from the payslip (service.get_payslip_by_id) and its lines
from service.payslip_line_items — the same lines the PDF prints. A payslip
whose lines don't add up to its stored gross / total deductions (a country
with its own statutory breakdown), or that is FAILED / PARTIAL, is never
rendered through a template: the caller falls back to the statutory payslip.

Safety: templates are Jinja2 rendered in a sandbox with autoescape on and
`|safe` / includes / autoescape-off refused; markup that could run script or
load anything external is refused at save; and the rendered document carries
a Content-Security-Policy that blocks scripts and every external request. The
frontend shows it in an iframe with an empty sandbox (no scripts, no origin).
"""

from __future__ import annotations

import html as _html
import logging
import re
from datetime import datetime, date
from decimal import Decimal
from typing import Optional, List, Tuple

import jinja2
from jinja2 import nodes
from jinja2.sandbox import SandboxedEnvironment, SecurityError
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from app.modules.payroll.models import (
    PayrollRun,
    PayslipItem,
    PayslipStatus,
    PayslipTemplate,
    PayslipTemplateVersion,
    PayslipTemplateAssignment,
)

logger = logging.getLogger("zoiko_payroll.payslip_templates")

ALL_COUNTRIES = "ALL"
MAX_HTML_BYTES = 200_000
MAX_CSS_BYTES = 100_000
_RECONCILE_TOLERANCE = Decimal("0.01")


# ── Built-in starter layouts ─────────────────────────────────────────────────
# Fragments (no <html>/<head>/<body>): render_document() wraps them. Colours
# come from the --ps-primary / --ps-accent variables set from the template's
# configuration. Table layout and plain CSS only (no flexbox / grid /
# gradients) so a template renders the same in the browser and in the PDF
# engine (xhtml2pdf).

_CLASSIC_NAVY_HTML = """<div class="payslip">
  <table class="ps-header" width="100%"><tr>
    <td width="62%" valign="top">
      {% if config.showCompanyLogo and company.logo_data_uri %}<img src="{{ company.logo_data_uri }}" alt="" class="ps-logo" height="48"><br>{% endif %}
      <h1>{{ company.name }}</h1>
      <p>{{ company.address }}</p>
      {% if company.tax_id %}<p>Tax ID: {{ company.tax_id }}</p>{% endif %}
    </td>
    <td width="38%" valign="top" align="right">
      <span class="ps-badge">&nbsp;PAYSLIP&nbsp;</span>
      <p class="ps-period-label">{{ payroll.period }}</p>
      <p class="ps-muted">Pay date: {{ payroll.pay_date }}</p>
    </td>
  </tr></table>
  <div class="ps-rule"></div>

  {% set details = [
    {"label": "Employee Name", "value": employee.name},
    {"label": "Employee ID", "value": employee.id},
    {"label": "Department", "value": employee.department},
    {"label": "Designation", "value": employee.designation},
    {"label": "Date of Joining", "value": employee.date_of_joining},
    {"label": "Payable / Working Days", "value": (payroll.payable_days or "-") ~ " / " ~ (payroll.total_days or "-")}
  ] + employee.identifiers + ([{"label": "Bank", "value": employee.bank_name},
                               {"label": "Account", "value": employee.bank_account}] if config.showEmployeeBank else []) %}
  <table class="ps-details" width="100%">
    {% for row in details | batch(3, {"label": "", "value": ""}) %}<tr>
      {% for f in row %}<td width="33%"><span class="ps-label">{{ f.label }}</span><br><strong>{{ f.value or (empty_text if f.label else "") }}</strong></td>{% endfor %}
    </tr>{% endfor %}
  </table>

  <table class="ps-split" width="100%"><tr>
    <td width="49%" valign="top">
      <table class="ps-table" width="100%">
        <tr><th align="left">EARNINGS</th><th align="right">{{ currency.code }}</th></tr>
        {% for line in earnings %}<tr><td>{{ line.label }}</td><td align="right">{{ line.amount_formatted }}</td></tr>{% endfor %}
        <tr class="ps-foot"><td>Gross Earnings</td><td align="right">{{ totals.gross_pay_formatted }}</td></tr>
      </table>
    </td>
    <td width="2%"></td>
    <td width="49%" valign="top">
      <table class="ps-table" width="100%">
        <tr><th align="left">DEDUCTIONS</th><th align="right">{{ currency.code }}</th></tr>
        {% for line in deductions %}<tr><td>{{ line.label }}</td><td align="right">{{ line.amount_formatted }}</td></tr>{% endfor %}
        <tr class="ps-foot"><td>Total Deductions</td><td align="right">{{ totals.total_deductions_formatted }}</td></tr>
      </table>
    </td>
  </tr></table>

  <table class="ps-net" width="100%"><tr>
    <td valign="middle"><span class="ps-net-title">NET PAY</span>{% if config.showNetInWords %}<br><span class="ps-net-words">{{ totals.net_pay_in_words }}</span>{% endif %}</td>
    <td valign="middle" align="right" class="ps-net-amount">{{ totals.net_pay_formatted }}</td>
  </tr></table>

  <table class="ps-footer" width="100%">
    <tr><td colspan="2" align="center">{{ disclaimer }}</td></tr>
    <tr><td>Payslip {{ payroll.payslip_number }}</td><td align="right">Generated {{ generated_on }}</td></tr>
  </table>
</div>"""

_CLASSIC_NAVY_CSS = """body { font-family: Arial, Helvetica, sans-serif; color: #1e293b; background-color: #ffffff; font-size: 10pt; margin: 0; }
.payslip { max-width: 820px; margin: 0 auto; padding: 24px; }
table { border-collapse: collapse; }
p { margin: 0; }
h1 { font-size: 16pt; color: var(--ps-primary); margin: 0 0 2px 0; }
.ps-header p, .ps-muted { font-size: 8.5pt; color: #64748b; }
.ps-logo { max-height: 48px; }
.ps-badge { background-color: var(--ps-primary); color: #ffffff; font-weight: bold; font-size: 10pt; padding: 3px 10px; }
.ps-period-label { font-weight: bold; font-size: 11pt; margin-top: 6px; }
.ps-rule { border-bottom: 2px solid var(--ps-primary); margin: 10px 0 14px 0; }
.ps-details { background-color: #f8fafc; border: 1px solid #e2e8f0; margin-bottom: 14px; }
.ps-details td { padding: 6px 10px; vertical-align: top; font-size: 9pt; }
.ps-label { font-size: 7.5pt; color: #64748b; }
.ps-split { margin-bottom: 14px; }
.ps-table { border: 1px solid #cbd5e1; }
.ps-table th { background-color: var(--ps-primary); color: #ffffff; font-size: 8.5pt; padding: 6px 8px; }
.ps-table td { padding: 5px 8px; font-size: 9pt; border-bottom: 1px solid #f1f5f9; }
.ps-foot td { background-color: #f1f5f9; font-weight: bold; border-top: 1px solid #cbd5e1; }
.ps-net { background-color: var(--ps-primary); color: #ffffff; margin-bottom: 14px; }
.ps-net td { padding: 10px 14px; }
.ps-net-title { font-weight: bold; font-size: 10pt; }
.ps-net-words { font-size: 8.5pt; font-style: italic; }
.ps-net-amount { font-size: 16pt; font-weight: bold; color: var(--ps-accent); }
.ps-footer { border-top: 1px solid #e2e8f0; color: #94a3b8; font-size: 8pt; }
.ps-footer td { padding-top: 6px; }"""

_MODERN_EMERALD_HTML = """<div class="payslip">
  <div class="ps-bar"></div>
  <table class="ps-header" width="100%"><tr>
    <td width="62%" valign="top">
      {% if config.showCompanyLogo and company.logo_data_uri %}<img src="{{ company.logo_data_uri }}" alt="" class="ps-logo" height="44"><br>{% endif %}
      <h1>{{ company.name }}</h1>
      <p>{{ company.address }}{% if company.tax_id %} &middot; Tax ID: {{ company.tax_id }}{% endif %}</p>
    </td>
    <td width="38%" valign="top" align="right">
      <span class="ps-tag">&nbsp;PAYSLIP&nbsp;</span>
      <h2>{{ payroll.period }}</h2>
      <p>Payment date: {{ payroll.pay_date }}</p>
    </td>
  </tr></table>

  {% set details = [
    {"label": "Employee", "value": employee.name},
    {"label": "Employee ID", "value": employee.id},
    {"label": "Department", "value": employee.department},
    {"label": "Designation", "value": employee.designation}
  ] + employee.identifiers + ([{"label": "Bank account", "value": employee.bank_name ~ " " ~ employee.bank_account}]
                              if config.showEmployeeBank else []) %}
  <table class="ps-employee" width="100%">
    {% for row in details | batch(4, {"label": "", "value": ""}) %}<tr>
      {% for f in row %}<td width="25%"><span class="ps-label">{{ f.label | upper }}</span><br><strong>{{ f.value or (empty_text if f.label else "") }}</strong></td>{% endfor %}
    </tr>{% endfor %}
  </table>

  <table class="ps-split" width="100%"><tr>
    <td width="49%" valign="top">
      <table class="ps-table" width="100%">
        <tr><th class="ps-earn" align="left">EARNINGS</th><th class="ps-earn" align="right">{{ currency.code }}</th></tr>
        {% for line in earnings %}<tr><td>{{ line.label }}</td><td align="right"><strong>{{ line.amount_formatted }}</strong></td></tr>{% endfor %}
        <tr class="ps-foot"><td>Gross Pay</td><td align="right">{{ totals.gross_pay_formatted }}</td></tr>
      </table>
    </td>
    <td width="2%"></td>
    <td width="49%" valign="top">
      <table class="ps-table" width="100%">
        <tr><th class="ps-ded" align="left">DEDUCTIONS</th><th class="ps-ded" align="right">{{ currency.code }}</th></tr>
        {% for line in deductions %}<tr><td>{{ line.label }}</td><td align="right"><strong>{{ line.amount_formatted }}</strong></td></tr>{% endfor %}
        <tr class="ps-foot"><td>Total Deductions</td><td align="right">{{ totals.total_deductions_formatted }}</td></tr>
      </table>
    </td>
  </tr></table>

  <table class="ps-net" width="100%"><tr>
    <td valign="middle"><span class="ps-net-title">NET PAYABLE</span>{% if config.showNetInWords %}<br><span class="ps-net-words">{{ totals.net_pay_in_words }}</span>{% endif %}</td>
    <td valign="middle" align="right" class="ps-net-amount">{{ totals.net_pay_formatted }}</td>
  </tr></table>

  <p class="ps-footer">{{ disclaimer }}</p>
</div>"""

_MODERN_EMERALD_CSS = """body { font-family: Arial, Helvetica, sans-serif; color: #0f172a; background-color: #ffffff; font-size: 10pt; margin: 0; }
.payslip { max-width: 820px; margin: 0 auto; padding: 24px; }
table { border-collapse: collapse; }
p { margin: 0; }
.ps-bar { height: 6px; background-color: var(--ps-primary); margin-bottom: 14px; }
h1 { font-size: 17pt; color: var(--ps-primary); margin: 0 0 2px 0; }
h2 { font-size: 12pt; margin: 4px 0 0 0; }
.ps-header p { font-size: 8.5pt; color: #64748b; }
.ps-logo { max-height: 44px; }
.ps-tag { background-color: #ccfbf1; color: var(--ps-primary); font-size: 8pt; font-weight: bold; padding: 2px 8px; }
.ps-employee { background-color: #f8fafc; border: 1px solid #e2e8f0; margin: 14px 0; }
.ps-employee td { padding: 7px 10px; vertical-align: top; font-size: 9pt; }
.ps-label { font-size: 7pt; font-weight: bold; color: #94a3b8; }
.ps-split { margin-bottom: 14px; }
.ps-table { border: 1px solid #e2e8f0; }
.ps-table th { padding: 7px 10px; font-size: 8.5pt; }
.ps-earn { background-color: #f0fdf4; color: #166534; border-bottom: 2px solid #22c55e; }
.ps-ded { background-color: #fef2f2; color: #991b1b; border-bottom: 2px solid #ef4444; }
.ps-table td { padding: 5px 10px; font-size: 9pt; }
.ps-foot td { background-color: #f8fafc; border-top: 1px solid #e2e8f0; font-weight: bold; }
.ps-net { background-color: var(--ps-primary); color: #ffffff; margin-bottom: 14px; }
.ps-net td { padding: 12px 16px; }
.ps-net-title { font-size: 9pt; font-weight: bold; }
.ps-net-words { font-size: 8.5pt; font-style: italic; }
.ps-net-amount { font-size: 17pt; font-weight: bold; color: var(--ps-accent); }
.ps-footer { text-align: center; color: #94a3b8; font-size: 8pt; border-top: 1px solid #f1f5f9; padding-top: 8px; }"""

DEFAULT_CONFIG = {
    "primaryColor": "#1E3A8A",
    "accentColor": "#FFFFFF",
    "showCompanyLogo": True,
    "showEmployeeBank": True,
    "showNetInWords": True,
    "disclaimerText": "This is a computer-generated payslip and does not require a signature.",
}

# ── Section designer (Payslip templates phase 2) ─────────────────────────────
# configuration_json["layout"]: which sections a "Zoiko Sections" template
# shows, in which order, with which headings, plus columns / font / spacing /
# borders / logo position / page. Presentation only: the sections print the
# payslip's own values. Mandatory sections can never be hidden.
SECTION_KEYS = ("header", "employee", "earnings", "deductions", "employer", "gross", "total_deductions", "net",
                "payment", "notes", "statutory", "footer")
MANDATORY_SECTIONS = frozenset({"header", "employee", "earnings", "deductions", "gross", "total_deductions", "net",
                                "statutory"})
SECTION_DEFAULT_LABELS = {
    "header": "Payslip", "employee": "Employee details", "earnings": "Earnings", "deductions": "Deductions",
    "employer": "Employer contributions", "gross": "Gross pay", "total_deductions": "Total deductions",
    "net": "Net pay", "payment": "Payment", "notes": "Notes", "statutory": "Statutory information", "footer": "",
}
SECTION_HINTS = {
    "header": "Logo, company name, address and tax ID, pay period and pay date",
    "employee": "Name, employee ID, designation, department, joining date, payslip number, days",
    "earnings": "Every earnings line of the payslip",
    "deductions": "Every employee deduction line of the payslip",
    "employer": "Employer-paid amounts the payslip holds (never taken off net pay); hidden when there are none",
    "gross": "Gross pay", "total_deductions": "Total employee deductions", "net": "Net pay (and in words)",
    "payment": "Payment method, pay date, payment status and (if shown) bank details",
    "notes": "Your organisation's note, the payroll period's note, the employee's note and a payment note; "
             "hidden when all are empty",
    "statutory": "The country's identifiers and declaration printed on the standard payslip (mandatory); "
                 "hidden only when there are none",
    "footer": "Footer text and the date the payslip was generated",
}
_LAYOUT_CHOICES = {
    "fontFamily": ("sans", "serif"), "align": ("left", "center"), "logoPosition": ("left", "center", "right"),
    "borders": ("lines", "boxed", "none"), "spacing": ("compact", "normal", "relaxed"),
    "employerWhenEmpty": ("hide", "nil"),
}
_PAGE_CHOICES = {"size": ("A4", "Letter"), "orientation": ("portrait", "landscape")}
DEFAULT_LAYOUT = {
    "sections": [{"key": k, "visible": True, "label": SECTION_DEFAULT_LABELS[k]} for k in SECTION_KEYS],
    "columns": 2, "fontFamily": "sans", "fontSize": 10, "align": "left", "logoPosition": "left",
    "borders": "lines", "spacing": "normal", "amountWidth": 30,
    "page": {"size": "A4", "orientation": "portrait", "marginMm": 10},
    "notesText": "",
    "paymentNote": "",
    "employerWhenEmpty": "hide",
}


def layout_sections() -> List[dict]:
    """The designer's section list (for the editor)."""
    return [{"key": k, "label": SECTION_DEFAULT_LABELS[k], "mandatory": k in MANDATORY_SECTIONS,
             "hint": SECTION_HINTS[k]} for k in SECTION_KEYS]


def _int_in(value, lo: int, hi: int, name: str) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise _bad_request(f"layout.{name} must be a whole number from {lo} to {hi}.")
    if not lo <= n <= hi:
        raise _bad_request(f"layout.{name} must be a whole number from {lo} to {hi}.")
    return n


def normalize_layout(layout) -> dict:
    """Validated layout: known sections only, each once, missing ones appended
    (visible); mandatory sections always visible; every choice checked."""
    if not isinstance(layout, dict):
        raise _bad_request("layout must be an object.")
    out = {**DEFAULT_LAYOUT, "page": {**DEFAULT_LAYOUT["page"]}}
    seen, sections = set(), []
    for item in layout.get("sections") or []:
        key = (item or {}).get("key") if isinstance(item, dict) else None
        if key not in SECTION_KEYS or key in seen:
            continue
        seen.add(key)
        label = clean_label(item.get("label") if item.get("label") is not None else SECTION_DEFAULT_LABELS[key], 60)
        sections.append({"key": key, "visible": True if key in MANDATORY_SECTIONS else bool(item.get("visible", True)),
                         "label": label})
    for key in SECTION_KEYS:
        if key not in seen:
            sections.append({"key": key, "visible": True, "label": SECTION_DEFAULT_LABELS[key]})
    out["sections"] = sections
    for name, choices in _LAYOUT_CHOICES.items():
        if name in layout:
            if layout[name] not in choices:
                raise _bad_request(f"layout.{name} must be one of: {', '.join(choices)}.")
            out[name] = layout[name]
    if "columns" in layout:
        out["columns"] = _int_in(layout["columns"], 1, 2, "columns")
    if "fontSize" in layout:
        out["fontSize"] = _int_in(layout["fontSize"], 8, 14, "fontSize")
    if "amountWidth" in layout:
        out["amountWidth"] = _int_in(layout["amountWidth"], 15, 50, "amountWidth")
    page = layout.get("page") or {}
    if not isinstance(page, dict):
        raise _bad_request("layout.page must be an object.")
    for name, choices in _PAGE_CHOICES.items():
        if name in page:
            if page[name] not in choices:
                raise _bad_request(f"layout.page.{name} must be one of: {', '.join(choices)}.")
            out["page"][name] = page[name]
    if "marginMm" in page:
        out["page"]["marginMm"] = _int_in(page["marginMm"], 5, 25, "page.marginMm")
    out["notesText"] = str(layout.get("notesText") or "")[:1000]
    out["paymentNote"] = str(layout.get("paymentNote") or "")[:300]
    return out


# ── Read-only data sections (Phase 3) ────────────────────────────────────────
# Employer-paid amounts: the same payslip fields, in the same order, as the run
# detail panel's "Employer contributions" (RunDetailPanel.jsx), with the same
# per-country labels (utils/jurisdictionLabels.js). Shown only; never part of
# gross, deductions, net pay or the tie-out. A country whose employer amounts
# live only in its calculation snapshot (FR, NL, SE, CH, IE, MX, ...) shows none.
_NEUTRAL_LABEL_COUNTRIES = frozenset({"FR", "AE", "NZ", "JP"})
_EMPLOYER_CONTRIBUTIONS = (
    ("employerPf", "employer_pf", "Employer PF", {"DE": "Employer Pension Insurance"},
     "Employer statutory contributions"),
    ("employerEsi", "employer_esi", "Employer ESI",
     {"DE": "Employer Social Insurance", "CA": "Employer EI Contribution", "ZA": "UIF (Employer)",
      "PL": "ZUS (Employer: pension, disability, accident)", "MY": "SOCSO + EIS (Employer)",
      "BE": "ONSS/RSZ (Employer)"}, "Employer social insurance"),
    ("employerSs", "employer_social_security", "Employer Social Security",
     {"CA": "Employer CPP Contribution", "BR": "CPP (Employer INSS)", "SA": "GOSI SANED / Unemployment (Employer)"},
     None),
    ("employerMedicare", "employer_medicare", "Employer Medicare", {}, None),
    ("employerPension", "employer_pension", "Employer Pension",
     {"AU": "Superannuation (Employer)", "HK": "MPF Mandatory Contribution (Employer)",
      "SA": "GOSI Pension (Employer)", "PL": "PPK (Employer)", "MY": "EPF (Employer)",
      "KY": "Mandatory Pension (Employer)"}, None),
    ("employerOccupationalHazard", "employer_occupational_hazard", "Occupational Hazards (Employer)",
     {"SA": "GOSI Occupational Hazards (Employer)"}, None),
    ("employerNi", "employer_ni", "Employer National Insurance", {}, None),
    ("employerPayrollTax", "employer_payroll_tax", "Employer Payroll Tax",
     {"AU": "State Payroll Tax (Employer)", "ZA": "SDL (Employer)", "PL": "FP/FS, FGŚP, FEP (Employer)",
      "MY": "HRD Levy (Employer)"}, "Employer levies"),
    ("employerApprenticeshipLevy", "employer_apprenticeship_levy", "Apprenticeship Levy", {}, None),
    ("employerFuta", "employer_futa", "FUTA (Employer)", {}, None),
    ("employerSui", "employer_sui", "SUI (Employer)", {}, None),
    ("employerStateProgramContributions", "employer_state_programs", "State Payroll Programs (Employer)", {}, None),
)
_EMPLOYER_BY_KEY = {row[0]: row for row in _EMPLOYER_CONTRIBUTIONS}
# The preview's illustrative employer line per country (none where real payslips have none).
_SAMPLE_EMPLOYER = {"IN": "employerPf", "DE": "employerPf", "UK": "employerNi", "US": "employerSs",
                    "CA": "employerSs", "AU": "employerPension", "HK": "employerPension", "SA": "employerPension",
                    "MY": "employerPension", "KY": "employerPension", "PL": "employerEsi", "ZA": "employerEsi"}
# Extra wording the standard payslip prints for a country (its footer guidance line).
_STATUTORY_DECLARATIONS = {
    "UK": "Keep this payslip — you may need it as proof of income. Questions about your tax code: HMRC, "
          "gov.uk/tax-codes.",
}


def _employer_label(key: str, country: str) -> str:
    _k, _code, default, by_country, neutral = _EMPLOYER_BY_KEY[key]
    if country in by_country:
        return by_country[country]
    if neutral and country in _NEUTRAL_LABEL_COUNTRIES:
        return neutral
    return default


def _employer_view(symbol: str, country: str, values: dict) -> dict:
    """{contributions: [{code, label, amount, amount_formatted}], total, total_formatted} from stored values."""
    lines = []
    for key, code, *_rest in _EMPLOYER_CONTRIBUTIONS:
        amount = Decimal(str(values.get(key) or 0))
        if amount > 0:
            lines.append({"code": code, "label": _employer_label(key, country), "amount": float(amount),
                          "amount_formatted": _money(symbol, amount)})
    total = sum((Decimal(str(line["amount"])) for line in lines), Decimal("0"))
    return {"contributions": lines, "total": float(total), "total_formatted": _money(symbol, total) if lines else ""}


# System notes (correction markers, block reasons such as "[PARTIALLY_CALCULATED] ...") are never printed.
_SYSTEM_NOTE = re.compile(r"^\s*(\[|Correction delta of payslip)")


def _human_note(text) -> str:
    text = str(text or "").strip()
    return "" if not text or _SYSTEM_NOTE.match(text) else text[:1000]


def _notes_view(cfg: dict, run_note=None, employee_note=None) -> dict:
    layout = cfg.get("layout") or {}
    notes = {"organization": str(layout.get("notesText") or "").strip(), "period": _human_note(run_note),
             "employee": _human_note(employee_note), "payment": str(layout.get("paymentNote") or "").strip()}
    notes["any"] = any(notes.values())
    return notes


# What a template prints where the payslip has no value (a component the
# employee doesn't have, a missing ID): Nil for new templates; a template
# saved before this setting existed keeps its dash.
EMPTY_VALUE_CHOICES = ("nil", "dash", "zero", "blank")
NEW_TEMPLATE_EMPTY_VALUE = "nil"


def empty_text(cfg: dict, symbol) -> str:
    choice = (cfg or {}).get("emptyValue") or "dash"
    if choice == "nil":
        return "Nil"
    if choice == "zero":
        return _money(symbol, 0)
    return "" if choice == "blank" else "-"


def mandatory_values(context: dict) -> List[Tuple[str, str]]:
    """(description, text) the rendered payslip must contain: the universal
    items plus each statutory identifier this payslip has a value for."""
    totals, payroll, employee = context["totals"], context["payroll"], context["employee"]
    items = [("the company name", context["company"]["name"]), ("the employee's name", employee["name"]),
             ("the employee ID", employee["id"]), ("the pay period", payroll["period"]),
             ("the pay date", payroll["pay_date"]), ("gross pay", totals["gross_pay_formatted"]),
             ("total deductions", totals["total_deductions_formatted"]), ("net pay", totals["net_pay_formatted"])]
    for ident in employee.get("identifiers") or []:
        if ident.get("label") not in _NON_STATUTORY_IDENTIFIERS:
            items.append((ident.get("label") or "an identifier", ident.get("value")))
    return [(label, str(value)) for label, value in items if value not in (None, "", "-")]


def missing_mandatory_output(rendered: str, context: dict) -> List[str]:
    """Mandatory items whose value does not appear in the rendered payslip
    (hidden by a field setting or a condition, or never placed)."""
    from markupsafe import escape
    return [label for label, value in mandatory_values(context) if str(escape(value)) not in rendered]


def mandatory_summary_html(fragment: str, shown_identifiers=()) -> str:
    """shown_identifiers: (identifier label, field key) pairs a template's own cells
    already show while that field is switched on — skipped here, listed when off."""
    """A small 'Payslip details' table with the mandatory items a generated
    template (PDF import) does not already show — so an imported design always
    carries them. '' when nothing is missing."""
    used = _check_jinja(fragment)
    rows = []
    for path, expr, label in (("company.name", "company.name", "Company"),
                              ("employee.id", "employee.id", "Employee ID"),
                              ("payroll.period", "payroll.period", "Pay period"),
                              ("payroll.pay_date", "payroll.pay_date", "Pay date"),
                              ("totals.gross_pay_formatted", "totals.gross_pay_formatted", "Gross pay"),
                              ("totals.total_deductions_formatted", "totals.total_deductions_formatted",
                               "Total deductions"),
                              ("totals.net_pay_formatted", "totals.net_pay_formatted", "Net pay")):
        if path in used or any(a in used for a in _MANDATORY_ALTERNATIVES.get(path, ())):
            continue
        rows.append(f'<tr><td class="ps-sum-k">{label}</td><td class="ps-sum-v">{{{{ {expr} }}}}</td></tr>')
    if "employee.identifiers" not in used and "statutory.identifiers" not in used:
        cond = "".join(f" and not (i.label == {label!r} and config.fields.{key}.include)"
                       for label, key in shown_identifiers)
        cond = f" if true{cond}" if cond else ""
        rows.append(f"{{% for i in employee.identifiers{cond} %}}"
                    '<tr><td class="ps-sum-k">{{ i.label }}</td><td class="ps-sum-v">{{ i.value or empty_text }}</td></tr>'
                    "{% endfor %}")
    if not rows:
        return ""
    return ('<table class="ps-sum" width="100%" style="margin-top: 6pt; border-collapse: collapse;">'
            + "".join(rows) + "</table>")


# ── Per-country field list (Phase 5) ─────────────────────────────────────────
# What a Word / HTML placeholder can be mapped to: the common fields plus every
# earnings / deduction line under the COUNTRY's own name (PAYE, CPP, PCB / MTD,
# Loonheffing ...). Names come from service.payslip_line_items_coded itself, so
# they always match the standard payslip. A mapping can only pick from this list
# (no formulas).
_COMMON_CHOICES = (
    ("Company", (("company.name", "Company name"), ("company.address", "Company address"),
                 ("company.tax_id", "Company tax ID"), ("company.registration_no", "Company registration no."))),
    ("Employee", (("employee.name", "Employee name"), ("employee.id", "Employee ID"),
                  ("employee.designation or empty_text", "Designation"),
                  ("employee.department or empty_text", "Department"),
                  ("employee.date_of_joining or empty_text", "Date of joining"),
                  ("employee.bank_name or empty_text", "Bank name"),
                  ("employee.bank_account or empty_text", "Bank account (masked)"),
                  ("employee.pan or empty_text", "PAN"), ("employee.ifsc or empty_text", "IFSC"))),
    ("Pay period", (("payroll.period", "Pay period"), ("payroll.pay_date", "Pay date"),
                    ("payroll.payslip_number", "Payslip number"), ("payroll.payable_days", "Payable days"),
                    ("payroll.total_days", "Working days"), ("payroll.unpaid_days", "Unpaid days"),
                    ("payment.mode", "Payment method"), ("payment.status", "Payment status"),
                    ("currency.code", "Currency code"))),
    ("Totals", (("totals.gross_pay_formatted", "Gross pay"),
                ("totals.total_deductions_formatted", "Total deductions"),
                ("totals.net_pay_formatted", "Net pay"), ("totals.net_pay_in_words", "Net pay in words"),
                ("other_earnings.amount_formatted", "Other earnings (lines without their own row)"),
                ("other_deductions.amount_formatted", "Other deductions (lines without their own row)"),
                ("employer.total_formatted", "Employer contributions total"))),
    ("Footer", (("disclaimer", "Footer text"), ("generated_on", "Generated on"))),
)


class _AnyAmount(dict):
    """Every amount 1 (so every line is listed), every other key absent — only to read line NAMES."""
    def __missing__(self, key):
        return 1.0

    def get(self, key, default=None):
        if key in self:
            return dict.__getitem__(self, key)
        return 1.0 if isinstance(default, (int, float)) and not isinstance(default, bool) else default


_LINE_NAMES_CACHE: dict = {}


def country_line_names(country: Optional[str]) -> dict:
    """{'earnings': [(code, name)], 'deductions': [(code, name)]} as this country's payslip names them."""
    from app.modules.payroll import service as payroll_service
    code = payroll_service._normalize_country(country or "IN")
    if code not in _LINE_NAMES_CACHE:
        try:
            earn, ded = payroll_service.payslip_line_items_coded(_AnyAmount({"country": code, "allowanceItems": []}),
                                                                 code)
        except Exception:  # noqa: BLE001 — a country the probe can't read falls back to the generic names
            logger.exception("Payslip template field list: could not read %s line names", code)
            earn, ded = [], []
        seen, out = set(), {"earnings": [], "deductions": []}
        for side, lines in (("earnings", earn), ("deductions", ded)):
            for line_code, name, _amount in lines:
                if (side, line_code) not in seen and not str(line_code).startswith("shg_"):
                    seen.add((side, line_code))
                    out[side].append((line_code, re.sub(r"\s*\(\d+(\.\d+)? days?\)$", "", name)))
        _LINE_NAMES_CACHE[code] = out
    return _LINE_NAMES_CACHE[code]


def mapping_choices(country: Optional[str]) -> List[dict]:
    """[{value, label, group}] — every field a placeholder can be mapped to, for this country."""
    out = [{"value": value, "label": label, "group": group}
           for group, items in _COMMON_CHOICES for value, label in items]
    names = country_line_names(country)
    for side, group in (("earnings", "Earnings lines"), ("deductions", "Deduction lines")):
        for line_code, name in names[side]:
            out.append({"value": f"{side}_by_code.{line_code}.amount_formatted or empty_text", "label": name,
                        "group": group})
    return out


def _template_countries(cfg) -> List[str]:
    """configuration_json.countries: the countries a template is for (empty = any)."""
    return list((cfg or {}).get("countries") or [])


def version_fits_country(version, country: Optional[str]) -> bool:
    allowed = _template_countries(getattr(version, "configuration_json", None))
    return not allowed or (country or "").strip().upper() in allowed


def resolved_layout(cfg: dict) -> Optional[dict]:
    """The layout as a template reads it: `blocks` = the visible sections in
    order, with earnings and deductions merged into one side-by-side block
    ('pay_tables') when there are two columns; `label` = heading per section."""
    layout = cfg.get("layout")
    if not layout:
        return None
    visible = [s["key"] for s in layout["sections"] if s["visible"]]
    blocks = []
    paired = layout["columns"] == 2 and "earnings" in visible and "deductions" in visible
    for key in visible:
        if paired and key in ("earnings", "deductions"):
            if "pay_tables" not in blocks:
                blocks.append("pay_tables")
            continue
        blocks.append(key)
    return {**layout, "blocks": blocks, "label": {s["key"]: s["label"] for s in layout["sections"]}}


def layout_css(cfg: dict) -> str:
    """CSS from a template's layout settings (added after its own CSS); '' without a layout."""
    layout = (cfg or {}).get("layout")
    if not layout:
        return ""
    cell, gap = {"compact": (2, 8), "normal": (4, 12), "relaxed": (7, 18)}[layout["spacing"]]
    family = "Georgia, 'Times New Roman', serif" if layout["fontFamily"] == "serif" else "Arial, Helvetica, sans-serif"
    css = (f"body {{ font-family: {family}; font-size: {layout['fontSize']}pt; }} "
           f".zs-lines td, .zs-lines th, .zs-grid td, .zs-sum td {{ padding-top: {cell}px; padding-bottom: {cell}px; }} "
           f".zs-section {{ margin-top: {gap}px; }} "
           f".zs-lines .zs-amt {{ width: {layout['amountWidth']}%; }} "
           f".zs-company {{ text-align: {layout['align']}; }} ")
    if layout["borders"] == "boxed":
        css += (".zs-lines, .zs-grid, .zs-sum { border: 1px solid #cbd5e1; } "
                ".zs-lines td, .zs-grid td, .zs-sum td { border: 1px solid #e2e8f0; } ")
    elif layout["borders"] == "none":
        css += ".zs-lines td, .zs-sum td, .zs-footer { border: none; } .zs-lines .zs-total td { border-top: none; } "
    return css


def page_css(cfg: dict) -> str:
    """@page for the PDF: the layout's size / orientation / margin, else A4 with 10 mm."""
    page = ((cfg or {}).get("layout") or {}).get("page")
    if not page:
        return "@page { size: A4; margin: 10mm; } "
    orient = " landscape" if page["orientation"] == "landscape" else ""
    return f"@page {{ size: {page['size']}{orient}; margin: {page['marginMm']}mm; }} "


_SECTIONS_HTML = """<div class="zs">
{% set logo = config.showCompanyLogo and company.logo_data_uri %}
{% for block in config.layout.blocks %}
{% if block == 'header' %}
  <table class="zs-header" width="100%">
    {% if logo and config.layout.logoPosition == 'center' %}<tr><td colspan="2" align="center"><img src="{{ company.logo_data_uri }}" alt="" class="zs-logo" height="48"></td></tr>{% endif %}
    <tr>
      {% if logo and config.layout.logoPosition == 'left' %}<td width="70" valign="top"><img src="{{ company.logo_data_uri }}" alt="" class="zs-logo" height="48"></td>{% endif %}
      <td valign="top" class="zs-company">
        <h1>{{ company.name }}</h1>
        <p>{{ company.address }}</p>
        {% if company.tax_id %}<p>Tax ID: {{ company.tax_id }}</p>{% endif %}
      </td>
      <td valign="top" align="right" width="32%">
        {% if config.layout.label.header %}<span class="zs-badge">&nbsp;{{ config.layout.label.header }}&nbsp;</span>{% endif %}
        <p class="zs-strong">{{ payroll.period }}</p>
        <p class="zs-muted">Pay date: {{ payroll.pay_date }}</p>
      </td>
      {% if logo and config.layout.logoPosition == 'right' %}<td width="70" valign="top" align="right"><img src="{{ company.logo_data_uri }}" alt="" class="zs-logo" height="48"></td>{% endif %}
    </tr>
  </table>
  <div class="zs-rule"></div>
{% elif block == 'employee' %}
  <div class="zs-section">
    {% if config.layout.label.employee %}<h2>{{ config.layout.label.employee }}</h2>{% endif %}
    <table class="zs-grid" width="100%">
      <tr><td class="zs-k">Name</td><td class="zs-v">{{ employee.name }}</td><td class="zs-k">Employee ID</td><td class="zs-v">{{ employee.id }}</td></tr>
      <tr><td class="zs-k">Designation</td><td class="zs-v">{{ employee.designation }}</td><td class="zs-k">Department</td><td class="zs-v">{{ employee.department }}</td></tr>
      <tr><td class="zs-k">Date of joining</td><td class="zs-v">{{ employee.date_of_joining }}</td><td class="zs-k">Payslip no.</td><td class="zs-v">{{ payroll.payslip_number }}</td></tr>
      <tr><td class="zs-k">Payable days</td><td class="zs-v">{{ payroll.payable_days }}{% if payroll.total_days %} / {{ payroll.total_days }}{% endif %}</td><td class="zs-k">{% if payroll.unpaid_days %}Unpaid days{% endif %}</td><td class="zs-v">{% if payroll.unpaid_days %}{{ payroll.unpaid_days }}{% endif %}</td></tr>
    </table>
  </div>
{% elif block == 'pay_tables' %}
  <table class="zs-section zs-pair" width="100%"><tr>
    <td width="50%" valign="top" class="zs-pair-left">
      <table class="zs-lines" width="100%">
        <tr><th>{{ config.layout.label.earnings }}</th><th class="zs-amt">Amount</th></tr>
        {% for line in earnings %}<tr><td>{{ line.label }}</td><td class="zs-amt">{{ line.amount_formatted }}</td></tr>{% endfor %}
        <tr class="zs-total"><td>{{ config.layout.label.gross or 'Gross pay' }}</td><td class="zs-amt">{{ totals.gross_pay_formatted }}</td></tr>
      </table>
    </td>
    <td width="50%" valign="top" class="zs-pair-right">
      <table class="zs-lines" width="100%">
        <tr><th>{{ config.layout.label.deductions }}</th><th class="zs-amt">Amount</th></tr>
        {% for line in deductions %}<tr><td>{{ line.label }}</td><td class="zs-amt">{{ line.amount_formatted }}</td></tr>{% endfor %}
        <tr class="zs-total"><td>{{ config.layout.label.total_deductions or 'Total deductions' }}</td><td class="zs-amt">{{ totals.total_deductions_formatted }}</td></tr>
      </table>
    </td>
  </tr></table>
{% elif block == 'earnings' %}
  <table class="zs-section zs-lines" width="100%">
    <tr><th>{{ config.layout.label.earnings }}</th><th class="zs-amt">Amount</th></tr>
    {% for line in earnings %}<tr><td>{{ line.label }}</td><td class="zs-amt">{{ line.amount_formatted }}</td></tr>{% endfor %}
  </table>
{% elif block == 'deductions' %}
  <table class="zs-section zs-lines" width="100%">
    <tr><th>{{ config.layout.label.deductions }}</th><th class="zs-amt">Amount</th></tr>
    {% for line in deductions %}<tr><td>{{ line.label }}</td><td class="zs-amt">{{ line.amount_formatted }}</td></tr>{% endfor %}
  </table>
{% elif block == 'employer' %}
  {% if employer.contributions %}
  <table class="zs-section zs-lines" width="100%">
    <tr><th>{{ config.layout.label.employer }}</th><th class="zs-amt">Amount</th></tr>
    {% for line in employer.contributions %}<tr><td>{{ line.label }}</td><td class="zs-amt">{{ line.amount_formatted }}</td></tr>{% endfor %}
    {% if employer.contributions|length > 1 %}<tr class="zs-subtotal"><td>Total employer contributions</td><td class="zs-amt">{{ employer.total_formatted }}</td></tr>{% endif %}
  </table>
  {% elif config.layout.employerWhenEmpty == 'nil' %}
  <table class="zs-section zs-lines" width="100%">
    <tr><th>{{ config.layout.label.employer }}</th><th class="zs-amt">Amount</th></tr>
    <tr><td>No employer contributions this period</td><td class="zs-amt">{{ empty_text }}</td></tr>
  </table>
  <p class="zs-muted zs-small">Paid by the employer in addition to your pay; not deducted from net pay.</p>
  {% endif %}
{% elif block == 'gross' %}
  <table class="zs-section zs-sum" width="100%"><tr><td>{{ config.layout.label.gross }}</td><td class="zs-amt" align="right">{{ totals.gross_pay_formatted }}</td></tr></table>
{% elif block == 'total_deductions' %}
  <table class="zs-section zs-sum" width="100%"><tr><td>{{ config.layout.label.total_deductions }}</td><td class="zs-amt" align="right">{{ totals.total_deductions_formatted }}</td></tr></table>
{% elif block == 'net' %}
  <table class="zs-section zs-net" width="100%"><tr>
    <td valign="middle">{{ config.layout.label.net }}{% if config.showNetInWords and totals.net_pay_in_words %}<br><span class="zs-words">{{ totals.net_pay_in_words }}</span>{% endif %}</td>
    <td valign="middle" align="right" class="zs-net-amount">{{ totals.net_pay_formatted }}</td>
  </tr></table>
{% elif block == 'payment' %}
  <div class="zs-section">
    {% if config.layout.label.payment %}<h2>{{ config.layout.label.payment }}</h2>{% endif %}
    <table class="zs-grid" width="100%">
      <tr><td class="zs-k">Payment method</td><td class="zs-v">{{ payment.mode }}</td><td class="zs-k">Pay date</td><td class="zs-v">{{ payroll.pay_date }}</td></tr>
      <tr><td class="zs-k">Payment status</td><td class="zs-v">{{ payment.status }}{% if payment.paid_on %} ({{ payment.paid_on }}){% endif %}</td><td class="zs-k">Payslip no.</td><td class="zs-v">{{ payroll.payslip_number }}</td></tr>
      {% if config.showEmployeeBank and employee.bank_name %}<tr><td class="zs-k">Bank</td><td class="zs-v">{{ employee.bank_name }}</td><td class="zs-k">Account</td><td class="zs-v">{{ employee.bank_account }}</td></tr>{% endif %}
    </table>
  </div>
{% elif block == 'notes' %}
  {% if notes.any %}
  <div class="zs-section">
    {% if config.layout.label.notes %}<h2>{{ config.layout.label.notes }}</h2>{% endif %}
    {% if notes.organization %}<p class="zs-note">{{ notes.organization }}</p>{% endif %}
    {% if notes.period %}<p class="zs-note"><span class="zs-strong">This pay period:</span> {{ notes.period }}</p>{% endif %}
    {% if notes.employee %}<p class="zs-note"><span class="zs-strong">For you:</span> {{ notes.employee }}</p>{% endif %}
    {% if notes.payment %}<p class="zs-note"><span class="zs-strong">Payment:</span> {{ notes.payment }}</p>{% endif %}
  </div>
  {% endif %}
{% elif block == 'statutory' %}
  {% if statutory.identifiers or statutory.declaration %}
  <div class="zs-section">
    {% if config.layout.label.statutory %}<h2>{{ config.layout.label.statutory }}</h2>{% endif %}
    {% if statutory.identifiers %}<table class="zs-grid" width="100%">
      {% for i in statutory.identifiers %}<tr><td class="zs-k">{{ i.label }}</td><td class="zs-v">{{ i.value or empty_text }}</td></tr>{% endfor %}
    </table>{% endif %}
    {% if statutory.declaration %}<p class="zs-muted zs-small">{{ statutory.declaration }}</p>{% endif %}
  </div>
  {% endif %}
{% elif block == 'footer' %}
  <div class="zs-footer">
    {% if config.layout.label.footer %}<p class="zs-strong">{{ config.layout.label.footer }}</p>{% endif %}
    <p>{{ disclaimer }}</p>
    <p>Generated on {{ generated_on }} · {{ company.name }}</p>
  </div>
{% endif %}
{% endfor %}
</div>"""

_SECTIONS_CSS = """body { font-family: Arial, Helvetica, sans-serif; color: #1e293b; background-color: #ffffff; font-size: 10pt; margin: 0; }
.zs { max-width: 820px; margin: 0 auto; padding: 20px; }
.zs p { margin: 0; }
.zs h1 { font-size: 16pt; color: var(--ps-primary); margin: 0 0 2px 0; }
.zs h2 { font-size: 10pt; color: var(--ps-primary); margin: 0 0 4px 0; text-transform: uppercase; letter-spacing: 1px; }
.zs-badge { background-color: var(--ps-primary); color: #ffffff; font-weight: bold; font-size: 9pt; padding: 3px 6px; }
.zs-muted { color: #64748b; }
.zs-strong { font-weight: bold; }
.zs-subtotal td { font-weight: bold; }
.zs-small { font-size: 8pt; margin-top: 3px; }
.zs-rule { border-bottom: 2px solid var(--ps-primary); margin: 8px 0 4px 0; }
.zs-section { margin-top: 12px; }
.zs-grid td { padding: 4px 6px; vertical-align: top; }
.zs-grid .zs-k { color: #64748b; width: 18%; }
.zs-grid .zs-v { font-weight: bold; width: 32%; }
.zs-pair-left { padding-right: 6px; }
.zs-pair-right { padding-left: 6px; }
.zs-lines { border-collapse: collapse; }
.zs-lines th { background-color: var(--ps-primary); color: #ffffff; text-align: left; padding: 5px 6px; }
.zs-lines td { padding: 4px 6px; border-bottom: 1px solid #e2e8f0; }
.zs-lines .zs-amt { text-align: right; }
.zs-lines .zs-total td { font-weight: bold; border-top: 2px solid var(--ps-primary); border-bottom: none; }
.zs-sum { border-collapse: collapse; }
.zs-sum td { padding: 6px; font-weight: bold; border-bottom: 1px solid #e2e8f0; }
.zs-net { background-color: var(--ps-primary); color: #ffffff; }
.zs-net td { padding: 10px 12px; color: #ffffff; }
.zs-net-amount { font-size: 16pt; font-weight: bold; }
.zs-words { font-size: 8pt; }
.zs-note { white-space: pre-line; }
.zs-footer { margin-top: 16px; padding-top: 8px; border-top: 1px solid #e2e8f0; color: #64748b; font-size: 8pt; }"""


STARTERS = {
    "CLASSIC_NAVY": {
        "name": "Classic Navy",
        "description": "Corporate layout: navy header, side-by-side earnings and deductions, net pay banner.",
        "html": _CLASSIC_NAVY_HTML,
        "css": _CLASSIC_NAVY_CSS,
        "configuration": {**DEFAULT_CONFIG},
    },
    "MODERN_EMERALD": {
        "name": "Modern Emerald",
        "description": "Light layout with an emerald accent bar, four-column employee details and a teal net pay panel.",
        "html": _MODERN_EMERALD_HTML,
        "css": _MODERN_EMERALD_CSS,
        "configuration": {**DEFAULT_CONFIG, "primaryColor": "#0F766E", "accentColor": "#ECFDF5"},
    },
    "ZOIKO_SECTIONS": {
        "name": "Zoiko Sections",
        "description": "Build it with the designer: choose, order and rename sections, columns, font, spacing, borders, "
                       "logo position and page size. No HTML needed.",
        "html": _SECTIONS_HTML,
        "css": _SECTIONS_CSS,
        "configuration": {**DEFAULT_CONFIG, "layout": DEFAULT_LAYOUT},
    },
}


# ── Field catalogue ──────────────────────────────────────────────────────────
# The key / value pairs a field-aware template (an exact-layout import) can
# show; the organisation includes or excludes each and may relabel it. Stored
# per template version in configuration_json["fields"] as
# {key: {include, label, code?}}; templates read config.fields.<key>.
#   side/code: an earnings or deduction row placed by line code — every line
#              not placed is summed into other_earnings / other_deductions.
#   flag:      also needs this existing setting on (showEmployeeBank, ...).
#   required:  always included (publish rules: name, net pay and the
#              'any other' rows that keep every line on the payslip).
# Labels are the fixture payslip's wording (Payslip_Blank_Template.pdf).

def _f(key, label, value, group, default=True, required=False, side=None, code=None, flag=None, hint=None):
    return {"key": key, "label": label, "value": value, "group": group, "defaultIncluded": default,
            "required": required, "side": side, "code": code, "flag": flag, "hint": hint}


FIELD_CATALOGUE = [
    _f("title", "Pay Slip for the month of", "payroll.period", "header"),
    _f("logo", "Company logo", "company.logo_data_uri", "header", flag="showCompanyLogo"),
    _f("company_name", "Company name", "company.name", "header"),
    _f("company_address", "Company address", "company.address", "header", default=False),
    _f("employee_id", "Employee ID", "employee.id", "employee"),
    _f("date_of_joining", "DOJ", "employee.date_of_joining", "employee"),
    _f("name", "Name", "employee.name", "employee", required=True),
    _f("pan", "Pan No.", "employee.pan", "employee"),
    _f("designation", "Designation", "employee.designation", "employee"),
    _f("paid_days", "Paid Days", "payroll.payable_days", "employee"),
    _f("department", "Department", "employee.department", "employee"),
    _f("bank_account", "Bank Account No.", "employee.bank_account", "employee", flag="showEmployeeBank"),
    _f("month_days", "Month Days", "payroll.month_days", "employee"),
    _f("ifsc", "IFSC", "employee.ifsc", "employee", flag="showEmployeeBank"),
    _f("payment_mode", "Mode of Payment", "payment.mode", "employee"),
    _f("bank_name", "Bank Name", "employee.bank_name", "employee", default=False, flag="showEmployeeBank"),
    _f("basic", "Basic Salary", "earnings_by_code", "earnings", side="earnings", code="basic"),
    _f("hra", "HRA", "earnings_by_code", "earnings", side="earnings", code="hra"),
    _f("conveyance", "Conv. Allowance", "earnings_by_code", "earnings", side="earnings", code="allowance_conveyance",
       hint="Uses the allowance with this code (allowance_<key> of the allowance component)."),
    _f("special", "Special Allowance", "earnings_by_code", "earnings", side="earnings", code="special"),
    _f("bonus", "Bonus", "earnings_by_code", "earnings", side="earnings", code="additional_compensation",
       hint="Additional compensation: rewards, bonus and other compensation together."),
    _f("other_earnings", "Other Earnings", "other_earnings", "earnings", required=True,
       hint="Every earnings line without its own row; shown only when not zero."),
    _f("employer_epf", "Employer Share of EPF", "employer.epf", "earnings",
       hint="Employer's cost — not part of gross pay or net pay."),
    _f("total_ctc", "Total CTC", "totals.ctc", "earnings",
       hint="Annual CTC ÷ 12 from the employee record (current value, not frozen) — not part of gross pay."),
    _f("gross", "Gross Earnings", "totals.gross_pay_formatted", "earnings", default=False),
    _f("tds", "TDS", "deductions_by_code", "deductions", side="deductions", code="tds"),
    _f("epf", "EPF Deduction", "deductions_by_code", "deductions", side="deductions", code="pf"),
    _f("advance", "Advance Deduction", "deductions_by_code", "deductions", side="deductions", code="advance",
       hint="No salary-advance deduction is recorded yet, so this shows the missing-value text (Nil by default)."),
    _f("other_deductions", "Any other", "other_deductions", "deductions", required=True,
       hint="Every deduction line without its own row (LOP, ESI, Professional Tax, ...)."),
    _f("total_deductions", "Total Deductions", "totals.total_deductions_formatted", "deductions"),
    _f("net_paid", "Net Paid", "totals.net_paid", "totals", required=True),
    _f("net_in_words", "Paid amount in words :", "totals.net_pay_in_words", "totals", flag="showNetInWords"),
    _f("note", "Note", "disclaimer", "footer"),
]
FIELDS_BY_KEY = {f["key"]: f for f in FIELD_CATALOGUE}
FIELD_GROUPS = ["header", "employee", "earnings", "deductions", "totals", "footer"]
_LABEL_UNSAFE = re.compile(r"[<>{}%=\"'`\\]")
_CODE = re.compile(r"[a-z0-9_]{1,80}")


def clean_label(value, limit: int = 80) -> str:
    """A field label as plain text: markup / template / attribute characters
    removed (same rule as the PDF importer)."""
    return _LABEL_UNSAFE.sub("", str(value or ""))[:limit].strip()


def normalize_fields(fields) -> dict:
    """Every catalogue field -> {include, label, code?, side?}. Unknown keys
    are dropped, required fields forced on, labels cleaned, codes checked."""
    if fields is not None and not isinstance(fields, dict):
        raise _bad_request("fields must be an object of field settings.")
    out = {}
    for f in FIELD_CATALOGUE:
        setting = (fields or {}).get(f["key"])
        setting = setting if isinstance(setting, dict) else {}
        include = bool(setting["include"]) if "include" in setting else f["defaultIncluded"]
        # The note is a sentence (the PDF's own footer wording); labels are short.
        label = clean_label(setting.get("label"), 200 if f["key"] == "note" else 80) or f["label"]
        entry = {"include": include or f["required"], "label": label}
        if f["side"]:
            code = str(setting.get("code") or f["code"]).strip().lower()
            if not _CODE.fullmatch(code):
                raise _bad_request(f"{f['label']}: line code must be lower-case letters, digits and _.")
            entry.update(code=code, side=f["side"])
        out[f["key"]] = entry
    return out


def resolved_fields(cfg: dict) -> dict:
    """Field settings as templates see them: the template's own, or the
    catalogue defaults; a field with a flag is shown only when that existing
    setting (showEmployeeBank / showCompanyLogo / showNetInWords) is on too."""
    fields = {k: dict(v) for k, v in (cfg.get("fields") or normalize_fields(None)).items()}
    for key, entry in fields.items():
        flag = FIELDS_BY_KEY[key]["flag"] if key in FIELDS_BY_KEY else None
        if flag and not cfg.get(flag, True):
            entry["include"] = False
    return fields


def field_catalogue() -> List[dict]:
    """The catalogue for the editor (no template expressions)."""
    return [{k: f[k] for k in ("key", "label", "group", "defaultIncluded", "required", "side", "code", "flag", "hint")}
            for f in FIELD_CATALOGUE]


def list_starters() -> List[dict]:
    return [
        {"key": key, "name": s["name"], "description": s["description"],
         "htmlContent": s["html"], "cssContent": s["css"], "configurationJson": s["configuration"]}
        for key, s in STARTERS.items()
    ]


# ── Validation ───────────────────────────────────────────────────────────────

def _bad_request(detail: str):
    return HTTPException(status.HTTP_400_BAD_REQUEST, detail=detail)


_FORBIDDEN_TAGS = re.compile(
    r"<\s*/?\s*(script|iframe|frame|frameset|object|embed|applet|meta|link|base|form|input|button|"
    r"textarea|select|svg|math|template|portal|noscript|style)\b",
    re.IGNORECASE,
)
_EVENT_HANDLER = re.compile(r"[\s/\"'`]on[a-z]+\s*=", re.IGNORECASE)
_BAD_SCHEME = re.compile(r"(javascript|vbscript|livescript)\s*:|data\s*:\s*text/", re.IGNORECASE)
_URL_ATTR = re.compile(
    r"\b(?:src|href|srcset|action|formaction|background|poster|xlink:href)\s*=\s*"
    r"(?:\"([^\"]*)\"|'([^']*)'|([^\s>]*))",
    re.IGNORECASE,
)
_LOGO_EXPR = re.compile(r"\{\{\s*company\.logo_data_uri\s*\}\}")
_STYLE_ATTR = re.compile(r"\bstyle\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.IGNORECASE)
_CSS_EXTERNAL = re.compile(r"@import|expression\s*\(|behavior\s*:|-moz-binding", re.IGNORECASE)
_CSS_URL = re.compile(r"url\s*\(\s*[\"']?\s*([^\"')\s]*)", re.IGNORECASE)
_COLOR = re.compile(r"^#[0-9a-fA-F]{3,8}$")
_BODY = re.compile(r"<body\b[^>]*>([\s\S]*?)(</body\s*>|$)", re.IGNORECASE)
_STYLE_BLOCK = re.compile(r"<style\b[^>]*>([\s\S]*?)</style\s*>", re.IGNORECASE)
_DOC_SHELL = re.compile(r"<!doctype[^>]*>|</?html\b[^>]*>|<head\b[^>]*>[\s\S]*?</head\s*>|</?body\b[^>]*>",
                        re.IGNORECASE)


def _check_markup(text: str, where: str) -> None:
    """Refuse anything that could execute or load something; checked on the raw
    text and on its entity-decoded form (so &#106;avascript: is caught too)."""
    for candidate in (text, _html.unescape(text)):
        if _FORBIDDEN_TAGS.search(candidate):
            raise _bad_request(f"{where}: <script>, <style>, <svg>, frames, forms and embedded objects are not allowed "
                               "(put styles in the CSS field).")
        if _EVENT_HANDLER.search(candidate):
            raise _bad_request(f"{where}: inline event handlers (onclick, onload, ...) are not allowed.")
        if _BAD_SCHEME.search(candidate):
            raise _bad_request(f"{where}: javascript:/vbscript:/data:text URLs are not allowed.")
        for groups in _URL_ATTR.findall(candidate):
            v = next((g for g in groups if g), "").strip().lower()
            if not v or v.startswith("#") or v.startswith("data:image/") or v.startswith("mailto:"):
                continue
            if _LOGO_EXPR.fullmatch(v):
                continue
            raise _bad_request(f"{where}: links and images may only use data:image/ URIs or "
                               "{{ company.logo_data_uri }} — external addresses are not allowed.")
        for groups in _STYLE_ATTR.findall(candidate):
            style = next((g for g in groups if g), "")
            if _CSS_EXTERNAL.search(style):
                raise _bad_request(f"{where}: style attributes may not use @import, expression() or behavior.")
            for value in _CSS_URL.findall(style):
                if not value.strip().lower().startswith("data:"):
                    raise _bad_request(f"{where}: style attributes may only use data: URIs in url() — "
                                       "external addresses are not allowed.")


def _check_css(css: str) -> None:
    for candidate in (css, _html.unescape(css)):
        if _CSS_EXTERNAL.search(candidate):
            raise _bad_request("CSS: @import, expression(), behavior and -moz-binding are not allowed.")
        for value in _CSS_URL.findall(candidate):
            if not value.strip().lower().startswith("data:"):
                raise _bad_request("CSS: url() may only reference data: URIs — external addresses are not allowed.")
        if "</" in candidate or "<!" in candidate:
            raise _bad_request("CSS: markup is not allowed in the stylesheet.")


# Every placeholder a template may use — must match build_payslip_context /
# sample_context. `None` = a plain value (no attributes of its own).
class _AnyKey(dict):
    """Schema for a mapping keyed by data (line codes): any key, each value
    shaped like `item`. A code a payslip doesn't have renders blank."""
    def __init__(self, item):
        super().__init__()
        self.item = item


_LINE = {"label": None, "amount": None, "amount_formatted": None,
         "code": None, "entitled": None, "entitled_formatted": None}
_IDENTIFIER = {"label": None, "value": None}
_BUCKET = {"amount": None, "amount_formatted": None, "labels": [None], "count": None}
_PAIR = {"entitled": None, "entitled_formatted": None, "paid": None, "paid_formatted": None}
PLACEHOLDER_SCHEMA = {
    "company": {"name": None, "address": None, "tax_id": None, "registration_no": None, "logo_data_uri": None},
    "employee": {"name": None, "id": None, "department": None, "designation": None, "date_of_joining": None,
                 "bank_name": None, "bank_account": None, "ifsc": None, "pan": None,
                 "identifiers": [_IDENTIFIER]},
    "payroll": {"period": None, "pay_date": None, "payslip_number": None, "total_days": None,
                "month_days": None, "payable_days": None, "unpaid_days": None, "country": None},
    "payment": {"mode": None, "status": None, "paid_on": None},
    "notes": {"organization": None, "period": None, "employee": None, "payment": None, "any": None},
    "statutory": {"identifiers": [_IDENTIFIER], "declaration": None},
    "currency": {"code": None, "symbol": None},
    "earnings": [_LINE],
    "deductions": [_LINE],
    "earnings_by_code": _AnyKey(_LINE),
    "deductions_by_code": _AnyKey(_LINE),
    "other_earnings": _BUCKET,
    "other_deductions": _BUCKET,
    "employer": {"epf": _PAIR, "contributions": [_LINE], "total": None, "total_formatted": None},
    "totals": {"gross_pay": None, "gross_pay_formatted": None, "total_deductions": None,
               "total_deductions_formatted": None, "net_pay": None, "net_pay_formatted": None,
               "net_paid": None, "net_pay_in_words": None, "ctc": _PAIR},
    "config": {**{key: None for key in DEFAULT_CONFIG}, "pdfFonts": None, "countries": [None], "emptyValue": None, "mandatoryRules": None,
               "layout": {"blocks": [None], "label": {k: None for k in SECTION_KEYS}, "columns": None,
                          "fontFamily": None, "fontSize": None, "align": None, "logoPosition": None,
                          "borders": None, "spacing": None, "amountWidth": None, "notesText": None,
                          "paymentNote": None, "employerWhenEmpty": None,
                          "page": {"size": None, "orientation": None, "marginMm": None}},
               "fields": {f["key"]: {"include": None, "label": None, "code": None, "side": None}
                          for f in FIELD_CATALOGUE}},
    "disclaimer": None,
    "generated_on": None,
    "empty_text": None,
}
_ANY = object()          # a template's own variable ({% set %}, macro args, loops over other things)
_BUILTINS = {"range": _ANY, "loop": _ANY, "caller": _ANY, "varargs": _ANY, "kwargs": _ANY}
# What a payslip must show before its template can be published (Phase 4,
# 2026-12-26: the universal mandatory content + the country's statutory
# identifiers). Each entry: placeholder -> description; _MANDATORY_ALTERNATIVES
# lists other placeholders that show the same thing.
REQUIRED_PLACEHOLDERS = {
    "company.name": "the company name",
    "employee.name": "the employee's name",
    "employee.id": "the employee ID",
    "payroll.period": "the pay period",
    "payroll.pay_date": "the pay date",
    "earnings": "the earnings lines",
    "deductions": "the deduction lines",
    "totals.gross_pay_formatted": "gross pay",
    "totals.total_deductions_formatted": "total deductions",
    "totals.net_pay_formatted": "net pay",
    "employee.identifiers": "the country's statutory identifiers",
}
_MANDATORY_ALTERNATIVES = {
    "totals.gross_pay_formatted": ("totals.gross_pay",),
    "totals.total_deductions_formatted": ("totals.total_deductions",),
    "totals.net_pay_formatted": ("totals.net_paid", "totals.net_pay"),
    "employee.identifiers": ("statutory.identifiers",),
}
# Identifier rows that are bank / payment routing, not statutory IDs: shown, but not mandatory.
_NON_STATUTORY_IDENTIFIERS = frozenset({"IFSC", "Sort Code", "BSB Code", "ABA Routing No.", "ACH Routing No.",
                                        "Bank/Branch Code", "IBAN", "Payment Mode"})


def _resolve(node, scope):
    """Schema for a Name/Getattr/Getitem chain, or _ANY, or raises KeyError(path)."""
    if isinstance(node, nodes.Name):
        if node.name in scope:
            return scope[node.name], node.name
        raise KeyError(node.name)
    if isinstance(node, (nodes.Getattr, nodes.Getitem)):
        if isinstance(node, nodes.Getattr):
            attr = node.attr
        elif isinstance(node.arg, nodes.Const) and isinstance(node.arg.value, str):
            attr = node.arg.value
        else:   # numeric / computed index: element of a list, or anything
            parent, path = _resolve(node.node, scope)
            if isinstance(parent, list):
                return parent[0], f"{path}[]"
            return _ANY, f"{path}[]"
        parent, path = _resolve(node.node, scope)
        full = f"{path}.{attr}"
        if parent is _ANY or parent is None:   # None: a plain value; its str methods are fine
            return _ANY, full
        if isinstance(parent, _AnyKey):        # earnings_by_code.<any code>
            if not re.fullmatch(r"[a-z0-9_]{1,80}", attr):
                raise KeyError(full)
            return parent.item, full
        if isinstance(parent, dict) and attr in parent:
            return parent[attr], full
        raise KeyError(full)
    return _ANY, "?"


def _check_placeholders(tree) -> set:
    """Refuse unknown placeholders (a misspelt name would otherwise render
    blank). Returns the set of placeholder paths the template uses."""
    scope = {**PLACEHOLDER_SCHEMA, **_BUILTINS}
    # Names the template declares itself.
    for node in tree.find_all((nodes.Assign, nodes.AssignBlock)):
        for name in node.target.find_all(nodes.Name) if not isinstance(node.target, nodes.Name) else [node.target]:
            scope[name.name] = _ANY
    for node in tree.find_all((nodes.Macro, nodes.CallBlock)):
        for arg in getattr(node, "args", []):
            scope[arg.name] = _ANY
    # Loop variables take the shape of one item of what they loop over.
    for node in tree.find_all(nodes.For):
        try:
            item, _path = _resolve(node.iter, scope)
        except KeyError:
            item = _ANY
        element = item[0] if isinstance(item, list) else _ANY
        if isinstance(node.target, nodes.Name):
            scope[node.target.name] = element
        else:
            for name in node.target.find_all(nodes.Name):
                scope[name.name] = _ANY

    used, unknown = set(), []
    outer = set()
    for node in tree.find_all((nodes.Getattr, nodes.Getitem)):
        outer.add(id(node.node))
    for node in tree.find_all((nodes.Name, nodes.Getattr, nodes.Getitem)):
        if id(node) in outer or (isinstance(node, nodes.Name) and node.ctx != "load"):
            continue
        try:
            _schema, path = _resolve(node, scope)
            used.add(path)
            parts = path.replace("[]", "").split(".")
            for i in range(1, len(parts)):
                used.add(".".join(parts[:i]))
        except KeyError as exc:
            unknown.append(exc.args[0])
    if unknown:
        names = ", ".join(sorted(set(unknown)))
        raise _bad_request(f"Unknown placeholder(s): {names}. Use the names in the placeholder list "
                           "(for example employee.name, totals.net_pay_formatted, earnings).")
    return used


# A field-aware template shows the lines through the keyed views plus the
# 'any other' row, which together are still every line of the payslip.
_LINES_EQUIVALENT = {
    "earnings": ("earnings_by_code", "other_earnings"),
    "deductions": ("deductions_by_code", "other_deductions"),
}


def _missing(used: set) -> List[Tuple[str, str]]:
    out = []
    for path, label in REQUIRED_PLACEHOLDERS.items():
        if path in used or any(a in used for a in _MANDATORY_ALTERNATIVES.get(path, ())):
            continue
        alt = _LINES_EQUIVALENT.get(path)
        if alt and all(p in used for p in alt):
            continue
        out.append((path, label))
    return out


def missing_required(fragment: str) -> List[str]:
    """Descriptions of the required placeholders a template does not use."""
    return [label for _path, label in _missing(_check_jinja(fragment))]


def _check_jinja(source: str) -> set:
    env = _sandbox()
    try:
        tree = env.parse(source)
    except jinja2.TemplateSyntaxError as exc:
        raise _bad_request(f"Template syntax error at line {exc.lineno}: {exc.message}")
    for node in tree.find_all((nodes.Include, nodes.Import, nodes.FromImport, nodes.Extends)):
        raise _bad_request("Template: include / import / extends are not allowed.")
    for node in tree.find_all((nodes.EvalContextModifier, nodes.ScopedEvalContextModifier)):
        raise _bad_request("Template: turning autoescape off is not allowed.")
    for node in tree.find_all(nodes.Filter):
        if node.name in ("safe", "attr"):
            raise _bad_request(f"Template: the '{node.name}' filter is not allowed.")
    for node in tree.find_all(nodes.MarkSafe):
        raise _bad_request("Template: marking output as safe is not allowed.")
    return _check_placeholders(tree)


def normalize_html(html_content: str) -> Tuple[str, str]:
    """Reduce an uploaded document to a body fragment. Returns (fragment,
    css pulled out of any <style> blocks)."""
    text = html_content or ""
    css = "\n".join(m.strip() for m in _STYLE_BLOCK.findall(text))
    text = _STYLE_BLOCK.sub("", text)
    body = _BODY.search(text)
    if body:
        text = body.group(1)
    text = _DOC_SHELL.sub("", text)
    return text.strip(), css


def normalize_config(config: Optional[dict]) -> dict:
    """The six display settings, plus — only for templates that have them —
    field settings and the PDF font mode. A config without 'fields' normalises
    exactly as before."""
    out = {**DEFAULT_CONFIG}
    config = config or {}
    if "fields" in config:
        out["fields"] = normalize_fields(config["fields"])
    if config.get("pdfFonts") == "full":
        out["pdfFonts"] = "full"
    if config.get("mandatoryRules"):
        out["mandatoryRules"] = 1          # published under the Phase 4 rules: every payslip is checked
    if config.get("emptyValue") is not None:
        if config["emptyValue"] not in EMPTY_VALUE_CHOICES:
            raise _bad_request("emptyValue must be one of: " + ", ".join(EMPTY_VALUE_CHOICES) + ".")
        out["emptyValue"] = config["emptyValue"]
    if config.get("countries"):
        raw = config["countries"]
        if not isinstance(raw, list) or len(raw) > 60:
            raise _bad_request("countries must be a list of country codes.")
        codes = []
        for c in raw:
            code = str(c or "").strip().upper()
            if not re.fullmatch(r"[A-Z]{2}", code):
                raise _bad_request("countries must be two-letter country codes such as IN or UK.")
            if code not in codes:
                codes.append(code)
        out["countries"] = codes
    if config.get("layout"):
        out["layout"] = normalize_layout(config["layout"])
        if out["layout"]["fontFamily"] == "serif":
            out["pdfFonts"] = "full"        # the serif face only exists in the full PDF font set
    for key, value in config.items():
        if key not in DEFAULT_CONFIG:
            continue
        if key in ("primaryColor", "accentColor"):
            if not isinstance(value, str) or not _COLOR.match(value.strip()):
                raise _bad_request(f"{key} must be a hex colour such as #1E3A8A.")
            out[key] = value.strip()
        elif key == "disclaimerText":
            out[key] = str(value or "")[:500]
        else:
            out[key] = bool(value)
    return out


def validate_template(html_content: str, css_content: Optional[str]) -> Tuple[str, str, List[str]]:
    """Validate a template for saving. Returns (html_fragment, css, warnings).
    Raises 400 on anything unsafe or unparseable."""
    if not html_content or not html_content.strip():
        raise _bad_request("Template HTML cannot be empty.")
    if len(html_content.encode("utf-8")) > MAX_HTML_BYTES:
        raise _bad_request(f"Template HTML is larger than {MAX_HTML_BYTES // 1000} KB.")
    css = css_content or ""
    if len(css.encode("utf-8")) > MAX_CSS_BYTES:
        raise _bad_request(f"Template CSS is larger than {MAX_CSS_BYTES // 1000} KB.")
    fragment, inline_css = normalize_html(html_content)
    if inline_css:
        css = (css + "\n" + inline_css).strip()
    _check_markup(fragment, "HTML")
    used = _check_jinja(fragment)
    if css:
        _check_css(css)
    warnings = [f"'{path}' ({label}) is not used — it must be before the template can be published."
                for path, label in _missing(used)]
    return fragment, css, warnings


# ── Rendering ────────────────────────────────────────────────────────────────

class _PayslipSandbox(SandboxedEnvironment):
    """Sandbox with autoescape and limits on range() and on string/list
    multiplication and powers, so a template cannot exhaust the server."""
    intercepted_binops = frozenset(["*", "**"])

    def call_binop(self, context, operator, left, right):
        if operator == "**":
            if isinstance(right, (int, float)) and abs(right) > 64:
                raise SecurityError("exponent too large")
            return left ** right
        if operator == "*":
            for seq, n in ((left, right), (right, left)):
                if isinstance(seq, (str, list, tuple)) and isinstance(n, int) and n * max(len(seq), 1) > 10_000:
                    raise SecurityError("result too large")
            return left * right
        return super().call_binop(context, operator, left, right)


def _limited_range(*args):
    r = range(*args)
    if len(r) > 1000:
        raise SecurityError("range() is limited to 1000 items")
    return r


def _sandbox() -> SandboxedEnvironment:
    env = _PayslipSandbox(autoescape=True, undefined=jinja2.ChainableUndefined,
                          finalize=lambda value: "" if value is None else value)
    env.globals = {"range": _limited_range}
    return env


_CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; "
        "form-action 'none'; base-uri 'none'")


def _render_body(fragment: str, context: dict) -> str:
    """Render a template fragment in the sandbox; 400 on any template error."""
    try:
        return _sandbox().from_string(fragment).render(**context)
    except SecurityError as exc:
        raise _bad_request(f"Template refused by the sandbox: {exc}")
    except jinja2.TemplateError as exc:
        raise _bad_request(f"Template could not be rendered: {exc}")
    except (TypeError, ValueError, ArithmeticError, AttributeError, KeyError) as exc:
        raise _bad_request(f"Template could not be rendered: {exc}")


def render_document(fragment: str, css: Optional[str], context: dict) -> str:
    """Render a template fragment into a complete, self-contained HTML
    document. No evaluation watermark (removed 2026-12-02)."""
    body = _render_body(fragment, context)
    cfg = context.get("config") or DEFAULT_CONFIG
    variables = f":root {{ --ps-primary: {cfg['primaryColor']}; --ps-accent: {cfg['accentColor']}; }}"
    safe_css = ((css or "") + "\n" + layout_css(cfg)).replace("</", "<\\/")
    return (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
        f"<meta http-equiv=\"Content-Security-Policy\" content=\"{_CSP}\">"
        f"<style>{variables}</style><style>{safe_css}</style>"
        f"</head><body>{body}</body></html>"
    )


# ── PDF (xhtml2pdf) ──────────────────────────────────────────────────────────
# xhtml2pdf supports a CSS 2.1 subset: the template's colour variables are
# substituted, its font-family is replaced by a Unicode TTF (the same files
# the reportlab payslip uses) so ₹ / Polish letters render, and it may load
# nothing but those font files and inline data: images — no URL, no file.

_PDF_FONT = "PayslipSans"
_CSS_VAR = re.compile(r"var\(\s*--ps-(primary|accent)\s*(?:,[^)]*)?\)")
_FONT_DECL = re.compile(r"font-family\s*:[^;}]*", re.IGNORECASE)


class PdfRenderError(Exception):
    """The PDF engine failed; callers fall back to the standard payslip PDF."""


def _font_files() -> Optional[Tuple[str, str]]:
    import os
    from app.modules.payroll import service as payroll_service
    for regular, bold in payroll_service.unicode_font_candidates():
        if os.path.isfile(regular):
            return regular, (bold if os.path.isfile(bold) else regular)
    return None


def _pdf_css(css: Optional[str], cfg: dict, has_font: bool) -> str:
    out = _CSS_VAR.sub(lambda m: cfg["primaryColor"] if m.group(1) == "primary" else cfg["accentColor"], css or "")
    if has_font:
        out = _FONT_DECL.sub(f"font-family: {_PDF_FONT}", out)
    return out.replace("</", "<\\/")


def _pdf_resource_policy(fonts):
    """No network at all; local reads confined to the font directories;
    bounded size, image pixels, element depth and render time."""
    from pathlib import Path
    from xhtml2pdf.config.resources import ResourceAccessPolicy

    fonts = tuple(fonts or ())
    font_dirs = sorted({str(Path(p).parent) for p in fonts}) if fonts else []
    return ResourceAccessPolicy(
        allow_remote=False,
        allow_private_networks=False,
        base_dir=Path(font_dirs[0]) if font_dirs else None,
        extra_roots=tuple(Path(d) for d in font_dirs[1:]),
        max_local_bytes=4_000_000,          # a 2 MB logo as a data: URI, or a font file
        max_image_pixels=25_000_000,
        # Standard mode: 2 fonts + logo (unchanged); full fonts: up to 8 faces + logo.
        max_resources=max(4, len(set(fonts)) + 2),
        max_render_seconds=20,
        max_document_bytes=2_000_000,
        max_depth=64,
    )


# ── Full fonts (exact-layout templates: config.pdfFonts == "full") ──────────
# Regular / bold / italic / bold-italic of a sans and a serif family, so
# bold-italic labels and a serif company name survive the PDF engine. Only
# templates that ask for it; every other template's PDF is unchanged.
_FULL_SANS, _FULL_SERIF = "PayslipFullSans", "PayslipFullSerif"
_SERIF_NAMES = re.compile(
    r"(?<![\w-])(serif|times|times new roman|georgia|garamond|cambria|book antiqua|palatino|"
    r"palatino linotype|dejavu serif|liberation serif|noto serif|bookman|century schoolbook)\b",
    re.IGNORECASE)
_FONT_SHORTHAND = re.compile(r"(?<![\w-])font\s*:\s*([^;}]*)", re.IGNORECASE)


def _family_for(value: str) -> str:
    return _FULL_SERIF if _SERIF_NAMES.search(value.replace('"', "").replace("'", "")) else _FULL_SANS


def _full_font_css(css: str) -> str:
    """font-family -> the full sans or serif family (by the families named);
    the `font:` shorthand gets an explicit font-family after it."""
    css = _FONT_DECL.sub(lambda m: f"font-family: {_family_for(m.group(0))}", css)
    return _FONT_SHORTHAND.sub(lambda m: f"{m.group(0)}; font-family: {_family_for(m.group(1))}", css)


def _full_font_faces() -> Tuple[str, List[str]]:
    """(@font-face rules, font files) for full fonts; ('', []) if none exist."""
    from app.modules.payroll import service as payroll_service
    faces = payroll_service.pdf_font_faces()
    rules, files = [], []
    for family, name in (("sans", _FULL_SANS), ("serif", _FULL_SERIF)):
        for style, path in (faces.get(family) or {}).items():
            weight = " font-weight: bold;" if "bold" in style else ""
            italic = " font-style: italic;" if "italic" in style else ""
            rules.append(f'@font-face {{ font-family: {name}; src: url("{path.replace(chr(92), "/")}");{weight}{italic} }}')
            files.append(path)
    if not rules:
        return "", []
    return " ".join(rules) + f" body {{ font-family: {_FULL_SANS}; }} ", files


def html_to_pdf(body_html: str, css: Optional[str], cfg: dict) -> bytes:
    """A4 PDF of an already-rendered template body."""
    import io
    import os
    from xhtml2pdf import pisa

    css = (css or "") + "\n" + layout_css(cfg)       # layout templates: font / spacing / borders / widths
    if (cfg or {}).get("pdfFonts") == "full":
        face, font_paths = _full_font_faces()
        styles = _CSS_VAR.sub(lambda m: cfg["primaryColor"] if m.group(1) == "primary" else cfg["accentColor"],
                              css or "")
        styles = (_full_font_css(styles) if font_paths else styles).replace("</", "<\\/")
        fonts = tuple(font_paths)
    else:
        fonts = _font_files()
        face = ""
        if fonts:
            regular, bold = (p.replace("\\", "/") for p in fonts)
            face = (f'@font-face {{ font-family: {_PDF_FONT}; src: url("{regular}"); }} '
                    f'@font-face {{ font-family: {_PDF_FONT}; src: url("{bold}"); font-weight: bold; }} '
                    f'body {{ font-family: {_PDF_FONT}; }} ')
        styles = _pdf_css(css, cfg, bool(fonts))
    allowed = {os.path.normcase(os.path.normpath(p)) for p in (fonts or ())}
    document = (
        "<html><head><meta charset=\"utf-8\"><style>"
        + page_css(cfg) + face + styles +
        f"</style></head><body>{body_html}</body></html>"
    )
    blocked = []

    def link_callback(uri, rel):
        if uri.startswith("data:"):
            return uri
        if os.path.normcase(os.path.normpath(uri)) in allowed:
            return uri
        blocked.append(uri)
        return ""          # nothing else is ever fetched or read

    buf = io.BytesIO()
    try:
        result = pisa.CreatePDF(src=document, dest=buf, encoding="utf-8", link_callback=link_callback,
                                resource_policy=_pdf_resource_policy(fonts))
    except Exception as exc:  # noqa: BLE001 — engine failure, never a payroll failure
        raise PdfRenderError(str(exc)) from exc
    if result.err or not buf.getvalue():
        raise PdfRenderError(f"PDF engine reported {result.err} error(s)")
    if blocked:
        logger.warning("Payslip template PDF: refused to load %d resource(s)", len(blocked))
    return buf.getvalue()


# ── Payslip context ──────────────────────────────────────────────────────────

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven",
         "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _words_below_thousand(n: int) -> str:
    parts = []
    if n >= 100:
        parts.append(_ONES[n // 100] + " Hundred")
        n %= 100
    if n >= 20:
        parts.append(_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))
    elif n:
        parts.append(_ONES[n])
    return " ".join(parts)


def _international_words(amount: int) -> str:
    if amount == 0:
        return "Zero"
    parts = []
    for value, name in ((10 ** 9, "Billion"), (10 ** 6, "Million"), (1000, "Thousand"), (1, "")):
        chunk, amount = divmod(amount, value)
        if chunk:
            parts.append((_words_below_thousand(chunk) + (" " + name if name else "")).strip())
    return " ".join(parts)


def amount_in_words(amount, country: str) -> str:
    from app.modules.payroll import service as payroll_service
    whole = int(round(float(amount or 0)))
    if country == "IN":
        return f"Rupees {payroll_service._amount_to_words(whole)} Only"
    sign = "Minus " if whole < 0 else ""
    return f"{sign}{_international_words(abs(whole))} Only"


def _mask_account(acc) -> str:
    if not acc:
        return ""
    s = str(acc)
    return s if len(s) <= 4 else "X" * (len(s) - 4) + s[-4:]


def _fmt_date(value) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        try:
            value = datetime.strptime(value[:10], "%Y-%m-%d").date()
        except ValueError:
            return value
    try:
        return value.strftime("%d-%b-%Y")
    except AttributeError:
        return str(value)


def _money(symbol: str, value) -> str:
    """The country's own way of writing money (money_format.py) when `symbol` is a MoneySymbol, as the standard PDF, the on-screen
    payslip and the run review write it; a plain symbol keeps "symbol 1,234.56"."""
    country = getattr(symbol, "country", None)
    if country:
        from app.modules.payroll.money_format import format_money
        return format_money(float(value or 0), country, str(symbol))
    return f"{symbol} {float(value or 0):,.2f}"


def _line(symbol: str, label: str, amount) -> dict:
    return {"label": label, "amount": float(amount or 0), "amount_formatted": _money(symbol, amount)}


def _coded_line(symbol: str, code: str, label: str, amount) -> dict:
    """A payslip line with its stable code. 'entitled' is the full-month
    amount: stored components are never prorated (LOP is its own deduction
    line), so it is the stored amount itself."""
    line = _line(symbol, label, amount)
    line.update(code=code, entitled=line["amount"], entitled_formatted=line["amount_formatted"])
    return line


def _by_code(symbol: str, lines: List[dict]) -> dict:
    """{code: line}. Two lines with one code (e.g. two allowances with the
    same key) are merged so the keyed view still adds up to the list."""
    out: dict = {}
    for line in lines:
        code = line["code"]
        if code in out:
            merged = Decimal(str(out[code]["amount"])) + Decimal(str(line["amount"]))
            out[code] = _coded_line(symbol, code, out[code]["label"], merged)
        else:
            out[code] = dict(line)
    return out


def _amount_pair(symbol: str, value) -> Optional[dict]:
    """{entitled, paid} (+ _formatted) for a value shown outside the earnings
    / deductions lists (employer EPF, CTC). None when there is no value."""
    if value is None:
        return None
    v = float(value or 0)
    f = _money(symbol, v)
    return {"entitled": v, "entitled_formatted": f, "paid": v, "paid_formatted": f}


def placed_codes(config: Optional[dict]) -> Tuple[set, set]:
    """(earning codes, deduction codes) that have a row of their own in this
    template's field settings — every other line is summed into
    other_earnings / other_deductions."""
    earn, ded = set(), set()
    for setting in ((config or {}).get("fields") or {}).values():
        if not isinstance(setting, dict) or not setting.get("include", True):
            continue
        target = earn if setting.get("side") == "earnings" else ded if setting.get("side") == "deductions" else None
        if target is not None and setting.get("code"):
            target.add(setting["code"])
    return earn, ded


def _bucket(symbol: str, lines: List[dict], placed: set) -> dict:
    """Sum of the lines without a row of their own ('Any other')."""
    rest = [line for line in lines if line["code"] not in placed]
    total = sum((Decimal(str(line["amount"])) for line in rest), Decimal("0"))
    return {"amount": float(total), "amount_formatted": _money(symbol, total),
            "labels": [line["label"] for line in rest], "count": len(rest)}


def _line_views(symbol: str, earnings: List[dict], deductions: List[dict], cfg: dict) -> dict:
    """Keyed and 'any other' views of the lines. Derived from the same lists
    the tie-out check uses, so they always add up to the stored totals."""
    placed_earn, placed_ded = placed_codes(cfg)
    return {
        "earnings_by_code": _by_code(symbol, earnings),
        "deductions_by_code": _by_code(symbol, deductions),
        "other_earnings": _bucket(symbol, earnings, placed_earn),
        "other_deductions": _bucket(symbol, deductions, placed_ded),
    }


class NotRepresentable(Exception):
    """The payslip cannot be shown through a template; show the statutory one.
    `reason` is a diagnostic code (TIE_OUT_MISMATCH, PAYSLIP_BLOCKED, BELGIUM);
    `detail` explains it (amounts, missing lines)."""

    def __init__(self, message: str, reason: str = "NOT_REPRESENTABLE", detail: Optional[dict] = None):
        super().__init__(message)
        self.reason = reason
        self.detail = detail or {}


def _tie_out_detail(data: dict, earned: Decimal, gross: Decimal, deducted: Decimal, total: Decimal) -> dict:
    """What doesn't add up, in money, and the stored values that explain it."""
    out = {
        "earningsLines": float(earned), "storedGross": float(gross), "earningsDifference": float(gross - earned),
        "deductionLines": float(deducted), "storedTotalDeductions": float(total),
        "deductionsDifference": float(total - deducted),
    }
    # Stored amounts that are inside the totals but have no payslip line.
    explained = []
    lwf = Decimal(str(data.get("employeeLwf") or 0))
    if lwf and abs((total - deducted) - lwf) <= _RECONCILE_TOLERANCE:
        explained.append("Labour Welfare Fund (employee) is in total deductions but has no payslip line.")
    if not explained and (total - deducted) and not (gross - earned):
        explained.append("Total deductions include an amount that has no payslip line.")
    if not explained and (gross - earned):
        explained.append("Gross pay includes an amount that has no payslip line.")
    out["explanation"] = explained
    return out


def build_payslip_context(db: Session, organization_id: int, payslip_id: int, config: Optional[dict] = None
                          ) -> Tuple[dict, PayslipItem]:
    """The template context for one payslip of this organisation."""
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.models import CompanyComplianceDetails
    from app.modules.organizations.models import Organization

    data, item, run = payroll_service.get_payslip_by_id(db, payslip_id, organization_id)
    if item.status in (PayslipStatus.FAILED, PayslipStatus.PARTIAL):
        raise NotRepresentable("This payslip is blocked or partially calculated; it is shown in the standard format.",
                               "PAYSLIP_BLOCKED", {"status": str(getattr(item.status, "value", item.status))})

    country = payroll_service._normalize_country(data.get("country"))
    earnings_items, deduction_items = payroll_service.payslip_line_items_coded(dict(data), country)
    gross = Decimal(str(data.get("salary") or 0))
    total_deductions = Decimal(str(data.get("totalDeductions") or 0))
    earned = sum((Decimal(str(v or 0)) for _c, _l, v in earnings_items), Decimal("0"))
    deducted = sum((Decimal(str(v or 0)) for _c, _l, v in deduction_items), Decimal("0"))
    if abs(earned - gross) > _RECONCILE_TOLERANCE or abs(deducted - total_deductions) > _RECONCILE_TOLERANCE:
        raise NotRepresentable(
            "This payslip's statutory breakdown has lines a template cannot show; it is shown in the standard format.",
            "TIE_OUT_MISMATCH", _tie_out_detail(data, earned, gross, deducted, total_deductions))

    from app.modules.payroll.money_format import MoneySymbol
    symbol = MoneySymbol(country, payroll_service._get_currency_symbol(country))
    cfg = normalize_config(config)

    company = db.query(CompanyComplianceDetails).filter(
        CompanyComplianceDetails.organization_id == organization_id).first()
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    logo = None
    if cfg.get("showCompanyLogo") and org is not None and getattr(org, "logo_path", None):
        from app.modules.organizations.router import _read_logo_data_uri
        logo = _read_logo_data_uri(org.logo_path)

    identifiers = [{"label": label, "value": value or ""}
                   for label, value in payroll_service._payslip_identity_rows(country, data)
                   # QA BUG-004: another country's payslip never shows an identifier row with no value.
                   if country == "IN" or value not in (None, "", "-")]
    net = data.get("netPay") or 0
    earnings = [_coded_line(symbol, code, label, amount) for code, label, amount in earnings_items]
    deductions = [_coded_line(symbol, code, label, amount) for code, label, amount in deduction_items]

    # Monthly CTC = the employee's annual CTC / 12, read from the employee
    # record (not stored on the payslip): shown for information only, never
    # part of earnings, deductions or the tie-out.
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll.models import PayrollEmployee
    annual_ctc = (organization_scoped(db, PayrollEmployee, organization_id)
                  .filter(PayrollEmployee.id == item.employee_id).with_entities(PayrollEmployee.ctc).scalar())
    monthly_ctc = (Decimal(str(annual_ctc)) / Decimal(12)).quantize(Decimal("0.01")) if annual_ctc else None
    employer_pf = data.get("employerPf")

    from app.modules.payroll.bank_routing import payment_mode_label
    paid = str(getattr(item.status, "value", item.status) or "") == "Paid"

    context = {
        "company": {
            "name": getattr(company, "name", None) or (org.organization_name if org else ""),
            "address": getattr(company, "address", None) or "",
            "tax_id": getattr(company, "tax_no", None) or "",
            "registration_no": getattr(company, "employer_id", None) or "",
            "logo_data_uri": logo,
        },
        "employee": {
            "name": data.get("employee") or "",
            "id": data.get("employeeCode") or "",      # the employee code (FR015), never the internal database id
            "department": data.get("department") or "",
            "designation": data.get("designation") or "",
            "date_of_joining": _fmt_date(data.get("dateOfJoining")),
            "bank_name": data.get("bankName") or "",
            "bank_account": _mask_account(data.get("bankAccount")),
            "ifsc": data.get("ifsc") or "",
            "pan": data.get("pan") or "",
            "identifiers": identifiers,
        },
        "payroll": {
            "period": data.get("period") or "",
            "pay_date": _fmt_date(data.get("payDate")),
            "payslip_number": data.get("payslipNumber") or "",
            "total_days": data.get("totalWorkingDays"),
            "month_days": data.get("totalWorkingDays"),
            "payable_days": data.get("payableDays"),
            "unpaid_days": data.get("unpaidLeaveDays"),
            "country": country,
        },
        "payment": {"mode": payment_mode_label(country), "status": "Paid" if paid else "Not yet paid",
                    "paid_on": _fmt_date(item.paid_at) if paid and item.paid_at else ""},
        "notes": _notes_view(cfg, getattr(run, "notes", None), item.notes),
        "statutory": {"identifiers": identifiers, "declaration": _STATUTORY_DECLARATIONS.get(country, "")},
        "currency": {"code": payroll_service._get_currency_code(country), "symbol": symbol},
        "earnings": earnings,
        "deductions": deductions,
        **_line_views(symbol, earnings, deductions, cfg),
        "employer": {"epf": _amount_pair(symbol, employer_pf) if employer_pf else None,
                     **_employer_view(symbol, country, data)},
        "totals": {
            "gross_pay": float(gross), "gross_pay_formatted": _money(symbol, gross),
            "total_deductions": float(total_deductions), "total_deductions_formatted": _money(symbol, total_deductions),
            "net_pay": float(net), "net_pay_formatted": _money(symbol, net),
            "net_paid": _money(symbol, net),
            "net_pay_in_words": amount_in_words(net, country),
            "ctc": _amount_pair(symbol, monthly_ctc),
        },
        "config": {**cfg, "fields": resolved_fields(cfg), "layout": resolved_layout(cfg)},
        "disclaimer": cfg["disclaimerText"],
        "generated_on": _fmt_date(date.today()),
        "empty_text": empty_text(cfg, symbol),
    }
    return context, item


def sample_context(country: str = "IN", config: Optional[dict] = None) -> dict:
    """Illustrative data for the editor preview (no real person)."""
    from app.modules.payroll import service as payroll_service
    country = payroll_service._normalize_country(country)
    from app.modules.payroll.money_format import MoneySymbol
    symbol = MoneySymbol(country, payroll_service._get_currency_symbol(country))
    cfg = normalize_config(config)
    # Same totals as before (gross 82,000 / deductions 12,400 / net 69,600);
    # Special Allowance is split so every common row has a sample value.
    earnings = [("basic", "Basic Salary", 50000), ("hra", "House Rent Allowance (HRA)", 20000),
                ("allowance_conveyance", "Conveyance Allowance", 1600), ("special", "Special Allowance", 8400),
                ("additional_compensation", "Bonus", 2000)]
    deductions = [("tds", "Income Tax", 6200), ("pf", "Provident Fund (PF)", 6000),
                  ("professional_tax", "Professional Tax", 200)]
    gross = sum(v for _c, _l, v in earnings)
    ded = sum(v for _c, _l, v in deductions)
    net = gross - ded
    earning_lines = [_coded_line(symbol, c, label, amount) for c, label, amount in earnings]
    deduction_lines = [_coded_line(symbol, c, label, amount) for c, label, amount in deductions]
    from app.modules.payroll.bank_routing import payment_mode_label
    return {
        "company": {"name": "Example Company Ltd", "address": "1 Example Street, Example City",
                    "tax_id": "TAX-0000000", "registration_no": "REG-0000", "logo_data_uri": None},
        "employee": {"name": "Sample Employee", "id": 1001, "department": "Engineering",
                     "designation": "Software Engineer", "date_of_joining": "01-Apr-2024",
                     "bank_name": "Example Bank", "bank_account": "XXXXXXXX1234",
                     "ifsc": "EXMP0001234", "pan": "XXXXX1234X",
                     "identifiers": [{"label": "PAN / Tax ID" if country == "IN" else "Tax ID", "value": "XXXXX1234X"}]},
        "payroll": {"period": "June 2026", "pay_date": "30-Jun-2026", "payslip_number": "PS-000001",
                    "total_days": 30, "month_days": 30, "payable_days": 30, "unpaid_days": 0, "country": country},
        "payment": {"mode": payment_mode_label(country), "status": "Paid", "paid_on": "30-Jun-2026"},
        "notes": _notes_view(cfg, "Salary revision effective from this month.", None),
        "statutory": {"identifiers": [{"label": "PAN / Tax ID" if country == "IN" else "Tax ID", "value": "XXXXX1234X"}],
                      "declaration": _STATUTORY_DECLARATIONS.get(country, "")},
        "currency": {"code": payroll_service._get_currency_code(country), "symbol": symbol},
        "earnings": earning_lines,
        "deductions": deduction_lines,
        **_line_views(symbol, earning_lines, deduction_lines, cfg),
        "employer": {"epf": _amount_pair(symbol, 1800),
                     **_employer_view(symbol, country, {_SAMPLE_EMPLOYER[country]: 1800}
                                      if country in _SAMPLE_EMPLOYER else {})},
        "totals": {"gross_pay": gross, "gross_pay_formatted": _money(symbol, gross),
                   "total_deductions": ded, "total_deductions_formatted": _money(symbol, ded),
                   "net_pay": net, "net_pay_formatted": _money(symbol, net),
                   "net_paid": _money(symbol, net),
                   "net_pay_in_words": amount_in_words(net, country),
                   "ctc": _amount_pair(symbol, gross + 1800)},
        "config": {**cfg, "fields": resolved_fields(cfg), "layout": resolved_layout(cfg)},
        "disclaimer": cfg["disclaimerText"],
        "generated_on": _fmt_date(date.today()),
        "empty_text": empty_text(cfg, symbol),
    }


# ── Serialisation ────────────────────────────────────────────────────────────

def _version_dict(v: Optional[PayslipTemplateVersion], with_content: bool = True) -> Optional[dict]:
    if v is None:
        return None
    out = {
        "id": v.id,
        "versionNumber": v.version_number,
        "status": v.status,
        "changeSummary": v.change_summary,
        "publishedAt": v.published_at.isoformat() if v.published_at else None,
    }
    if with_content:
        out.update({"htmlContent": v.html_content, "cssContent": v.css_content or "",
                    "configurationJson": normalize_config(v.configuration_json)})
    return out


def _template_dict(t: PayslipTemplate, assigned_countries: List[str], assigned_scopes: Optional[List[dict]] = None) -> dict:
    versions = list(t.versions)
    latest = versions[-1] if versions else None
    active = next((v for v in reversed(versions) if v.status == "Active"), None)
    return {
        "id": t.id,
        "code": t.code,
        "name": t.name,
        "description": t.description or "",
        "country": t.jurisdiction_country,
        "sourceStarter": t.source_starter,
        "isArchived": bool(t.is_archived),
        "latestVersion": _version_dict(latest),
        "activeVersion": _version_dict(active, with_content=False),
        "hasUnpublishedChanges": bool(latest and latest.status == "Draft"),
        "assignedCountries": assigned_countries,
        # Every scope this template is used for (employee, category, country, organisation default).
        "assignedScopes": assigned_scopes or [],
        "updatedAt": (t.updated_at or t.created_at).isoformat() if (t.updated_at or t.created_at) else None,
    }


# ── Lookups (always org-scoped) ──────────────────────────────────────────────

def _get_template(db: Session, organization_id: int, template_id: int) -> PayslipTemplate:
    t = db.query(PayslipTemplate).filter(
        PayslipTemplate.id == template_id, PayslipTemplate.organization_id == organization_id).first()
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Payslip template not found.")
    return t


def _assignments(db: Session, organization_id: int) -> List[PayslipTemplateAssignment]:
    return db.query(PayslipTemplateAssignment).filter(
        PayslipTemplateAssignment.organization_id == organization_id).all()


# ── Assignment scopes ────────────────────────────────────────────────────────
# First match wins: one employee -> the employee's category -> the payslip's
# country -> the organisation default -> (none) the standard payslip.
SCOPE_EMPLOYEE, SCOPE_CATEGORY, SCOPE_COUNTRY, SCOPE_DEFAULT = "EMPLOYEE", "CATEGORY", "COUNTRY", "ORG_DEFAULT"
SCOPE_ORDER = (SCOPE_EMPLOYEE, SCOPE_CATEGORY, SCOPE_COUNTRY, SCOPE_DEFAULT)
_NO_COUNTRY = "-"     # jurisdiction_country of an employee / category assignment


def _category_labels() -> dict:
    from app.modules.payroll.policy.models import EmployeeCategoryType
    return {c.value: c.value.replace("_", " ").title() for c in EmployeeCategoryType}


def _category_key(value: Optional[str]) -> str:
    from app.modules.payroll.short_days import _category_key as key
    return key(value)


def scope_keys_for(country: Optional[str], employee_id: Optional[int], category: Optional[str]) -> List[str]:
    """The scope keys a payslip is matched against, most specific first."""
    keys = []
    if employee_id:
        keys.append(f"{SCOPE_EMPLOYEE}:{int(employee_id)}")
    if category:
        keys.append(f"{SCOPE_CATEGORY}:{_category_key(category)}")
    if country:
        c = _normalize_scope(country)
        if c != ALL_COUNTRIES:
            keys.append(f"{SCOPE_COUNTRY}:{c}")
    keys.append(SCOPE_DEFAULT)
    return keys


def _scope_label(a: PayslipTemplateAssignment, employee_names: Optional[dict] = None) -> str:
    from app.modules.billing.jurisdiction_entitlement import country_name
    if a.scope_type == SCOPE_EMPLOYEE:
        return (employee_names or {}).get(a.employee_id) or f"Employee #{a.employee_id}"
    if a.scope_type == SCOPE_CATEGORY:
        return _category_labels().get(a.category or "", a.category or "") + " employees"
    if a.scope_type == SCOPE_COUNTRY:
        return country_name(a.jurisdiction_country)
    return "Organisation default"


def _employee_names(db: Session, organization_id: int, ids) -> dict:
    ids = [i for i in set(ids) if i]
    if not ids:
        return {}
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll.models import PayrollEmployee
    rows = (organization_scoped(db, PayrollEmployee, organization_id).filter(PayrollEmployee.id.in_(ids))
            .with_entities(PayrollEmployee.id, PayrollEmployee.name, PayrollEmployee.employee_code).all())
    return {i: f"{n} ({c})" if c else n for i, n, c in rows}


def _scope_view(a: PayslipTemplateAssignment, employee_names: dict, codes: set) -> dict:
    return {
        "scopeKey": a.scope_key, "scopeType": a.scope_type, "label": _scope_label(a, employee_names),
        "country": a.jurisdiction_country if a.scope_type in (SCOPE_COUNTRY, SCOPE_DEFAULT) else None,
        "employeeId": a.employee_id, "category": a.category,
        "templateId": a.template_id, "templateName": a.template.name if a.template else None,
        "versionId": a.version_id, "versionNumber": a.version.version_number if a.version else None,
        # A country the organisation no longer runs payroll in: kept so payslips
        # already issued there keep their layout; can be removed.
        "countryInactive": a.scope_type == SCOPE_COUNTRY and a.jurisdiction_country not in codes,
    }


def _sorted_assignments(assignments) -> list:
    return sorted(assignments, key=lambda a: (SCOPE_ORDER.index(a.scope_type) if a.scope_type in SCOPE_ORDER else 9,
                                              a.scope_key))


def _normalize_scope(country: Optional[str]) -> str:
    c = (country or "").strip().upper()
    if not c or c in ("ALL", "GLOBAL", "DEFAULT"):
        return ALL_COUNTRIES
    if c == "GB":
        c = "UK"
    if not re.fullmatch(r"[A-Z]{2,3}", c):
        raise _bad_request("Country must be a 2-letter code such as IN, UK or US, or ALL.")
    return c


def org_countries(db: Session, organization_id: int) -> List[dict]:
    """The countries this organisation runs (or has run) payroll in — its
    default country first, then its entitled countries, REMOVED ones left
    out — the same rule the platform uses for country-specific setup
    (billing.jurisdiction_entitlement.org_payroll_countries). Read-only."""
    from app.modules.billing import jurisdiction_entitlement as entitlement
    from app.modules.billing.models import OrganizationJurisdiction

    codes = entitlement.org_payroll_countries(db, organization_id)
    statuses = dict(db.query(OrganizationJurisdiction.country_code, OrganizationJurisdiction.status).filter(
        OrganizationJurisdiction.organization_id == organization_id).all())
    return [{"code": code, "name": entitlement.country_name(code), "status": statuses.get(code, entitlement.ACTIVE)}
            for code in codes]


def _be_refuse_template_scope(scope: str) -> str:
    """Belgium (ZP-BE-ENG-001 Block H1): templates never apply to Belgian
    payslips — they only render through the Belgian §11 layout."""
    if scope == "BE":
        from app.modules.payroll.belgium_payslip_pdf import BE_TEMPLATE_REFUSAL
        raise _bad_request(BE_TEMPLATE_REFUSAL)
    return scope


def _org_scope(db: Session, organization_id: int, country: Optional[str]) -> str:
    """ALL, or one of the organisation's own countries — never any other."""
    scope = _normalize_scope(country)
    _be_refuse_template_scope(scope)
    if scope == ALL_COUNTRIES:
        return scope
    if scope not in {c["code"] for c in org_countries(db, organization_id)}:
        from app.modules.billing.jurisdiction_entitlement import country_name
        raise _bad_request(f"Your organisation doesn't run payroll in {country_name(scope)} ({scope}). "
                           "Choose one of its countries, or All countries.")
    return scope


def _sample_country(db: Optional[Session], organization_id: Optional[int], country: Optional[str]) -> str:
    """Country for sample-data previews: the requested one if the organisation
    has it, else its default country, else India."""
    codes = [c["code"] for c in org_countries(db, organization_id)] if db is not None and organization_id else []
    wanted = _normalize_scope(country) if country else None
    if wanted and wanted != ALL_COUNTRIES and (not codes or wanted in codes):
        return _be_refuse_template_scope(wanted)
    return _be_refuse_template_scope(codes[0]) if codes else "IN"


def get_template_detail(db: Session, organization_id: int, template_id: int) -> dict:
    t = _get_template(db, organization_id, template_id)
    mine = _sorted_assignments([a for a in _assignments(db, organization_id) if a.template_id == t.id])
    names = _employee_names(db, organization_id, [a.employee_id for a in mine])
    assigned = sorted(a.jurisdiction_country for a in mine if a.scope_type in (SCOPE_COUNTRY, SCOPE_DEFAULT))
    return _template_dict(t, assigned, [{"scopeKey": a.scope_key, "label": _scope_label(a, names)} for a in mine])


def list_templates(db: Session, organization_id: int) -> dict:
    templates = db.query(PayslipTemplate).filter(
        PayslipTemplate.organization_id == organization_id
    ).order_by(PayslipTemplate.is_archived.asc(), PayslipTemplate.name.asc()).all()
    assignments = _sorted_assignments(_assignments(db, organization_id))
    names = _employee_names(db, organization_id, [a.employee_id for a in assignments])
    by_template: dict = {}
    scopes_by_template: dict = {}
    for a in assignments:
        if a.scope_type in (SCOPE_COUNTRY, SCOPE_DEFAULT):
            by_template.setdefault(a.template_id, []).append(a.jurisdiction_country)
        scopes_by_template.setdefault(a.template_id, []).append({"scopeKey": a.scope_key, "label": _scope_label(a, names)})
    countries = org_countries(db, organization_id)
    codes = {c["code"] for c in countries}
    return {
        "starters": list_starters(),
        "fieldCatalogue": field_catalogue(),
        "countryFields": {c["code"]: mapping_choices(c["code"]) for c in countries},
        "layoutSections": layout_sections(),
        "templates": [_template_dict(t, sorted(by_template.get(t.id, [])), scopes_by_template.get(t.id, []))
                      for t in templates],
        "categories": [{"key": k, "label": v} for k, v in _category_labels().items()],
        # Only this organisation's own countries can be chosen; with one
        # country there is nothing to choose and the UI hides the picker.
        "countries": countries,
        "singleCountry": len(countries) <= 1,
        # Most specific first: the order a payslip is matched in.
        "assignments": [_scope_view(a, names, codes) for a in assignments],
    }


# ── Mutations ────────────────────────────────────────────────────────────────

def _audit_template_action(db: Session, organization_id: int, action: str, actor_id: Optional[int], **detail) -> None:
    """Best-effort row in the payslip audit log (payslip_settings.record); committed with the change."""
    from app.modules.payroll import payslip_settings
    logger.info("payslip template %s org=%s actor=%s %s", action, organization_id, actor_id, detail)
    payslip_settings.record(db, organization_id, action, actor_id, detail=detail or None, commit=False)


def _unique_code(db: Session, organization_id: int, wanted: Optional[str], name: str) -> str:
    base = re.sub(r"[^A-Z0-9]+", "-", (wanted or name or "TEMPLATE").upper()).strip("-")[:50] or "TEMPLATE"
    if wanted:
        if db.query(PayslipTemplate.id).filter(PayslipTemplate.organization_id == organization_id,
                                               PayslipTemplate.code == base).first():
            raise HTTPException(status.HTTP_409_CONFLICT, detail=f"Template code '{base}' is already used.")
        return base
    code, n = base, 1
    while db.query(PayslipTemplate.id).filter(PayslipTemplate.organization_id == organization_id,
                                              PayslipTemplate.code == code).first():
        n += 1
        code = f"{base[:46]}-{n}"
    return code


def create_template(db: Session, organization_id: int, actor_id: Optional[int], data: dict) -> dict:
    name = (data.get("name") or "").strip()
    starter_key = (data.get("starter") or "").strip().upper() or None
    starter = STARTERS.get(starter_key) if starter_key else None
    if starter_key and starter is None:
        raise _bad_request(f"Unknown starter '{starter_key}'.")
    if not name:
        name = f"{starter['name']} (copy)" if starter else ""
    if not name:
        raise _bad_request("Template name is required.")

    html_content = data.get("htmlContent") or (starter or STARTERS["CLASSIC_NAVY"])["html"]
    css_content = data.get("cssContent") if data.get("htmlContent") else (starter or STARTERS["CLASSIC_NAVY"])["css"]
    config = data.get("configurationJson") or (starter or STARTERS["CLASSIC_NAVY"])["configuration"]
    config = {"emptyValue": NEW_TEMPLATE_EMPTY_VALUE, **config}     # new templates print Nil unless told otherwise
    fragment, css, warnings = validate_template(html_content, css_content)
    config = normalize_config(config)
    country = _org_scope(db, organization_id, data.get("country"))
    country = None if country == ALL_COUNTRIES else country

    t = PayslipTemplate(
        organization_id=organization_id,
        code=_unique_code(db, organization_id, (data.get("code") or "").strip() or None, name),
        name=name[:200],
        description=(data.get("description") or (starter["description"] if starter else "")).strip() or None,
        jurisdiction_country=country,
        source_starter=starter_key,
        created_by_id=actor_id,
    )
    db.add(t)
    db.flush()
    db.add(PayslipTemplateVersion(
        organization_id=organization_id, template_id=t.id, version_number=1, status="Draft",
        html_content=fragment, css_content=css, configuration_json=config,
        change_summary=(data.get("changeSummary") or "Initial draft")[:300], created_by_id=actor_id,
    ))
    _audit_template_action(db, organization_id, "template_created", actor_id, templateId=t.id, name=t.name, starter=starter_key)
    db.commit()
    db.refresh(t)
    out = get_template_detail(db, organization_id, t.id)
    out["warnings"] = warnings
    return out


def update_template(db: Session, organization_id: int, template_id: int, actor_id: Optional[int], data: dict) -> dict:
    t = _get_template(db, organization_id, template_id)
    if t.is_archived:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This template is archived.")
    if "name" in data and (data.get("name") or "").strip():
        t.name = data["name"].strip()[:200]
    if "description" in data:
        t.description = (data.get("description") or "").strip() or None
    if "country" in data:
        c = _org_scope(db, organization_id, data.get("country"))
        t.jurisdiction_country = None if c == ALL_COUNTRIES else c

    versions = list(t.versions)
    latest = versions[-1] if versions else None
    warnings: List[str] = []
    content_keys = ("htmlContent", "cssContent", "configurationJson")
    if any(k in data for k in content_keys) or latest is None:
        html_content = data.get("htmlContent") if data.get("htmlContent") is not None else (
            latest.html_content if latest else STARTERS["CLASSIC_NAVY"]["html"])
        css_content = data.get("cssContent") if "cssContent" in data else (latest.css_content if latest else "")
        config = data.get("configurationJson") if "configurationJson" in data else (
            latest.configuration_json if latest else None)
        fragment, css, warnings = validate_template(html_content, css_content)
        config = normalize_config(config)
        if latest is not None and latest.status == "Draft":
            latest.html_content, latest.css_content, latest.configuration_json = fragment, css, config
            if data.get("changeSummary"):
                latest.change_summary = data["changeSummary"][:300]
        else:
            db.add(PayslipTemplateVersion(
                organization_id=organization_id, template_id=t.id,
                version_number=(latest.version_number + 1) if latest else 1, status="Draft",
                html_content=fragment, css_content=css, configuration_json=config,
                change_summary=(data.get("changeSummary") or "Draft revision")[:300], created_by_id=actor_id,
            ))
    t.updated_at = datetime.utcnow()
    _audit_template_action(db, organization_id, "template_saved", actor_id, templateId=t.id, name=t.name)
    db.commit()
    db.refresh(t)
    out = get_template_detail(db, organization_id, t.id)
    out["warnings"] = warnings
    return out


def publish_template(db: Session, organization_id: int, template_id: int, actor_id: Optional[int]) -> dict:
    """Make the latest Draft the Active version. Countries already using this
    template move to the new version (payslips already issued keep theirs)."""
    t = _get_template(db, organization_id, template_id)
    if t.is_archived:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This template is archived.")
    versions = list(t.versions)
    latest = versions[-1] if versions else None
    if latest is None or latest.status != "Draft":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="There are no unpublished changes to publish.")
    # Re-validate: rules may have tightened since the draft was saved.
    validate_template(latest.html_content, latest.css_content)
    # A template without real payslip data would show the same static text
    # on every employee's payslip.
    missing = missing_required(latest.html_content)
    if missing:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            detail="This template cannot be published until it shows " + ", ".join(missing) +
                                   ". Add those placeholders and save the draft again.")
    # The placeholders are there; check they are actually shown (a field switched
    # off or a condition can still hide them) on a sample payslip of each country
    # the template is made for.
    cfg = normalize_config(latest.configuration_json)
    for country in (_template_countries(cfg) or [t.jurisdiction_country or "IN"]):
        ctx = sample_context(country, cfg)
        hidden = missing_mandatory_output(_render_body(latest.html_content, ctx), ctx)
        if hidden:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                detail="This template cannot be published: it hides " + ", ".join(hidden) +
                                       " (a field is switched off or a condition hides it). Show them and save "
                                       "the draft again.")
    latest.configuration_json = {**(latest.configuration_json or {}), "mandatoryRules": 1}
    for v in versions:
        if v.status == "Active":
            v.status = "Archived"
    latest.status = "Active"
    latest.published_by_id = actor_id
    latest.published_at = datetime.utcnow()
    for a in _assignments(db, organization_id):
        if a.template_id == t.id:
            a.version_id = latest.id
            a.assigned_by_id = actor_id
    t.updated_at = datetime.utcnow()
    _audit_template_action(db, organization_id, "template_published", actor_id, templateId=t.id, name=t.name,
           versionNumber=latest.version_number)
    db.commit()
    return get_template_detail(db, organization_id, t.id)


def _scope_for(db: Session, organization_id: int, scope_type: Optional[str], country: Optional[str],
               employee_id, category: Optional[str]) -> dict:
    """The assignment row fields for a requested scope; refuses anything outside this organisation."""
    st = (scope_type or "").strip().upper()
    if not st:
        st = SCOPE_DEFAULT if _normalize_scope(country) == ALL_COUNTRIES else SCOPE_COUNTRY
    if st == SCOPE_DEFAULT:
        return {"scope_type": st, "scope_key": SCOPE_DEFAULT, "jurisdiction_country": ALL_COUNTRIES,
                "employee_id": None, "category": None}
    if st == SCOPE_COUNTRY:
        code = _org_scope(db, organization_id, country)
        if code == ALL_COUNTRIES:
            return _scope_for(db, organization_id, SCOPE_DEFAULT, None, None, None)
        return {"scope_type": st, "scope_key": f"{SCOPE_COUNTRY}:{code}", "jurisdiction_country": code,
                "employee_id": None, "category": None}
    if st == SCOPE_CATEGORY:
        key = _category_key(category) if category else ""
        if key not in _category_labels():
            raise _bad_request("Choose an employee category: " + ", ".join(_category_labels().values()) + ".")
        return {"scope_type": st, "scope_key": f"{SCOPE_CATEGORY}:{key}", "jurisdiction_country": _NO_COUNTRY,
                "employee_id": None, "category": key}
    if st == SCOPE_EMPLOYEE:
        try:
            emp_id = int(employee_id)
        except (TypeError, ValueError):
            raise _bad_request("Choose the employee this template is for.")
        from app.core.authz.scopes import organization_scoped
        from app.modules.payroll.models import PayrollEmployee
        row = (organization_scoped(db, PayrollEmployee, organization_id).filter(PayrollEmployee.id == emp_id)
               .with_entities(PayrollEmployee.id, PayrollEmployee.country_code).first())
        if row is None:
            raise _bad_request("That employee isn't in your organisation.")
        _be_refuse_template_scope((row[1] or "").strip().upper())
        return {"scope_type": st, "scope_key": f"{SCOPE_EMPLOYEE}:{emp_id}", "jurisdiction_country": _NO_COUNTRY,
                "employee_id": emp_id, "category": None}
    raise _bad_request("Scope must be ORG_DEFAULT, COUNTRY, CATEGORY or EMPLOYEE.")


def assign_template(db: Session, organization_id: int, actor_id: Optional[int], template_id: int,
                    country: Optional[str], scope_type: Optional[str] = None, employee_id=None,
                    category: Optional[str] = None) -> dict:
    t = _get_template(db, organization_id, template_id)
    if t.is_archived:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This template is archived.")
    active = next((v for v in reversed(list(t.versions)) if v.status == "Active"), None)
    if active is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Publish the template before assigning it.")
    fields = _scope_for(db, organization_id, scope_type, country, employee_id, category)
    if fields["scope_type"] == SCOPE_COUNTRY and not version_fits_country(active, fields["jurisdiction_country"]):
        raise _bad_request(f"This template is made for {', '.join(_template_countries(active.configuration_json))} "
                           f"only, so it can't be assigned to {fields['jurisdiction_country']}.")
    a = db.query(PayslipTemplateAssignment).filter(
        PayslipTemplateAssignment.organization_id == organization_id,
        PayslipTemplateAssignment.scope_key == fields["scope_key"]).first()
    if a is None:
        a = PayslipTemplateAssignment(organization_id=organization_id, **fields)
        db.add(a)
    else:
        for k, v in fields.items():
            setattr(a, k, v)
    a.template_id, a.version_id, a.assigned_by_id = t.id, active.id, actor_id
    _audit_template_action(db, organization_id, "template_assigned", actor_id, templateId=t.id, name=t.name,
           scope=fields["scope_key"], versionNumber=active.version_number)
    db.commit()
    return list_templates(db, organization_id)


def _scope_key_from_path(value: Optional[str]) -> str:
    """DELETE /assignments/{key}: a scope key (EMPLOYEE:42, CATEGORY:intern, COUNTRY:IN, ORG_DEFAULT), or — as
    before — a bare country code or ALL."""
    raw = (value or "").strip()
    head = raw.split(":", 1)[0].upper()
    if head in (SCOPE_EMPLOYEE, SCOPE_CATEGORY, SCOPE_COUNTRY) and ":" in raw:
        rest = raw.split(":", 1)[1].strip()
        if head == SCOPE_COUNTRY:
            return f"{SCOPE_COUNTRY}:{_normalize_scope(rest)}"
        return f"{head}:{rest.lower() if head == SCOPE_CATEGORY else rest}"
    if head == SCOPE_DEFAULT:
        return SCOPE_DEFAULT
    c = _normalize_scope(raw)
    return SCOPE_DEFAULT if c == ALL_COUNTRIES else f"{SCOPE_COUNTRY}:{c}"


def unassign(db: Session, organization_id: int, country: Optional[str], actor_id: Optional[int] = None) -> dict:
    key = _scope_key_from_path(country)
    removed = db.query(PayslipTemplateAssignment).filter(
        PayslipTemplateAssignment.organization_id == organization_id,
        PayslipTemplateAssignment.scope_key == key).delete(synchronize_session=False)
    if removed:
        _audit_template_action(db, organization_id, "template_unassigned", actor_id, scope=key)
    db.commit()
    return list_templates(db, organization_id)


def _remove_all_assignments(db: Session, organization_id: int, template_id: int) -> int:
    return db.query(PayslipTemplateAssignment).filter(
        PayslipTemplateAssignment.organization_id == organization_id,
        PayslipTemplateAssignment.template_id == template_id).delete(synchronize_session=False)


def deactivate_template(db: Session, organization_id: int, template_id: int, actor_id: Optional[int] = None) -> dict:
    """Stop using a template everywhere (every assignment removed) but keep it and its versions, ready to be
    assigned again. Payslips already issued with it keep it."""
    t = _get_template(db, organization_id, template_id)
    removed = _remove_all_assignments(db, organization_id, t.id)
    _audit_template_action(db, organization_id, "template_deactivated", actor_id, templateId=t.id, name=t.name, removed=removed)
    db.commit()
    return list_templates(db, organization_id)


def archive_template(db: Session, organization_id: int, template_id: int, actor_id: Optional[int] = None) -> dict:
    """Archive (never delete: issued payslips may point at its versions) and
    remove it from every scope it was assigned to."""
    t = _get_template(db, organization_id, template_id)
    _remove_all_assignments(db, organization_id, t.id)
    t.is_archived = True
    t.updated_at = datetime.utcnow()
    _audit_template_action(db, organization_id, "template_archived", actor_id, templateId=t.id, name=t.name)
    db.commit()
    return list_templates(db, organization_id)


def duplicate_template(db: Session, organization_id: int, template_id: int, actor_id: Optional[int] = None) -> dict:
    """A new template (Draft v1) copied from this one's latest version. Nothing is assigned."""
    src = _get_template(db, organization_id, template_id)
    versions = list(src.versions)
    latest = versions[-1] if versions else None
    if latest is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This template has no content to copy.")
    name = f"{src.name} (copy)"[:200]
    t = PayslipTemplate(
        organization_id=organization_id, code=_unique_code(db, organization_id, None, name), name=name,
        description=src.description, jurisdiction_country=src.jurisdiction_country,
        source_starter=src.source_starter, created_by_id=actor_id,
    )
    db.add(t)
    db.flush()
    db.add(PayslipTemplateVersion(
        organization_id=organization_id, template_id=t.id, version_number=1, status="Draft",
        html_content=latest.html_content, css_content=latest.css_content,
        configuration_json=normalize_config(latest.configuration_json),
        change_summary=f"Copied from {src.name} v{latest.version_number}"[:300], created_by_id=actor_id,
    ))
    _audit_template_action(db, organization_id, "template_duplicated", actor_id, templateId=t.id, name=t.name, fromTemplateId=src.id)
    db.commit()
    return get_template_detail(db, organization_id, t.id)


def list_versions(db: Session, organization_id: int, template_id: int) -> dict:
    """Every version, newest first, with who saved / published it — for the history view (read-only)."""
    from app.modules.auth.models import User
    t = _get_template(db, organization_id, template_id)
    versions = list(t.versions)
    user_ids = {v.created_by_id for v in versions} | {v.published_by_id for v in versions}
    user_ids.discard(None)
    users = {}
    if user_ids:
        users = {u.id: f"{u.first_name or ''} {u.last_name or ''}".strip() or u.email
                 for u in db.query(User).filter(User.id.in_(user_ids), User.organization_id == organization_id).all()}
    out = []
    for v in reversed(versions):
        d = _version_dict(v)
        d.update({"createdAt": v.created_at.isoformat() if v.created_at else None,
                  "createdBy": users.get(v.created_by_id), "publishedBy": users.get(v.published_by_id),
                  # Effective from = when it was published (Active versions apply to payslips approved after that).
                  "effectiveFrom": v.published_at.isoformat() if v.published_at else None})
        out.append(d)
    return {"templateId": t.id, "templateName": t.name, "versions": out}


# ── Preview / render ─────────────────────────────────────────────────────────

# Diagnostic codes: why a payslip is shown in the standard format instead of
# through a template (preview / Sample PDF with a real payslip, 409 details,
# logs). Messages are for the operator; nothing here changes a payslip.
DIAGNOSTIC_MESSAGES = {
    "TIE_OUT_MISMATCH": "This payslip's lines don't add up to its stored gross pay / total deductions, so it "
                        "would be shown in the standard format.",
    "PAYSLIP_BLOCKED": "This payslip is blocked or partially calculated, so it is shown in the standard format.",
    "BELGIUM": "Belgian payslips always use the Belgian payslip layout; templates never apply to them.",
    "RENDER_ERROR": "The template could not be filled in with this payslip's data.",
    "ENGINE_FAILURE": "The PDF engine could not turn this template into a PDF; the standard PDF would be used.",
    "NOT_ASSIGNED": "No template is assigned for this payslip's country, so it uses the standard format.",
}


def _diagnostic(code: str, message: Optional[str] = None, detail: Optional[dict] = None) -> dict:
    return {"code": code, "message": message or DIAGNOSTIC_MESSAGES.get(code, code), "detail": detail or {}}


def _preview_context(db: Optional[Session], organization_id: Optional[int], payslip_id, country, config):
    """(context, diagnostic) for a preview: sample data, or — with payslip_id —
    that payslip of this organisation, rendered with the draft's settings.
    A payslip the template can't show gives (None, diagnostic)."""
    if payslip_id in (None, ""):
        return sample_context(_sample_country(db, organization_id, country), config), None
    try:
        payslip_id = int(payslip_id)
    except (TypeError, ValueError):
        raise _bad_request("payslipId must be a payslip number.")
    if db is None or organization_id is None:
        raise _bad_request("A payslip can only be previewed inside an organisation.")
    item = db.query(PayslipItem).filter(
        PayslipItem.id == payslip_id, PayslipItem.organization_id == organization_id).first()
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Payslip {payslip_id} not found.")
    if (item.country_code or "").strip().upper() == "BE":
        return None, _diagnostic("BELGIUM")
    try:
        context, _item = build_payslip_context(db, organization_id, payslip_id, config)
    except NotRepresentable as exc:
        return None, _diagnostic(exc.reason, DIAGNOSTIC_MESSAGES.get(exc.reason, str(exc)), exc.detail)
    return context, None


def preview(html_content: str, css_content: Optional[str], config: Optional[dict], country: Optional[str],
            db: Optional[Session] = None, organization_id: Optional[int] = None, payslip_id=None) -> dict:
    """The draft rendered with sample data, or with a real payslip (payslip_id):
    then 'diagnostics' says why that payslip would fall back to the standard
    format, if it would (renderedHtml is then empty)."""
    fragment, css, warnings = validate_template(html_content, css_content)
    context, diagnostic = _preview_context(db, organization_id, payslip_id, country, config)
    if diagnostic:
        return {"renderedHtml": "", "warnings": warnings, "diagnostics": diagnostic}
    if payslip_id in (None, ""):
        return {"renderedHtml": render_document(fragment, css, context), "warnings": warnings, "diagnostics": None}
    try:
        html = render_document(fragment, css, context)
    except HTTPException as exc:
        return {"renderedHtml": "", "warnings": warnings,
                "diagnostics": _diagnostic("RENDER_ERROR", f"{DIAGNOSTIC_MESSAGES['RENDER_ERROR']} {exc.detail}")}
    return {"renderedHtml": html, "warnings": warnings, "diagnostics": None}


def preview_pdf(html_content: str, css_content: Optional[str], config: Optional[dict],
                country: Optional[str], db: Optional[Session] = None,
                organization_id: Optional[int] = None, payslip_id=None) -> bytes:
    """The template as a PDF with sample data (or a real payslip) — what a
    downloaded payslip will look like. 409 / 422 carry a diagnostic."""
    fragment, css, _warnings = validate_template(html_content, css_content)
    context, diagnostic = _preview_context(db, organization_id, payslip_id, country, config)
    if diagnostic:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=diagnostic)
    try:
        return html_to_pdf(_render_body(fragment, context), css, context["config"])
    except PdfRenderError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=_diagnostic(
            "ENGINE_FAILURE", f"This template could not be turned into a PDF: {exc}"))


def _active_assignments(db: Session, organization_id: int) -> dict:
    """{scope_key: Active version} for this organisation (inactive / missing versions left out)."""
    out = {}
    for a in _assignments(db, organization_id):
        if a.version is not None and a.version.status == "Active":
            out[a.scope_key] = a.version
    return out


def _pick(active: dict, country: Optional[str], employee_id=None, category: Optional[str] = None
          ) -> Optional[PayslipTemplateVersion]:
    """The first assigned Active version, in priority order, made for the payslip's country
    (a template limited to other countries is skipped, so the next level applies)."""
    for key in scope_keys_for(country, employee_id, category):
        if key in active and version_fits_country(active[key], country):
            return active[key]
    return None


def _resolve_version(db: Session, organization_id: int, country: Optional[str], employee_id=None,
                     category: Optional[str] = None) -> Optional[PayslipTemplateVersion]:
    """The Active version for a payslip: employee -> category -> country -> organisation default."""
    return _pick(_active_assignments(db, organization_id), country, employee_id, category)


def _employee_categories(db: Session, organization_id: int, employee_ids) -> dict:
    ids = [i for i in set(employee_ids) if i]
    if not ids:
        return {}
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll.models import PayrollEmployee
    rows = (organization_scoped(db, PayrollEmployee, organization_id).filter(PayrollEmployee.id.in_(ids))
            .with_entities(PayrollEmployee.id, PayrollEmployee.employment_type).all())
    return {i: t for i, t in rows}


def _payslip_template(db: Session, organization_id: int, payslip_id: int):
    """(item, version, frozen, context) for a payslip shown through a template:
    its frozen version, or (before its run is approved) the org's current
    assignment. 404 TEMPLATE_NOT_ASSIGNED / 409 TEMPLATE_NOT_REPRESENTABLE mean
    the standard statutory payslip is used instead."""
    item = db.query(PayslipItem).filter(
        PayslipItem.id == payslip_id, PayslipItem.organization_id == organization_id).first()
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Payslip {payslip_id} not found.")
    if (item.country_code or "").strip().upper() == "BE":      # Belgium (Block H1): §11 layout only
        from app.modules.payroll.belgium_payslip_pdf import BE_TEMPLATE_REFUSAL
        raise HTTPException(status.HTTP_409_CONFLICT,
                            detail={"code": "TEMPLATE_NOT_REPRESENTABLE", "message": BE_TEMPLATE_REFUSAL,
                                    "reason": "BELGIUM", "detail": {}})
    version = None
    frozen = False
    if item.template_version_id:
        version = db.query(PayslipTemplateVersion).filter(
            PayslipTemplateVersion.id == item.template_version_id,
            PayslipTemplateVersion.organization_id == organization_id).first()
        frozen = version is not None
    if version is None:
        category = _employee_categories(db, organization_id, [item.employee_id]).get(item.employee_id)
        version = _resolve_version(db, organization_id, item.country_code, item.employee_id, category)
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            detail={"code": "TEMPLATE_NOT_ASSIGNED", "message": "No payslip template is assigned.",
                                    "reason": "NOT_ASSIGNED", "detail": {}})
    try:
        context, _item = build_payslip_context(db, organization_id, payslip_id, version.configuration_json)
    except NotRepresentable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            detail={"code": "TEMPLATE_NOT_REPRESENTABLE", "message": str(exc),
                                    "reason": exc.reason, "detail": exc.detail})
    return item, version, frozen, context


def _enforce_mandatory(version, context: dict, rendered: str) -> None:
    """A version published under the Phase 4 rules must show every mandatory
    item of THIS payslip (its country's identifiers included); otherwise the
    standard payslip is used, with the reason. Older versions are not checked."""
    if not (version.configuration_json or {}).get("mandatoryRules"):
        return
    missing = missing_mandatory_output(rendered, context)
    if missing:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={
            "code": "TEMPLATE_NOT_REPRESENTABLE", "reason": "MANDATORY_MISSING", "detail": {"missing": missing},
            "message": "The standard payslip is shown because this template doesn't show " + ", ".join(missing) + "."})


def render_payslip(db: Session, organization_id: int, payslip_id: int) -> dict:
    """The payslip rendered through its template, for the on-screen view."""
    item, version, frozen, context = _payslip_template(db, organization_id, payslip_id)
    rendered = render_document(version.html_content, version.css_content, context)
    _enforce_mandatory(version, context, rendered)
    return {
        "renderedHtml": rendered,
        "metadata": {
            "payslipId": item.id,
            "templateId": version.template_id,
            "templateName": version.template.name if version.template else None,
            "versionId": version.id,
            "versionNumber": version.version_number,
            "frozen": frozen,
        },
    }


def render_payslip_pdf(db: Session, organization_id: int, payslip_id: int) -> bytes:
    """The payslip as a PDF in its template's layout (same rules as render_payslip)."""
    _item, version, _frozen, context = _payslip_template(db, organization_id, payslip_id)
    body = _render_body(version.html_content, context)
    _enforce_mandatory(version, context, body)
    return html_to_pdf(body, version.css_content, context["config"])


def template_pdf_or_none(db: Session, payslip_id: int, organization_id: Optional[int]) -> Optional[bytes]:
    """For service.generate_payslip_pdf_bytes: the template PDF, or None to use
    the standard PDF. Never raises — a template problem must not stop a payslip
    being downloaded or emailed — and runs in a savepoint so a failed query
    cannot poison the caller's transaction."""
    try:
        with db.begin_nested():
            query = db.query(PayslipItem.organization_id).filter(PayslipItem.id == payslip_id)
            if organization_id is not None:
                query = query.filter(PayslipItem.organization_id == organization_id)
            row = query.first()
            if row is None:
                return None
            return render_payslip_pdf(db, row[0], payslip_id)
    except HTTPException as exc:
        reason = exc.detail.get("reason") if isinstance(exc.detail, dict) else None
        if exc.status_code == status.HTTP_409_CONFLICT:
            # Expected fallbacks (mismatch / blocked / Belgium): say which, no alarm.
            logger.info("Payslip %s: standard PDF used (%s)", payslip_id, reason or "NOT_REPRESENTABLE")
        elif exc.status_code != status.HTTP_404_NOT_FOUND:
            logger.warning("Payslip %s: template PDF unavailable (%s); using the standard PDF",
                           payslip_id, exc.detail)
        return None
    except PdfRenderError as exc:
        logger.warning("Payslip %s: standard PDF used (ENGINE_FAILURE: %s)", payslip_id, exc)
        return None
    except Exception:  # noqa: BLE001
        logger.exception("Payslip %s: template PDF failed; using the standard PDF", payslip_id)
        return None


# ── Freezing at approval ─────────────────────────────────────────────────────

def freeze_run_templates(db: Session, run: PayrollRun) -> None:
    """Pin each payslip of an approved run to the template version it is issued
    with. Runs in a savepoint: a failure is logged and never blocks approval."""
    try:
        with db.begin_nested():
            from sqlalchemy import func, or_

            items = db.query(PayslipItem).filter(
                PayslipItem.payroll_run_id == run.id, PayslipItem.template_version_id.is_(None),
                # Belgium (Block H1 / J2): never pinned — and not even loaded (their snapshots are large).
                or_(PayslipItem.country_code.is_(None), func.upper(PayslipItem.country_code) != "BE")).all()
            active = _active_assignments(db, run.organization_id)
            if not active:
                return
            categories = _employee_categories(db, run.organization_id, [it.employee_id for it in items])
            for it in items:
                if (it.country_code or "").upper() == "BE":     # Belgium (Block H1): never pinned to a template
                    continue
                version = _pick(active, it.country_code, it.employee_id, categories.get(it.employee_id))
                if version is not None:
                    it.template_version_id = version.id
    except Exception:  # noqa: BLE001 — presentation only; payroll approval must proceed
        logger.exception("Could not freeze payslip templates for run %s", run.id)
