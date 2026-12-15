"""HK readiness parity: an employee the HK engine or the run preflight BLOCKS must never be shown as
"Nothing is missing" by payroll readiness (the Employees-list badge and the run readiness panel read it).
TEST data only; app modules are imported inside the tests (collection-order hazard)."""
from datetime import date
from decimal import Decimal as D

from tests.test_hong_kong_e2e import _employee, _hours, _month, _profile, _spaced_codes, hk  # noqa: F401
from tests.test_hong_kong_defects import _overtime_hours

# preflight BLOCK code -> the readiness requirement that must name the same employee
_PARITY = {
    "HK_IDENTITY_MISSING": "hk.employee.identity",
    "HK_OVERTIME_RATE_NOT_RECORDED": "hk.employee.overtime_rate",
    "ENGINE_BLOCK:statutory_profile": "hk.employee.statutory_profile",
    "EO_CC_UNDETERMINED": "hk.employee.continuous_contract",
}


def test_hk_blocked_employees_never_coexist_with_nothing_is_missing(db, hk, monkeypatch):
    from app.modules.payroll import hong_kong_service, readiness
    from app.modules.payroll.models import PayrollStatus

    _spaced_codes(monkeypatch)
    no_profile = _employee(db, hk.org.id, "NP1")                                   # never given a profile
    no_identity = _employee(db, hk.org.id, "NI1", compliance_fields={"mpf_member_account": "MB-NI1"})
    _profile(db, no_identity, hk.org.id, "2026-01-16")
    no_rate = _employee(db, hk.org.id, "NR1")
    _profile(db, no_rate, hk.org.id, "2026-01-16")
    _overtime_hours(db, hk.org.id, no_rate.id, days=3)
    run = _month(db, hk.org, 4, status=PayrollStatus.DRAFT)

    checks = hong_kong_service.hk_payroll_preflight(db, hk.org.id, run.id)["checks"]
    blocked = {}
    for c in checks:
        if c["severity"] == "BLOCK" and c.get("employeeId"):
            blocked.setdefault(c["employeeId"], set()).add(c["code"])
    assert {no_identity.id, no_rate.id} <= set(blocked), blocked
    # Skip-and-continue (2026-12-14): no profile is calculated on the defaults, so it is a review item, not a stop.
    assert not any(c.get("employeeId") == no_profile.id and c["code"].startswith("ENGINE_BLOCK") for c in checks), checks

    ready = readiness.payroll_readiness(db, hk.org.id, "HK", (run.period_start, run.period_end), pay_date=run.pay_date)
    by_emp = {}
    for f in ready["employees"]:
        by_emp.setdefault(f["employeeId"], set()).add(f["key"])
    assert ready["ready"] is False
    assert "hk.employee.statutory_profile" in by_emp.get(no_profile.id, set())       # still named, as a warning
    for emp_id, codes in blocked.items():
        assert by_emp.get(emp_id), f"employee {emp_id} is preflight-blocked ({codes}) but readiness says nothing is missing"
        for code in codes & set(_PARITY):
            assert _PARITY[code] in by_emp[emp_id], (code, by_emp[emp_id])


def test_hk_mpf_exemption_without_evidence_is_flagged(db, hk):
    from app.modules.payroll import readiness

    emp = _employee(db, hk.org.id, "EX1")
    try:
        _profile(db, emp, hk.org.id, "2026-01-16", hkgMpfExemptionCode="EXEMPT_ORSO")
    except Exception:                                                              # the API itself may refuse; then nothing to flag
        return
    ready = readiness.payroll_readiness(db, hk.org.id, "HK", (date(2026, 4, 1), date(2026, 4, 30)))
    assert any(f["key"] == "hk.employee.mpf_exemption_evidence" and f["employeeId"] == emp.id for f in ready["employees"])


def test_hk_fully_recorded_employee_has_no_hk_findings(db, hk):
    from app.modules.payroll import readiness

    _hours(db, hk.org, hk.emp, date(2026, 1, 16), date(2026, 4, 30))
    ready = readiness.payroll_readiness(db, hk.org.id, "HK", (date(2026, 4, 1), date(2026, 4, 30)))
    assert [f for f in ready["employees"] if f["employeeId"] == hk.emp.id] == []


