"""Belgium calculation errors and reason codes (ZP-BE-ENG-001 BE-004 / BE-005).

A block code is the ``key`` of BECalculationBlockedError; keyed() adds detail
after a colon (``BE_ROW_MISSING:be_rounding_onss``). Exception codes are not
blocks: once the engine exists (Phase 5) they ride on ``be_result["exceptions"]``
and stop run approval.

Phase 1: only the fail-closed scaffold codes exist. The engine always blocks.
"""
from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError

_COUNTRY = "BE"


class BECalculationBlockedError(MissingComplianceConfigurationError):
    """A Belgian statutory calculation that must not proceed — engine not built,
    missing classification or rule, unsigned content, or an unsupported worker
    category / special regime. A MissingComplianceConfigurationError, so the
    existing MISSING_COMPLIANCE_CONFIGURATION 400 handler applies unchanged.
    Never falls back to the generic calculator or simple mode."""

    def __init__(self, key: str, reason: str, organization_id: int = None):
        super().__init__(key, _COUNTRY, organization_id)
        self.reason = reason
        self.args = (f"Belgium calculation blocked ({key}): {reason}",)


def keyed(code: str, detail) -> str:
    return f"{code}:{detail}"


# ── block codes ─────────────────────────────────────────────────────────────
SIMPLE_MODE_UNSUPPORTED = "BE_SIMPLE_MODE_UNSUPPORTED"
ENGINE_NOT_BUILT = "BE_ENGINE_NOT_BUILT"
# Phase 3A (pack reader): content not signed, empty, or decided NOT_SUPPORTED.
CONTENT_PENDING = "BE_CONTENT_PENDING"
FEATURE_BLOCKED = "BE_FEATURE_BLOCKED"
ROW_MISSING = "BE_ROW_MISSING"
TABLE_EMPTY = "BE_TABLE_EMPTY"
ROUNDING_KEY_INVALID = "BE_ROUNDING_KEY_INVALID"

# ── exception codes (not blocks) ────────────────────────────────────────────
# Special social security contribution: no spec requirement ID; pending
# external specialist confirmation (gap G-06 / G-17, decision D7). The engine
# only ever emits this exception and never computes the contribution.
BSSC_PENDING = "BE_BSSC_PENDING"

# ── Block A2: applicability resolver (spec §2, fail closed) ─────────────────
PACK_MISSING = "BE_PACK_MISSING"
REGISTRATION_MISSING = "BE_REGISTRATION_MISSING"
REGISTRATION_NOT_ACTIVE = "BE_REGISTRATION_NOT_ACTIVE"
REGISTRATION_UNVERIFIED = "BE_REGISTRATION_UNVERIFIED"
EMPLOYER_CATEGORY_UNSUPPORTED = "BE_EMPLOYER_CATEGORY_UNSUPPORTED"
PROFILE_MISSING = "BE_PROFILE_MISSING"
PROFILE_NOT_ACTIVE = "BE_PROFILE_NOT_ACTIVE"
WORKER_CATEGORY_UNSUPPORTED = "BE_WORKER_CATEGORY_UNSUPPORTED"
WORKER_CODE_UNSUPPORTED = "BE_WORKER_CODE_UNSUPPORTED"
SPECIAL_STATUS_UNSUPPORTED = "BE_SPECIAL_STATUS_UNSUPPORTED"
FACT_MISSING = "BE_FACT_MISSING"
CONTRACT_UNSUPPORTED = "BE_CONTRACT_UNSUPPORTED"
FREQUENCY_UNSUPPORTED = "BE_FREQUENCY_UNSUPPORTED"
PAY_BASIS_UNSUPPORTED = "BE_PAY_BASIS_UNSUPPORTED"
CLASSIFICATION_MISSING = "BE_CLASSIFICATION_MISSING"
CLASSIFICATION_NOT_ACTIVE = "BE_CLASSIFICATION_NOT_ACTIVE"
JOINT_COMMITTEE_MISSING = "BE_JOINT_COMMITTEE_MISSING"
AGREEMENT_INVALID = "BE_AGREEMENT_INVALID"
UNIT_INVALID = "BE_UNIT_INVALID"
SCHEDULE_MISSING = "BE_SCHEDULE_MISSING"
SCHEDULE_AMBIGUOUS = "BE_SCHEDULE_AMBIGUOUS"
MID_PERIOD_CHANGE = "BE_MID_PERIOD_CLASSIFICATION_CHANGE"
# exceptions (not blocks): stop approval, never auto-pay (spec §2 / §4)
SECTOR_AGREEMENT_MISSING = "BE_SECTOR_AGREEMENT_MISSING"
SCALE_INPUT_MISSING = "BE_SCALE_INPUT_MISSING"

