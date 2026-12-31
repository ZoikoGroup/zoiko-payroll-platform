"""Switzerland (CH Step 12) end to end through the real payroll service.

The engine / resolver tests prove the arithmetic and the fail-closed facts;
these prove the WIRING: the federal canonical pack feeding the CH rate map,
resolve_ch_calc_inputs + the QST tariff lookup feeding switzerland.py, the
payslip snapshot, YTD posted exactly once (and re-posted, never added, on a
regenerate), the approval preflight + fingerprint at run transitions, the
locks on approved runs, and the Super Admin readiness / preview routes.

In-memory SQLite only (the `db` fixture). Every rate, tariff and scheme value
is SYNTHETIC (the federal rows come from the Draft content catalog).
"""
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.modules.payroll import service, switzerland_service
from app.modules.payroll.models import PayslipStatus
from app.modules.payroll.engine.countries.switzerland_content import CH_FEDERAL_SEED_2026
from app.modules.payroll.models import (
    ChEntityProfile, ChQstTariffFile, ChQstTariffRow, ChSchemeProfile, CompanyComplianceDetails, ContributionRate,
    EmployeeStatutoryProfile, JurisdictionPack, PayrollEmployee, PayrollRun, PayrollYtdAccumulator, PayslipItem,
    TaxabilityRule, TaxConfigurationAudit,
)
from tests.test_hong_kong_governance import SA_A, _http

PREPARER, APPROVER, AUTHORIZER = 701, 702, 703
COMPONENTS = ("ch_ahv", "ch_iv", "ch_eo", "ch_alv", "ch_uvg", "ch_bvg", "ch_qst")


def _stub_codes(monkeypatch):
    import app.core.code_generation as code_generation
    counter = {"n": 0}

    def _fake(db, organization_id, prefix, table, code_column, date_format=None, seq_width=3):
        counter["n"] += 1
        return f"TEST{prefix}{counter['n']:05d}"

    monkeypatch.setattr(code_generation, "generate_business_code", _fake)


def _pack(db, pack_id, canton=None, rows=()):
    pack = JurisdictionPack(pack_id=pack_id, jurisdiction_country="CH", jurisdiction_state=canton, version="1.0",
                            pack_type="tax", status="Active", effective_from=date(2026, 1, 1),
                            effective_to=date(2026, 12, 31))
    db.add(pack)
    db.flush()
    for key, ee, er, amount, text in rows:
        db.add(ContributionRate(jurisdiction_pack_id=pack.id, jurisdiction_country="CH", jurisdiction_state=canton,
                                organization_id=None, component_key=key, label=f"TEST {key}", employee_share="-",
                                employer_share="-", total="-", employee_rate_pct=ee, employer_rate_pct=er,
                                flat_amount=amount, text_value=text))
    db.flush()
    return pack


def _scheme(db, org_id, scheme_type, code, rules, version="1.0"):
    s = ChSchemeProfile(organization_id=org_id, scheme_type=scheme_type, scheme_code=code, name=f"TEST {code}",
                        rules=rules, version=version, status="LIVE", effective_from=date(2026, 1, 1))
    db.add(s)
    db.flush()
    return s


