"""Japan employer registration: field validation before it is saved, and "in force" behaviour (a saved + approved registration clears the
engine blocker; a missing or expired one blocks with a clear message). Lazy imports only."""
from datetime import date

import pytest


def test_corporate_number_check_digit():
    from app.modules.payroll.japan_service import jp_corporate_number_ok

    assert jp_corporate_number_ok("1180301018771")          # published NTA example (check digit 1)
    assert not jp_corporate_number_ok("2180301018771")       # wrong check digit
    assert not jp_corporate_number_ok("118030101877")        # 12 digits
    assert not jp_corporate_number_ok("118030101877A")


@pytest.mark.parametrize("field,value,message", [
    ("corporate_number", "1234567890123", "check digit"),
    ("labour_insurance_number", "1234", "14 digits"),
    ("health_insurer_prefecture", "48", "01-47"),
    ("health_insurer_prefecture", "AB", "01-47"),
    ("ei_industry_class", "UNKNOWN", "ei_industry_class"),
    ("health_insurer_type", "SOMETHING", "health_insurer_type"),
])
def test_bad_registration_values_are_refused(db, organization, field, value, message):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_service as jp

    payload = {"effective_from": "2026-04-01", "health_insurer_type": "KYOKAI_KENPO", "health_insurer_prefecture": "13",
               "ei_industry_class": "GENERAL", field: value}
    with pytest.raises(BadRequestException, match=message):
        jp.record_employer_registration(db, organization.id, payload, 1)


def test_kyokai_without_a_prefecture_is_refused(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_service as jp

    with pytest.raises(BadRequestException, match="prefecture"):
        jp.record_employer_registration(db, organization.id, {"effective_from": "2026-04-01", "health_insurer_type": "KYOKAI_KENPO",
                                                              "ei_industry_class": "GENERAL"}, 1)


def test_a_valid_registration_saves_as_draft_and_only_an_approved_one_is_in_force(db, organization):
    from app.modules.payroll import japan_service as jp
    from app.modules.payroll.readiness import _jp_registration

    class Ctx:                                              # the readiness check only reads these
        pass

    ctx = Ctx()
    ctx.db, ctx.org_id, ctx.pay_date = db, organization.id, date(2026, 12, 31)
    assert "no ACTIVE Japan employer registration" in _jp_registration(ctx)          # missing -> clear block message
    row = jp.record_employer_registration(db, organization.id, {
        "effective_from": "2026-04-01", "corporate_number": "1180301018771", "labour_insurance_number": "13101234567890",
        "health_insurer_type": "KYOKAI_KENPO", "health_insurer_prefecture": "13", "ei_industry_class": "GENERAL"}, 1)
    db.commit()
    assert row.status == "DRAFT" and "no ACTIVE Japan employer registration" in _jp_registration(ctx)   # a draft is not in force
    jp.approve_employer_registration(db, organization.id, row.id, 2)                 # second person approves
    db.commit()
    assert _jp_registration(ctx) is None                                             # in force: blocker clears
    ctx.pay_date = date(2026, 3, 31)                                                 # before it starts
    assert "no ACTIVE Japan employer registration" in _jp_registration(ctx)
