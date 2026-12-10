"""Brazil paused in production (owner decision 2026-12-10, "pause Brazil like Mexico and Italy; not available in
Super Admin and register"): with BR_JURISDICTION_ENABLED off (the production default) Brazil is refused at sign-up,
trial sign-up, Super Admin create, a country change, add-country, employee create/edit, payroll preview / run and the
Brazil API - whatever BR_TENANT_ONBOARDING_ENABLED says. Existing data is untouched; the flag back on restores
everything. tests/conftest.py pins the flag ON for the rest of the suite. Synthetic data only."""
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from app.config import settings
from app.core.exceptions import BadRequestException, ForbiddenException
from app.modules.auth.schemas import RegisterRequest, TrialRegisterRequest
from app.modules.auth.service import register_enterprise, register_trial
from app.modules.billing import jurisdiction_entitlement as ent
from app.modules.organizations.models import Organization
from app.modules.payroll import brazil_dormancy, service
from app.modules.payroll.employee_validation import is_supported_employee_country
from app.modules.payroll.engine.tax_resolver import get_jurisdiction_change_block_reason
from app.modules.payroll.models import PayrollEmployee

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))
MSG = brazil_dormancy.JURISDICTION_PAUSED_MESSAGE


@pytest.fixture()
def paused(monkeypatch):
    monkeypatch.setattr(settings, "BR_JURISDICTION_ENABLED", False, raising=False)
    # The old onboarding flag ON must not reopen Brazil while it is paused.
    monkeypatch.setattr(settings, "BR_TENANT_ONBOARDING_ENABLED", True, raising=False)


@pytest.fixture()
def resumed(monkeypatch):
    monkeypatch.setattr(settings, "BR_JURISDICTION_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "BR_TENANT_ONBOARDING_ENABLED", True, raising=False)


def test_the_production_default_is_paused():
    from app.config import Settings

    assert Settings.model_fields["BR_JURISDICTION_ENABLED"].default is False


@pytest.mark.parametrize("country", ["BR", "Brazil", "brazil"])
def test_brazil_is_recognised_by_code_or_name(paused, country):
    assert brazil_dormancy.pause_refusal(country) == MSG


@pytest.mark.parametrize("country", [None, "", "France", "MX", "IT", "India"])
def test_other_countries_are_never_refused(paused, country):
    assert brazil_dormancy.pause_refusal(country) is None


def test_the_pause_closes_the_onboarding_flag(paused):
    assert brazil_dormancy.onboarding_enabled() is False
    assert brazil_dormancy.closed_message() == MSG


def test_resumed_refuses_nothing(resumed):
    assert brazil_dormancy.pause_refusal("Brazil") is None
    assert brazil_dormancy.onboarding_enabled() is True


# ── sign-up and Super Admin ─────────────────────────────────────────────────

def test_registration_refuses_brazil(db, paused):
    data = RegisterRequest(organization="Test Co", name="Ada Admin", email="br-admin@example.com",
                           password="a-strong-password-1", country="Brazil", terms_accepted=True)
    with pytest.raises(BadRequestException, match="Brazil is paused"):
        register_enterprise(db, data)
    assert db.query(Organization).count() == 0


def test_trial_registration_refuses_brazil(db, paused):
    data = TrialRegisterRequest(organization="Trial Co", name="Tia Trial", email="br-trial@example.com",
                                password="a-strong-password-1", country="Brazil")
    with pytest.raises(BadRequestException, match="Brazil is paused"):
        register_trial(db, data)
    assert db.query(Organization).count() == 0


def test_super_admin_create_refuses_brazil(db, paused):
    from app.modules.organizations.router import create_organization
    from app.modules.organizations.schemas import OrganizationBase

    data = OrganizationBase(organization_name="SA Co", email="br-sa@example.com", country="Brazil")
    with pytest.raises(BadRequestException, match="Brazil is paused"):
        create_organization(data=data, current_user=SimpleNamespace(id=1), db=db)
    assert db.query(Organization).count() == 0


def test_paused_countries_endpoint_lists_brazil(paused, monkeypatch):
    from app.modules.auth.router import paused_registration_countries

    monkeypatch.setattr(settings, "IT_TENANT_ONBOARDING_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "MX_JURISDICTION_ENABLED", True, raising=False)
    assert paused_registration_countries() == {"countries": ["Brazil"]}
    monkeypatch.setattr(settings, "IT_TENANT_ONBOARDING_ENABLED", False, raising=False)
    monkeypatch.setattr(settings, "MX_JURISDICTION_ENABLED", False, raising=False)
    assert paused_registration_countries() == {"countries": ["Italy", "Mexico", "Brazil"]}


# ── organisation country, add-country, employees ───────────────────────────

def test_an_org_cannot_move_into_brazil(db, paused):
    assert get_jurisdiction_change_block_reason(db, "France", "Brazil") == MSG


def test_brazil_has_no_employee_validator_while_paused(paused):
    assert not is_supported_employee_country("BR")
    assert is_supported_employee_country("FR")


def test_brazil_has_its_employee_validator_when_resumed(resumed):
    assert is_supported_employee_country("BR")


def test_add_country_refuses_brazil(paused):
    with pytest.raises(Exception):
        ent._require_payroll_country("BR")


# ── payroll ────────────────────────────────────────────────────────────────

def test_preview_refuses_brazil(db, organization, paused):
    emp = PayrollEmployee(organization_id=organization.id, employee_code="BR-1", name="Emp BR-1", country_code="BR",
                          ctc=D("120000"), date_of_joining=date(2025, 1, 6), date_of_birth=date(1990, 3, 3))
    db.add(emp)
    db.commit()
    with pytest.raises(BadRequestException, match="Brazil is paused"):
        service.preview_payroll_run(db, organization.id, [emp.id], "BR", *PERIOD, pay_date=PERIOD[1])


def test_the_run_gate_refuses_brazil_whatever_the_billing_mode(db, organization, paused):
    gate = ent.payroll_run_country_gate(db, organization.id)
    assert gate is not None
    assert gate("BR") == MSG
    assert gate("FR") is None


def test_a_brazilian_entitlement_shows_paused(paused):
    assert ent._italy_paused("BR") is True
    assert ent._italy_paused("FR") is False


def test_the_brazil_api_refuses(db, organization, paused):
    from app.modules.payroll.brazil_org_router import require_brazil_tenant

    with pytest.raises(ForbiddenException, match="Brazil is paused"):
        require_brazil_tenant(SimpleNamespace(organization_id=organization.id), db)
