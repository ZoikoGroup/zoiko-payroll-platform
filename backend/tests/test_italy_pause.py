"""Italy paused in production (owner decision 2026-12-08, "full stop"): with IT_TENANT_ONBOARDING_ENABLED off (the
production default) Italy is refused at sign-up, Super Admin create, a country change, add-country, employee
create/edit, payroll preview / run and the Italy write endpoints. Existing data is untouched; the flag back on restores
everything. tests/conftest.py pins the flag ON for the rest of the suite; these tests turn it off. Synthetic data only."""
from datetime import date
from decimal import Decimal as D

import pytest

from app.config import settings
from app.core.exceptions import BadRequestException, ForbiddenException
from app.modules.auth.schemas import RegisterRequest, TrialRegisterRequest
from app.modules.auth.service import register_enterprise, register_trial
from app.modules.billing import jurisdiction_entitlement as ent
from app.modules.organizations.models import Organization
from app.modules.payroll import italy_dormancy, service
from app.modules.payroll.employee_validation import is_supported_employee_country
from app.modules.payroll.engine.tax_resolver import get_jurisdiction_change_block_reason
from app.modules.payroll.models import PayrollEmployee

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))


@pytest.fixture()
def paused(monkeypatch):
    monkeypatch.setattr(settings, "IT_TENANT_ONBOARDING_ENABLED", False, raising=False)


@pytest.fixture()
def resumed(monkeypatch):
    monkeypatch.setattr(settings, "IT_TENANT_ONBOARDING_ENABLED", True, raising=False)


def test_the_production_default_is_paused():
    from app.config import Settings

    assert Settings.model_fields["IT_TENANT_ONBOARDING_ENABLED"].default is False


@pytest.mark.parametrize("country", ["IT", "Italy", "italy"])
def test_italy_is_recognised_by_code_or_name(paused, country):
    assert italy_dormancy.refusal(country) == italy_dormancy.PAUSED_MESSAGE


@pytest.mark.parametrize("country", [None, "", "France", "IE", "Ireland"])
def test_other_countries_are_never_refused(paused, country):
    assert italy_dormancy.refusal(country) is None


def test_resumed_refuses_nothing(resumed):
    assert italy_dormancy.refusal("Italy") is None
    italy_dormancy.assert_open()


# ── sign-up ────────────────────────────────────────────────────────────────

def test_registration_refuses_italy(db, paused):
    data = RegisterRequest(organization="Test Co", name="Ada Admin", email="it-admin@example.com",
                           password="a-strong-password-1", country="Italy", terms_accepted=True)
    with pytest.raises(BadRequestException, match="Italy is paused"):
        register_enterprise(db, data)
    assert db.query(Organization).count() == 0


def test_trial_registration_refuses_italy(db, paused):
    data = TrialRegisterRequest(organization="Trial Co", name="Tia Trial", email="it-trial@example.com",
                                password="a-strong-password-1", country="Italy")
    with pytest.raises(BadRequestException, match="Italy is paused"):
        register_trial(db, data)
    assert db.query(Organization).count() == 0


def test_paused_countries_endpoint(paused):
    from app.modules.auth.router import paused_registration_countries

    assert paused_registration_countries() == {"countries": ["Italy"]}


def test_paused_countries_endpoint_is_empty_when_resumed(resumed):
    from app.modules.auth.router import paused_registration_countries

    assert paused_registration_countries() == {"countries": []}


# ── organisation country, add-country, employees ───────────────────────────

def test_an_org_cannot_move_into_italy(db, paused):
    assert get_jurisdiction_change_block_reason(db, "France", "Italy") == italy_dormancy.PAUSED_MESSAGE


def test_italy_has_no_employee_validator_while_paused(paused):
    assert not is_supported_employee_country("IT")
    assert is_supported_employee_country("FR")


def test_italy_has_its_employee_validator_when_resumed(resumed):
    assert is_supported_employee_country("IT")


def test_add_country_refuses_italy(paused):
    with pytest.raises(Exception):
        ent._require_payroll_country("IT")


# ── payroll ────────────────────────────────────────────────────────────────

def _italian(db, org):
    emp = PayrollEmployee(organization_id=org.id, employee_code="IT-1", name="Emp IT-1", country_code="IT",
                          ctc=D("42000"), date_of_joining=date(2025, 1, 6), date_of_birth=date(1990, 3, 3))
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def test_preview_refuses_italy(db, organization, paused):
    emp = _italian(db, organization)
    with pytest.raises(BadRequestException, match="Italy is paused"):
        service.preview_payroll_run(db, organization.id, [emp.id], "IT", *PERIOD, pay_date=PERIOD[1])


def test_the_run_gate_refuses_italy_whatever_the_billing_mode(db, organization, paused):
    gate = ent.payroll_run_country_gate(db, organization.id)
    assert gate is not None
    assert gate("IT") == italy_dormancy.PAUSED_MESSAGE
    assert gate("FR") is None


def test_the_run_gate_is_unchanged_when_resumed(db, organization, resumed, monkeypatch):
    monkeypatch.setattr(ent, "_enforcement_mode", lambda: "off")
    assert ent.payroll_run_country_gate(db, organization.id) is None


def test_the_italy_write_endpoints_refuse(paused):
    with pytest.raises(ForbiddenException, match="Italy is paused"):
        italy_dormancy.assert_open()


def test_every_italy_write_route_is_guarded():
    """Each POST / PUT under /italy/ calls the pause guard first (GETs stay open: existing data stays readable)."""
    import inspect

    from app.modules.payroll import router as payroll_router_module

    writes = [r for r in payroll_router_module.payroll_router.routes
              if "/italy/" in getattr(r, "path", "") and set(getattr(r, "methods", ())) & {"POST", "PUT", "PATCH", "DELETE"}]
    assert len(writes) >= 9
    for route in writes:
        assert "_italy_open()" in inspect.getsource(route.endpoint), route.path
