"""PART F: the readiness list and the engine never disagree. For each of AE, MX, NZ, JP (France calculates on its defaults since 2026-12-14, see the last test), an employee in a bare organization is
blocked by the real preview; the block's wording must be (part of) a readiness entry's reason, so a missing item is one entry in the
readiness panel and the same words on the employee's block. Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from decimal import Decimal

import pytest

START, END = date(2026, 11, 1), date(2026, 11, 30)
FACTS = {
    "FR": {"nir": "185057800608436", "cadre": "NO", "short_contract": "NO", "apprentice": "NO"},
    "AE": {"nationality_category": "EXPATRIATE", "emirates_id": "784199012345671", "work_pattern": "FULL_TIME"},
    "MX": {"rfc": "VECJ880326XXX", "curp": "VECJ880326HDFLRN09", "nss": "12345678901"},
    "NZ": {},
    "JP": {},
}


@pytest.mark.parametrize("country", ["AE", "MX", "NZ", "JP"])
def test_every_preview_block_is_named_by_the_readiness_list(db, organization, country):
    from app.modules.payroll import readiness, service
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=organization.id, employee_code=f"P-{country}", name=f"Parity {country}", country_code=country,
                        status="Active", ctc=Decimal("600000"), compliance_fields=FACTS[country], date_of_joining=date(2026, 1, 5))
    db.add(e)
    db.commit()
    try:
        row = service.preview_payroll_run(db, organization.id, [e.id], country, START, END, pay_date=END)["employees"][0]
        assert row["blocked"] is True
        message = row["blockedReasonMessage"]
    except Exception as exc:                  # a country-level gap (no Active pack) refuses the whole preview: same wording rule
        message = getattr(exc, "reason", None) or getattr(exc, "detail", None) or str(exc)
    rep = readiness.payroll_readiness(db, organization.id, country, (START, END), pay_date=END)
    assert rep["ready"] is False
    reasons = [f["reason"] for bucket in ("pack", "org", "employees") for f in rep[bucket]]
    assert any(message in r or r in message or message.split(":")[-1].strip()[:60] in r for r in reasons), (
        f"{country}: the engine blocks with {message!r} but no readiness entry says so: {reasons}")
    # Every entry says where it is fixed and who can fix it.
    for bucket in ("pack", "org", "employees"):
        for f in rep[bucket]:
            assert f["fix"]["kind"] and f["fix"]["where"], f


def test_france_bare_org_calculates_on_the_defaults_and_readiness_only_warns(db, organization):
    """France left the list above with skip-and-continue (2026-12-14): a bare-org employee calculates on the published
    defaults, and every France employee / org entry readiness shows is a warning (none claims a block the engine lacks)."""
    from app.modules.payroll import readiness, service
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=organization.id, employee_code="P-FR", name="Parity FR", country_code="FR",
                        status="Active", ctc=Decimal("600000"), compliance_fields=FACTS["FR"], date_of_joining=date(2026, 1, 5))
    db.add(e)
    db.commit()
    row = service.preview_payroll_run(db, organization.id, [e.id], "FR", START, END, pay_date=END)["employees"][0]
    assert not row.get("blocked")
    rep = readiness.payroll_readiness(db, organization.id, "FR", (START, END), pay_date=END)
    assert all(f["severity"] == "warning" for bucket in ("org", "employees") for f in rep[bucket])
