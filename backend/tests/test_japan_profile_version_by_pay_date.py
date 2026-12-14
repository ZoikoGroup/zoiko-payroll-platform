"""Japan worker tax profile: the version whose effective range contains the pay date governs it, even after a later version has
superseded it going forward; a DRAFT is never used; no version covering the date stays a genuine block; a second capture at an
existing effective date is refused instead of creating an unapprovable duplicate. Lazy app.* imports (tests/conftest.py)."""
from datetime import date

import pytest

ME = 7


@pytest.fixture()
def emp(db, organization):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=organization.id, employee_code="EMP001", name="Alex Morgan", country_code="JP")
    db.add(e)
    db.commit()
    return e


def _version(db, org, emp, start, approve=True):
    from app.modules.payroll import japan_service as jp

    row = jp.record_worker_tax_profile(db, org.id, emp.id, {"effective_from": start, "residency_status": "RESIDENT",
                                                            "declaration_class": "PRIMARY", "dependants_count": 0}, ME)
    if approve:
        jp.approve_worker_tax_profile(db, org.id, row.id, ME, actor_role="org_admin", confirmed=True)
    db.commit()
    return row


def _alex(db, org, emp):
    """2022-01-01 -> 2026-09-08 SUPERSEDED, 2026-09-09 -> 2026-12-09 SUPERSEDED, 2026-12-10 -> open ACTIVE."""
    a = _version(db, org, emp, date(2022, 1, 1))
    b = _version(db, org, emp, date(2026, 9, 9))
    c = _version(db, org, emp, date(2026, 12, 10))
    for r in (a, b, c):
        db.refresh(r)
    return a, b, c


def _resolved(db, org, emp, on):
    from app.modules.payroll import japan_service as jp

    return jp._jp_one_active(db, jp._jp_models().PayrollJpWorkerTaxProfile, org.id, emp.id, on, "worker tax profile")


def test_the_history_has_the_shape_in_the_report(db, organization, emp):
    a, b, c = _alex(db, organization, emp)
    assert (a.status, a.effective_to) == ("SUPERSEDED", date(2026, 9, 8))
    assert (b.status, b.effective_to) == ("SUPERSEDED", date(2026, 12, 9))
    assert (c.status, c.effective_to) == ("ACTIVE", None)


def test_a_pay_date_inside_a_superseded_range_uses_that_version(db, organization, emp):
    a, b, c = _alex(db, organization, emp)
    assert _resolved(db, organization, emp, date(2026, 12, 1)).id == b.id      # the reported pay date
    assert _resolved(db, organization, emp, date(2026, 3, 1)).id == a.id
    assert _resolved(db, organization, emp, date(2026, 12, 10)).id == c.id     # the newer version takes over on its own date
    assert _resolved(db, organization, emp, date(2027, 6, 1)).id == c.id


def test_nothing_covering_the_pay_date_is_still_a_block_not_a_fallback(db, organization, emp):
    _alex(db, organization, emp)
    assert _resolved(db, organization, emp, date(2021, 12, 31)) is None


def test_a_draft_is_never_used(db, organization, emp):
    _version(db, organization, emp, date(2026, 1, 1), approve=False)
    assert _resolved(db, organization, emp, date(2026, 6, 1)) is None


def test_readiness_agrees_with_the_engine(db, organization, emp):
    from app.modules.payroll import readiness

    _alex(db, organization, emp)
    ctx = readiness.Ctx(db=db, org_id=organization.id, country="JP", period_start=date(2026, 12, 1), period_end=date(2026, 12, 31),
                        pay_date=date(2026, 12, 1), emp=emp)
    assert readiness._jp_profile(ctx) is None


def test_a_second_capture_at_an_approved_date_is_refused_not_stored(db, organization, emp):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_service as jp
    from app.modules.payroll.models import PayrollJpWorkerTaxProfile as P

    _alex(db, organization, emp)
    before = db.query(P).filter(P.employee_id == emp.id).count()
    with pytest.raises(BadRequestException) as exc:
        jp.record_worker_tax_profile(db, organization.id, emp.id, {"effective_from": date(2026, 12, 10), "residency_status": "RESIDENT",
                                                                   "declaration_class": "PRIMARY", "dependants_count": 0}, ME)
    assert "already exists" in str(exc.value)
    assert db.query(P).filter(P.employee_id == emp.id).count() == before


def test_a_second_draft_at_the_same_date_is_refused(db, organization, emp):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_service as jp

    _version(db, organization, emp, date(2026, 5, 1), approve=False)
    with pytest.raises(BadRequestException) as exc:
        jp.record_worker_tax_profile(db, organization.id, emp.id, {"effective_from": date(2026, 5, 1), "residency_status": "RESIDENT",
                                                                   "declaration_class": "PRIMARY", "dependants_count": 0}, ME)
    assert "waits for approval" in str(exc.value)


