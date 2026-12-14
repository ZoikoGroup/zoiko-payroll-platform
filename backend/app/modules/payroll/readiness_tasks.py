"""Readiness findings grouped by TASK, not by employee (all countries).

`payroll_readiness()` returns one finding per employee per missing requirement; for a 19-employee organization that repeats the same two
messages 19 times. This module turns the findings into a short list of tasks: one card per cause, with a count, a short reason, the
fields involved, the action that fixes it, and the affected employees collapsed underneath.

Nothing here decides what is missing (that is the registry and the engine) and nothing here writes. It only groups, shortens and links.
Suggested values are never applied: they are returned for the admin to confirm.
"""
from __future__ import annotations

import re
from typing import Callable, Dict, List, Optional

# ── which fields does a reason name? (the reasons are the engine's / validator's own wording) ──────────────────────────────────

_VALIDATOR = re.compile(r"\b([a-z][a-z0-9_]*) is required for [A-Z]{2} employees")
_AFTER_COLON = re.compile(r"(?:never assumed|\(FR-013\)|each fact not recorded|until they are entered): (.+?)\.?$")


def fields_in_reason(reason: str) -> List[str]:
    """The field keys a missing-data reason names, in order, without duplicates ([] when it names none)."""
    found: List[str] = []
    for m in _VALIDATOR.finditer(reason or ""):
        found.append(m.group(1))
    m = _AFTER_COLON.search(reason or "")
    if m:
        for part in m.group(1).split(", "):
            key = re.split(r"[ (]", part.strip(), 1)[0]
            if re.fullmatch(r"[a-z][a-z0-9_]*", key):
                found.append(key)
    seen, out = set(), []
    for f in found:
        if f not in seen:
            seen.add(f)
            out.append(f)
    return out


def _validator_fields(f: dict) -> List[str]:
    """2026-12-07 (ireland zoiko inc): the `<cc>.employee.compliance_fields` card carries the country validator's own messages.
    Only "<key> is required" names its field; "<key> must be one of", a rule's custom format text ("PPSN must be 7 digits ...")
    and the IBAN check-digit message did not, so Bulk edit opened with no column to fill. Map each message back to the field
    rule (FIELD_SPECS) that produced it."""
    if not str(f.get("key") or "").endswith(".employee.compliance_fields"):
        return []
    from app.modules.payroll.employee_validation import get_employee_validation_strategy

    reason = f.get("reason") or ""
    try:
        specs = get_employee_validation_strategy(f.get("country") or "").FIELD_SPECS
    except Exception:
        return []
    out: List[str] = []
    for message in reason.split("; "):
        for key, spec in specs.items():
            error = spec.get("error") if isinstance(spec, dict) else None
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(key)}(?![A-Za-z0-9_])", message) or (error and message.startswith(error)):
                if key not in out:
                    out.append(key)
        if "IBAN" in message and "iban" in specs and "iban" not in out:
            out.append("iban")                                   # the mod-97 check-digit message
    return out


# Requirements whose reason names no field and whose fix.field is not a single key: the employee-form fields that satisfy them (all of them are
# compliance_fields keys declared in that country's validator, so Bulk edit and the fill-in sheet can save them).
_FIELDS_BY_REQUIREMENT = {
    "hk.employee.identity": ["hkid", "passport_number"],        # HKID or passport (HK_IDENTITY_MISSING: either one satisfies the IRD identifier)
}


# Facts the country's validator requires TOGETHER with a field a card names (its combination rules), so one bulk save can succeed instead of
# being refused for the next missing fact. Only added to the columns offered: an empty cell is left unchanged, and the validator still decides
# which of them apply to each employee (nothing is defaulted or inferred here).
_COUPLED_FIELDS = {
    "AE": {   # employee_validation.AEEmployeeValidation._validate_combination
        "nationality_category": ["eos_regime", "pension_scheme", "pension_contribution_salary", "gcc_country"],   # expatriate / UAE / GCC national
        "pension_scheme": ["pension_contribution_salary"],
        "eos_regime": ["savings_enrollment_date", "savings_enrollment_basic_wage"],                               # the savings scheme
    },
}


def fields_for_finding(f: dict) -> List[str]:
    fields = _base_fields_for_finding(f)
    coupled = _COUPLED_FIELDS.get(str(f.get("country") or "").upper(), {})
    out = list(fields)
    for key in fields:
        for extra in coupled.get(key, []):
            if extra not in out:
                out.append(extra)
    for key in list(out):                               # one more pass: the coupled field may itself be coupled (eos_regime -> savings dates)
        for extra in coupled.get(key, []):
            if extra not in out:
                out.append(extra)
    return out


