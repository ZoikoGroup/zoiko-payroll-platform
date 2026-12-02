"""
tests/test_command_center_alert_rules.py
----------------------------------------
Command Center signal rules (pure helpers, no database):

  - a payroll run is "at risk" only when its pay date is between today and
    the window end; one already past its pay date is "overdue" (often an
    abandoned draft) - counting it as "due soon" kept the high-severity
    alert, and the sidebar badge, on for ever;
  - dashboard money is grouped by the run's real currency: the org's
    override, else its jurisdiction's default, else unknown - never added
    across currencies.
"""

from datetime import date, timedelta

import pytest

from app.modules.super_admin.command_center_router import _run_due_state
from app.modules.super_admin.service import _run_currency

TODAY = date(2026, 12, 2)
CUTOFF = TODAY + timedelta(days=5)


@pytest.mark.parametrize("status, pay_date, expected", [
    ("Draft", TODAY, "at_risk"),
    ("Review", CUTOFF, "at_risk"),
    ("Approved", TODAY + timedelta(days=2), "at_risk"),
    ("Draft", CUTOFF + timedelta(days=1), None),          # beyond the window
    ("Draft", TODAY - timedelta(days=1), "overdue"),       # pay date passed
    ("Review", TODAY - timedelta(days=300), "overdue"),
    ("Authorized", TODAY, None),                           # already authorized
    ("Paid", TODAY - timedelta(days=30), None),
    ("Closed", TODAY, None),
    ("Draft", None, None),
])
def test_run_due_state(status, pay_date, expected):
    assert _run_due_state(status, pay_date, TODAY, CUTOFF) == expected


@pytest.mark.parametrize("jurisdiction, org_currency, expected", [
    ("IN", None, "INR"),
    ("UK", None, "GBP"),
    ("GB", None, "GBP"),
    ("US", None, "USD"),
    ("CA", None, "CAD"),
    ("in", None, "INR"),
    ("IN", "usd", "USD"),       # an explicit org currency always wins
    (None, None, ""),            # unknown: its own group, never merged
    ("XX", None, ""),
])
def test_run_currency(jurisdiction, org_currency, expected):
    assert _run_currency(jurisdiction, org_currency) == expected