# ── Block A3: engine ────────────────────────────────────────────────────────
PAY_DATE_MISSING = "BE_PAY_DATE_MISSING"
FORMULA_INVALID = "BE_FORMULA_INVALID"
BAND_NOT_FOUND = "BE_BAND_NOT_FOUND"
COMPONENT_UNKNOWN = "BE_COMPONENT_UNKNOWN"              # free-text / unknown earning (BE-008)
COMPONENTS_MISMATCH = "BE_COMPONENTS_MISMATCH"          # components do not add up to gross
EARNING_CLASS_MISSING = "BE_EARNING_CLASS_MISSING"      # no signed treatment for a paid component
EARNING_CLASS_REVIEW = "BE_EARNING_CLASS_REVIEW"        # REVIEW treatment never calculates (BE-006)
EARNING_CLASS_CONFLICT = "BE_EARNING_CLASS_CONFLICT"    # exceptional also in the regular base (BE-011)
SOURCE_PERIOD_MISSING = "BE_SOURCE_PERIOD_MISSING"      # arrears / corrections need their period (BE-009)
MULTI_LINE_UNSUPPORTED = "BE_MULTI_LINE_UNSUPPORTED"    # line-level pay split not modelled
NON_RESIDENT_UNSUPPORTED = "BE_NON_RESIDENT_UNSUPPORTED"
YTD_MISSING = "BE_YTD_MISSING"
DECLARATION_INVALID = "BE_DECLARATION_INVALID"
# exceptions (not blocks)
EXC_NEGATIVE_NET = "BE_NEGATIVE_NET"
EXC_REDUCTION_CAPPED = "BE_REDUCTION_CAPPED"

# ── Block B decisions (G-22 .. G-28) ────────────────────────────────────────
SPECIAL_160_UNKNOWN = "BE_SPECIAL_160_UNKNOWN"          # G-25: the employer status is UNKNOWN
COMPONENT_UNMAPPED = "BE_COMPONENT_UNMAPPED"            # G-28: platform pay with no ACTIVE mapping (BE-008)
REDUCTION_UNSUPPORTED = "BE_REDUCTION_UNSUPPORTED"      # G-27: a reduction applies but is not built
BENEFIT_IN_KIND_UNSUPPORTED = "BE_BENEFIT_IN_KIND_UNSUPPORTED"  # G-27: company car / BIK valuation not built

# ── Block M-ECWC: the ONSS rate table (all blocks) ──────────────────────────
ONSS_RATE_TABLE_MISSING = "BE_ONSS_RATE_TABLE_MISSING"        # no rate file for the pay date's quarter
ONSS_RATE_FILE_UNATTESTED = "BE_ONSS_RATE_FILE_UNATTESTED"    # the quarterly file is not attested authentic
ONSS_RATE_UNSIGNED = "BE_ONSS_RATE_UNSIGNED"                  # a rate row / combination / type rule is not signed
ONSS_RATE_ROW_MISSING = "BE_ONSS_RATE_ROW_MISSING"            # no live row for (category, code, type)
ONSS_RATE_FLAT_UNSUPPORTED = "BE_ONSS_RATE_FLAT_UNSUPPORTED"  # flat amount / quarterly minimum not calculated
ONSS_RATE_PERSONAL_UNSUPPORTED = "BE_ONSS_RATE_PERSONAL_UNSUPPORTED"  # a combined code with a personal share
ONSS_FACT_MISSING = "BE_ONSS_FACT_MISSING"                    # an employer fact is not recorded (evidence optional)
ONSS_TYPE_UNRESOLVED = "BE_ONSS_TYPE_UNRESOLVED"              # no signed type rule matches the facts
ONSS_TYPE_AMBIGUOUS = "BE_ONSS_TYPE_AMBIGUOUS"                # several signed rules give different types
ONSS_RATE_MARKERS_MIXED = "BE_ONSS_RATE_MARKERS_MIXED"        # base and funds not both on the rate table

# ── Block B1: wages and working time (exceptions unless noted) ──────────────
SECTOR_MINIMUM_UNVERIFIED = "BE_SECTOR_MINIMUM_UNVERIFIED"
SCALE_ROW_MISSING = "BE_SCALE_ROW_MISSING"
MINIMUM_WAGE_BREACH = "BE_MINIMUM_WAGE_BREACH"            # never auto-paid
INDEXATION_ABOVE_LIMIT = "BE_INDEXATION_ABOVE_LIMIT"
WAGE_NORM_WARNING = "BE_WAGE_NORM_WARNING"                # warning only
OVERTIME_FACTS_MISSING = "BE_OVERTIME_FACTS_MISSING"      # block: paid overtime without facts
WORKING_TIME_LIMIT = "BE_WORKING_TIME_LIMIT"
OVERTIME_PREMIUM_UNVERIFIED = "BE_OVERTIME_PREMIUM_UNVERIFIED"
OVERTIME_PREMIUM_SHORT = "BE_OVERTIME_PREMIUM_SHORT"

# ── Block B2: holiday pay and absence (exceptions unless noted) ─────────────
HOLIDAY_CATEGORY_TRANSITION = "BE_HOLIDAY_CATEGORY_TRANSITION"
HOLIDAY_PAID_BY_FUND = "BE_HOLIDAY_PAID_BY_FUND"
HOLIDAY_FUND_MISMATCH = "BE_HOLIDAY_FUND_MISMATCH"
HOLIDAY_PAY_SHORT = "BE_HOLIDAY_PAY_SHORT"
ABSENCE_DIFFERENT_CAUSE = "BE_ABSENCE_DIFFERENT_CAUSE"
ABSENCE_PAY_UNVERIFIED = "BE_ABSENCE_PAY_UNVERIFIED"
ABSENCE_PAY_SHORT = "BE_ABSENCE_PAY_SHORT"