@pytest.fixture()
def ch(db, organization, monkeypatch):
    """A fully configured Swiss employer + one QST-liable, BVG-insured worker
    in Zurich, resolvable for March / April 2026."""
    _stub_codes(monkeypatch)
    org = organization
    federal_rows = [(key, D(ee) if ee else None, D(er) if er else None, D(flat) if flat else None, None)
                    for key, _l, ee, er, flat, _s, _g in CH_FEDERAL_SEED_2026]
    federal = _pack(db, "CH-FEDERAL-TEST", rows=federal_rows)
    tariff = ChQstTariffFile(canton="CH-ZH", file_sha256="b" * 64, status="ACTIVE", row_count=2,
                             format_version="ESTV_FIXED_WIDTH_V1",
                             effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31))
    db.add(tariff)
    db.flush()
    db.add_all([ChQstTariffRow(tariff_file_id=tariff.id, tariff_code="A", children=0, church_tax=False,
                               income_from=D("0"), income_to=D("5000"), rate_pct=D("2"), min_tax=None),
                ChQstTariffRow(tariff_file_id=tariff.id, tariff_code="A", children=0, church_tax=False,
                               income_from=D("5000"), income_to=None, rate_pct=D("8"), min_tax=None)])
    zh = _pack(db, "CH-ZH-TEST", "CH-ZH", rows=[("ch_qst_model", None, None, None, "MONTHLY"),
                                               ("ch_qst_tariff_file_id", None, None, None, str(tariff.id))])
    comp = _scheme(db, None, "COMPENSATION_OFFICE", "SVA-TEST", {"admin_cost_pct": "1.0"})
    fak = _scheme(db, org.id, "FAK", "FAK-TEST", {"employer_pct": "1.2"})
    bvg = _scheme(db, org.id, "BVG_PLAN", "BVG-TEST", {
        "entry_rules": {}, "insured_salary_def": "AHV salary less coordination deduction",
        "coordination": {"mode": "STATUTORY"},
        "bands": [{"age_from": 18, "age_to": 65, "employee_pct": "5", "employer_pct": "5", "component": "MANDATORY"}]})
    uvg = _scheme(db, org.id, "UVG_POLICY", "UVG-TEST", {"insurer": "TEST", "risk_classes": [
        {"code": "A1", "bu_employer_pct": "0.3", "nbu_pct": "0.9", "nbu_employee_share_pct": "100"}]})
    db.add(ChEntityProfile(organization_id=org.id, uid="CHE-123.456.789", seat_canton="CH-ZH",
                           canton_registrations=[{"canton": "CH-ZH"}], compensation_office_scheme_id=comp.id,
                           fak_scheme_id=fak.id, effective_from=date(2026, 1, 1)))
    for component in COMPONENTS:
        db.add(TaxabilityRule(jurisdiction_country="CH", earning_type="base_salary", tax_component=component,
                              is_taxable=True, status="Approved", effective_from=date(2026, 1, 1),
                              treatment="PERIODIC" if component == "ch_qst" else None))
    # CH Step 14: the Lohnausweis (ch_la) is a statutory declaration in its own
    # right — classify it (BOX_1) so G5 stays complete for ch_la and the
    # reporting suite can generate certificates from this fixture.
    db.add(TaxabilityRule(jurisdiction_country="CH", earning_type="base_salary", tax_component="ch_la",
                          is_taxable=True, status="Approved", effective_from=date(2026, 1, 1),
                          treatment="BOX_1"))
    db.add(CompanyComplianceDetails(organization_id=org.id, jurisdiction_country="Switzerland",
                                    active_pack_id=federal.id))
    emp = PayrollEmployee(organization_id=org.id, employee_code="CH-001", name="Test Worker", country_code="CH",
                          ctc=D("96000"), basic=D("96000"), hra=D("0"), date_of_birth=date(1990, 5, 1),
                          date_of_joining=date(2025, 1, 1), pay_frequency="Monthly")
    db.add(emp)
    db.flush()
    db.add(EmployeeStatutoryProfile(
        employee_id=emp.id, organization_id=org.id, country_code="CH", effective_from=date(2026, 1, 1),
        ch_work_canton="CH-ZH", ch_residence_canton="CH-ZH", ch_residence_country="CH", ch_qst_canton="CH-ZH",
        ch_qst_subject="YES", ch_qst_tariff_code="A", ch_children_count=0, ch_church_tax=False,
        ch_bvg_plan_scheme_id=bvg.id, ch_uvg_policy_scheme_id=uvg.id, ch_uvg_risk_class="A1",
        ch_weekly_hours=D("42")))
    db.commit()
    return SimpleNamespace(org=org, emp=emp, federal=federal, zh=zh, tariff=tariff, comp=comp, fak=fak, bvg=bvg,
                           uvg=uvg)


