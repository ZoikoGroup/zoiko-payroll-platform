"""tests/test_preview_blocked_rows_and_de_registration.py
----------------------------------------------------------
2026-12-03 production fixes.

1. One blocked employee no longer empties the whole run. Every country's
   "calculation blocked" error (Malaysia, Japan, New Zealand, Poland, …) used
   to abort the preview and the real run for EVERY employee — a Malaysian run
   with one employee missing a statutory profile showed 0 employees and RM 0.
   The preview now shows that employee blocked with the reason; the real run
   records a FAILED payslip with the reason and generates the rest. Mexico
   keeps its own coded refusal.
2. German sign-up requires the Steuernummer (the ID German payroll files
   wage tax under) instead of marking the USt-IdNr. (a VAT ID) as required.

Imports are lazy — see conftest.
"""
from datetime import date
from decimal import Decimal

import pytest

PERIOD = (date(2026, 3, 1), date(2026, 3, 31))


def _employee(db, org, code, country):
    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code=country,
                          ctc=Decimal("600000"), compliance_fields={})
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _tag_contexts(monkeypatch):
    """PayrollContext carries no generic employee id: tag each one so the fake
    calculation below can tell employees apart."""
    from app.modules.payroll.engine import resolver

    real_build = resolver.build_context_from_employee

    def _build(employee, *args, **kwargs):
        ctx = real_build(employee, *args, **kwargs)
        ctx._test_employee_id = employee.id
        return ctx

    monkeypatch.setattr(resolver, "build_context_from_employee", _build)


def _fake_calculation(monkeypatch, errors):
    """calculate_payroll returns a small result, except for the employees in
    `errors` ({employee_id: exception factory}) whose calculation raises —
    standing in for a country engine's own block."""
    from app.modules.payroll.engine import resolver
    from app.modules.payroll.engine.base import PayrollResult

    _tag_contexts(monkeypatch)

    def _calc(ctx, mode=None, *args, **kwargs):
        factory = errors.get(getattr(ctx, "_test_employee_id", None))
        if factory is not None:
            raise factory()
        return PayrollResult(gross=Decimal("1000"), net_pay=Decimal("900"))

    monkeypatch.setattr(resolver, "calculate_payroll", _calc)


def _preview(db, org, employees, country):
    from app.modules.payroll.service import preview_payroll_run

    return preview_payroll_run(db, org.id, [e.id for e in employees], country, *PERIOD, pay_date=PERIOD[1])


@pytest.mark.parametrize("country, error_path, error_name", [
    ("MY", "app.modules.payroll.engine.jurisdictions.malaysia.errors", "MYCalculationBlockedError"),
    ("JP", "app.modules.payroll.engine.jurisdictions.japan.errors", "JapanCalculationBlockedError"),
    ("NZ", "app.modules.payroll.engine.jurisdictions.new_zealand.errors", "NZCalculationBlockedError"),
    ("PL", "app.modules.payroll.engine.jurisdictions.poland.errors", "PLCalculationBlockedError"),
])
def test_one_blocked_employee_does_not_empty_the_preview(db, organization, monkeypatch, country, error_path, error_name):
    import importlib

    from app.modules.payroll import jurisdiction_hooks

    error_cls = getattr(importlib.import_module(error_path), error_name)
    ok, blocked = _employee(db, organization, "OK1", "IN"), _employee(db, organization, "BL1", "IN")

    def _blocked_error():
        try:
            return error_cls(f"{country}_PROFILE_MISSING", "no statutory profile in force on the pay date", organization.id)
        except TypeError:
            return error_cls(f"{country}_PROFILE_MISSING", country, organization.id)

    _fake_calculation(monkeypatch, {blocked.id: _blocked_error})
    monkeypatch.setattr(jurisdiction_hooks, "call", lambda *a, **k: {})
    out = _preview(db, organization, [ok, blocked], "IN")

    rows = {r["employeeId"]: r for r in out["employees"]}
    assert not rows[ok.id].get("blocked")
    assert rows[blocked.id]["blocked"] is True
    assert rows[blocked.id]["blockedReasonCode"].startswith(f"{country}_PROFILE_MISSING")
    assert rows[blocked.id]["blockedReasonMessage"]
    assert out["totals"]["count"] == 1                     # the blocked row is not in the totals


