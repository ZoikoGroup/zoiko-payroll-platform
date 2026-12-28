"""
modules/payroll/bank_routing.py
--------------------------------
Multi-jurisdiction routing / bank-code abstraction (ZP-MJR-2026-001).

Each jurisdiction's salary payment uses one canonical routing code:

    IN -> IFSC               UK -> Sort Code      US -> ABA routing number
    CA -> Transit + Institution Number   DE -> IBAN + BIC   AU -> BSB
    HK -> HKICL bank (clearing) code + branch code (3 digits each)

This module is the single source of truth for:

  * the per-country routing fields exposed on employee/payslip APIs,
  * the Bank Transfer File (BTF) routing column header and value, and
  * the payslip payment-mode label (NEFT/BACS/ACH/EFT/SEPA/Direct Entry).

Storage stays exactly as today — nothing is renamed or duplicated:

  * India keeps its dedicated `ifsc` column (PayrollEmployee.ifsc →
    PayslipItem.ifsc), snapshotted at run generation.
  * Every other country keeps its codes in the per-country
    `compliance_fields` JSON, already validated by
    employee_validation.py's Strategy classes and snapshotted onto
    PayslipItem.compliance_fields at run generation.

This module is deliberately standalone (no imports from payroll models or
service) so both `models.py` (which exposes a computed `routing` property)
and `service.py` / `bank_export/*` can consume it with zero import-cycle
risk. It is pure — a routing resolution never touches the database.
"""

import re
from typing import List, Optional

# ── Jurisdiction registry ────────────────────────────────────────────────

# Countries with a canonical salary-payment routing code in scope.
# Caribbean production jurisdictions (ZP-MJR-2026-002, 2026-09-24):
# Barbados/Cayman/Dominican Republic/Guyana/Jamaica/Trinidad have no
# confirmed national bank-clearing standard, so they route through a
# generic `bank_branch_code` field; Bahamas and Puerto Rico both ride a
# NACHA-style 9-digit ACH rail (Puerto Rico via the US banking system
# directly) and route through `ach_routing_number`.
# France (ZP-FR-ENG-001, 2026-09-24) joins DE on the SEPA rail: IBAN + BIC
# read from compliance_fields, exactly like every non-India country.
# Netherlands (ZP-NL-ENG-001) also rides SEPA with IBAN + BIC, following the
# DE pattern (combined "{iban} {bic}" BTF routing value).
# Mexico (ZP-MX-ENG-001 Phase 4b): the 18-digit CLABE on the SPEI rail —
# inert until a Mexican employee can exist (MX_TENANT_ONBOARDING_ENABLED);
# no Mexican payment file exists before Phase 10.
# Switzerland and Saudi Arabia (Phase 4.1, 2026-10-23) route by IBAN (+ BIC).
ROUTING_COUNTRIES = ("IN", "UK", "US", "CA", "DE", "AU", "BB", "KY", "DO", "GY", "JM", "BS", "TT", "PR", "FR", "IE", "HK", "NL", "MX", "BR",
                     "CH", "SA", "ZA", "PL", "MY", "BE", "AE", "ES")

