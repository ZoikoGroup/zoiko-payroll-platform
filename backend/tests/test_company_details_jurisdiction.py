"""The Company Details / Compliance page must show the organization's OWN jurisdiction, never India by default.

Seen on a South-Africa-only test organization: "Jurisdiction - Country: India" and an "India compliance pack" badge. The cause was a
blank company-compliance jurisdiction (Organization.country empty, an older path / seed) falling through to India on the page, plus the
backend never using the org's entitled-country ledger. Lazy app.* imports."""
from datetime import datetime

import pytest


def _ledger(db, org_id, *codes):
    from app.modules.billing.models import OrganizationJurisdiction

    for i, code in enumerate(codes):
        db.add(OrganizationJurisdiction(organization_id=org_id, country_code=code, is_primary=(i == 0), status="ACTIVE",
                                        activated_at=datetime.utcnow()))
    db.commit()


def _company(db, org_id, country):
    from app.modules.payroll.models import CompanyComplianceDetails

    row = CompanyComplianceDetails(organization_id=org_id, jurisdiction_country=country)
    db.add(row)
    db.commit()
    return row


@pytest.mark.parametrize("stored", ["", "India", None])
def test_south_africa_only_org_with_no_registered_country_shows_south_africa(db, organization, stored):
    from app.modules.payroll import service

    organization.country = None                      # created by Super Admin / a seed: no registration country
    db.commit()
    _ledger(db, organization.id, "ZA")
    _company(db, organization.id, stored)
    assert service.get_company_details(db, organization.id).jurisdiction_country == "ZA"


def test_registered_country_still_wins_and_is_not_overridden(db, organization):
    from app.modules.payroll import service

    organization.country = "Germany"
    db.commit()
    _ledger(db, organization.id, "ZA")
    assert service.get_company_details(db, organization.id).jurisdiction_country == "DE"


def test_a_real_choice_is_never_replaced(db, organization):
    from app.modules.payroll import service

    organization.country = None
    db.commit()
    _ledger(db, organization.id, "ZA")
    _company(db, organization.id, "HK")
    assert service.get_company_details(db, organization.id).jurisdiction_country == "HK"


def test_several_entitled_countries_are_not_guessed(db, organization):
    from app.modules.payroll import service

    organization.country = None
    db.commit()
    _ledger(db, organization.id, "ZA", "HK")
    assert not service.get_company_details(db, organization.id).jurisdiction_country        # blank, never India or a coin-toss


def test_dashboard_labels_follow_the_org_country_not_india(db, organization):
    """With a blank company jurisdiction the statutory labels came from the India map."""
    from app.modules.payroll import service

    organization.country = "South Africa"
    db.commit()
    _company(db, organization.id, "")
    assert service._resolve_org_country(db, organization.id) == "ZA"
    out = service.get_dashboard_breakdowns(db, organization.id)
    assert "TDS" not in str(out) and "Provident" not in str(out)