def test_malaysian_employee_without_profile_is_one_blocked_row(db, organization, monkeypatch):
    """The production case: Malaysia's own input resolution refuses an
    employee with no statutory profile — shown on that row only."""
    ok, my_emp = _employee(db, organization, "OK1", "IN"), _employee(db, organization, "MY1", "MY")
    _fake_calculation(monkeypatch, {})
    out = _preview(db, organization, [ok, my_emp], "IN")

    rows = {r["employeeId"]: r for r in out["employees"]}
    assert not rows[ok.id].get("blocked")
    assert rows[my_emp.id]["blocked"] is True
    assert rows[my_emp.id]["blockedReasonCode"].startswith("MY")


def test_ireland_block_and_unexpected_errors_become_blocked_rows(db, organization, monkeypatch):
    from app.modules.payroll.engine.countries.ireland import IrelandCalculationBlockedError

    ok = _employee(db, organization, "OK1", "IN")
    ie_block, broken = _employee(db, organization, "IE1", "IN"), _employee(db, organization, "BR1", "IN")
    _fake_calculation(monkeypatch, {
        ie_block.id: lambda: IrelandCalculationBlockedError("IE_RPN_MISSING", "no Revenue Payroll Notification"),
        broken.id: lambda: RuntimeError("boom"),
    })
    out = _preview(db, organization, [ok, ie_block, broken], "IN")

    rows = {r["employeeId"]: r for r in out["employees"]}
    assert rows[ie_block.id]["blockedReasonCode"] == "IE_RPN_MISSING"
    assert rows[broken.id]["blockedReasonCode"] == "UNEXPECTED_ERROR"
    assert "boom" not in rows[broken.id]["blockedReasonMessage"]          # internals stay in the log
    assert out["totals"]["count"] == 1


def test_whole_preview_refusals_still_refuse(db, organization, monkeypatch):
    """HTTP / Zoiko errors (e.g. an unsupported pay schedule) still refuse
    the whole preview rather than becoming a blocked row."""
    from app.core.exceptions import BadRequestException

    emp = _employee(db, organization, "OK1", "IN")
    _fake_calculation(monkeypatch, {emp.id: lambda: BadRequestException("refused as a whole")})
    with pytest.raises(BadRequestException, match="refused as a whole"):
        _preview(db, organization, [emp], "IN")


def test_real_run_records_failed_payslip_and_generates_the_rest(db, organization, monkeypatch):
    import app.core.code_generation as code_generation
    from app.modules.payroll import service

    # Payslip / run codes take a Postgres advisory lock SQLite lacks.
    monkeypatch.setattr(code_generation, "generate_business_code",
                        lambda db_, org_id, prefix, *a, **k: f"TEST{prefix}00001")
    from app.modules.payroll.engine.jurisdictions.malaysia.errors import MYCalculationBlockedError
    from app.modules.payroll.models import PayrollRun, PayslipItem, PayslipStatus

    ok, blocked = _employee(db, organization, "OK1", "IN"), _employee(db, organization, "BL1", "MY")
    run = PayrollRun(organization_id=organization.id, period_label="Mar 2026", period_start=PERIOD[0],
                     period_end=PERIOD[1], pay_date=PERIOD[1])
    db.add(run)
    db.commit()

    real_single = service._generate_single_payslip

    def _single(db_, run_, emp, **kwargs):
        if emp.id == blocked.id:
            raise MYCalculationBlockedError("MY_PROFILE_MISSING", "no statutory profile in force", organization.id)
        item = PayslipItem(payroll_run_id=run_.id, employee_id=emp.id, organization_id=run_.organization_id,
                           employee_name=emp.name, country_code="IN", status=PayslipStatus.PENDING)
        db_.add(item)
        db_.flush()
        return item

    monkeypatch.setattr(service, "_generate_single_payslip", _single)
    monkeypatch.setattr(service, "_resolve_payslip_generation_inputs",
                        lambda db_, run_, emp, org_id, **kw: {"employee": emp, "country": emp.country_code})
    assert real_single is not None
    service.generate_payslips_for_run(db, run, organization.id, employee_ids=[ok.id, blocked.id])

    items = {i.employee_id: i for i in db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id)}
    assert items[ok.id].status != PayslipStatus.FAILED
    assert items[blocked.id].status == PayslipStatus.FAILED
    assert items[blocked.id].notes.startswith("[MY_PROFILE_MISSING]")


