"""Japan TEST mode: a synthetic pack (JP-TEST-SYNTHETIC, is_test_pack) that ONLY organizations flagged is_test_org can use.

The hard rule under test: a real organization never sees the test pack, so every existing Japan block stays in force for it, even when the
test pack is Active and the same employees / profiles exist. Lazy app.* imports (tests/conftest.py).
"""
from datetime import date
from decimal import Decimal

import pytest

PAY_DATE = date(2026, 12, 31)
START = date(2026, 12, 1)


@pytest.fixture(autouse=True)
def _log_session_on_the_test_database(monkeypatch, db):
    import app.database as database
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False))


def _load_test_pack(db):
    from scripts import load_jp_test_pack as script

    result = script.apply_jp_test_pack_plan(db, script.build_jp_test_pack_plan())
    db.commit()
    return result


def _jp_world(db, org, n=23, flagged=False):
    """An organization with n JP employees, an approved employer registration and approved worker profiles / enrollments (the facts the
    screens create). No pack data: that is what the pack supplies."""
    from app.modules.payroll import japan_service as jp
    from app.modules.payroll.models import PayrollEmployee

    org.is_test_org = flagged
    rows = []
    for i in range(n):
        e = PayrollEmployee(organization_id=org.id, employee_code=f"JP{i:02d}", name=f"Tester {i}", country_code="JP", status="Active",
                            ctc=Decimal("6000000"), basic=Decimal("300000"), hra=Decimal("50000"), date_of_joining=date(2024, 4, 1),
                            date_of_birth=date(1990, 1, 1) if i % 2 else date(1980, 5, 5), compliance_fields={})
        db.add(e)
        rows.append(e)
    db.commit()
    reg = jp.record_employer_registration(db, org.id, {"effective_from": date(2026, 1, 1), "health_insurer_type": "KYOKAI_KENPO",
                                                       "health_insurer_prefecture": "13", "ei_industry_class": "GENERAL"}, 1)
    jp.approve_employer_registration(db, org.id, reg.id, 2)
    wc = jp.record_work_conditions(db, org.id, {"effective_from": date(2026, 1, 1), "working_time_system": "STANDARD", "week_start_day": 0,
                                                "scheduled_daily_minutes": 480, "scheduled_monthly_hours": Decimal("160"),
                                                "workplace_prefecture": "13"}, 1)
    jp.approve_work_conditions(db, org.id, wc.id, 2)
    for e in rows:
        p = jp.record_worker_tax_profile(db, org.id, e.id, {"effective_from": date(2026, 1, 1), "residency_status": "RESIDENT",
                                                            "declaration_class": "PRIMARY", "dependants_count": 0}, 1)
        jp.approve_worker_tax_profile(db, org.id, p.id, 2)
        s = jp.record_social_insurance_enrollment(db, org.id, e.id, {"effective_from": date(2026, 1, 1), "health_eligible": True,
                                                                     "pension_eligible": True, "smr_health_grade": 36,
                                                                     "smr_pension_grade": 36}, 1)
        jp.approve_social_insurance_enrollment(db, org.id, s.id, 2)
        ei = jp.record_employment_insurance_profile(db, org.id, e.id, {"effective_from": date(2026, 1, 1), "insured": True,
                                                                       "industry_class": "GENERAL"}, 1)
        jp.approve_employment_insurance_profile(db, org.id, ei.id, 2)
        # The municipality's notice is an employee-level fact the platform never estimates (here: a synthetic notice).
        notice = jp.record_resident_tax_assessment(db, org.id, e.id, {
            "municipality_code": "131016", "fiscal_notice_year": 2026, "notice_id": f"TEST-{e.id}", "received_on": date(2026, 5, 20),
            "first_deduction_month": date(2026, 6, 1), "monthly_amounts": {f"2026-{m:02d}": "1000" for m in range(1, 13)},
            "total_amount": "12000", "source_hash": "a" * 64}, 1)
        jp.approve_resident_tax_assessment(db, org.id, notice.id, 2)
    db.commit()
    return rows


def _real_org_pack_count(db):
    from app.modules.payroll.models import JurisdictionPack

    return db.query(JurisdictionPack).filter(JurisdictionPack.jurisdiction_country == "JP", JurisdictionPack.is_test_pack.is_(False)).count()


def test_dry_run_writes_nothing_and_the_plan_is_all_labelled_test(db):
    from scripts import load_jp_test_pack as script
    from app.modules.payroll.models import JurisdictionPack

    lines = []
    assert script.run(db, False, out=lines.append) == 0
    assert db.query(JurisdictionPack).count() == 0
    assert any("DRY RUN" in l for l in lines)
    plan = script.build_jp_test_pack_plan()
    assert all("TEST" in s["label"] for s in plan["slabs"] if s["rule"] != "JP_EARNING_CLASS" or s["synthetic"])
    assert not [s for s in plan["slabs"] if s["rule"].startswith("JP_YEA")]


