"""
modules/billing/feature_keys.py
---------------------------------
Single source of truth for billing_entitlement_flags.feature_key strings.
Every seed/migration script and every require_entitlement()/
require_scope_limit() call site imports these instead of typing the raw
string, so a typo on either side (seeding vs. checking) can't silently
produce a flag that's never read or a check that never matches.
"""

# Numeric scope limits (BillingEntitlementFlag.limit_value is an int cap;
# require_scope_limit compares a computed "current_count + 1" against it).
MAX_ENTITIES = "max_entities"
MAX_JURISDICTIONS = "max_jurisdictions"
MAX_SCHEDULES = "max_schedules"
MAX_BWM = "max_billable_worker_months"

# C2/C3: keys that older seeds wrote under a different name. ONE key is the truth ("max_schedules"); the old
# spelling is read as the same entitlement everywhere (matrix, /billing/plans, enforcement) so the same plan can
# never show "Up to 2 payroll schedules" on one screen and a cross on another.
LEGACY_KEY_ALIASES = {"max_payroll_schedules": MAX_SCHEDULES}


def canonical_key(key: str) -> str:
    return LEGACY_KEY_ALIASES.get(key, key)


def key_spellings(key: str) -> tuple:
    """The canonical key followed by every legacy spelling that means the same entitlement."""
    canon = canonical_key(key)
    return (canon, *[old for old, new in LEGACY_KEY_ALIASES.items() if new == canon])


def canonical_flags(flags: dict) -> dict:
    """{key: limit} with legacy spellings folded into the canonical key (the canonical row wins if both exist)."""
    out: dict = {}
    for key, value in flags.items():
        if canonical_key(key) == key:
            out[key] = value
    for key, value in flags.items():
        out.setdefault(canonical_key(key), value)
    return out


# Boolean capability toggles (limit_value=None means "on"; limit_value=0
# means "explicitly off" — see entitlements.py's _resolve_entitlement).
MULTI_ENTITY = "multi_entity"
MULTI_CURRENCY = "multi_currency"
API_ACCESS = "api_access"
ASSIST = "assist"
PAYROLL_RUNS = "payroll_runs"


# Display metadata for the Super Admin entitlement matrix. `kind` decides how a
# stored limit_value reads: boolean keys show a tick/cross, limit keys show a
# number or "Unlimited". `enforced` is honest: False means no code checks the
# key today (Batch B decides enforce-or-remove).
ENTITLEMENT_REGISTRY = {
    MAX_ENTITIES: {"label": "Legal entities (max)", "kind": "limit", "enforced": True,
                   "help": "How many legal entities an organization can create."},
    MAX_JURISDICTIONS: {"label": "Countries / jurisdictions (max)", "kind": "limit", "enforced": True,
                        "help": "How many countries an organization can run payroll in."},
    MAX_SCHEDULES: {"label": "Payroll schedules (max)", "kind": "limit", "enforced": True,
                    "help": "Different pay schedules (monthly, weekly, ...) an organization has run in the last 12 months. "
                            "A new run on a new schedule over the cap is refused."},
    MAX_BWM: {"label": "Billable workers per month (max)", "kind": "limit", "enforced": True,
              "help": "Employees paid in a month, used for plan limits and usage billing."},
    MULTI_ENTITY: {"label": "Multiple legal entities", "kind": "boolean", "enforced": True,
                   "help": "Allows a second legal entity and beyond."},
    MULTI_CURRENCY: {"label": "Multi-currency", "kind": "boolean", "enforced": True,
                     "help": "Allows an organization to work in more than one currency."},
    API_ACCESS: {"label": "API access", "kind": "boolean", "enforced": True,
                 "help": "Creating API clients and calling the API with one. Never affects normal sign-in."},
    ASSIST: {"label": "Zoiko Assist", "kind": "boolean", "enforced": True,
             "help": "Assisted-access support tooling."},
    PAYROLL_RUNS: {"label": "Payroll runs per month (max)", "kind": "limit", "enforced": True,
                   "help": "New payroll runs (regular and off-cycle) created per calendar month in the organization's "
                           "timezone. Corrections, reversals and adding employees to an existing run do not count."},
}