def test_diagnosis_sorts_employees_into_the_reason_their_profile_does_or_does_not_resolve(db, organization, emp):
    from app.modules.payroll.models import PayrollEmployee, PayrollJpWorkerTaxProfile as P
    from scripts.jp_profile_diagnosis import classify

    _alex(db, organization, emp)                                   # covered by the superseded 2026-09-09 -> 2026-12-09 version
    later = PayrollEmployee(organization_id=organization.id, employee_code="LATE", name="L", country_code="JP", status="Active")
    draft = PayrollEmployee(organization_id=organization.id, employee_code="DRAFT", name="D", country_code="JP", status="Active")
    none = PayrollEmployee(organization_id=organization.id, employee_code="NONE", name="N", country_code="JP", status="Active")
    db.add_all([later, draft, none])
    db.commit()
    _version(db, organization, later, date(2027, 1, 1))
    _version(db, organization, draft, date(2026, 6, 1), approve=False)
    got = {r["code"]: r["state"] for r in classify(db, organization.id, date(2026, 12, 1))}
    assert got == {"EMP001": "COVERED", "LATE": "STARTS_AFTER_PAY_DATE", "DRAFT": "DRAFT_ONLY", "NONE": "NO_PROFILE"}
    # a pre-existing duplicate (as in the report) is flagged, not hidden
    db.add(P(organization_id=organization.id, employee_id=emp.id, status="DRAFT", effective_from=date(2026, 12, 10), residency_status="RESIDENT",
             declaration_class="PRIMARY", dependants_count=0, created_by_id=ME))
    db.commit()
    (row,) = [r for r in classify(db, organization.id, date(2026, 12, 1)) if r["code"] == "EMP001"]
    assert row["duplicate_same_date"] == ["2026-12-10"] and row["state"] == "COVERED"


class _User:
    def __init__(self, org_id):
        self.organization_id, self.id = org_id, ME


def test_a_draft_can_be_discarded_and_nothing_else_is(db, organization, emp):
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.payroll import japan_org_router as r
    from app.modules.payroll.models import PayrollJpWorkerTaxProfile as P, TaxConfigurationAudit as A

    a, b, c = _alex(db, organization, emp)
    draft = P(organization_id=organization.id, employee_id=emp.id, status="DRAFT", effective_from=date(2026, 12, 10),
              residency_status="RESIDENT", declaration_class="PRIMARY", dependants_count=0, created_by_id=ME)   # the orphan from the report
    db.add(draft)
    db.commit()
    did = draft.id
    user = _User(organization.id)
    for row in (a, b, c):                                           # approved history is never deleted
        with pytest.raises(BadRequestException, match="Only a DRAFT"):
            r.jp_discard_draft_version("worker-tax-profile", row.id, current_user=user, db=db)
    with pytest.raises(BadRequestException, match="kind must be"):
        r.jp_discard_draft_version("nonsense", did, current_user=user, db=db)
    assert r.jp_discard_draft_version("worker-tax-profile", did, current_user=user, db=db)["discarded"] is True
    assert db.query(P).filter(P.id == did).first() is None
    assert db.query(P).filter(P.employee_id == emp.id).count() == 3
    (entry,) = db.query(A).filter(A.entity_type == "jp_worker_tax_profile", A.entity_id == did, A.action == "discarded").all()
    assert entry.actor_id == ME and entry.old_value["status"] == "DRAFT"
    with pytest.raises(NotFoundException):
        r.jp_discard_draft_version("worker-tax-profile", did, current_user=user, db=db)
    assert _resolved(db, organization, emp, date(2026, 12, 1)).id == b.id     # calculation untouched
    assert r.jp_diagnose_worker_tax_profiles(date(2026, 12, 1), current_user=user, db=db)["counts"] == {"COVERED": 1}


def test_a_discard_cannot_reach_another_organisations_draft(db, organization, emp):
    from app.core.exceptions import NotFoundException
    from app.modules.payroll import japan_org_router as r

    draft = _version(db, organization, emp, date(2026, 5, 1), approve=False)
    with pytest.raises(NotFoundException):
        r.jp_discard_draft_version("worker-tax-profile", draft.id, current_user=_User(organization.id + 999), db=db)


class _Pack:
    def __init__(self):
        self.blocks = []
        self.notes = []

    def block(self, key, msg):
        self.blocks.append((key, msg))

    def note(self, code, detail):
        self.notes.append(code)


