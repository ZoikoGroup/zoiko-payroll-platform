"""
payroll/italy_dormancy.py
-------------------------
Italy pause switch (owner decision 2026-12-08: "pause this jurisdiction in production"; full stop).

One setting, `IT_TENANT_ONBOARDING_ENABLED` (default False), decides whether Italy can be used at all:

  * sign-up (production and evaluation) and Super Admin organisation create for Italy;
  * an organisation moving INTO Italy (Organization.country, the payroll company jurisdiction and its back-fill);
  * Italy in the Countries catalogue / add-country, and the Italy employee validator
    (employee_validation._DORMANT_STRATEGIES) — so no Italian employee can be created, imported or edited and no
    Italian statutory profile written;
  * payroll for Italian employees (preview and run generation, whatever the billing enforcement mode);
  * the organisation's Italy write endpoints (/api/payroll/italy/... PUT / POST).

Existing Italian data is kept untouched; setting the flag to true and restarting resumes everything with no data step.
Mirrors brazil_dormancy (dependency-free: settings + the jurisdiction code map only, so tax_resolver can import it).
"""

from __future__ import annotations

from typing import Optional

IT = "IT"
PAUSED_MESSAGE = ("Italy is paused on this platform: Italian payroll, employees and sign-up are disabled until Zoiko "
                  "re-opens the jurisdiction. Existing Italian data is kept.")


def onboarding_enabled() -> bool:
    from app.config import settings

    return bool(getattr(settings, "IT_TENANT_ONBOARDING_ENABLED", False))


def paused() -> bool:
    return not onboarding_enabled()


def is_italy(country: Optional[str]) -> bool:
    """Code or name ("IT", "Italy", "italia" ...) as the jurisdiction registry knows it. Blank / unknown is never Italy."""
    if not country:
        return False
    from app.core.jurisdiction import get_jurisdiction_code

    return get_jurisdiction_code(country) == IT


def refusal(country: Optional[str]) -> Optional[str]:
    """The paused message when `country` is Italy and Italy is paused; None otherwise."""
    return PAUSED_MESSAGE if paused() and is_italy(country) else None


def entering_italy_refusal(old_country: Optional[str], new_country: Optional[str]) -> Optional[str]:
    """Refuse a change that would move an organisation INTO Italy while paused (an org already Italian is not
    'entering'; its Italy features are refused at their own gates)."""
    if is_italy(new_country) and not is_italy(old_country):
        return refusal(new_country)
    return None


def assert_open() -> None:
    """For the Italy write endpoints: 403 while paused."""
    if paused():
        from app.core.exceptions import ForbiddenException

        raise ForbiddenException(PAUSED_MESSAGE)