def _run(db, org, month, created_by=PREPARER):
    end = date(2026, month, 30 if month in (4, 6, 9, 11) else 31)
    run = PayrollRun(organization_id=org.id, period_label=f"2026-{month:02d}", period_start=date(2026, month, 1),
                     period_end=end, pay_date=end, created_by=created_by,
                     attendance_override_reason="TEST synthetic run - no attendance records")
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def _item(db, run, emp):
    return db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id, PayslipItem.employee_id == emp.id).one()


def _ytd(db, emp, component, year=2026):
    row = (db.query(PayrollYtdAccumulator)
           .filter(PayrollYtdAccumulator.employee_id == emp.id, PayrollYtdAccumulator.tax_year == f"CH-CY-{year}",
                   PayrollYtdAccumulator.tax_component == component).one_or_none())
    return None if row is None else (D(str(row.ytd_taxable_wages)), D(str(row.ytd_tax_withheld)))


# ── generation, snapshot, YTD ────────────────────────────────────────────

def test_run_generation_writes_the_snapshot_and_a_consistent_net_pay(db, ch):
    run = _run(db, ch.org, 3)
    service.generate_payslips_for_run(db, run, ch.org.id)
    item = _item(db, run, ch.emp)
    snap = item.ch_calculation_snapshot
    assert item.country_code == "CH" and snap is not None
    assert D(str(item.gross_pay)) == D("8000.00")
    totals = snap["totals"]
    assert D(str(item.net_pay)) == D("8000.00") - D(totals["ch_employee_total"])
    obligations = {ln["obligation"] for ln in snap["trace"]["lines"]}
    assert {"ch_ahv", "ch_alv", "ch_bvg_mandatory", "ch_uvg_bu", "ch_qst_periodic", "ch_fak", "ch_admin"} <= obligations
    qst = snap["trace"]["qst"]
    assert qst["tariff_file_id"] == ch.tariff.id and qst["file_sha256"] == "b" * 64 and D(qst["rate_pct"]) == D("8")
    assert D(totals["ch_qst_total"]) == D("640.00")                  # 8000 x 8 % (band from 5000)
    assert snap["trace"]["resolved_versions"]["federal_pack_id"] == ch.federal.id


def test_without_an_imported_tariff_file_the_estv_tariff_in_code_is_used(db, ch):
    """Owner decision 2026-12-09: no upload needed - with no imported file in force (here the file is superseded),
    the run takes tax at source from ESTV's official 2026 tariff held in code (ZH A0N, 7,951-8,000.99: 8.66 %)."""
    ch.tariff.status = "SUPERSEDED"
    db.commit()
    run = _run(db, ch.org, 3)
    service.generate_payslips_for_run(db, run, ch.org.id)
    snap = _item(db, run, ch.emp).ch_calculation_snapshot
    qst = snap["trace"]["qst"]
    assert qst["tariff_file_id"] == "ESTV:2026:CH-ZH" and D(qst["rate_pct"]) == D("8.66")
    assert qst["file_sha256"] == "619b53e364545ffcd32e01669983326f79e5dea82c520de5e158c4e9e10943d6"
    assert D(snap["totals"]["ch_qst_total"]) == D("692.80")             # 8000 x 8.66 %
    # A correction replay of such a payslip reads the same built-in tariff.
    assert switzerland_service._qst_rate_from(db, "ESTV:2026:CH-ZH", "A", 0, False, D("8000"))[0] == D("8.66")


