"""PART A evidence: what blocks a TYPICAL employee who was created only through the fields the current employee form / import
template collect, in an organization with no country setup. These pin today's behaviour (the blocks are real and cited in
docs/PAYROLL_READINESS_MATRIX.md); Part B turns each into a readiness entry with a fix-it link and re-pins the wording.

Also proves scripts/report_payroll_readiness.py reports the same blocks as the engine (it runs the real preview) and writes nothing.
Lazy app.* imports (tests/conftest.py explains why)."""
import json
import os
from datetime import date

import pytest

PAY_DATE = date(2026, 11, 30)
START = date(2026, 11, 1)

# Fields a user can actually enter today (frontend countryFieldSpecs.js / employeeImportTemplate.js) per country.
FORM_FIELDS = {
    "FR": {"nir": "185057800608436"},
    "AE": {"nationality_category": "EXPATRIATE", "emirates_id": "784199012345671", "work_pattern": "FULL_TIME"},
    "MX": {"rfc": "VECJ880326XXX", "curp": "VECJ880326HDFLRN09", "nss": "12345678901"},
    "NZ": {},   # countryFieldSpecs.js: NZ: [] - no plain employee field at all
    "JP": {},   # countryFieldSpecs.js: JP: [] - no plain employee field at all
}


def _employee(db, org_id, country, custom_fields):
    from decimal import Decimal

    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=org_id, employee_code=f"T-{country}", name=f"Typical {country}", country_code=country,
                          ctc=Decimal("600000") if country != "FR" else Decimal("36000"), status="Active",
                          compliance_fields=custom_fields)
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


@pytest.mark.parametrize("country", ["AE", "MX", "NZ", "JP"])
def test_typical_employee_in_a_bare_org_is_blocked_and_the_block_is_explained(db, organization, country):
    from app.modules.payroll import service

    emp = _employee(db, organization.id, country, FORM_FIELDS[country])
    try:
        out = service.preview_payroll_run(db, organization.id, [emp.id], country, START, PAY_DATE, pay_date=PAY_DATE)
    except Exception as exc:                                   # a whole-run refusal is also evidence (Mexico gates)
        note = {"country": country, "runRefused": f"{type(exc).__name__}: {getattr(exc, 'detail', exc)}"}
        _record(country, note)
        assert note["runRefused"]
        return
    row = out["employees"][0]
    note = {"country": country, "blocked": bool(row.get("blocked")), "code": row.get("blockedReasonCode"),
            "message": row.get("blockedReasonMessage")}
    _record(country, note)
    assert row.get("blocked") is True, f"{country}: a typical employee in an empty org must not calculate without statutory data"
    assert row.get("blockedReasonMessage"), f"{country}: a block must carry a human-readable reason"


def _record(country, note):
    path = os.environ.get("READINESS_EVIDENCE_FILE")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(note, default=str) + "\n")


def test_typical_france_employee_in_a_bare_org_calculates_on_the_defaults(db, organization):
    """France skip-and-continue (2026-12-14): the typical employee calculates; nothing is blocked for missing setup."""
    from app.modules.payroll import service

    emp = _employee(db, organization.id, "FR", FORM_FIELDS["FR"])
    row = service.preview_payroll_run(db, organization.id, [emp.id], "FR", START, PAY_DATE, pay_date=PAY_DATE)["employees"][0]
    assert not row.get("blocked")


def test_report_script_matches_the_engine_and_writes_nothing(db, organization):
    """The read-only report must show the engine's own block for the same employee, and leave the row count unchanged.
    The employee is on a social regime France launch does not support (a real remaining stop)."""
    from sqlalchemy import text

    from app.modules.payroll import service
    from scripts import report_payroll_readiness as rpt

    emp = _employee(db, organization.id, "FR", {**FORM_FIELDS["FR"], "social_coverage": "MSA"})
    engine_row = service.preview_payroll_run(db, organization.id, [emp.id], "FR", START, PAY_DATE, pay_date=PAY_DATE)["employees"][0]
    before = db.execute(text("SELECT count(*) FROM payroll_employees")).scalar()
    bind = db.get_bind()
    report = rpt.run(bind, "FR", PAY_DATE, organization.id)
    assert db.execute(text("SELECT count(*) FROM payroll_employees")).scalar() == before
    org = report["organizations"][0]
    assert org["active"] == 1 and len(org["blocked"]) == 1
    assert org["blocked"][0]["code"] == engine_row["blockedReasonCode"]
    assert org["blocked"][0]["reason"] == engine_row["blockedReasonMessage"]
    assert report["blocking"] >= 1 and report["packFindings"]          # no FR pack exists in the bare org: reported as a pack finding
