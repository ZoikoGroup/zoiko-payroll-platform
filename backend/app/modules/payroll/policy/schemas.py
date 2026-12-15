"""
modules/payroll/policy/schemas.py
-----------------------------------
Pydantic schemas for Payroll Policy Management.

Follows the same convention as app/modules/payroll/schemas.py: camelCase
aliases for the frontend, response_model_by_alias=True on every route
that returns these models.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ── Employee Category ────────────────────────────────────────────────────

class EmployeeCategoryBase(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: Optional[int] = Field(None, exclude=True)
    category: str = Field(..., alias="category")
    working_days: int = Field(5, alias="workingDays")
    weekly_off: Optional[List[str]] = Field(None, alias="weeklyOff")
    expected_hours: int = Field(8, alias="expectedHours")
    minimum_hours: int = Field(4, alias="minimumHours")
    expected_weekly_hours: Optional[Decimal] = Field(None, alias="expectedWeeklyHours")   # null = workingDays x expectedHours
    paid_leave_eligible: bool = Field(True, alias="paidLeaveEligible")
    grace_time_minutes: int = Field(10, alias="graceTimeMinutes")
    half_day_rule: Optional[Dict[str, Any]] = Field(None, alias="halfDayRule")


class EmployeeCategoryResponse(EmployeeCategoryBase):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    id: int


# ── Allowance Component (dynamic, Super-Admin-defined) ────────────────────

class AllowanceComponentBase(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: Optional[int] = Field(None, exclude=True)
    key: str = Field(..., alias="key")
    label: str = Field(..., alias="label")
    pct: Optional[Decimal] = Field(None, alias="pct")
    flat_amount: Optional[Decimal] = Field(None, alias="flatAmount")
    allow_override: bool = Field(True, alias="allowOverride")
    sort_order: int = Field(0, alias="sortOrder")


class AllowanceComponentResponse(AllowanceComponentBase):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    id: int


# ── Leave Rule ────────────────────────────────────────────────────────────

class LeaveRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    id: int
    rule_type: str = Field(..., alias="ruleType")
    config: Optional[Dict[str, Any]] = None


# ── Overtime Rule ─────────────────────────────────────────────────────────

class OvertimeRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    enabled: bool
    minimum_overtime_minutes: int = Field(..., alias="minimumOvertimeMinutes")
    approval_required: bool = Field(..., alias="approvalRequired")
    # Explicit rate, used only where the country pack has no overtime multiplier (null = not set).
    overtime_basis: Optional[str] = Field(None, alias="overtimeBasis")
    overtime_multiplier: Optional[Decimal] = Field(None, alias="overtimeMultiplier")
    overtime_tier2_multiplier: Optional[Decimal] = Field(None, alias="overtimeTier2Multiplier")
    overtime_tier2_after_weekly_hours: Optional[Decimal] = Field(None, alias="overtimeTier2AfterWeeklyHours")
    overtime_base: Optional[str] = Field(None, alias="overtimeBase")


# ── Integration ───────────────────────────────────────────────────────────

class IntegrationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    id: int
    category: str
    provider_key: str = Field(..., alias="providerKey")
    enabled: bool


class IntegrationToggleRequest(BaseModel):
    """Body is empty on purpose — category/provider_key come from the URL path,
    organization_id comes from current_user, never from client input."""
    pass


# ── Policy (full read model) ───────────────────────────────────────────────

class PayrollPolicyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    name: str
    description: Optional[str] = None
    status: str
    effective_date: date = Field(..., alias="effectiveDate")
    is_default: bool = Field(..., alias="isDefault")
    calculation_mode: str = Field(..., alias="calculationMode")

    # Enterprise Payroll was removed (2026-10-29); it always calculated
    # exactly like Standard, so a stored "enterprise" reads as "standard".
    @field_validator("calculation_mode")
    @classmethod
    def _enterprise_reads_as_standard(cls, value):
        return "standard" if value == "enterprise" else value

    basic_pct: Decimal = Field(Decimal("50"), alias="basicPct")
    hra_pct: Decimal = Field(Decimal("20"), alias="hraPct")
    bank_export_format: str = Field("pdf", alias="bankExportFormat")
    attendance_required: bool = Field(True, alias="attendanceRequired")
    attendance_required_employment_types: Optional[List[str]] = Field(None, alias="attendanceRequiredEmploymentTypes")
    attendance_weekly_off_days: Optional[List[int]] = Field(None, alias="attendanceWeeklyOffDays")
    # Standard working day. standardDayMinutes is what is stored (null = not set);
    # the effective* fields are what attendance/overtime/leave actually use.
    # "<Organization name> policy" shown in the page badge (the stored name may still be the legacy generic "Default Policy").
    display_name: Optional[str] = Field(None, alias="displayName")
    allow_payroll_before_period_end: bool = Field(False, alias="allowPayrollBeforePeriodEnd")
    standard_day_minutes: Optional[int] = Field(None, alias="standardDayMinutes")
    standard_day_effective_minutes: int = Field(480, alias="standardDayEffectiveMinutes")
    # The zone that decides "today" for pay-period rules (pay_period_rules.organization_today), so the run wizard agrees with the server.
    organization_timezone: str = Field("UTC", alias="organizationTimezone")
    standard_day_source: str = Field("default", alias="standardDaySource")
    standard_day_pack_default_minutes: Optional[int] = Field(None, alias="standardDayPackDefaultMinutes")
    standard_day_pack_key: Optional[str] = Field(None, alias="standardDayPackKey")
    # India: does CTC include employer PF + ESI + EDLI? (default false)
    ctc_includes_employer_contributions: bool = Field(False, alias="ctcIncludesEmployerContributions")
    enterprise_status: str = Field("not_configured", alias="enterpriseStatus")
    enterprise_activated_at: Optional[datetime] = Field(None, alias="enterpriseActivatedAt")
    configured_at: Optional[datetime] = Field(None, alias="configuredAt")
    is_configured: bool = Field(False, alias="isConfigured")

    employee_categories: List[EmployeeCategoryResponse] = Field(default_factory=list, alias="employeeCategories")
    leave_rules: List[LeaveRuleResponse] = Field(default_factory=list, alias="leaveRules")
    overtime_rule: Optional[OvertimeRuleResponse] = Field(None, alias="overtimeRule")
    integrations: List[IntegrationResponse] = Field(default_factory=list)
    allowance_components: List[AllowanceComponentResponse] = Field(default_factory=list, alias="allowanceComponents")

    # The org's assigned compliance pack's policy_defaults (see
    # JurisdictionPack.policy_defaults) — {} when no pack is assigned or
    # the pack sets no defaults, so the frontend can tell "not locked"
    # apart from "locked to this value" per field.
    policy_locks: dict = Field(default_factory=dict, alias="policyLocks")


class OvertimeRuleUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    id: Optional[int] = Field(None, exclude=True)
    enabled: Optional[bool] = None
    minimum_overtime_minutes: Optional[int] = Field(None, alias="minimumOvertimeMinutes")
    approval_required: Optional[bool] = Field(None, alias="approvalRequired")
    overtime_basis: Optional[str] = Field(None, alias="overtimeBasis")
    overtime_multiplier: Optional[Decimal] = Field(None, alias="overtimeMultiplier", gt=0, le=10)
    overtime_tier2_multiplier: Optional[Decimal] = Field(None, alias="overtimeTier2Multiplier", gt=0, le=10)
    overtime_tier2_after_weekly_hours: Optional[Decimal] = Field(None, alias="overtimeTier2AfterWeeklyHours", gt=0, le=168)

    overtime_base: Optional[str] = Field(None, alias="overtimeBase")

    @field_validator("overtime_base")
    @classmethod
    def _base(cls, value):
        if value in (None, ""):
            return None
        v = str(value).lower()
        if v not in ("gross", "basic", "basic_da"):
            raise ValueError("overtimeBase must be 'gross', 'basic' or 'basic_da'.")
        return v

    @field_validator("overtime_basis")
    @classmethod
    def _basis(cls, value):
        if value in (None, ""):
            return None
        v = str(value).lower()
        if v not in ("daily", "weekly"):
            raise ValueError("overtimeBasis must be 'daily' or 'weekly'.")
        return v


class PayrollPolicyUpdate(BaseModel):
    """Partial update — only fields present in the request are changed."""
    model_config = ConfigDict(populate_by_name=True)

    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    effective_date: Optional[date] = Field(None, alias="effectiveDate")
    calculation_mode: Optional[str] = Field(None, alias="calculationMode")

    @field_validator("calculation_mode")
    @classmethod
    def _no_enterprise_mode(cls, value):
        if value == "enterprise":
            raise ValueError("Enterprise Payroll is no longer available — use Standard (every employee is "
                             "calculated by their own country's payroll engine).")
        return value

    basic_pct: Optional[Decimal] = Field(None, alias="basicPct")
    hra_pct: Optional[Decimal] = Field(None, alias="hraPct")
    bank_export_format: Optional[str] = Field(None, alias="bankExportFormat")
    # Attendance gate. Employment types: [] or null = every employee.
    # Weekly off days: Python weekday numbers (Mon=0 … Sun=6); null = Sat+Sun.
    attendance_required: Optional[bool] = Field(None, alias="attendanceRequired")
    attendance_required_employment_types: Optional[List[str]] = Field(None, alias="attendanceRequiredEmploymentTypes")
    attendance_weekly_off_days: Optional[List[int]] = Field(None, alias="attendanceWeeklyOffDays")
    # Standard working day in minutes (1..1440); null clears it back to the pack/8 h default.
    standard_day_minutes: Optional[int] = Field(None, alias="standardDayMinutes", ge=1, le=1440)
    allow_payroll_before_period_end: Optional[bool] = Field(None, alias="allowPayrollBeforePeriodEnd")
    # India CTC convention: true = monthly gross is solved so gross + employer
    # PF + ESI + EDLI = CTC / 12; false (default) = gross = CTC / 12.
    ctc_includes_employer_contributions: Optional[bool] = Field(None, alias="ctcIncludesEmployerContributions")
    employee_categories: Optional[List[EmployeeCategoryBase]] = Field(None, alias="employeeCategories")
    overtime_rule: Optional[OvertimeRuleUpdate] = Field(None, alias="overtimeRule")
    allowance_components: Optional[List[AllowanceComponentBase]] = Field(None, alias="allowanceComponents")

    @model_validator(mode="after")
    def _validate_attendance_settings(self):
        from app.modules.payroll.models import EmploymentType
        if "attendance_required" in self.model_fields_set and self.attendance_required is None:
            raise ValueError("attendanceRequired must be true or false.")
        if ("ctc_includes_employer_contributions" in self.model_fields_set
                and self.ctc_includes_employer_contributions is None):
            raise ValueError("ctcIncludesEmployerContributions must be true or false.")
        if self.attendance_weekly_off_days is not None:
            days = self.attendance_weekly_off_days
            if any(d < 0 or d > 6 for d in days) or len(set(days)) != len(days):
                raise ValueError("attendanceWeeklyOffDays must be distinct weekday numbers 0 (Mon) to 6 (Sun).")
            if len(days) >= 7:
                raise ValueError("attendanceWeeklyOffDays cannot mark every day of the week as off.")
        if self.attendance_required_employment_types is not None:
            allowed = {e.value for e in EmploymentType}
            bad = [t for t in self.attendance_required_employment_types if t not in allowed]
            if bad:
                raise ValueError(f"Unknown employment type(s) {bad}; expected any of {sorted(allowed)}.")
        return self

    @model_validator(mode="before")
    @classmethod
    def _drop_blank_effective_date(cls, data):
        # <input type="date"> reports "" (not null) when a user clears it.
        # effective_date is a NOT NULL column, so an explicit null would fail
        # at the DB layer (update_policy uses exclude_unset=True — a key
        # that's *present* but None still gets written). Dropping the key
        # entirely makes "" behave as "no change", the only sane meaning
        # for clearing a required date on a partial-update endpoint.
        if isinstance(data, dict):
            for key in ("effectiveDate", "effective_date"):
                if data.get(key) == "":
                    data.pop(key)
        return data


class SuccessResponse(BaseModel):
    success: bool = True
    message: Optional[str] = None