def test_an_imported_full_tariff_code_calculates(db, ch):
    """2026-12-09: a worker imported with the full ESTV code "A0N" (and no separate children / church fields) is taxed
    at source like one recorded as "A" + 0 children + no church tax (ESTV ZH A0N at 8,000: 8.66 %)."""
    ch.tariff.status = "SUPERSEDED"
    profile = db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == ch.emp.id).one()
    profile.ch_qst_tariff_code, profile.ch_children_count, profile.ch_church_tax = "A0N", None, None
    db.commit()
    run = _run(db, ch.org, 3)
    service.generate_payslips_for_run(db, run, ch.org.id)
    snap = _item(db, run, ch.emp).ch_calculation_snapshot
    assert D(snap["totals"]["ch_qst_total"]) == D("692.80")


def test_ytd_is_posted_once_and_the_next_month_reads_it(db, ch):
    march = _run(db, ch.org, 3)
    service.generate_payslips_for_run(db, march, ch.org.id)
    first = _ytd(db, ch.emp, "ch_ahv")
    assert first[0] == D("8000.00")
    assert _ytd(db, ch.emp, "ch_qst") == (D("8000.00"), D("640.00"))
    april = _run(db, ch.org, 4)
    service.generate_payslips_for_run(db, april, ch.org.id)
    assert _ytd(db, ch.emp, "ch_ahv")[0] == D("16000.00")
    before = _item(db, april, ch.emp).ch_calculation_snapshot["trace"]["accumulators_before"]["ch_ahv"]
    assert D(before["wages"]) == first[0]                            # April consumed exactly what March posted


def test_regenerate_is_idempotent(db, ch):
    run = _run(db, ch.org, 3)
    service.generate_payslips_for_run(db, run, ch.org.id)
    snap1, ytd1 = _item(db, run, ch.emp).ch_calculation_snapshot, _ytd(db, ch.emp, "ch_ahv")
    assert ytd1 == (D("8000.00"), D(snap1["trace"]["accumulators_after"]["ch_ahv"]["withheld"]))
    for _ in range(2):
        service.regenerate_employee_payslip(db, run.id, ch.emp.id, ch.org.id, actor_id=PREPARER)
    item = _item(db, run, ch.emp)
    assert _ytd(db, ch.emp, "ch_ahv") == ytd1                        # re-posted, never added twice
    assert item.ch_calculation_snapshot["totals"] == snap1["totals"]
    assert db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id).count() == 1


def test_a_blocked_worker_surfaces_like_italy(db, ch):
    db.query(TaxabilityRule).filter(TaxabilityRule.tax_component == "ch_ahv").update({"status": "Draft"})
    db.commit()
    run = _run(db, ch.org, 3)
    # Since 2026-12-03 (like Italy): a FAILED payslip with the reason, not a
    # whole-run abort; still no figures.
    service.generate_payslips_for_run(db, run, ch.org.id)
    item = _item(db, run, ch.emp)
    assert item.status == PayslipStatus.FAILED
    assert item.notes.startswith("[ch_taxability:ch_ahv]")
    assert not item.net_pay


def test_preview_shows_a_blocked_swiss_worker_with_every_reason(db, ch):
    """Production 2026-12-03 (Tester_switzerland): a worker the Swiss resolver
    blocks — no Approved earning classification, no employer / worker
    profile — emptied the whole preview (0 employees, CHF 0.00, "did not
    return a result"). The worker is now one blocked row naming every reason."""
    from app.modules.payroll.models import PayrollEmployee

    db.query(TaxabilityRule).filter(TaxabilityRule.tax_component == "ch_ahv").update({"status": "Draft"})
    other = PayrollEmployee(organization_id=ch.org.id, employee_code="CH-BARE", name="Bare Swiss Worker",
                            country_code="CH", ctc=D("78000"), compliance_fields={})
    db.add(other)
    db.commit()
    out = service.preview_payroll_run(db, ch.org.id, [ch.emp.id, other.id], "CH", date(2026, 3, 1), date(2026, 3, 31))
    rows = {r["employeeId"]: r for r in out["employees"]}
    assert set(rows) == {ch.emp.id, other.id}
    for row in rows.values():
        assert row["blocked"] is True and row["blockedReasonCode"].upper().startswith("CH_")
    assert "no Approved CH earning classification for ch_ahv" in rows[ch.emp.id]["blockedReasonMessage"]
    # A worker with no profile is no longer blocked for that (2026-12-10 fallbacks); the real gap is still named.
    assert "no Approved CH earning classification for ch_ahv" in rows[other.id]["blockedReasonMessage"]
    assert "no CH statutory profile" not in rows[other.id]["blockedReasonMessage"]
    assert out["totals"]["count"] == 0


