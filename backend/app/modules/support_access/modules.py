"""
modules/support_access/modules.py
---------------------------------
The Organization Admin modules a support request can cover (2026-12-30), and
the map from an API route to its module.

A grant of scope "modules" lists module keys. A temporary support login of
such a grant may READ a route only when the route belongs to one of those
modules (or to the few shared, read-only lookups every Org Admin page needs).
A route that belongs to no module is refused (fail closed): a page added
later never becomes visible to a support login until it is mapped here.

Write, delete, approve and export stay refused by the role matrix whatever
this map says; this file only narrows what may be READ.
"""

from __future__ import annotations

from typing import FrozenSet, Iterable, Optional, Tuple

# (key, label, what the read-only login can see) - the order of the Org Admin sidebar.
SUPPORT_MODULES: Tuple[Tuple[str, str, str], ...] = (
    ("dashboard", "Dashboard", "The organization's dashboard cards and payroll readiness."),
    ("organization", "My Organization", "Company details, jurisdiction and registered tax IDs."),
    ("employees", "Employees", "Employee list and profiles; only the field classes the organization allows."),
    ("attendance", "Attendance", "Attendance records, summaries, holidays and overtime."),
    ("leaves", "Leaves", "Leave requests and balances."),
    ("policy", "Policy", "Every Payroll Policy tab: categories, working hours, leave and overtime."),
    ("payroll_runs", "Payroll Runs", "Payroll runs, run review and status history."),
    ("payslips", "Payslips", "Payslips, payslip settings, templates and email settings."),
    ("compliance", "Compliance", "Compliance, employer statutory pages, jurisdiction packs and filings."),
    ("reports", "Reports", "Reports, report templates and generated reports."),
)
MODULE_KEYS: Tuple[str, ...] = tuple(k for k, _, _ in SUPPORT_MODULES)
MODULE_LABELS = {k: label for k, label, _ in SUPPORT_MODULES}

# Country statutory pages (Compliance > Employer Statutory, filings, registers).
_COUNTRY_PREFIXES = (
    "au", "belgium", "brazil", "france", "germany", "germany-overtime-premium-components", "hong-kong", "india",
    "ireland", "italy", "japan", "malaysia", "mexico", "mexico-transfer", "netherlands", "new-zealand",
    "poland", "pr", "saudi-arabia", "singapore", "south-africa", "sweden", "switzerland", "uk", "uk-ca", "us",
)

# Route prefix -> the modules it belongs to. A prefix matches the path itself or the path followed by "/".
# The longest matching prefix decides (e.g. /api/payroll/mexico-transfer before /api/payroll/mexico).
_PREFIX_MODULES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("/api/payroll/dashboard", ("dashboard",)),
    ("/api/payroll/dashboard/activity", ("dashboard", "organization")),
    ("/api/payroll/readiness", ("dashboard",)),
    ("/api/organizations/me", ("organization",)),
    ("/api/payroll/employees", ("employees",)),
    ("/api/payroll/employee-forms", ("employees",)),
    ("/api/payroll/statutory-records", ("employees",)),
    ("/api/payroll/attendance", ("attendance",)),
    ("/api/payroll/holidays", ("attendance",)),
    ("/api/payroll/overtime", ("attendance",)),
    ("/api/payroll/leaves", ("leaves",)),
    ("/api/payroll/leave-requests", ("leaves",)),
    ("/api/payroll/policy", ("policy",)),
    ("/api/payroll/runs", ("payroll_runs",)),
    ("/api/payroll/payslips", ("payslips",)),
    ("/api/payroll/payslip-settings", ("payslips",)),
    ("/api/payroll/payslip-templates", ("payslips",)),
    ("/api/payroll/payslip-access", ("payslips",)),
    ("/api/payroll/payslip-acknowledgements", ("payslips",)),
    ("/api/payroll/payslip-audit", ("payslips",)),
    ("/api/payroll/payslip-distributions", ("payslips",)),
    ("/api/payroll/payslip-reports", ("payslips",)),
    ("/api/payroll/payslip-requests", ("payslips",)),
    ("/api/payroll/payslip-revisions", ("payslips",)),
    ("/api/payroll/mail", ("payslips",)),
    ("/api/payroll/compliance", ("compliance",)),
    ("/api/payroll/filings", ("compliance",)),
    ("/api/payroll/reports", ("reports",)),
    ("/api/payroll/generated-reports", ("reports",)),
    ("/api/payroll/report-templates", ("reports",)),
) + tuple((f"/api/payroll/{c}", ("compliance",)) for c in _COUNTRY_PREFIXES)

# Read-only lookups every Org Admin page uses (the organization header, country names): allowed for any
# module grant. Exact paths only; the organization is still the grant's own (tenant binding).
SHARED_PATHS: FrozenSet[str] = frozenset({
    "/api/organizations/me", "/api/payroll/jurisdictions", "/api/payroll/jurisdictions/entitled",
})

# Exact routes shared by several modules. The employee LIST names the people on attendance, leave, run,
# payslip, compliance and report pages; it keeps the strict employee-record field projection
# (projection.py), and one employee's full profile still needs the Employees module.
_EXACT_MODULES = {
    "/api/payroll/employees": ("employees", "attendance", "leaves", "payroll_runs", "payslips", "compliance", "reports"),
}
SHARED = "shared"


def _matches(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def modules_of(path: str) -> FrozenSet[str]:
    """The modules a route template belongs to; {"shared"} for the common lookups; empty = unmapped."""
    if path in SHARED_PATHS:
        return frozenset({SHARED})
    if path in _EXACT_MODULES:
        return frozenset(_EXACT_MODULES[path])
    best = None
    for prefix, modules in _PREFIX_MODULES:
        if _matches(path, prefix) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, modules)
    return frozenset(best[1]) if best else frozenset()


def is_mapped(path: str) -> bool:
    return bool(modules_of(path))


def route_allowed(path: str, granted: Iterable[str]) -> bool:
    """A module grant may read the route: a shared lookup, or a route of one of the granted modules."""
    modules = modules_of(path)
    return SHARED in modules or bool(modules & set(granted or ()))


def clean_modules(values: Optional[Iterable[str]]) -> Tuple[str, ...]:
    """Known module keys in sidebar order, duplicates removed; unknown keys raise ValueError."""
    chosen = {str(v).strip() for v in (values or ()) if str(v).strip()}
    unknown = sorted(chosen - set(MODULE_KEYS))
    if unknown:
        raise ValueError(f"Unknown modules: {unknown}. Choose from {list(MODULE_KEYS)}.")
    return tuple(k for k in MODULE_KEYS if k in chosen)


def labels(keys: Iterable[str]) -> FrozenSet[str]:
    return frozenset(MODULE_LABELS.get(k, k) for k in keys)
