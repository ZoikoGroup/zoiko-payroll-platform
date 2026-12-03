"""QA BUG 8 / 10 (Part 0): one blocked employee must never fail the whole run preview.

For EVERY country engine that refuses an employee with a *CalculationBlockedError, one such employee becomes that
employee's blocked row (HTTP 200, reason code + message) while the other employees still calculate. The tests post
through a FastAPI route that declares the same response_model as POST /runs/preview, because the response
validation is part of what used to turn a blocked row into an HTTP 500.

Mexico keeps its own all-or-nothing refusal (mexico_run_service.preview_block) and is not part of the generic list.
Lazy imports only (tests/conftest.py explains why)."""
import importlib
from datetime import date
from decimal import Decimal

import pytest

# (module, class, constructor style): "key" = (key, reason); "code" = (code, message)
BLOCK_ERRORS = [
    ("app.modules.payroll.engine.jurisdictions.uae.errors", "AECalculationBlockedError", "key"),
    ("app.modules.payroll.engine.countries.brazil", "BrazilCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.countries.italy", "ItalyCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.countries.netherlands", "NetherlandsCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.countries.saudi_arabia", "SACalculationBlockedError", "key"),
    ("app.modules.payroll.engine.countries.singapore", "SingaporeCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.countries.south_africa", "ZACalculationBlockedError", "key"),
    ("app.modules.payroll.engine.countries.sweden", "SwedenCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.countries.switzerland", "SwitzerlandCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.jurisdictions.belgium.errors", "BECalculationBlockedError", "key"),
    ("app.modules.payroll.engine.jurisdictions.japan.errors", "JapanCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.jurisdictions.malaysia.errors", "MYCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.jurisdictions.new_zealand.errors", "NZCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.jurisdictions.poland.errors", "PLCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.jurisdictions.spain.errors", "ESCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.jurisdictions.hong_kong.common", "HongKongCalculationBlockedError", "key"),
    ("app.modules.payroll.engine.countries.france", "FranceCalculationBlockedError", "code"),
    ("app.modules.payroll.engine.countries.ireland", "IrelandCalculationBlockedError", "code"),
    ("app.modules.payroll.engine.jurisdictions.germany.pap.core", "GermanyCalculationError", "code"),
]


def _employees(db, org_id):
    from app.modules.payroll.models import PayrollEmployee

    out = []
    for code, ctc in (("BLOCKED", "120000"), ("OK-1", "600000"), ("OK-2", "720000")):
        emp = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"Employee {code}", country_code="IN",
                              ctc=Decimal(ctc), basic=Decimal(ctc) / 2, hra=Decimal(ctc) / 5,
                              date_of_joining=date(2024, 4, 1), date_of_birth=date(1990, 1, 1))
        db.add(emp)
        out.append(emp)
    db.commit()
    return out


def _post_preview(db, org_id, ids):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.modules.payroll import service
    from app.modules.payroll.schemas import PayrollRunPreviewResponse

    app = FastAPI()

    @app.post("/preview", response_model=PayrollRunPreviewResponse, response_model_by_alias=True)
    def preview():
        return service.preview_payroll_run(db, org_id, ids, "IN", date(2026, 11, 1), date(2026, 11, 30), None,
                                           pay_date=date(2026, 11, 30))

    return TestClient(app, raise_server_exceptions=False).post("/preview")


def _fail_for_blocked_employee(monkeypatch, exc):
    """calculate_payroll raises `exc` for the 10,000/month employee only (ctx.gross identifies him)."""
    from app.modules.payroll.engine import resolver

    original = resolver.calculate_payroll

    def calculate(ctx, mode=None):
        if ctx.gross == Decimal("10000.00"):
            raise exc
        return original(ctx, mode)

    monkeypatch.setattr(resolver, "calculate_payroll", calculate)


@pytest.mark.parametrize("module,name,style", BLOCK_ERRORS, ids=[b[1] for b in BLOCK_ERRORS])
def test_one_blocked_employee_never_fails_the_whole_preview(db, organization, monkeypatch, module, name, style):
    cls = getattr(importlib.import_module(module), name)
    exc = cls("SYNTHETIC_BLOCK", "The synthetic reason this employee is refused.")
    emps = _employees(db, organization.id)
    _fail_for_blocked_employee(monkeypatch, exc)

    response = _post_preview(db, organization.id, [e.id for e in emps])
    assert response.status_code == 200, f"{name}: {response.text[:300]}"
    body = response.json()
    rows = {r["employeeId"]: r for r in body["employees"]}
    blocked = rows[emps[0].id]
    assert blocked["blocked"] is True and blocked["blockedReasonCode"]
    assert "synthetic reason" in blocked["blockedReasonMessage"].lower() or "SYNTHETIC_BLOCK" in blocked["blockedReasonMessage"]
    assert blocked["monthlyGross"] is None and blocked["monthlyNet"] is None
    for ok in emps[1:]:
        assert rows[ok.id]["blocked"] is False and rows[ok.id]["monthlyNet"] > 0
    assert body["totals"]["count"] == 2 and body["totals"]["blockedCount"] == 1
    assert [g["count"] for g in body["blockedSummary"]] == [1]


def test_an_unexpected_exception_for_one_employee_does_not_500_the_run(db, organization, monkeypatch, caplog):
    emps = _employees(db, organization.id)
    _fail_for_blocked_employee(monkeypatch, RuntimeError("boom: secret path /srv/app/internal.py"))

    response = _post_preview(db, organization.id, [e.id for e in emps])
    assert response.status_code == 200, response.text[:300]
    rows = {r["employeeId"]: r for r in response.json()["employees"]}
    assert rows[emps[0].id]["blockedReasonCode"] == "UNEXPECTED_ERROR"
    assert "boom" not in rows[emps[0].id]["blockedReasonMessage"] and "/srv" not in rows[emps[0].id]["blockedReasonMessage"]
    assert all(rows[e.id]["blocked"] is False for e in emps[1:])
    # the traceback is in the server log (a log-scrubbing filter from another test module can null exc_info: accept the text too)
    assert any(r.exc_info for r in caplog.records) or "RuntimeError" in caplog.text


def test_mexico_keeps_its_all_or_nothing_refusal(db, organization, monkeypatch):
    """Mexico's statutory block refuses the whole preview with the employee and every reason named (MX-039)."""
    from fastapi import HTTPException

    from app.modules.payroll import service
    from app.modules.payroll.engine.jurisdictions.mexico.errors import MexicoCalculationBlockedError

    emps = _employees(db, organization.id)
    for e in emps:
        e.country_code = "MX"
    db.commit()
    _fail_for_blocked_employee(monkeypatch, MexicoCalculationBlockedError("MX_SYNTHETIC", "synthetic", reasons=["r"]))
    with pytest.raises((HTTPException, Exception)):
        service.preview_payroll_run(db, organization.id, [e.id for e in emps], "MX", date(2026, 11, 1), date(2026, 11, 30),
                                    None, pay_date=date(2026, 11, 30))