def test_canton_work_state_never_replaces_the_federal_rate_map(db, ch):
    ch.emp.work_state = "CH-ZH"                                       # legacy field, never used for CH
    db.commit()
    run = _run(db, ch.org, 3)
    service.generate_payslips_for_run(db, run, ch.org.id)
    assert _item(db, run, ch.emp).ch_calculation_snapshot["totals"]["ch_employee_total"] is not None


def test_the_one_click_standard_classification_is_enough_to_calculate(db, ch):
    """2026-12-03: with only the standard set (Super Admin's one click), a
    worker paid basic + HRA + special allowance + an org allowance
    ("transport") + a bonus calculates — no ch_taxability / ch_classification
    / ch_qst_treatment block."""
    from app.modules.payroll import switzerland_service
    from app.modules.payroll.models import PayrollAttendanceRecord
    from app.modules.payroll.policy.models import PolicyAllowanceComponent
    from app.modules.payroll.policy.service import get_active_policy

    db.query(TaxabilityRule).filter(TaxabilityRule.jurisdiction_country == "CH",
                                    TaxabilityRule.tax_component != "ch_la").delete()
    ch.emp.basic, ch.emp.hra = None, None                         # the policy split: basic, HRA, special
    policy = get_active_policy(db, ch.org.id)
    db.add(PolicyAllowanceComponent(policy_id=policy.id, key="transport", label="Transport", flat_amount=D("300")))
    db.add(PayrollAttendanceRecord(organization_id=ch.org.id, employee_id=ch.emp.id, date=date(2026, 3, 10),
                                   status="present", bonus=D("500"), rewards=D("0"), other_compensation=D("0")))
    db.commit()
    assert switzerland_service.apply_standard_ch_classification(db, actor_id=None)["created"] == 48
    db.commit()

    out = service.preview_payroll_run(db, ch.org.id, [ch.emp.id], "CH", date(2026, 3, 1), date(2026, 3, 31))
    row = out["employees"][0]
    assert not row.get("blocked"), row.get("blockedReasonMessage")
    assert out["totals"]["count"] == 1 and out["totals"]["totalGross"] > 0


def test_preview_payroll_run_carries_the_swiss_snapshot(db, ch):
    out = service.preview_payroll_run(db, ch.org.id, [ch.emp.id], "CH", date(2026, 3, 1), date(2026, 3, 31))
    row = out["employees"][0] if "employees" in out else out["results"][0]
    assert D(row["switzerland"]["totals"]["ch_qst_total"]) == D("640")
    assert db.query(PayrollYtdAccumulator).count() == 0               # a preview writes nothing


# ── approval: preflight, four-eyes, fingerprint ──────────────────────────

def _to_review(db, ch, month=3):
    run = _run(db, ch.org, month)
    service.generate_payslips_for_run(db, run, ch.org.id)
    service.advance_payroll_run_status(db, run.id, PREPARER, ch.org.id)          # Draft -> Review
    return run


def test_preflight_reruns_every_check_at_approval(db, ch):
    run = _to_review(db, ch)
    profile = db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == ch.emp.id).one()
    profile.ch_qst_subject = "REVIEW_REQUIRED"                           # a fact breaks after generation
    db.commit()
    with pytest.raises(HTTPException) as exc:
        service.advance_payroll_run_status(db, run.id, APPROVER, ch.org.id)
    assert "ch_qst_subject_review" in exc.value.detail
    db.refresh(run)
    assert run.status == "Review"


