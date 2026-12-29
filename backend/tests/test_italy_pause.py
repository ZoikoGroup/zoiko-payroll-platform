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


# ── The Super Admin pause switch (owner decision 2026-12-29: 22 live, 11 paused) ──────────────────────────────────
# Germany stands in for any country paused on the Jurisdiction status page; Italy / Mexico / Brazil keep their
# settings above. tests/conftest.py clears the switch's cache before every test.

from datetime import timedelta  # noqa: E402

from app.modules.billing import bwm  # noqa: E402
from app.modules.billing.models import BillingCommercialAuditEvent, OrganizationJurisdiction  # noqa: E402
from app.modules.payroll import jurisdiction_pause as jp  # noqa: E402
from app.modules.payroll.employee_validation import get_employee_validation_strategy  # noqa: E402

REASON = "Quality first: German 2027 pack not ready"


def _german(db, org):
    db.add(OrganizationJurisdiction(organization_id=org.id, country_code="DE", is_primary=False, status="ACTIVE"))
    emp = PayrollEmployee(organization_id=org.id, employee_code="DE-1", name="Emp DE-1", country_code="DE",
                          ctc=D("60000"), date_of_joining=date(2025, 1, 6), date_of_birth=date(1990, 3, 3))
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def test_switch_pause_refuses_germany_at_every_gate(db, organization, resumed):
    emp = _german(db, organization)
    assert jp.refusal("Germany") is None
    jp.schedule_pause(db, "DE", REASON)

    message = jp.paused_message("DE")
    assert jp.refusal("DE") == message and jp.refusal("Germany") == message
    assert jp.refusal("FR") is None and jp.refusal("UK") is None
    # sign-up list, organisation country change, employees, readiness, preview, the run gate, Add country
    from app.modules.auth.router import paused_registration_countries

    assert "Germany" in paused_registration_countries()["countries"]
    assert get_jurisdiction_change_block_reason(db, "France", "Germany") == message
    with pytest.raises(BadRequestException, match="Germany is paused"):
        get_employee_validation_strategy("DE")
    with pytest.raises(BadRequestException, match="Germany is paused"):
        service.preview_payroll_run(db, organization.id, [emp.id], "DE", *PERIOD, pay_date=PERIOD[1])
    gate = ent.payroll_run_country_gate(db, organization.id)
    assert gate("DE") == message and gate("FR") is None
    assert all(c["code"] != "DE" for c in ent._country_catalog(db, organization.id, set()))
    # the country list shows it PAUSED, and it does not use a plan country slot (D5)
    summary = ent.entitlement_summary(db, organization.id)
    assert next(c for c in summary["countries"] if c["code"] == "DE")["status"] == "PAUSED"
    assert any(n["code"] == "DE" and n["status"] == "PAUSED" for n in summary["pauseNotices"])
    assert not ent._counts_toward_limit(OrganizationJurisdiction(country_code="DE", status="ACTIVE"))
    assert ent._counts_toward_limit(OrganizationJurisdiction(country_code="FR", status="ACTIVE"))
    # audited
    assert db.query(BillingCommercialAuditEvent).filter_by(event_type="JURISDICTION_PAUSED").count() == 1


def test_switch_pause_registration_refuses_germany(db, resumed):
    jp.schedule_pause(db, "DE", REASON)
    data = RegisterRequest(organization="DE Co", name="Ada Admin", email="de-admin@example.com",
                           password="a-strong-password-1", country="Germany", terms_accepted=True)
    with pytest.raises(BadRequestException, match="Germany is paused"):
        register_enterprise(db, data)


def test_paused_employees_are_not_billable_workers(db, organization, resumed):
    _german(db, organization)
    assert bwm.count_billable_workers(db, organization.id) == 1
    jp.schedule_pause(db, "DE", REASON)
    assert bwm.count_billable_workers(db, organization.id) == 0


def test_reopen_restores_everything(db, organization, resumed):
    _german(db, organization)
    jp.schedule_pause(db, "DE", REASON)
    jp.reopen(db, "DE", "German 2027 pack activated and certified")
    assert jp.refusal("DE") is None
    get_employee_validation_strategy("DE")
    assert db.query(BillingCommercialAuditEvent).filter_by(event_type="JURISDICTION_REOPENED").count() == 1
    assert bwm.count_billable_workers(db, organization.id) == 1


