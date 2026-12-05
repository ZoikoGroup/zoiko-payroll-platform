"""Part 2: bulk fix tools, backend side: the PAS import dry run (validate, store nothing), duplicate rows in one file, the SIRET Luhn check
on the establishment routes, and bulk update of employee facts through the existing partial bulk-update API. Lazy app.* imports."""
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

TODAY = date.today()


@pytest.fixture(autouse=True)
def _activity_log_goes_to_the_test_database(monkeypatch, db):
    """service.bulk_update_employees logs its activity entry through app.database.SessionLocal(), which is bound to whatever
    PAYROLL_DATABASE_URL says (backend/.env: the shared Postgres). A test must never reach that, so point it at this test's own database
    (otherwise the call also hangs for minutes where the shared database is unreachable)."""
    import app.database as database
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False))


def _emps(db, org_id, n=3):
    from app.modules.payroll.models import PayrollEmployee

    rows = [PayrollEmployee(organization_id=org_id, employee_code=f"B{i}", name=f"Bulk {i}", country_code="FR", status="Active",
                            ctc=Decimal("36000"), compliance_fields={"nir": "185057800608436"}) for i in range(n)]
    db.add_all(rows)
    db.commit()
    return rows


def _row(emp_id, **kw):
    from app.modules.payroll.schemas import FrancePASRateUpsert

    base = dict(employeeId=emp_id, rateType="PERSONALIZED", ratePct=Decimal("7.5"), dgfipRateId="DG-1", crmReference="CRM-1",
                receivedDate=TODAY - timedelta(days=5), effectiveFrom=TODAY - timedelta(days=2))
    base.update(kw)
    return FrancePASRateUpsert(**base)


def _import(db, org_id, rows, dry_run=False):
    from app.modules.payroll.tenant_statutory_router import import_france_pas_rates

    return import_france_pas_rates(rows=rows, dry_run=dry_run, organization_id=org_id, current_user=SimpleNamespace(id=1), db=db)


def test_dry_run_validates_every_row_and_stores_nothing(db, organization):
    from app.modules.payroll.models import FrancePASRate

    a, b, c = _emps(db, organization.id)
    out = _import(db, organization.id, [_row(a.id), _row(b.id, crmReference=None), _row(99999)], dry_run=True)
    assert out["dryRun"] is True and [x["row"] for x in out["accepted"]] == [1] and [x["row"] for x in out["refused"]] == [2, 3]
    assert "provenance" in out["refused"][0]["reason"]
    assert db.query(FrancePASRate).count() == 0


def test_a_clean_dry_run_then_a_real_import_stages_the_same_rows_awaiting_approval(db, organization):
    from app.modules.payroll.models import FrancePASRate

    a, b, _c = _emps(db, organization.id)
    rows = [_row(a.id), _row(b.id, ratePct=Decimal("0"), dgfipRateId="DG-2")]
    assert [x["row"] for x in _import(db, organization.id, rows, dry_run=True)["accepted"]] == [1, 2]
    real = _import(db, organization.id, rows)
    assert real["dryRun"] is False and len(real["accepted"]) == 2 and real["refused"] == []
    assert {r.status for r in db.query(FrancePASRate).all()} == {"AWAITING_APPROVAL"}


def test_the_same_employee_and_start_date_twice_in_one_file_is_refused_on_the_second_row(db, organization):
    a, _b, _c = _emps(db, organization.id)
    out = _import(db, organization.id, [_row(a.id), _row(a.id, dgfipRateId="DG-9")], dry_run=True)
    assert [x["row"] for x in out["accepted"]] == [1] and "appears twice" in out["refused"][0]["reason"]


def test_a_correction_target_is_checked_in_the_dry_run(db, organization):
    from app.core.exceptions import NotFoundException

    a, _b, _c = _emps(db, organization.id)
    out = _import(db, organization.id, [_row(a.id, correctionOfId=424242)], dry_run=True)
    assert out["accepted"] == [] and out["refused"][0]["row"] == 1


def test_validate_only_never_changes_a_rate_the_employee_already_has(db, organization):
    from app.modules.payroll import service

    a, _b, _c = _emps(db, organization.id)
    first = service.ingest_france_pas_rate(db, organization.id, _row(a.id), actor_id=1, require_approval=True)
    service.approve_france_pas_rate(db, organization.id, first.id, approver_id=2)
    _import(db, organization.id, [_row(a.id, effectiveFrom=TODAY, dgfipRateId="DG-5")], dry_run=True)
    db.refresh(first)
    assert first.status == "ACTIVE" and first.effective_to is None