# Per-country routing fields, in display order. `key` is the storage key:
# "ifsc" is India's dedicated top-level column; every other key is read
# from that country's `compliance_fields` JSON.
ROUTING_FIELDS = {
    "IN": [{"key": "ifsc", "label": "IFSC"}],                              # dedicated column
    "UK": [{"key": "sort_code", "label": "Sort code"}],
    "US": [{"key": "aba_routing_number", "label": "ABA routing number"}],
    "CA": [
        {"key": "transit_number", "label": "Transit number"},
        {"key": "financial_institution_number", "label": "Institution number"},
    ],
    "DE": [
        {"key": "iban", "label": "IBAN"},
        {"key": "bic", "label": "BIC"},
    ],
    "FR": [
        {"key": "iban", "label": "IBAN"},
        {"key": "bic", "label": "BIC"},
    ],
    "AU": [{"key": "bsb_code", "label": "BSB code"}],
    # Hong Kong: HKICL "Clearing Code and Branch Code" list — a 3-digit bank
    # (clearing) code and a 3-digit branch code; the account number format is
    # bank-specific and is not validated beyond presence.
    "HK": [
        {"key": "bank_code", "label": "Bank code"},
        {"key": "branch_code", "label": "Branch code"},
    ],
    "BB": [{"key": "bank_branch_code", "label": "Bank/Branch Code"}],
    "KY": [{"key": "bank_branch_code", "label": "Bank/Branch Code"}],
    "DO": [{"key": "bank_branch_code", "label": "Bank/Branch Code"}],
    "GY": [{"key": "bank_branch_code", "label": "Bank/Branch Code"}],
    "JM": [{"key": "bank_branch_code", "label": "Bank/Branch Code"}],
    "TT": [{"key": "bank_branch_code", "label": "Bank/Branch Code"}],
    "BS": [{"key": "ach_routing_number", "label": "ACH Routing #"}],
    "PR": [{"key": "ach_routing_number", "label": "ACH Routing #"}],
    "IE": [
        {"key": "iban", "label": "IBAN"},
        {"key": "bic", "label": "BIC"},
    ],
    "NL": [
        {"key": "iban", "label": "IBAN"},
        {"key": "bic", "label": "BIC"},
    ],
    "MX": [{"key": "clabe", "label": "CLABE"}],
    "CH": [
        {"key": "iban", "label": "IBAN"},
        {"key": "bic", "label": "BIC"},
    ],
    "SA": [
        {"key": "iban", "label": "IBAN"},
    ],
    # Poland (ZP-PL-ENG-001 Phase 0): domestic transfers route by the Polish
    # IBAN alone (PL + 26 digits, checked in PLEmployeeValidation).
    "PL": [
        {"key": "iban", "label": "IBAN"},
    ],
    # Malaysia (ZP-MY-ENG-001 Phase 0): no IBAN; the account number + SWIFT/BIC
    # (checked in MYEmployeeValidation).
    "MY": [
        {"key": "swift_bic", "label": "SWIFT / BIC"},
        {"key": "bank_account", "label": "Account Number"},
    ],
    # Belgium (ZP-BE-ENG-001 Phase 1): SEPA credit transfer by the Belgian IBAN
    # alone (BE + 14 digits, checked in BEEmployeeValidation).
    "BE": [
        {"key": "iban", "label": "IBAN"},
    ],
    # United Arab Emirates (ZP-AE-ENG-001): the UAE IBAN alone (AE + 21
    # digits, checked in AEEmployeeValidation); WPS needs the bank's layout.
    "AE": [
        {"key": "iban", "label": "IBAN"},
    ],
    # Spain (ZP-ES-ENG-001 §19): the Spanish IBAN alone (ES + 22 digits, checked
    # in ESEmployeeValidation); SEPA credit transfer.
    "ES": [
        {"key": "iban", "label": "IBAN"},
    ],
    "ZA": [
        {"key": "branch_code", "label": "Branch Code"},
        {"key": "account_number", "label": "Account Number"},
    ],
    "BR": [
        {"key": "pix_key", "label": "PIX Key"},
        {"key": "bank_compe", "label": "Bank COMPE"},
        {"key": "bank_agency", "label": "Agency"},
        {"key": "bank_account", "label": "Account"},
        {"key": "bank_ispb", "label": "ISPB"},
    ],
}

# Canonical name used as the BTF routing column header per country. India
# must stay literally "IFSC" so India bank-transfer output remains
# byte-identical to what it was before this abstraction existed.
BTF_ROUTING_LABEL = {
    "IN": "IFSC",
    "UK": "Sort Code",
    "US": "ABA Routing #",
    "CA": "Transit No.",
    "DE": "IBAN",
    "AU": "BSB",
    "HK": "Bank-Branch Code",
    "FR": "IBAN",
    "IE": "IBAN",
    "NL": "IBAN",
    "MX": "CLABE",
    "BB": "Bank/Branch Code",
    "KY": "Bank/Branch Code",
    "DO": "Bank/Branch Code",
    "GY": "Bank/Branch Code",
    "JM": "Bank/Branch Code",
    "TT": "Bank/Branch Code",
    "BS": "ACH Routing #",
    "PR": "ACH Routing #",
    "BR": "PIX Key / COMPE",
    "CH": "IBAN",
    "SA": "IBAN",
    "ZA": "Branch Code / Account",
    "PL": "IBAN",
    "MY": "SWIFT / Account",
    "BE": "IBAN",
    "AE": "IBAN",
    "ES": "IBAN",
}