def test_approval_stores_the_fingerprint_and_an_unchanged_run_authorizes(db, ch):
    run = _to_review(db, ch)
    service.advance_payroll_run_status(db, run.id, APPROVER, ch.org.id)
    stored = switzerland_service.ch_stored_approval(db, run)
    assert set(stored["components"]) == {"inputs", "ruleHashes", "schemeVersions", "payslips"}
    service.advance_payroll_run_status(db, run.id, AUTHORIZER, ch.org.id)
    db.refresh(run)
    assert run.status == "Authorized"


def test_fingerprint_mismatch_blocks_authorize_and_returns_the_run_to_review(db, ch):
    run = _to_review(db, ch)
    service.advance_payroll_run_status(db, run.id, APPROVER, ch.org.id)
    item = _item(db, run, ch.emp)
    item.net_pay = D(str(item.net_pay)) + D("100")                        # tampered after approval
    db.commit()
    with pytest.raises(HTTPException) as exc:
        service.advance_payroll_run_status(db, run.id, AUTHORIZER, ch.org.id)
    assert exc.value.status_code == 409 and "payslips" in exc.value.detail
    db.refresh(run)
    assert run.status == "Review" and run.approved_by is None
    audit = (db.query(TaxConfigurationAudit).filter(TaxConfigurationAudit.entity_type == "ch_run_approval")
             .order_by(TaxConfigurationAudit.id.desc()).first())
    assert audit.action == "status_change" and audit.new_value["changed"] == ["payslips"]


def test_a_scheme_change_after_approval_also_invalidates_it(db, ch):
    run = _to_review(db, ch)
    service.advance_payroll_run_status(db, run.id, APPROVER, ch.org.id)
    ch.bvg.status = "RETIRED"
    db.commit()
    v2 = _scheme(db, ch.org.id, "BVG_PLAN", "BVG-TEST", ch.bvg.rules, version="2.0")
    db.query(EmployeeStatutoryProfile).update({"ch_bvg_plan_scheme_id": v2.id})
    db.commit()
    with pytest.raises(HTTPException) as exc:
        service.advance_payroll_run_status(db, run.id, AUTHORIZER, ch.org.id)
    assert "schemeVersions" in exc.value.detail


def test_approved_ch_runs_refuse_add_and_recalculate(db, ch):
    from app.modules.payroll.schemas import PayslipItemCreate

    run = _to_review(db, ch)
    service.advance_payroll_run_status(db, run.id, APPROVER, ch.org.id)
    with pytest.raises(HTTPException) as exc:
        service.regenerate_employee_payslip(db, run.id, ch.emp.id, ch.org.id)
    assert exc.value.status_code in (400, 409)
    with pytest.raises(HTTPException) as exc:
        service._ch_refuse_locked_run(run, "CH")
    assert exc.value.status_code == 409 and "Approved" in exc.value.detail
    service._ch_refuse_locked_run(run, "IT")                              # other countries untouched
    data = PayslipItemCreate.model_validate({"employee_id": ch.emp.id, "basic_salary": "8000"})
    with pytest.raises(HTTPException) as exc:
        service.add_payslip_item(db, run.id, data, ch.org.id)
    assert exc.value.status_code == 409


def test_runs_without_ch_payslips_skip_every_ch_hook(db, ch):
    run = _run(db, ch.org, 3)                                             # no CH payslips: one non-CH payslip only
    other = PayrollEmployee(organization_id=ch.org.id, employee_code="SYN-IN", name="Synthetic IN", country_code="IN",
                            status="Active")
    db.add(other)
    db.flush()
    db.add(PayslipItem(payroll_run_id=run.id, employee_id=other.id, organization_id=ch.org.id, employee_name=other.name,
                       country_code="IN"))
    db.commit()
    service.advance_payroll_run_status(db, run.id, PREPARER, ch.org.id)
    service.advance_payroll_run_status(db, run.id, PREPARER, ch.org.id)   # self-approval allowed: no CH payslip
    db.refresh(run)
    assert run.status == "Approved" and switzerland_service.ch_stored_approval(db, run) is None


