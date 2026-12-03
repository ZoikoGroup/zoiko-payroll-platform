"""QA BUG-9: a Mexico organisation's entitled-countries payload lists Mexico as ACTIVE and primary.

Production: organization_jurisdictions has MX / ACTIVE / is_primary for org 103 and 124, and the import modal still
said "no active countries". The API side is correct (this test pins it); the cause was the frontend's employee
COUNTRIES list lacking MX (and SA), see frontend/scripts/employee-import-template-validation.mjs.
Lazy imports only (tests/conftest.py explains why)."""
from datetime import datetime


def test_entitlement_summary_lists_an_active_primary_mexico(db, organization):
    from app.modules.billing import jurisdiction_entitlement as entitlement
    from app.modules.billing.models import OrganizationJurisdiction

    db.add(OrganizationJurisdiction(organization_id=organization.id, country_code="MX", status="ACTIVE",
                                    is_primary=True, activated_at=datetime.utcnow()))
    db.commit()
    summary = entitlement.entitlement_summary(db, organization.id)
    mexico = [c for c in summary["countries"] if c["code"] == "MX"]
    assert len(mexico) == 1
    assert mexico[0]["status"] == "ACTIVE" and mexico[0]["isPrimary"] is True and mexico[0]["name"] == "Mexico"
    assert summary["used"] == 1


def test_every_registration_country_is_a_supported_entitlement_code():
    from app.core.jurisdiction import REGISTRATION_COUNTRIES, get_jurisdiction_code
    from app.modules.billing.jurisdiction_entitlement import normalize_country_code

    for name in REGISTRATION_COUNTRIES:
        assert normalize_country_code(get_jurisdiction_code(name)) is not None, name
