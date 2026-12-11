"""The payslip header shows the company's own name/address; with no compliance record it falls back to the organization's registered
name/address, and the literal "Company Name" placeholder only when the organization itself has none. Lazy app.* imports."""
from types import SimpleNamespace


def test_compliance_record_wins(db, organization):
    from app.modules.payroll import service

    organization.organization_name = "Registered Org"
    db.commit()
    name, address = service._payslip_company_identity(db, organization.id, SimpleNamespace(name="Legal Name Ltd", address="1 High St"))
    assert (name, address) == ("Legal Name Ltd", "1 High St")


def test_no_compliance_record_uses_the_organization_name_and_address(db, organization):
    from app.modules.payroll import service

    organization.organization_name = "Registered Org"
    organization.address = "9 Registered Rd"
    db.commit()
    assert service._payslip_company_identity(db, organization.id, None) == ("Registered Org", "9 Registered Rd")
    # only the missing half is filled from the organization
    assert service._payslip_company_identity(db, organization.id, SimpleNamespace(name="Legal Name Ltd", address="")) == ("Legal Name Ltd", "9 Registered Rd")


def test_placeholder_only_when_the_organization_has_no_name_either(db, organization):
    from app.modules.payroll import service

    organization.organization_name = ""
    db.commit()
    assert service._payslip_company_identity(db, organization.id, None)[0] == "Company Name"
