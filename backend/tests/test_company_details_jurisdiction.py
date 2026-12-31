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


def _frontend_tax_fields():
    """{country: {key: (pattern, primary, compliance only, options)}} and the country-name map of jurisdictionTax.js."""
    import json
    import re
    from pathlib import Path

    text = (Path(__file__).resolve().parents[2] / "frontend/src/utils/jurisdictionTax.js").read_text(encoding="utf-8")
    body, rest = text.split("const COUNTRY_NAME_TO_CODE = {", 1)
    js_string = r'"(?:[^"\\]|\\.)*"'
    schemas = {}
    for block in re.split(r"(?m)^  (?=[A-Z]{2}: \{)", body)[1:]:
        schemas[block[:2]] = {
            json.loads(m[1]): (json.loads(m[2]), "primary: true" in m[0], "complianceOnly: true" in m[0],
                               json.loads(o[1]) if (o := re.search(r"options: (\[[^\]]*\])", m[0])) else None)
            for m in re.finditer(rf'(?m)^ +\{{ key: ({js_string}).*?pattern: ({js_string}).*$', block)}
    names = dict(re.findall(r'(?m)^  "?([^":\n]+?)"?: "([A-Z]{2})",', rest.split("};", 1)[0]))
    return schemas, names


def test_frontend_tax_fields_mirror_the_backend():
    """2026-12-31: 15 countries (all the Caribbean ones too) were missing from the frontend list, so there was no screen
    to enter e.g. the Barbados NIS number the reports ask for; "Canada" was not mapped to its code."""
    from app.core.jurisdiction import CODE_TO_COUNTRY_NAME, JURISDICTION_TAX_SCHEMAS

    schemas, names = _frontend_tax_fields()
    assert set(schemas) == set(JURISDICTION_TAX_SCHEMAS)
    for code, schema in JURISDICTION_TAX_SCHEMAS.items():
        for field in schema["fields"]:
            if code == "AU" and field["key"].startswith("payroll_tax_reg_"):
                continue                                     # built in a loop on the frontend
            assert field["key"] in schemas[code], (code, field["key"])
            pattern, primary, compliance_only, options = schemas[code][field["key"]]
            assert pattern == field["pattern"], (code, field["key"])
            assert primary == bool(field.get("primary")), (code, field["key"])
            assert options == field.get("options"), (code, field["key"])
            if field.get("compliance_only"):
                assert compliance_only, (code, field["key"])
        name = CODE_TO_COUNTRY_NAME.get(code, "Canada" if code == "CA" else None)
        assert names.get(name.lower()) == code, name


def test_saving_only_the_nis_number_keeps_the_main_tax_number(db, organization):
    """The NIS number saved alone became tax_no, and was then printed as the TAMIS TIN."""
    from app.modules.organizations.router import _prepare_tax_identifier_edit
    from app.modules.payroll import service
    from app.modules.payroll.schemas import CompanyDetailsUpdate

    organization.country, organization.tax_no, organization.tax_identifiers = "Barbados", "TEST-BRB-000123", None
    db.commit()
    row = _company(db, organization.id, "BB")
    row.tax_no = "TEST-BRB-000123"
    db.commit()

    fields = {"tax_identifiers": {"nis_number": "NIS-7654321"}}
    changed, removed = _prepare_tax_identifier_edit(organization, fields)
    assert fields["tax_no"] == "TEST-BRB-000123"
    service.sync_organization_tax_identifiers_to_company(db, organization.id, changed, removed)
    db.refresh(row)
    assert (row.tax_no, row.tax_identifiers) == ("TEST-BRB-000123", {"nis_number": "NIS-7654321"})
    assert service._bb_employer_ids(db, organization.id) == {"tin": "TEST-BRB-000123", "nis": "NIS-7654321"}

    # The same from Company Compliance; the main ID replaces the old number when it is entered.
    service.update_company_details(db, organization.id, CompanyDetailsUpdate(
        taxIdentifiers={"nis_number": "NIS-1111111"}))
    db.refresh(row)
    assert row.tax_no == "TEST-BRB-000123"
    service.update_company_details(db, organization.id, CompanyDetailsUpdate(
        taxIdentifiers={"nis_number": "NIS-1111111", "tamis_tin": "1234567890123"}))
    db.refresh(row)
    db.refresh(organization)
    assert row.tax_no == organization.tax_no == "1234567890123"


def test_a_tax_number_taken_from_another_id_follows_its_edit():
    from app.core.jurisdiction import tax_no_after_edit

    assert tax_no_after_edit("UK", "GB123456789", {"vat_number": "GB123456789"}, {"vat_number": "GB987654321"}) == "GB987654321"
    assert tax_no_after_edit("BB", None, None, {"nis_number": "NIS-1"}) == "NIS-1"
    assert tax_no_after_edit("BB", "OLD", {}, None) == "OLD"
