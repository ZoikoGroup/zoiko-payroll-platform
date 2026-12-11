"""Mexico paused in production (owner decision 2026-12-10, "pause Mexico like Italy"): with MX_JURISDICTION_ENABLED off
(the production default) Mexico is refused at sign-up, Super Admin create, a country change, add-country, employee
create/edit, payroll preview / run and the whole Mexico API - whatever MX_TENANT_ONBOARDING_ENABLED says. Existing data
is untouched; the flag back on restores everything. tests/conftest.py pins the flag ON for the rest of the suite; these
tests turn it off. Synthetic data only."""
from datetime import date
from decimal import Decimal as D

import pytest

from app.config import settings
from app.core.exceptions import BadRequestException, ForbiddenException
from app.modules.auth.schemas import RegisterRequest, TrialRegisterRequest
from app.modules.auth.service import register_enterprise, register_trial
from app.modules.billing import jurisdiction_entitlement as ent
from app.modules.organizations.models import Organization
from app.modules.payroll import mexico_dormancy, service
from app.modules.payroll.employee_validation import is_supported_employee_country
from app.modules.payroll.engine.tax_resolver import get_jurisdiction_change_block_reason
from app.modules.payroll.models import PayrollEmployee

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))
MSG = mexico_dormancy.JURISDICTION_PAUSED_MESSAGE


@pytest.fixture()
def paused(monkeypatch):
    monkeypatch.setattr(settings, "MX_JURISDICTION_ENABLED", False, raising=False)
    # The old kill switch ON must not reopen Mexico while it is paused.
    monkeypatch.setattr(settings, "MX_TENANT_ONBOARDING_ENABLED", True, raising=False)


@pytest.fixture()
def resumed(monkeypatch):
    monkeypatch.setattr(settings, "MX_JURISDICTION_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "MX_TENANT_ONBOARDING_ENABLED", True, raising=False)


def test_the_production_default_is_paused():
    from app.config import Settings

    assert Settings.model_fields["MX_JURISDICTION_ENABLED"].default is False


@pytest.mark.parametrize("country", ["MX", "Mexico", "mexico"])
def test_mexico_is_recognised_by_code_or_name(paused, country):
    assert mexico_dormancy.pause_refusal(country) == MSG


@pytest.mark.parametrize("country", [None, "", "France", "IT", "IN", "India"])
def test_other_countries_are_never_refused(paused, country):
    assert mexico_dormancy.pause_refusal(country) is None


def test_the_pause_closes_the_kill_switch(paused):
    assert mexico_dormancy.flag_enabled() is False
    assert mexico_dormancy.closed_message() == MSG


def test_resumed_refuses_nothing(resumed):
    assert mexico_dormancy.pause_refusal("Mexico") is None
    assert mexico_dormancy.flag_enabled() is True
    assert mexico_dormancy.closed_message() == mexico_dormancy.DORMANT_MESSAGE


# ── sign-up ────────────────────────────────────────────────────────────────

def test_registration_refuses_mexico(db, paused):
    data = RegisterRequest(organization="Test Co", name="Ada Admin", email="mx-admin@example.com",
                           password="a-strong-password-1", country="Mexico", terms_accepted=True)
    with pytest.raises(BadRequestException, match="Mexico is paused"):
        register_enterprise(db, data)
    assert db.query(Organization).count() == 0


def test_trial_registration_refuses_mexico(db, paused):
    data = TrialRegisterRequest(organization="Trial Co", name="Tia Trial", email="mx-trial@example.com",
                                password="a-strong-password-1", country="Mexico")
    with pytest.raises(BadRequestException, match="Mexico is paused"):
        register_trial(db, data)
    assert db.query(Organization).count() == 0


def test_paused_countries_endpoint_lists_mexico(paused, monkeypatch):
    from app.modules.auth.router import paused_registration_countries

    monkeypatch.setattr(settings, "IT_TENANT_ONBOARDING_ENABLED", True, raising=False)
    assert paused_registration_countries() == {"countries": ["Mexico"]}
    monkeypatch.setattr(settings, "IT_TENANT_ONBOARDING_ENABLED", False, raising=False)
    assert paused_registration_countries() == {"countries": ["Italy", "Mexico"]}


def test_paused_countries_endpoint_without_mexico_when_resumed(resumed, monkeypatch):
    from app.modules.auth.router import paused_registration_countries

    monkeypatch.setattr(settings, "IT_TENANT_ONBOARDING_ENABLED", True, raising=False)
    assert paused_registration_countries() == {"countries": []}


# ── organisation country, add-country, employees ───────────────────────────

def test_an_org_cannot_move_into_mexico(db, paused):
    assert get_jurisdiction_change_block_reason(db, "France", "Mexico") == MSG


def test_mexico_has_no_employee_validator_while_paused(paused):
    assert not is_supported_employee_country("MX")
    assert is_supported_employee_country("FR")


def test_mexico_has_its_employee_validator_when_resumed(resumed):
    assert is_supported_employee_country("MX")


def test_add_country_refuses_mexico(paused):
    with pytest.raises(Exception):
        ent._require_payroll_country("MX")


# ── payroll ────────────────────────────────────────────────────────────────

def _mexican(db, org):
    emp = PayrollEmployee(organization_id=org.id, employee_code="MX-1", name="Emp MX-1", country_code="MX",
                          ctc=D("420000"), date_of_joining=date(2025, 1, 6), date_of_birth=date(1990, 3, 3))
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def test_preview_refuses_mexico(db, organization, paused):
    emp = _mexican(db, organization)
    with pytest.raises(BadRequestException, match="Mexico is paused"):
        service.preview_payroll_run(db, organization.id, [emp.id], "MX", *PERIOD, pay_date=PERIOD[1])


def test_the_run_gate_refuses_mexico_whatever_the_billing_mode(db, organization, paused):
    gate = ent.payroll_run_country_gate(db, organization.id)
    assert gate is not None
    assert gate("MX") == MSG
    assert gate("FR") is None


def test_a_mexican_entitlement_shows_paused(paused):
    assert ent._italy_paused("MX") is True
    assert ent._italy_paused("FR") is False


def test_the_mexico_run_guard_refuses(db, organization, paused):
    from app.modules.payroll import mexico_run_service

    emp = _mexican(db, organization)
    with pytest.raises(mexico_run_service.MXBlock) as raised:
        mexico_run_service.guard(db, emp)
    assert "Mexico is paused" in str(raised.value.args) or "Mexico is paused" in getattr(raised.value, "message", "")


def test_the_mexico_api_refuses(db, organization, paused):
    from types import SimpleNamespace

    from app.modules.payroll.mexico_org_router import require_mexico_tenant

    with pytest.raises(ForbiddenException, match="Mexico is paused"):
        require_mexico_tenant(SimpleNamespace(organization_id=organization.id), db)
