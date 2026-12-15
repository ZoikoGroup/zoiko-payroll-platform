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
    MAX_SCHEDULES: {"label": "Pay schedules (max)", "kind": "limit", "enforced": False,
                    "help": "Pay schedules per organization. Not enforced yet."},
    MAX_BWM: {"label": "Billable workers per month (max)", "kind": "limit", "enforced": True,
              "help": "Employees paid in a month, used for plan limits and usage billing."},
    MULTI_ENTITY: {"label": "Multiple legal entities", "kind": "boolean", "enforced": True,
                   "help": "Allows a second legal entity and beyond."},
    MULTI_CURRENCY: {"label": "Multi-currency", "kind": "boolean", "enforced": True,
                     "help": "Allows an organization to work in more than one currency."},
    API_ACCESS: {"label": "API access", "kind": "boolean", "enforced": False,
                 "help": "Programmatic API access. Not enforced yet."},
    ASSIST: {"label": "Zoiko Assist", "kind": "boolean", "enforced": True,
             "help": "Assisted-access support tooling."},
    PAYROLL_RUNS: {"label": "Payroll runs", "kind": "boolean", "enforced": False,
                   "help": "Running payroll. Not enforced yet."},
}
