"""
tests/test_uk_rti_config_fields.py
--------------------------------------------
Coverage for the UK RTI data-gap config fields added in ZP-TAX-UK-2026-27-
001 §18 gap-closure Part 9 (2026-09-09): PayrollEmployee address/starter-
declaration fields flow through create_employee/update_employee, and
CompanyComplianceDetails paye_reference/accounts_office_reference flow
through update_company_details — both real, persisted columns, not just
schema-only additions.
"""
from app.modules.payroll import service
from app.modules.payroll.schemas import EmployeeCreate, EmployeeUpdate, CompanyDetailsUpdate


_UK_COMPLIANCE_FIELDS = {"nino": "AB123456C", "paye_tax_code": "1257L", "sort_code": "12-34-56"}


def test_create_employee_persists_uk_rti_fields(db, organization):
    # employee_code supplied explicitly — generate_employee_code() calls a
    # Postgres-only pg_advisory_xact_lock() the SQLite test DB can't run
    # (the same pre-existing test-infrastructure gap noted for leave
    # requests in test_uk_statutory_leave_wiring.py).
    data = EmployeeCreate(
        employee_code="RTICFG1", name="Ada Lovelace", countryCode="UK",
        addressLine1="1 Test Street", addressTown="London", addressPostcode="SW1A 1AA",
        starterDeclaration="A", complianceFields=_UK_COMPLIANCE_FIELDS,
    )
    employee = service.create_employee(db, data, organization.id)
    assert employee.address_line1 == "1 Test Street"
    assert employee.address_town == "London"
    assert employee.address_postcode == "SW1A 1AA"
    assert employee.starter_declaration == "A"


def test_update_employee_persists_uk_rti_fields(db, organization):
    created = service.create_employee(
        db, EmployeeCreate(employee_code="RTICFG2", name="Grace Hopper", countryCode="UK", complianceFields=_UK_COMPLIANCE_FIELDS), organization.id,
    )
    assert created.address_line1 is None

    updated = service.update_employee(
        db, created.id,
        EmployeeUpdate(addressLine1="2 Test Avenue", addressCounty="Greater London", starterDeclaration="B"),
        organization.id,
    )
    assert updated.address_line1 == "2 Test Avenue"
    assert updated.address_county == "Greater London"
    assert updated.starter_declaration == "B"


def test_update_company_details_persists_paye_and_accounts_office_reference(db, organization):
    service.get_company_details(db, organization.id)  # ensures a row exists
    updated = service.update_company_details(
        db, organization.id,
        CompanyDetailsUpdate(payeReference="123/AB45678", accountsOfficeReference="123PX00012345"),
    )
    assert updated.paye_reference == "123/AB45678"
    assert updated.accounts_office_reference == "123PX00012345"


def test_uk_tax_identifiers_sync_to_paye_and_accounts_office_reference(db, organization):
    service.get_company_details(db, organization.id)
    updated = service.update_company_details(
        db, organization.id,
        CompanyDetailsUpdate(
            jurisdictionCountry="UK",
            taxIdentifiers={
                "crn": "12345678",
                "paye_reference": "083/AB12345",
                "accounts_office_reference": "083PX00123456",
            },
        ),
    )
    assert updated.paye_reference == "083/AB12345"
    assert updated.accounts_office_reference == "083PX00123456"
    assert updated.tax_identifiers["paye_reference"] == "083/AB12345"
    assert updated.tax_identifiers["accounts_office_reference"] == "083PX00123456"


def test_uk_payslip_pdf_paye_ref_and_employer_paid_panel(db, organization):
    import io
    from datetime import date
    from decimal import Decimal
    from pypdf import PdfReader
    from app.modules.payroll.models import PayrollRun, PayslipItem, PayslipStatus, PayrollStatus

    company = service.get_company_details(db, organization.id)
    company.jurisdiction_country = "UK"
    company.paye_reference = None
    company.accounts_office_reference = None
    company.tax_identifiers = {
        "paye_reference": "456/CD78910",
        "accounts_office_reference": "456PA00098765",
    }
    db.flush()

    emp = service.create_employee(
        db,
        EmployeeCreate(
            employee_code="UKPAY1", name="Archie Khan", countryCode="UK",
            complianceFields=_UK_COMPLIANCE_FIELDS,
        ),
        organization.id,
    )
    run = PayrollRun(
        organization_id=organization.id, run_code="RUN-UK-TEST",
        period_label="Sep 2026", period_start=date(2026, 9, 1),
        period_end=date(2026, 9, 30), pay_date=date(2026, 9, 30),
        status=PayrollStatus.APPROVED,
    )
    db.add(run)
    db.flush()
    item = PayslipItem(
        organization_id=organization.id, payroll_run_id=run.id, employee_id=emp.id,
        employee_name=emp.name, country_code="UK",
        basic_salary=Decimal("3000.00"), gross_pay=Decimal("3000.00"),
        tds=Decimal("400.00"), ni_employee=Decimal("150.00"),
        employer_ni=Decimal("350.00"), employer_pension=Decimal("90.00"),
        total_deductions=Decimal("550.00"), net_pay=Decimal("2450.00"),
        status=PayslipStatus.PAID,
    )
    db.add(item)
    db.commit()

    pdf_bytes = service.generate_payslip_pdf_bytes(db, item.id, organization.id)
    text = "".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf_bytes)).pages)

    # The UK layout (ZP-UK-PSL-001 wireframe, 2027-01-01): the employer PAYE reference from tax_identifiers; the
    # Accounts Office reference is for the employer's payments to HMRC and is not on the employee's copy.
    text = " ".join(text.split())                                 # where a line wraps depends on the font
    assert "PAYE ref: 456/CD78910" in text
    assert "456PA00098765" not in text
    assert "BACS to account" in text and "Bank Transfer (BACS)" in text
    assert "EMPLOYER PAID / PAYMENT" in text and "not deducted from your pay" in text
    assert "Employer Class 1 NI" in text and "£350.00" in text and "£90.00" in text
    assert "DRAFT" not in text                                     # the run is approved


def test_edit_organization_paye_reference_reaches_company_compliance(db, organization):
    """2026-12-18: a UK PAYE / Accounts Office reference entered in "Edit organization"
    is copied into Company Compliance (the column RTI and payslips read)."""
    from app.modules.auth.models import User, UserRole
    from app.modules.organizations.router import update_my_organization
    from app.modules.organizations.schemas import OrganizationUpdate

    organization.country = "United Kingdom"
    organization.tax_identifiers = {"crn": "12345678"}
    db.commit()
    service.get_company_details(db, organization.id)
    admin = User(email="uk-edit-org@example.com", hashed_password="x", role=UserRole.ORG_ADMIN,
                 organization_id=organization.id, first_name="Org", last_name="Admin", is_active=True, is_verified=True)
    db.add(admin)
    db.commit()
    update_my_organization(OrganizationUpdate(tax_identifiers={"paye_reference": "083/AB12345",
                                                               "accounts_office_reference": "083PX00123456"}),
                           current_user=admin, db=db)
    company = service.get_company_details(db, organization.id)
    assert company.paye_reference == "083/AB12345"
    assert company.accounts_office_reference == "083PX00123456"
    assert company.tax_identifiers["crn"] == "12345678"