# ── Super Admin: readiness + calculation preview ─────────────────────────

def test_readiness_reports_gates_and_per_canton_status(db, ch):
    with _http(db, SA_A) as c:
        out = c.get("/api/super-admin/compliance/switzerland/readiness", params={"on": "2026-03-31"}).json()
    gates = {g["key"]: g for g in out["gates"]}
    assert list(gates) == ["G1", "G2", "G3", "G4", "G5", "G6", "G7"] and out["ready"] is False
    # Step 16 gates: each needs reviewed CH-GATE-Gn evidence; none exists here
    assert all(g["complete"] is False and g["state"] == "EVIDENCE_REQUIRED" for g in gates.values())
    assert "VERIFY AGAINST ESTV SPEC" in gates["G2"]["detail"]
    g1_checks = {c["key"]: c for c in gates["G1"]["checks"]}
    assert g1_checks["classification_coverage"]["detail"] == "No Approved classification for: ch_ktg"
    zh = next(c for c in out["cantons"] if c["canton"] == "CH-ZH")
    assert zh["packId"] == ch.zh.id and zh["qstModel"] == "MONTHLY" and zh["tariffFileStatus"] == "ACTIVE"
    assert zh["ready"] is False and zh["fak"]["child"]["amount"] is None              # FAK amounts unset
    assert len(out["cantons"]) == 26


def test_super_admin_calculation_preview_is_read_only(db, ch):
    body = {"organizationId": ch.org.id, "employeeId": ch.emp.id, "payDate": "2026-03-31"}
    # ZP-PRIV B.1: a preview for a REAL employee (their salary) is worker
    # data - refused for Super Admin, available to the tenant itself.
    with _http(db, SA_A) as c:
        assert c.post("/api/super-admin/compliance/switzerland/calculation-preview", json=body).status_code == 403
    admin = SimpleNamespace(id=PREPARER, organization_id=ch.org.id, role="org_admin", is_active=True)
    with _http(db, admin) as c:
        out = c.post("/api/payroll/switzerland/calculation-preview", json=body).json()
        assert out["blocked"] is False and out["result"]["gross"] == "8000.00"
        assert D(out["switzerland"]["totals"]["ch_qst_total"]) == D("640")
        db.query(TaxabilityRule).filter(TaxabilityRule.tax_component == "ch_alv").update({"status": "Draft"})
        db.commit()
        blocked = c.post("/api/payroll/switzerland/calculation-preview", json=body).json()
    assert blocked["blocked"] is True and blocked["blockedKey"] == "ch_taxability:ch_alv"
    assert db.query(PayslipItem).count() == 0 and db.query(PayrollYtdAccumulator).count() == 0


def test_the_snapshot_reaches_the_api_for_the_trace_drawer(db, ch):
    """Step 15: PayslipItemResponse declares chCalculationSnapshot — before it
    did, response_model silently stripped what _serialize_payslip emitted, so
    the run-detail / payslip trace drawer would never have received it."""
    run = _run(db, ch.org, 3)
    service.generate_payslips_for_run(db, run, ch.org.id)
    admin = SimpleNamespace(id=PREPARER, organization_id=ch.org.id, role="org_admin", is_active=True)
    with _http(db, admin) as c:
        items = c.get(f"/api/payroll/runs/{run.id}/items").json()
        payslips = c.get("/api/payroll/payslips").json()
    for rows in (items, payslips):
        snap = rows[0]["chCalculationSnapshot"]
        assert snap["trace"]["lines"] and snap["totalsAll"]["ch_qst_total"] and "frozenContext" in snap