def test_establishment_routes_refuse_a_siret_that_fails_the_luhn_check(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.schemas import FranceEstablishmentUpsert
    from app.modules.payroll.tenant_statutory_router import create_france_establishment

    user = SimpleNamespace(id=1)
    bad = FranceEstablishmentUpsert(siret="55210055400022", name="Bad")
    with pytest.raises(BadRequestException, match="Luhn"):
        create_france_establishment(payload=bad, organization_id=organization.id, current_user=user, db=db)
    with pytest.raises(BadRequestException, match="14 digits"):
        create_france_establishment(payload=FranceEstablishmentUpsert(siret="1234", name="Short"), organization_id=organization.id,
                                    current_user=user, db=db)


def test_a_valid_siret_is_accepted_by_the_route(db, organization):
    from app.modules.payroll.schemas import FranceEstablishmentUpsert
    from app.modules.payroll.tenant_statutory_router import create_france_establishment

    row = create_france_establishment(payload=FranceEstablishmentUpsert(siret="55210055400021", name="Siege"),
                                      organization_id=organization.id, current_user=SimpleNamespace(id=1), db=db)
    assert getattr(row, "siret", None) == "55210055400021"


def test_siret_rules_match_the_documented_exception_and_ignore_spaces():
    from app.modules.payroll.france_identifiers import siret_problem

    assert siret_problem("552 100 554 00021") is None
    assert siret_problem("35600000000015") is None and siret_problem("35600000000016") is not None     # La Poste
    assert siret_problem("5521005540002") is not None and siret_problem("552100554000211") is not None


def test_bulk_update_sets_the_missing_facts_per_employee_and_touches_nothing_else(db, organization):
    """What the bulk-edit dialog sends: partial rows by id with complianceFields; other facts and columns stay as they were."""
    from app.modules.payroll import service
    from app.modules.payroll.schemas import BulkEmployeeRequest

    a, b, c = _emps(db, organization.id)
    a.designation = "Keep me"
    db.commit()
    req = BulkEmployeeRequest.model_validate({"employees": [
        {"id": a.id, "name": a.name, "complianceFields": {"cadre": "NO", "short_contract": "NO", "apprentice": "NO"}},
        {"id": b.id, "name": b.name, "complianceFields": {"cadre": "YES", "short_contract": "NO", "apprentice": "NO", "working_hours": "100"}},
        {"id": 99999, "name": "Ghost", "complianceFields": {"cadre": "NO"}}]})
    out = service.bulk_update_employees(db, req, organization.id, actor_id=1)
    assert out["updated"] == 2 and len(out["failed"]) == 1
    db.expire_all()
    from app.modules.payroll.models import PayrollEmployee

    ra, rb, rc = (db.get(PayrollEmployee, x.id) for x in (a, b, c))
    assert ra.compliance_fields["cadre"] == "NO" and ra.compliance_fields["nir"] == "185057800608436" and ra.designation == "Keep me"
    assert rb.compliance_fields["cadre"] == "YES" and rb.compliance_fields["working_hours"] == "100"
    assert "cadre" not in (rc.compliance_fields or {})                                              # not selected: untouched


def test_bulk_update_refuses_an_invalid_fact_with_the_validators_words(db, organization):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import BulkEmployeeRequest

    a, _b, _c = _emps(db, organization.id)
    req = BulkEmployeeRequest.model_validate({"employees": [{"id": a.id, "name": a.name, "complianceFields": {"cadre": "MAYBE"}}]})
    out = service.bulk_update_employees(db, req, organization.id, actor_id=1)
    assert out["updated"] == 0 and "cadre" in out["failed"][0]["reason"].lower()


def test_after_the_bulk_fix_the_facts_card_disappears_from_readiness(db, organization):
    from app.modules.payroll import readiness, service
    from app.modules.payroll.schemas import BulkEmployeeRequest

    rows = _emps(db, organization.id, n=3)
    period = (date(2026, 12, 1), date(2026, 12, 31))
    before = readiness.payroll_readiness(db, organization.id, "FR", period, pay_date=period[1])
    assert any(t["key"] == "fr.employee.facts" and t["count"] == 3 for t in before["tasks"])
    req = BulkEmployeeRequest.model_validate({"employees": [
        {"id": r.id, "name": r.name, "complianceFields": {"cadre": "NO", "short_contract": "NO", "apprentice": "NO"}} for r in rows]})
    assert service.bulk_update_employees(db, req, organization.id, actor_id=1)["updated"] == 3
    after = readiness.payroll_readiness(db, organization.id, "FR", period, pay_date=period[1])
    assert not any(t["key"] == "fr.employee.facts" for t in after["tasks"])