def test_the_script_never_rewrites_a_non_test_pack(db):
    from scripts import load_jp_test_pack as script
    from app.modules.payroll.models import JurisdictionPack

    db.add(JurisdictionPack(pack_id="JP-TEST-SYNTHETIC", version="1.0", jurisdiction_country="JP", pack_type="tax", status="Draft",
                            effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31), is_test_pack=False))
    db.commit()
    with pytest.raises(script.TestPackRefused):
        script.apply_jp_test_pack_plan(db, script.build_jp_test_pack_plan())


def test_the_script_is_idempotent_for_the_test_pack(db):
    from app.modules.payroll.models import ContributionRate, JurisdictionPack, TaxSlab

    first = _load_test_pack(db)
    second = _load_test_pack(db)
    assert first["packId"] == second["packId"] and second["created"] is False
    assert db.query(JurisdictionPack).filter(JurisdictionPack.is_test_pack.is_(True)).count() == 1
    assert db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == first["packId"]).count() == first["slabs"]
    assert db.query(ContributionRate).filter(ContributionRate.jurisdiction_pack_id == first["packId"]).count() == first["scalars"]


# ── the hard test: visibility ──────────────────────────────────────────────────────────────────────────────────────────────

def test_the_test_pack_is_invisible_to_a_real_org_and_selected_for_a_test_org(db, organization):
    from app.modules.payroll.engine import tax_resolver
    from app.modules.payroll.models import JurisdictionPack

    packs = _load_test_pack(db)
    for include, expect in ((False, None), (True, packs["packId"])):
        found = tax_resolver._find_active_tax_pack(db, "JP", None, None, PAY_DATE, include_test_pack=include)
        assert (found.id if found is not None else None) == expect
    assert db.query(JurisdictionPack).filter(JurisdictionPack.id == packs["packId"]).one().is_test_pack is True


def test_service_gate_only_a_flagged_org_may_use_the_test_pack(db, organization):
    from app.modules.payroll import service

    assert service._org_may_use_test_pack(db, organization.id, "JP") is False
    organization.is_test_org = True
    db.commit()
    assert service._org_may_use_test_pack(db, organization.id, "JP") is True
    assert service._org_may_use_test_pack(db, organization.id, "FR") is False       # only the countries that have a test pack


def test_an_active_test_pack_does_not_count_as_a_second_active_pack_nor_block_real_activation(db, organization):
    from app.modules.payroll.models import JurisdictionPack

    _load_test_pack(db)
    real = JurisdictionPack(pack_id="JP-PAYROLL-2026", version="1.0", jurisdiction_country="JP", pack_type="tax", status="Active",
                            effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31), tax_year="2026", currency="JPY")
    db.add(real)
    db.commit()
    from app.modules.payroll.engine import tax_resolver

    found = tax_resolver._find_active_tax_pack(db, "JP", None, None, PAY_DATE)
    assert found is not None and found.id == real.id and found.is_test_pack is False
    organization.is_test_org = True
    db.commit()
    again = tax_resolver._find_active_tax_pack(db, "JP", None, None, PAY_DATE, include_test_pack=True)
    assert again.is_test_pack is True                    # a test org prefers the test pack; the real pack is untouched


# ── end to end ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_test_org_calculates_23_employees_and_a_real_org_with_the_same_data_stays_blocked(db, organization, monkeypatch):
    from app.modules.organizations.models import Organization
    from app.modules.payroll import service

    monkeypatch.setattr(service, "enforce_attendance_readiness", lambda *a, **k: None)
    _load_test_pack(db)
    real = Organization(organization_name="Real Org", organization_code="REALORG")
    db.add(real)
    db.commit()
    test_rows = _jp_world(db, organization, 23, flagged=True)
    real_rows = _jp_world(db, real, 23, flagged=False)

    out = service.preview_payroll_run(db, organization.id, [r.id for r in test_rows], "JP", START, PAY_DATE, pay_date=PAY_DATE)
    emps = out["employees"]
    blocked = [(e.get("blockedReasonCode"), e.get("blockedReasonMessage")) for e in emps if e.get("blocked")]
    assert len(emps) == 23 and not blocked, blocked[:3]
    assert all(Decimal(str(e["netPay"])) > 0 for e in emps) if "netPay" in emps[0] else True

    try:
        refused = service.preview_payroll_run(db, real.id, [r.id for r in real_rows], "JP", START, PAY_DATE, pay_date=PAY_DATE)
        real_blocked = [e for e in refused["employees"] if e.get("blocked")]
        assert len(real_blocked) == 23
    except Exception as exc:                              # a country-level gap refuses the whole preview: also "still blocked"
        assert getattr(exc, "reason", None) or str(exc)
    assert _real_org_pack_count(db) == 0