def _base_fields_for_finding(f: dict) -> List[str]:
    """The fields a finding asks for: those its reason names; otherwise (2026-12-06) the fields the employee form collects
    for that requirement: every declared profile fact of the country (SE / IT / CH tax profile, ...) when the requirement's
    own field is one of them, else the requirement's own field. Without this, a reason in the engine's words named no field
    and Bulk edit opened with nothing to fill (and no fill-in sheet)."""
    found = fields_in_reason(f.get("reason") or "")
    if found:
        return found
    found = _validator_fields(f)
    if found:
        return found
    if f.get("key") in _FIELDS_BY_REQUIREMENT:
        return list(_FIELDS_BY_REQUIREMENT[f["key"]])
    fix = f.get("fix") or {}
    if f.get("level") != "employee" or fix.get("kind") != "employee_form" or not fix.get("field"):
        return []
    from app.modules.payroll.declared_profiles import declared_fields

    declared = [d.key for d in declared_fields(f.get("country") or "")]
    # date_of_birth is declared by HK / ZA only so the import template can carry it; its card asks for the date alone.
    return declared if (fix["field"] in declared and fix["field"] != "date_of_birth") else [fix["field"]]


def _words(field: str) -> str:
    return field.replace("_", " ")


def short_reason(key: str, label: str, reason: str, pay_date: str) -> str:
    """One short line for a finding (what the card and the tooltips show instead of the full engine text)."""
    fields = fields_in_reason(reason)
    if key == "fr.employee.pas_rate":
        return f"No PAS rate for {pay_date[:7]}"
    if fields:
        return "Missing: " + ", ".join(_words(f) for f in fields)
    return label


# ── suggestions: pre-fill only where existing data maps unambiguously; the admin must confirm, nothing is saved ───────────────

def _suggest_fr_facts(emp) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if str(getattr(emp, "employment_type", "") or "").strip().lower() == "permanent":      # a permanent contract is not a short contract
        out["short_contract"] = "NO"
    return out


# Where an employee-level "Fill in" must land: that employee's own record (never a generic listing / overview page), with the
# relevant section opened and, where the requirement names one, the field focused (?focus=<field>, read by the employee screen).
_FOCUS_FIELD = {
    "hk.employee.mpf_exemption_code": "hkgMpfExemptionCode",
    "hk.employee.mpf_exemption_evidence": "hkgMpfExemptionEvidenceRef",
}


# Cards about a profile that does not exist yet keep the organisation-wide importer as their card-level link (it fills every employee
# at once); every card about ONE fact of an existing record goes to that employee (see build()). Each row still has its own link.
_BULK_IMPORT_CARDS = {"hk.employee.statutory_profile", "za.employee.statutory_profile", "za.employee.profile_scope",
                      "za.employee.uif_status", "za.employee.medical_dependants"}


def employee_fill_in_path(finding: dict, employee_id, fields: Optional[List[str]] = None) -> Optional[str]:
    if not employee_id:
        return None
    key = finding.get("key") or ""
    fix = finding.get("fix") or {}
    focus = _FOCUS_FIELD.get(key) or ((fields or [None])[0] if key.startswith("hk.") else None) or fix.get("field") or ""
    if key.startswith("hk.") and not focus:
        focus = "hk_profile"
    if key.startswith("jp.") and not focus:
        focus = "jp_worker_tax_profile"
    path = f"/payroll/employees?employee={employee_id}"
    return path + (f"&focus={focus}" if focus else "")


SUGGESTERS: Dict[str, Callable] = {"fr.employee.facts": _suggest_fr_facts}


def suggest(key: str, emp, fields: List[str]) -> Dict[str, str]:
    fn = SUGGESTERS.get(key)
    if fn is None:
        return {}
    return {k: v for k, v in fn(emp).items() if not fields or k in fields}


# ── actions ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

_ACTION_PATHS = {
    "fr.org.establishment_rates": "/payroll/employer-statutory?tab=fr&section=establishments&open=setup",
}


def actions_for(finding: dict, fields: List[str]) -> List[dict]:
    """The buttons on a card. `kind` is interpreted by the screen: link | bulk_edit | fill_sheet | pas_import."""
    key, level, fix = finding["key"], finding["level"], finding.get("fix") or {}
    if level == "pack":
        return []                                                 # information only: waiting on Zoiko compliance
    if key == "fr.employee.pas_rate":
        return [{"kind": "pas_import", "label": "Import PAS rates", "path": "/payroll/employer-statutory?tab=fr&section=pas&import=1"}]
    if level == "employee" and fix.get("kind") == "employee_form":
        acts = [{"kind": "bulk_edit", "label": "Bulk edit", "fields": fields}]
        if fields:
            acts.append({"kind": "fill_sheet", "label": "Download fill-in sheet", "fields": fields})
        return acts
    path = _ACTION_PATHS.get(key) or fix.get("path")
    if fix.get("available") and path:
        return [{"kind": "link", "label": "Fill in", "path": path}]
    return []