def _engine_check(status, start, end, pay):
    from types import SimpleNamespace
    from app.modules.payroll.engine.countries import japan

    pack = _Pack()
    japan._status_active(SimpleNamespace(status=status, effective_from=start, effective_to=end), "jp_worker_tax_profile", pack, pay)
    return pack.blocks, pack.notes


def test_the_engine_uses_a_version_outside_its_range_or_a_draft_and_records_it():
    # Skip-and-continue (owner decision 2026-12-13): nothing here blocks any more; anything unusual is recorded.
    assert _engine_check("SUPERSEDED", date(2026, 9, 9), date(2026, 12, 9), date(2026, 12, 1)) == ([], [])
    assert _engine_check("ACTIVE", date(2026, 12, 10), None, date(2026, 12, 11)) == ([], [])
    assert _engine_check("SUPERSEDED", date(2026, 9, 9), date(2026, 12, 9), date(2026, 12, 20)) == ([], ["JP_RECORD_DATES"])
    assert _engine_check("SUPERSEDED", date(2026, 9, 9), date(2026, 12, 9), date(2026, 9, 1)) == ([], ["JP_RECORD_DATES"])
    assert _engine_check("DRAFT", date(2026, 9, 9), None, date(2026, 12, 1)) == ([], ["JP_RECORD_NOT_APPROVED"])
    assert _engine_check("REJECTED", date(2026, 9, 9), None, date(2026, 12, 1))[0]                      # rejected: still refused


def test_readiness_flags_an_eligible_employee_with_no_smr_and_stays_quiet_once_it_is_recorded(db, organization, emp):
    from app.modules.payroll import japan_service as jp, readiness

    def ctx():
        return readiness.Ctx(db=db, org_id=organization.id, country="JP", period_start=date(2026, 12, 1), period_end=date(2026, 12, 31),
                             pay_date=date(2026, 12, 31), emp=emp)

    assert "no Japan social-insurance enrolment" in readiness._jp_social_insurance(ctx())
    row = jp.record_social_insurance_enrollment(db, organization.id, emp.id, {"effective_from": date(2026, 1, 1), "health_eligible": True,
                                                                              "pension_eligible": True}, ME)
    jp.approve_social_insurance_enrollment(db, organization.id, row.id, ME, actor_role="org_admin", confirmed=True)
    db.commit()
    assert "health and pension" in readiness._jp_social_insurance(ctx())
    row.smr_health_grade, row.smr_pension_grade = 20, 20
    db.commit()
    assert readiness._jp_social_insurance(ctx()) is None


def test_a_ctc_only_japan_employee_is_not_given_an_invented_basic_housing_split():
    from decimal import Decimal

    from app.modules.payroll import service

    for code in ("JP", "ZA"):                                           # ZA: the invented split made its engine block "OTHER_EARNINGS"
        row = {"country_code": code, "ctc": Decimal("9000000")}
        service._fill_missing_basic_hra(row)
        assert row.get("basic") is None and row.get("hra") is None      # whole salary stays in Basic on the payslip
    other = {"country_code": "IN", "ctc": Decimal("9000000")}
    service._fill_missing_basic_hra(other)
    assert other["basic"] is not None and other["hra"] is not None      # countries with a housing structure keep the default


def test_a_japan_payslip_lists_every_deduction_and_the_lines_add_up_to_the_total():
    """Found in the real-browser run: the PDF listed only Withholding Tax (25,000) against total deductions of 86,307."""
    from app.modules.payroll import service

    data = {"basicPay": 600000, "hra": 0, "specialAllowance": 0, "tds": 25000, "pf": 0, "esi": 0, "professionalTax": 0,
            "jpCalculationSnapshot": {"jp_health_employee": "20250", "jp_care_employee": "0", "jp_epi_employee": "37057",
                                      "jp_child_support_employee": "0", "jp_ei_employee": "3000", "jp_resident_tax": "1000"}}
    _earnings, deductions = service.payslip_line_items_coded(data, "JP")
    labels = {label: amount for _code, label, amount in deductions}
    assert labels["Health Insurance"] == 20250 and labels["Employees' Pension Insurance"] == 37057
    assert labels["Employment Insurance"] == 3000 and labels["Resident Tax (special collection)"] == 1000
    assert "Long-Term Care Insurance" not in labels                    # a zero line is omitted
    assert round(sum(amount for _c, _l, amount in deductions), 2) == 86307.00
    assert service.payslip_line_items_coded({**data, "jpCalculationSnapshot": None}, "JP")[1] != deductions    # without a snapshot, no invented lines