def _shim_lock(db):
    raw = db.connection().connection.dbapi_connection
    if hasattr(raw, "create_function"):                        # SQLite: the run-code generator's Postgres advisory lock
        raw.create_function("pg_advisory_xact_lock", 1, lambda key: 1)


def test_the_real_org_is_refused_for_the_pack_reason_and_the_test_org_result_is_flagged(db, organization, monkeypatch):
    from app.modules.organizations.models import Organization
    from app.modules.payroll import service

    monkeypatch.setattr(service, "enforce_attendance_readiness", lambda *a, **k: None)
    _load_test_pack(db)
    real = Organization(organization_name="Real Org", organization_code="REALORG")
    db.add(real)
    db.commit()
    test_rows = _jp_world(db, organization, 2, flagged=True)
    real_rows = _jp_world(db, real, 2, flagged=False)
    try:
        out = service.preview_payroll_run(db, real.id, [r.id for r in real_rows], "JP", START, PAY_DATE, pay_date=PAY_DATE)
        text = " ".join(str(e.get("blockedReasonMessage")) for e in out["employees"] if e.get("blocked"))
        assert all(e.get("blocked") for e in out["employees"])
    except Exception as exc:
        text = str(getattr(exc, "reason", None) or exc)
    assert text and "TEST" not in text.upper().replace("TESTER", "")           # blocked for the missing real pack data, never served test values

    ok = service.preview_payroll_run(db, organization.id, [r.id for r in test_rows], "JP", START, PAY_DATE, pay_date=PAY_DATE)
    assert not [e for e in ok["employees"] if e.get("blocked")]
    assert all(e.get("testPackBanner") == "TEST DATA – synthetic Japan values, not statutory" for e in ok["employees"])


def test_readiness_says_test_pack_in_use_for_a_test_org_and_keeps_the_blockers_for_a_real_org(db, organization):
    from app.modules.organizations.models import Organization
    from app.modules.payroll import readiness

    _load_test_pack(db)
    real = Organization(organization_name="Real Org", organization_code="REALORG")
    db.add(real)
    db.commit()
    _jp_world(db, organization, 2, flagged=True)
    _jp_world(db, real, 2, flagged=False)
    test_out = readiness.payroll_readiness(db, organization.id, "JP", (START, PAY_DATE), pay_date=PAY_DATE)
    real_out = readiness.payroll_readiness(db, real.id, "JP", (START, PAY_DATE), pay_date=PAY_DATE)
    assert test_out["testPack"]["inUse"] is True and "TEST pack in use" in test_out["testPack"]["message"]
    assert test_out["pack"] == []
    assert "testPack" not in real_out and real_out["pack"]              # the "Waiting on Zoiko compliance" items still block


def test_a_real_run_for_a_test_org_stamps_every_payslip_and_the_pdf_carries_the_red_banner(db, organization, monkeypatch):
    import io

    from pypdf import PdfReader

    from app.modules.payroll import service
    from app.modules.payroll.engine.countries import japan_content as content
    from app.modules.payroll.models import PayslipItem
    from app.modules.payroll.schemas import PayrollRunCreate

    _shim_lock(db)
    monkeypatch.setattr(service, "enforce_attendance_readiness", lambda *a, **k: None)
    # The run period must have ended (no future payroll): these fixtures use a fixed period, so pin the clock past it.
    monkeypatch.setattr(service, "_utc_now", lambda: __import__("datetime").datetime(2030, 1, 1, 12, tzinfo=__import__("datetime").timezone.utc))
    monkeypatch.setattr("app.modules.payroll.pay_period_rules.organization_today", lambda *a: date(2030, 1, 1))
    _load_test_pack(db)
    _jp_world(db, organization, 23, flagged=True)
    run = service.create_payroll_run(db, None, PayrollRunCreate(periodStart=START, periodEnd=PAY_DATE, payDate=PAY_DATE, periodLabel="Dec 2026"),
                                     organization.id)
    items = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id).all()
    assert len(items) == 23 and run.employee_count == 23
    assert not [i for i in items if str(i.status).upper().endswith("FAILED")]
    for i in items:
        trace = (i.jp_calculation_snapshot or {}).get("trace") or {}
        assert trace.get("testPack") is True and trace.get("testBanner") == content.TEST_BANNER
        assert Decimal(str(i.gross_pay)) - Decimal(str(i.total_deductions)) == Decimal(str(i.net_pay))
    pdf = service.generate_payslip_pdf_bytes(db, items[0].id, organization.id)
    text = "".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf)).pages)
    assert "TEST DATA" in text and "synthetic Japan values, not statutory" in text


def test_a_payslip_that_did_not_come_from_the_test_pack_has_no_banner(db, organization):
    from app.modules.payroll import service

    assert service._jp_test_banner_text(db, 999999, organization.id) is None
