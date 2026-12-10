"""Germany: the 'no statutory profile' block is plain language an admin can act on
(no raw HTTP method/path), and it still blocks."""
import re
from decimal import Decimal

import pytest


def _blocked_message():
    from app.modules.payroll.engine.base import PayrollContext
    from app.modules.payroll.engine.countries import germany
    from app.modules.payroll.engine.jurisdictions.germany.pap.core import GermanyStatutoryProfileMissingError

    ctx = PayrollContext(gross=Decimal("4000"), basic=Decimal("4000"), country="DE")
    assert ctx.germany_statutory_profile is None
    with pytest.raises(GermanyStatutoryProfileMissingError) as ei:   # behaviour unchanged: still blocks
        germany.calculate(ctx)
    return str(ei.value.message)


def test_missing_profile_still_blocks_with_plain_language_and_no_raw_http():
    msg = _blocked_message()
    assert not re.search(r"\b(POST|GET|PUT|PATCH|DELETE)\b", msg)
    assert "/payroll" not in msg and "{id}" not in msg and "EmployeeStatutoryProfile" not in msg
    assert "no Germany statutory profile" in msg
    assert "Bulk Edit" in msg and "fill-in sheet" in msg