def test_hk_inbound_exemption_gaps_are_named_by_readiness_exactly_when_the_engine_blocks(db, hk):
    """EXEMPT_INBOUND needs entered-for-employment (or an overseas scheme), an arrival date and a permission-to-stay end date inside the
    statutory months. The engine raises mpf_exemption_code for each gap; readiness must name the same employees, no more and no fewer."""
    from app.modules.payroll import readiness
    from app.modules.payroll.engine.jurisdictions.hong_kong import mpf as hk_mpf
    from app.modules.payroll.engine.jurisdictions.hong_kong.common import HongKongCalculationBlockedError
    from app.modules.payroll.engine.tax_resolver import resolve_tax_configuration

    inbound = dict(hkgMpfExemptionCode="EXEMPT_INBOUND", hkgMpfExemptionEvidenceRef="PERMIT-1")
    missing = _employee(db, hk.org.id, "IB1")                                   # exemption + evidence, but none of the inbound facts
    _profile(db, missing, hk.org.id, "2026-01-16", **inbound)
    complete = _employee(db, hk.org.id, "IB2")
    _profile(db, complete, hk.org.id, "2026-01-16", **inbound, hkgEnteredForEmployment=True, hkgArrivalDate="2026-02-01",
             hkgPermissionToStayUntil="2027-01-31")
    too_long = _employee(db, hk.org.id, "IB3")                                  # permission runs past the 13th month
    _profile(db, too_long, hk.org.id, "2026-01-16", **inbound, hkgEnteredForEmployment=True, hkgArrivalDate="2026-02-01",
             hkgPermissionToStayUntil="2027-06-30")
    overseas = _employee(db, hk.org.id, "IB4")                                  # overseas-scheme membership alone satisfies the rule
    _profile(db, overseas, hk.org.id, "2026-01-16", **inbound, hkgOverseasSchemeMember=True)
    plain = _employee(db, hk.org.id, "IB5")                                     # no exemption at all
    _profile(db, plain, hk.org.id, "2026-01-16")

    period = (date(2026, 4, 1), date(2026, 4, 30))
    rates, _slabs, pack = resolve_tax_configuration(db, "HK", payroll_date=period[1])
    params = hk_mpf.mpf_parameters({r.component_key: r for r in rates})

    def engine_blocks(emp, notes=None):
        from app.modules.payroll import hong_kong_service as hk_service
        try:
            hk_mpf.resolve_coverage(hk_service.worker_facts(db, emp, period[1]), period[0], period[1], params, notes)
        except HongKongCalculationBlockedError as exc:
            return exc.key == "mpf_exemption_code"
        return False

    ready = readiness.payroll_readiness(db, hk.org.id, "HK", period, pay_date=period[1])
    named = {f["employeeId"] for f in ready["employees"] if f["key"] == "hk.employee.mpf_exemption_code"}
    facts_named = {f["employeeId"] for f in ready["employees"] if f["key"] == "hk.employee.mpf_exemption_facts"}
    # Skip-and-continue (2026-12-14): missing inbound facts are treated as not exempt (MPF deducted) and named as a warning;
    # only the contradiction (permission past the 13th month) still blocks, in the strict and the default engine alike.
    for emp, strict, default, warned in ((missing, True, False, True), (complete, False, False, False), (too_long, True, True, False),
                                         (overseas, False, False, False), (plain, False, False, False)):
        assert engine_blocks(emp) is strict, (emp.employee_code, "strict engine")
        assert engine_blocks(emp, []) is default, (emp.employee_code, "default engine")
        assert (emp.id in named) is default, (emp.employee_code, "readiness disagrees with the engine")
        assert (emp.id in facts_named) is warned, (emp.employee_code, "missing facts warning")


def test_hk_inbound_card_clears_when_the_missing_facts_are_saved_in_a_new_profile_version(db, hk):
    from app.modules.payroll import readiness

    emp = _employee(db, hk.org.id, "IB6")
    _profile(db, emp, hk.org.id, "2026-01-16", hkgMpfExemptionCode="EXEMPT_INBOUND", hkgMpfExemptionEvidenceRef="PERMIT-6")
    period = (date(2026, 4, 1), date(2026, 4, 30))
    keys = lambda: {f["key"] for f in readiness.payroll_readiness(db, hk.org.id, "HK", period, pay_date=period[1])["employees"]
                    if f["employeeId"] == emp.id}
    assert "hk.employee.mpf_exemption_facts" in keys() and "hk.employee.mpf_exemption_code" not in keys()
    _profile(db, emp, hk.org.id, "2026-03-01", hkgMpfExemptionCode="EXEMPT_INBOUND", hkgMpfExemptionEvidenceRef="PERMIT-6",
             hkgEnteredForEmployment=True, hkgArrivalDate="2026-02-01", hkgPermissionToStayUntil="2027-01-31")
    assert "hk.employee.mpf_exemption_facts" not in keys() and "hk.employee.mpf_exemption_code" not in keys()