# ── German registration ──────────────────────────────────────────────────

STATE_STEUERNUMMERN = [
    "93815/08152",      # Baden-Württemberg
    "181/815/08155",    # Bayern
    "21/815/08150",     # Berlin
    "048/815/08155",    # Brandenburg
    "75 815 08152",     # Bremen
    "02/815/08156",     # Hamburg
    "013 815 08153",    # Hessen
    "079/815/08151",    # Mecklenburg-Vorpommern
    "24/815/08151",     # Niedersachsen
    "133/8150/8159",    # Nordrhein-Westfalen
    "22/815/0815/4",    # Rheinland-Pfalz
    "010/815/08182",    # Saarland
    "201/123/12340",    # Sachsen
    "101/815/08154",    # Sachsen-Anhalt
    "29/815/08158",     # Schleswig-Holstein
    "151/815/08156",    # Thüringen
    "2893081508152",    # 13-digit ELSTER form
]


def test_german_schema_requires_the_steuernummer_only():
    from app.core.jurisdiction import JURISDICTION_TAX_SCHEMAS, primary_tax_value

    fields = {f["key"]: f for f in JURISDICTION_TAX_SCHEMAS["DE"]["fields"]}
    assert fields["steuernummer"].get("required") and fields["steuernummer"].get("primary")
    assert not fields["ust_idnr"].get("required") and not fields["ust_idnr"].get("primary")
    assert not fields["hrb"].get("required")
    assert primary_tax_value("DE", {"steuernummer": "143/123/45678", "ust_idnr": "DE312345678"}) == "143/123/45678"


@pytest.mark.parametrize("value", STATE_STEUERNUMMERN)
def test_every_state_steuernummer_format_is_accepted(value):
    from app.core.jurisdiction import validate_tax_identifiers

    normalized, errors = validate_tax_identifiers("DE", {"steuernummer": value})
    assert errors == [] and normalized["steuernummer"] == value


@pytest.mark.parametrize("value", ["123/45", "DE312345678", "12345678901234", "143//123/45678", "abc/123/45678"])
def test_wrong_steuernummer_is_refused(value):
    from app.core.jurisdiction import validate_tax_identifiers

    _, errors = validate_tax_identifiers("DE", {"steuernummer": value})
    assert errors


def test_registration_requires_steuernummer_but_compliance_save_does_not():
    from app.core.exceptions import BadRequestException
    from app.core.jurisdiction import require_registration_tax_identifiers, validate_tax_identifiers_or_raise

    with pytest.raises(BadRequestException, match="Steuernummer is required"):
        require_registration_tax_identifiers("Germany", {"ust_idnr": "DE312345678"})
    with pytest.raises(BadRequestException, match="Steuernummer is required"):
        require_registration_tax_identifiers("DE", None)
    require_registration_tax_identifiers("Germany", {"steuernummer": "143/123/45678"})
    # Other countries have no required ID (unchanged).
    require_registration_tax_identifiers("India", {})
    # The Company Compliance save path only checks formats — an existing German
    # organisation without a Steuernummer can still save its details.
    assert validate_tax_identifiers_or_raise("Germany", {"ust_idnr": "DE312345678"}) == {"ust_idnr": "DE312345678"}