def test_readiness_lists_each_swiss_employee_blocker_in_the_run_s_own_words(db, ch):
    """2026-12-09: the readiness page names exactly what the Swiss run would block on (resolve_ch_calc_inputs)."""
    from app.modules.payroll import readiness

    start, pay = date(2026, 3, 1), date(2026, 3, 31)
    keys = lambda rep: [f for f in rep["employees"] if f["key"] == "ch.employee.payroll_inputs"]
    assert keys(readiness.payroll_readiness(db, ch.org.id, "CH", (start, pay), pay_date=pay)) == []
    profile = db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == ch.emp.id).one()
    profile.ch_uvg_risk_class = "Z9"                         # not in the policy: UVG skipped, not listed (2026-12-10)
    db.commit()
    assert keys(readiness.payroll_readiness(db, ch.org.id, "CH", (start, pay), pay_date=pay)) == []
    profile.ch_qst_subject = "REVIEW_REQUIRED"               # still blocks: QST liability under review
    db.commit()
    found = keys(readiness.payroll_readiness(db, ch.org.id, "CH", (start, pay), pay_date=pay))
    assert len(found) == 1 and "QST liability is under review" in found[0]["reason"]
    assert found[0]["severity"] == "blocking" and found[0]["fix"]["path"] == "/payroll/compliances?tab=ch"


def test_the_preparer_approves_authorizes_and_pays_their_own_swiss_run(db, ch):
    """Owner decision 2026-12-09 (like Sweden): no preparer / approver separation for Swiss payroll."""
    run = _to_review(db, ch)
    service.advance_payroll_run_status(db, run.id, PREPARER, ch.org.id)
    db.refresh(run)
    assert run.status == "Approved" and run.approved_by == PREPARER == run.created_by


# ── skip-and-continue (owner decisions 2026-12-10) ─────────────────────────

def test_a_worker_with_no_profile_and_no_employer_profile_gets_a_payslip(db, ch):
    """End to end through the real run: no CH profile in force and no employer profile. The worker is calculated on
    the facts on the employee record (Swiss national in Zurich: not taxed at source), the employer-only admin cost and
    FAK contribution are skipped, and every fallback is kept in the payslip snapshot (no warning, no block)."""
    from app.modules.payroll.models import ChEntityProfile

    profile = db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == ch.emp.id).one()
    profile.effective_from = date(2026, 6, 1)                              # nothing in force in March
    db.query(ChEntityProfile).filter(ChEntityProfile.organization_id == ch.org.id).delete()
    ch.emp.compliance_fields = {**(ch.emp.compliance_fields or {}), "ch_work_canton": "CH-ZH", "ch_nationality": "CH"}
    db.commit()
    run = _run(db, ch.org, 3)
    service.generate_payslips_for_run(db, run, ch.org.id)
    item = _item(db, run, ch.emp)
    snap = item.ch_calculation_snapshot
    assert snap["totals"]["ch_qst_total"] in ("0", "0.00", 0, None)
    attrs = snap["frozenContext"]["attrs"]
    assert attrs["ch_qst_subject"] == "NO" and attrs["ch_work_canton"] == "CH-ZH"
    notes = " | ".join(attrs["ch_derived_notes"])
    assert "No Switzerland statutory profile in force" in notes and "No Switzerland employer profile in force" in notes
    assert D(str(item.net_pay)) > 0


def test_no_bvg_plan_and_no_uvg_policy_are_skipped_and_the_payslip_is_calculated(db, ch):
    ch.bvg.status, ch.uvg.status = "RETIRED", "RETIRED"
    db.commit()
    run = _run(db, ch.org, 3)
    service.generate_payslips_for_run(db, run, ch.org.id)
    item = _item(db, run, ch.emp)
    snap = item.ch_calculation_snapshot
    assert snap is not None and D(str(item.net_pay)) > 0
    assert D(str(snap["totals"]["ch_bvg_employee"])) == 0
    attrs = snap["frozenContext"]["attrs"]
    assert attrs["ch_bvg_skip_reason"] and attrs["ch_uvg_skip_reason"]
    notes = " | ".join(attrs["ch_derived_notes"])
    assert "BVG not calculated" in notes and "UVG not calculated" in notes