# ── the grouping ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def build(out: dict, country_name: str, suggestions: Optional[Dict[tuple, dict]] = None) -> tuple:
    """(tasks, progress) from a payroll_readiness() result. `suggestions` maps (finding key, employee id) -> {field: suggested value}."""
    suggestions = suggestions or {}
    pay_date = out["payDate"]
    tasks: List[dict] = []

    def card(f: dict, **extra) -> dict:
        fields = fields_for_finding(f)
        t = {"key": f["key"], "level": f["level"], "category": f["category"], "label": f["label"], "severity": f.get("severity", "blocking"),
             "count": 1, "short": short_reason(f["key"], f["label"], f["reason"], pay_date), "reason": f["reason"], "fields": fields,
             "fix": f.get("fix"), "actions": actions_for(f, fields), "employees": []}
        t.update(extra)
        return t

    for f in out.get("pack", []):
        t = card(f)
        t["kind"] = "zoiko"                                            # "Waiting on Zoiko compliance": information only
        tasks.append(t)
    for f in out.get("org", []):
        t = card(f)
        t["kind"] = "company"
        if t["fields"]:
            t["count"] = len(t["fields"])                               # "4 establishment details missing"
        tasks.append(t)
    for f in out.get("warnings", []):
        t = card(f)
        t["kind"] = "notice"                                           # advance notice: shown, never counted as a task left
        t["actions"] = []
        tasks.append(t)
    by_key: Dict[tuple, dict] = {}
    for f in out.get("employees", []):
        k = (f["key"], f.get("severity", "blocking"))
        if k not in by_key:
            t = card(f)
            t.update(kind="employees", count=0, fields=[], reason=f["reason"])
            by_key[k] = t
            tasks.append(t)
        t = by_key[k]
        emp_fields = fields_for_finding(f)
        for fld in emp_fields:
            if fld not in t["fields"]:
                t["fields"].append(fld)
        t["count"] += 1
        t["employees"].append({
            "employeeId": f.get("employeeId"), "name": f.get("employeeName"), "code": f.get("employeeCode"),
            "short": short_reason(f["key"], f["label"], f["reason"], pay_date), "fields": emp_fields,
            "fillInPath": employee_fill_in_path(f, f.get("employeeId"), emp_fields),
            "suggested": suggestions.get((f["key"], f.get("employeeId")), {})})
    for t in by_key.values():                                          # the card's short line names every field any employee lacks
        t["short"] = short_reason(t["key"], t["label"], ("; ".join(f"{x} is required for XX employees" for x in t["fields"]) or t["reason"]), pay_date)
        t["actions"] = actions_for({"key": t["key"], "level": "employee", "fix": t["fix"]}, t["fields"])
        # A card whose fix is an organisation screen (e.g. the Hong Kong Compliance Centre) still has to take the admin to the
        # blocked employee: with one employee the card's own "Fill in" goes straight to that record; with several, every
        # listed employee carries its own link and the organisation-wide screen stays as an explicitly named bulk option.
        if (t["fix"] or {}).get("kind") != "employee_form" and t["key"] not in _BULK_IMPORT_CARDS:
            links = [e for e in t["employees"] if e.get("fillInPath")]
            if len(links) == 1:
                t["actions"] = [{"kind": "link", "label": "Fill in", "path": links[0]["fillInPath"]}]
            elif links:
                t["actions"] = [dict(a, label="Open all employees' import") if a.get("kind") == "link" else a for a in t["actions"]]
    order = {"company": 0, "employees": 1, "zoiko": 2, "notice": 3}
    tasks.sort(key=lambda t: (t["severity"] == "warning", order.get(t["kind"], 1)))
    mine = [t for t in tasks if t["kind"] not in ("zoiko", "notice") and t["severity"] != "warning"]
    zoiko = [t for t in tasks if t["kind"] == "zoiko"]
    n = len(mine)
    text = (f"{n} task{'s' if n != 1 else ''} left before {country_name} payroll can run" if n else
            (f"Nothing left for you to do; waiting on Zoiko compliance ({len(zoiko)})" if zoiko else f"{country_name} payroll can run"))
    return tasks, {"tasksLeft": n, "waitingOnZoiko": len(zoiko), "text": text}