# Payment rail shown on the payslip for each jurisdiction.
PAYMENT_MODE_LABEL = {
    "IN": "NEFT",
    "UK": "BACS",
    "US": "ACH",
    "CA": "EFT",
    "DE": "SEPA",
    "AU": "Direct Entry",
    "FR": "SEPA",
    "IE": "SEPA",
    "NL": "SEPA",
    "MX": "SPEI",
    "BB": "EFT",
    "KY": "EFT",
    "DO": "EFT",
    "GY": "EFT",
    "JM": "EFT",
    "TT": "EFT",
    "BS": "ACH",
    "PR": "ACH",
    "BR": "PIX / TED",
    "CH": "SIC / ISO 20022",
    "SA": "SARIE",
    "ZA": "EFT",
    "PL": "Elixir / SEPA",
    "MY": "IBG / DuitNow",
    "BE": "SEPA",
    "AE": "WPS",
    "ES": "SEPA",
    # Added 2026-12-03: these jurisdictions fell back to a bare "Bank Transfer".
    "HK": "FPS / Autopay",
    "SG": "GIRO / FAST",
    "SE": "Bankgiro",
    "IT": "SEPA",
    "JP": "Zengin",
    "NZ": "Direct Credit",
}


# ── Helpers ──────────────────────────────────────────────────────────────

def normalize_country(country: Optional[str]) -> Optional[str]:
    """Upper-case a country code; returns None for empty/unknown values."""
    if not country:
        return None
    code = str(country).strip().upper()
    return code if code in ROUTING_FIELDS else None


def _country_of(obj, country: Optional[str] = None) -> Optional[str]:
    """Resolve the effective country for an employee/payslip-like object.

    An explicit `country` argument wins (BTF/resolution callers know the
    org's jurisdiction even when a legacy row has a NULL snapshotted
    country); otherwise the object's own `country_code` is used."""
    if country:
        return normalize_country(country)
    return normalize_country(getattr(obj, "country_code", None))


def _field_value(obj, key: str) -> str:
    """Read one routing value from an employee/payslip-like object.

    India's `ifsc` is a dedicated top-level column; every other key lives
    in the per-country `compliance_fields` JSON. Both are snapshotted onto
    PayslipItem at run generation, so this one accessor works identically
    for PayrollEmployee and PayslipItem (and anything else that exposes
    `.ifsc` / `.compliance_fields`)."""
    if key == "ifsc":
        value = getattr(obj, "ifsc", None)
        return str(value) if value is not None else ""
    fields = dict(getattr(obj, "compliance_fields", None) or {})
    value = fields.get(key)
    return str(value) if value is not None else ""


# ── Public API ───────────────────────────────────────────────────────────

def resolve_routing(obj, country: Optional[str] = None) -> List[dict]:
    """The employee/payslip routing block: [{key, label, value}, ...].

    Additive API surface — callers keep `ifsc`/`ifscCode`/`complianceFields`
    exactly as before and may additionally read `routing` for a
    jurisdiction-correct list of routing codes. Returns [] when the
    object's country is unknown or has no routing fields configured."""
    effective = _country_of(obj, country)
    if not effective:
        return []
    return [
        {"key": spec["key"], "label": spec["label"], "value": _field_value(obj, spec["key"])}
        for spec in ROUTING_FIELDS[effective]
    ]


def btf_routing_value(obj, country: Optional[str] = None) -> str:
    """The single combined BTF routing-column value for one row.

    Keeps BTF at exactly 12 columns for every jurisdiction:

      IN  ifsc
      UK  sort_code
      US  aba_routing_number
      CA  "{transit_number}-{financial_institution_number}"  (e.g. 12345-001)
      DE  "{iban} {bic}"                                     (IBAN alone if no BIC on file)
      AU  bsb_code

    Always returns a string (empty when nothing is on file) so exporters
    never need their own None-handling."""
    effective = _country_of(obj, country)
    if effective == "CA":
        transit = _field_value(obj, "transit_number")
        institution = _field_value(obj, "financial_institution_number")
        if transit and institution:
            return f"{transit}-{institution}"
        return transit or institution
    if effective == "HK":
        bank = _field_value(obj, "bank_code")
        branch = _field_value(obj, "branch_code")
        return f"{bank}-{branch}" if bank and branch else (bank or branch)
    if effective == "MY":
        bic, account = _field_value(obj, "swift_bic"), _field_value(obj, "bank_account")
        return f"{bic} {account}" if bic and account else (bic or account)
    if effective in ("DE", "NL", "CH"):
        iban = _field_value(obj, "iban")
        bic = _field_value(obj, "bic")
        if iban and bic:
            return f"{iban} {bic}"
        return iban or bic
    if effective == "BR":
        # TED routing "COMPE/agency-digit/account-digit", else the PIX key —
        # the old first-field rule exported only the PIX key, dropping a
        # TED-only employee's bank details entirely.
        compe, agency, account = (_field_value(obj, k) for k in ("bank_compe", "bank_agency", "bank_account"))
        if compe and agency and account:
            agency_digit, account_digit = _field_value(obj, "bank_agency_digit"), _field_value(obj, "bank_account_digit")
            return (f"{compe}/{agency}{'-' + agency_digit if agency_digit else ''}"
                    f"/{account}{'-' + account_digit if account_digit else ''}")
        return _field_value(obj, "pix_key")
    fields = ROUTING_FIELDS.get(effective, [])
    if not fields:
        return ""
    return _field_value(obj, fields[0]["key"])


