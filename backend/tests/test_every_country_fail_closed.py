"""Every supported country: (a) its own display pages show its own country's data whatever else is seeded (never India's), and
(b) an employee with a blank country BLOCKS the calculation instead of falling back to the organization's / company record's country
or to India. Lazy app.* imports (collection-order DB-binding hazard)."""
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest


def _all_countries():
    from app.modules.payroll.employee_validation import _STRATEGIES

    return sorted(_STRATEGIES)


def pytest_generate_tests(metafunc):
    if "code" in metafunc.fixturenames:
        metafunc.parametrize("code", _all_countries())


def _org_of(db, organization, code):
    from app.modules.billing.models import OrganizationJurisdiction
    from app.modules.payroll.models import CompanyComplianceDetails

    organization.country = code
    db.add(OrganizationJurisdiction(organization_id=organization.id, country_code=code, is_primary=True, status="ACTIVE",
                                    activated_at=datetime.utcnow()))
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country=code))
    db.commit()


def _india_sample(db):
    from app.modules.payroll.models import ContributionRate, JurisdictionPack, TaxSlab

    pack = JurisdictionPack(pack_id="IN-TEST-ALL", jurisdiction_country="IN", pack_type="tax", version="1.0", status="Active",
                            effective_from=date(2020, 1, 1), tax_year="2026", currency="INR")
    db.add(pack)
    db.commit()
    db.add(ContributionRate(organization_id=None, jurisdiction_country="IN", jurisdiction_pack_id=pack.id, component_key="epf_employee",
                            label="Provident Fund (India)", employee_share="12%", employer_share="12%", total="24%",
                            employee_rate_pct=Decimal("12"), employer_rate_pct=Decimal("12"), sort_order=1))
    db.add(TaxSlab(organization_id=None, jurisdiction_country="IN", jurisdiction_pack_id=pack.id, min_amount=Decimal("0"),
                   max_amount=Decimal("300000"), rate_pct=Decimal("5"), rate_label="5% (India)", tax_formula="", rule_type="MARGINAL_RATE",
                   sort_order=1))
    db.commit()


def test_display_pages_show_only_this_countrys_data(db, organization, code):
    from app.modules.payroll import service

    _india_sample(db)
    _org_of(db, organization, code)
    rates = service.get_contribution_rates(db, organization.id, country=code)
    slabs = service.get_tax_slabs(db, organization.id, country=code)
    countries = {r.jurisdiction_country for r in list(rates) + list(slabs)}
    assert countries <= {code}, (code, countries)
    if code != "IN":
        assert not any("India" in (r.label or "") for r in rates)
    assert service.get_company_details(db, organization.id).jurisdiction_country == code


def test_a_blank_country_request_returns_nothing_not_india(db, organization, code):
    from app.modules.payroll import service

    _india_sample(db)
    _org_of(db, organization, code)
    assert list(service.get_contribution_rates(db, organization.id, country="")) == []
    assert list(service.get_tax_slabs(db, organization.id, country="")) == []


def test_employee_with_blank_country_blocks_whatever_the_org_country_is(db, organization, code):
    from app.modules.payroll import service
    from app.modules.payroll.engine.countries.shared import EmployeeCountryMissingError, MissingComplianceConfigurationError

    _india_sample(db)
    _org_of(db, organization, code)                       # org + company record BOTH say `code`: still must not be borrowed
    for blank in (None, "", "   "):
        employee = SimpleNamespace(id=1, name="No Country", country_code=blank, work_state=None, tax_regime=None,
                                   w4_filing_status=None, work_locality=None)
        with pytest.raises(EmployeeCountryMissingError) as exc:
            service._resolve_employee_calc_inputs(db, organization.id, employee)
        assert isinstance(exc.value, MissingComplianceConfigurationError)       # every handler already turns this into a blocked row
        assert exc.value.key == "EMPLOYEE_COUNTRY_MISSING"
        assert "no country assigned" in exc.value.reason


def test_a_real_run_refuses_a_selected_employee_with_a_blank_country(db, organization, code):
    from fastapi import HTTPException

    from app.modules.payroll import service

    _org_of(db, organization, code)
    employee = SimpleNamespace(id=7, name="No Country", country_code=None)
    data = SimpleNamespace(period_start=date(2026, 6, 1), period_end=date(2026, 6, 30), pay_date=date(2026, 6, 30))
    with pytest.raises(HTTPException) as exc:
        service._refuse_if_selected_employees_blocked(db, organization.id, [employee], data)
    assert exc.value.status_code == 400
    assert "no country assigned" in exc.value.detail


def test_normalize_country_never_defaults_to_india():
    from app.modules.payroll import service

    for blank in (None, "", "   "):
        assert service._normalize_country(blank) == ""
    assert service._normalize_country("India") == "IN"