def test_a_scheduled_pause_takes_effect_on_its_date(db, organization):
    _german(db, organization)
    start = date.today() + timedelta(days=jp.NOTICE_DAYS)
    jp.schedule_pause(db, "DE", REASON, effective_from=start)
    assert jp.refusal("DE") is None                                   # notice period: still live
    assert [n["code"] for n in jp.scheduled_notices()] == ["DE"]
    assert jp.org_notices(["DE", "FR"])[0]["status"] == "SCHEDULED"
    assert jp.settle_scheduled(db, today=start) == ["DE"]
    assert jp.refusal("DE") == jp.paused_message("DE")


@pytest.mark.parametrize("country", ["BE", "UK", "US", "IN", "CA", "AU", "ZA", "JM"])
def test_the_fixed_live_countries_can_never_be_paused(db, country):
    with pytest.raises(BadRequestException, match="always stays live"):
        jp.schedule_pause(db, country, REASON)


def test_pause_needs_a_reason_and_a_date_not_in_the_past(db):
    with pytest.raises(BadRequestException, match="reason"):
        jp.schedule_pause(db, "DE", "short")
    with pytest.raises(BadRequestException, match="past"):
        jp.schedule_pause(db, "DE", REASON, effective_from=date.today() - timedelta(days=1))
    with pytest.raises(BadRequestException, match="server setting"):
        jp.schedule_pause(db, "IT", REASON)


def test_year_end_forms_stay_available_until_the_grace_date(db):
    jp.schedule_pause(db, "DE", REASON)
    assert jp.report_refusal("DE", 2026, today=date(2027, 3, 31)) is None     # 2026 year-end forms (D4)
    assert "can't be generated" in jp.report_refusal("DE", 2026, today=date(2027, 4, 1))
    assert "can't be generated" in jp.report_refusal("DE", 2027, today=date(2027, 1, 15))
    assert jp.report_refusal("FR", 2027, today=date(2027, 4, 1)) is None


def test_a_new_report_row_for_a_paused_country_is_refused_on_save(db, organization):
    from app.modules.payroll.models import GeneratedReport

    jp.schedule_pause(db, "DE", REASON)
    db.add(GeneratedReport(organization_id=organization.id, report_template_id=1, template_version="1.0",
                           report_type="LSTB", jurisdiction_country="DE", reporting_year="2027", rendered_data={}))
    with pytest.raises(BadRequestException, match="can't be generated"):
        db.flush()
    db.rollback()


def test_country_write_screens_refuse_after_the_grace_date(db):
    jp.schedule_pause(db, "DE", REASON)
    after, before = jp.YEAR_END_GRACE_UNTIL + timedelta(days=1), jp.YEAR_END_GRACE_UNTIL
    assert jp.write_refusal("POST", "/api/payroll/germany/elster-transmissions", today=after) == jp.paused_message("DE")
    assert jp.write_refusal("POST", "/api/payroll/germany/elster-transmissions", today=before) is None
    assert jp.write_refusal("GET", "/api/payroll/germany/elster-transmissions", today=after) is None
    assert jp.write_refusal("POST", "/api/payroll/france/dsn-submissions", today=after) is None


def test_status_overview_lists_who_a_pause_affects(db, organization, resumed):
    _german(db, organization)
    jp.schedule_pause(db, "DE", REASON)
    overview = jp.status_overview(db)
    de = next(c for c in overview["countries"] if c["code"] == "DE")
    assert de["status"] == "PAUSED" and de["canReopen"] and not de["canPause"]
    assert de["summary"]["organizations"] == 1 and de["summary"]["employees"] == 1
    assert [o["name"] for o in de["organizations"]] == ["Test Org"]
    assert {c["key"] for c in de["reopenChecks"]} == {"pack", "reports", "certification", "golden", "pilot"}
    it = next(c for c in overview["countries"] if c["code"] == "IT")
    assert it["source"] == "setting" and not it["canPause"]
    be = next(c for c in overview["countries"] if c["code"] == "BE")
    assert be["protected"] and not be["canPause"]