# Bank-file column headers when a country's routing codes get one column each
# (btf_routing_columns). A key not listed keeps its ROUTING_FIELDS label; a
# country with a single routing code keeps its BTF_ROUTING_LABEL header.
_BTF_COLUMN_LABELS = {
    "transit_number": "Transit No.",
    "financial_institution_number": "Institution No.",
    "bank_code": "Bank Code",
    "branch_code": "Branch Code",
    "swift_bic": "SWIFT / BIC",
    "bank_compe": "Bank COMPE",
    "bank_agency": "Agency",
    "bank_ispb": "ISPB",
    "pix_key": "PIX Key",
}
# Keys that hold the account itself: the bank file's Account Number column
# already carries them (btf_account_value), so they never get a routing column.
_BTF_ACCOUNT_KEYS = ("bank_account", "account_number")


def btf_routing_columns(obj, country: Optional[str] = None) -> List[tuple]:
    """The bank file's routing columns for one row: [(header, value), ...],
    one column per routing code of the country (Germany IBAN and BIC,
    Canada Transit No. and Institution No.). India is exactly
    [("IFSC", ifsc)], as before. A country with no routing code on file
    (Singapore, Sweden, Japan...) returns [] — no empty column."""
    effective = _country_of(obj, country)
    if not effective:
        return []
    specs = [s for s in ROUTING_FIELDS[effective] if s["key"] not in _BTF_ACCOUNT_KEYS]
    if len(specs) == 1 and effective not in ("MY", "ZA", "BR"):
        return [(BTF_ROUTING_LABEL.get(effective) or specs[0]["label"], _field_value(obj, specs[0]["key"]))]
    columns = []
    for spec in specs:
        value = _field_value(obj, spec["key"])
        if effective == "BR" and spec["key"] == "bank_agency" and value:
            digit = _field_value(obj, "bank_agency_digit")
            value = f"{value}-{digit}" if digit else value
        columns.append((_BTF_COLUMN_LABELS.get(spec["key"], spec["label"]), value))
    return columns


def btf_account_value(obj) -> str:
    """The BTF account-number column: the top-level bank_account column, else
    the per-country account stored in compliance_fields (Brazil bank_account,
    Saudi Arabia account_number). IBAN countries carry the account in the
    routing column instead."""
    top = getattr(obj, "bank_account", None)
    if top:
        return str(top)
    return _field_value(obj, "bank_account") or _field_value(obj, "account_number")


def btf_routing_label(country: Optional[str] = None) -> str:
    """The BTF routing column header for a country (canonical code name)."""
    return BTF_ROUTING_LABEL.get(normalize_country(country) or "", "Routing Code")


def _payment_country_code(country: Optional[str]) -> str:
    """Upper-case country code for payment-rail lookup (maps GB -> UK)."""
    if not country:
        return ""
    code = str(country).strip().upper()
    return "UK" if code == "GB" else code


def payment_mode_label(country: Optional[str] = None) -> str:
    """Payslip payment-mode label (NEFT/BACS/ACH/EFT/SEPA/Direct Entry)."""
    return PAYMENT_MODE_LABEL.get(_payment_country_code(country), "Bank Transfer")


def payslip_payment_mode_text(country: Optional[str] = None) -> str:
    """The payslip's Payment Mode wording: "Bank Transfer (<the country's
    rail>)", e.g. Direct Entry for Australia, BACS for the UK, NEFT for
    India; a bare "Bank Transfer" for a country without a rail. The payslip
    PDF used to print "Bank Transfer (NEFT)" for every country."""
    label = PAYMENT_MODE_LABEL.get(_payment_country_code(country))
    return f"Bank Transfer ({label})" if label else "Bank Transfer"


# ── Soft (non-blocking) IFSC guidance ────────────────────────────────────

_IN_IFSC_PATTERN = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")


def ifsc_warning(ifsc: Optional[str]) -> Optional[str]:
    """Non-blocking IFSC-format advisory.

    Deliberately NOT enforced on the write path: legacy/messy values are
    never rejected (India's dedicated column predates any pattern), but
    screen-level helpers can flag a likely typo without stopping a save."""
    if not ifsc:
        return None
    if _IN_IFSC_PATTERN.match(str(ifsc).upper()):
        return None
    return "IFSC format looks incorrect (e.g. HDFC0001234) — please verify before payment."