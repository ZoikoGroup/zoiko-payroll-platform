"""Group B Parts 2-3: readiness uses the ENGINE's own pack resolver, required-key predicate and spec-gap gates, for every country the
engine gates. Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from decimal import Decimal

import pytest

PAY = date(2026, 11, 30)
START = date(2026, 11, 1)


def _pack(db, country, pack_id, status="Active", frm=date(2026, 1, 1), to=date(2026, 12, 31), with_row=True):
    from app.modules.payroll.models import ContributionRate, JurisdictionPack

    p = JurisdictionPack(pack_id=pack_id, jurisdiction_country=country, pack_type="tax", version="1", status=status,
                         effective_from=frm, effective_to=to, tax_year="2026")
    db.add(p)
    db.flush()
    if with_row:
        db.add(ContributionRate(jurisdiction_pack_id=p.id, organization_id=None, jurisdiction_country=country, component_key="x_row", label="x", employee_share=1.0, employer_share=1.0,
                                employee_rate_pct=1.0, employer_rate_pct=1.0, total=2.0, effective_from=frm))
    db.commit()
    return p


def _report(db, org_id, country):
    from app.modules.payroll import readiness

    return readiness.pack_completeness(db, country, PAY)


# ── Part 3: HK overlap parity ────────────────────────────────────────────────

def test_two_active_hk_packs_are_reported_as_an_overlap_never_ready(db):
    from app.modules.payroll import service
    from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError

    a = _pack(db, "HK", "HK-PAYROLL-2025", frm=date(2025, 1, 1), to=date(2026, 12, 31))
    b = _pack(db, "HK", "HK-PAYROLL-2026", frm=date(2026, 1, 1), to=date(2026, 12, 31))
    out = _report(db, 0, "HK")
    gate = next(f for f in out["missing"] if f["key"] == "hk.pack.active")
    assert out["complete"] is False
    assert "2 Active packs overlap 2026-11-30" in gate["reason"] and "HK-PAYROLL-2025" in gate["reason"] and "HK-PAYROLL-2026" in gate["reason"]
    assert "end-date one" in gate["reason"]
    # The engine refuses with the very same words.
    with pytest.raises(MissingComplianceConfigurationError) as exc:
        service._resolve_effective_rate_inputs(db, 0, "HK", PAY, True)
    assert "2 Active packs overlap 2026-11-30" in str(exc.value) and str(exc.value) in gate["reason"]
    assert a.id != b.id


def test_one_active_hk_pack_is_not_an_overlap(db):
    _pack(db, "HK", "HK-PAYROLL-2026")
    gate = [f for f in _report(db, 0, "HK")["missing"] if f["key"] == "hk.pack.active"]
    assert gate == []


def test_readiness_calls_the_engine_functions_not_its_own_copy(db, monkeypatch):
    """If the engine's overlap guard says no, readiness says no: proves the call goes through service._assert_single_active_pack."""
    from app.modules.payroll import service
    from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError

    _pack(db, "HK", "HK-PAYROLL-2026")

    def boom(db_, country, on, org):
        raise MissingComplianceConfigurationError("a single active statutory pack - SENTINEL", country, org)

    monkeypatch.setattr(service, "_assert_single_active_pack", boom)
    gate = next(f for f in _report(db, 0, "HK")["missing"] if f["key"] == "hk.pack.active")
    assert "SENTINEL" in gate["reason"]


def test_expired_draft_and_approved_packs_do_not_count_as_in_force(db):
    _pack(db, "ES", "ES-DRAFT", status="Draft")
    _pack(db, "BE", "BE-APPROVED", status="Approved")
    # MX, not PL / ZA: Poland and Malaysia (2026-12-10), South Africa and Hong Kong (2026-12-14) carry an ended pack forward.
    _pack(db, "MX", "MX-EXPIRED", to=date(2026, 6, 30))
    for cc in ("ES", "BE", "MX"):
        assert any(f["key"] == f"{cc.lower()}.pack.active" for f in _report(db, 0, cc)["missing"]), cc


# ── Part 2: every gated country ──────────────────────────────────────────────

def test_every_country_the_engine_gates_has_a_pack_gate_with_a_valid_fix_link():
    from app.modules.payroll import readiness
    from app.modules.payroll import service
    from app.modules.payroll.engine.countries.shared import _VALIDATION_ENABLED_COUNTRIES

    gated = set(service._CANONICAL_PACK_ONLY_COUNTRIES) | set(_VALIDATION_ENABLED_COUNTRIES) | {"FR"}
    for cc in sorted(gated):
        reqs = readiness.requirements_for(cc, "pack")
        gate = [r for r in reqs if r.key == f"{cc.lower()}.pack.active"]
        assert gate, cc
        assert gate[0].fix.path.startswith("/super-admin/compliance/") and gate[0].fix.who
    for cc in ("MY", "BE", "ES", "PL", "ZA", "NL", "BR", "SA", "SG", "HK", "IE", "CH", "IT", "AE", "MX", "JP", "NZ", "SE", "FR"):
        assert cc in gated, cc


@pytest.mark.parametrize("cc", ["MY", "BE", "ES", "PL", "ZA", "NL", "BR", "SA", "SG", "HK", "IE", "CH", "IT", "SE", "AE", "MX", "JP", "NZ"])
def test_preview_block_wording_is_a_readiness_entry_for_every_gated_country(db, organization, cc):
    from app.modules.payroll import readiness, service
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=organization.id, employee_code=f"G-{cc}", name=f"Gate {cc}", country_code=cc, status="Active",
                        ctc=Decimal("600000"), compliance_fields={}, date_of_joining=date(2026, 1, 5))
    db.add(e)
    db.commit()
    try:
        row = service.preview_payroll_run(db, organization.id, [e.id], cc, START, PAY, pay_date=PAY)["employees"][0]
        assert row["blocked"] is True
        message = row["blockedReasonMessage"]
    except Exception as exc:
        message = getattr(exc, "reason", None) or getattr(exc, "detail", None) or str(exc)
    rep = readiness.payroll_readiness(db, organization.id, cc, (START, PAY), pay_date=PAY)
    assert rep["ready"] is False
    reasons = [f["reason"] for bucket in ("pack", "org", "employees") for f in rep[bucket]]
    assert any(message in r or r in message for r in reasons), f"{cc}: engine says {message!r}; readiness says {reasons}"
    for bucket in ("pack", "org", "employees"):
        for f in rep[bucket]:
            assert f["fix"]["kind"] and f["fix"]["where"], f


def test_required_pack_values_are_listed_from_the_engines_own_key_list(db):
    """An Active SA pack with a row but none of the engine's required policy keys: readiness lists them all (engine predicate)."""
    _pack(db, "SA", "SA-PAYROLL-2026")
    out = _report(db, 0, "SA")
    keys = [f for f in out["missing"] if f["key"] == "sa.pack.required_keys"]
    assert keys and "Missing required pack values" in keys[0]["reason"]


# ── spec gaps derived from the engine, not typed in ─────────────────────────

def test_malaysia_pcb_is_no_longer_a_spec_gap(db):
    """The LHDN 2026 PCB specification is implemented (2026-12-10): the spec-gap probe clears itself."""
    assert [f for f in _report(db, 0, "MY")["missing"] if f["key"] == "my.spec.pcb"] == []


def test_malaysia_pcb_gap_returns_if_the_engine_blocks_again(db, monkeypatch):
    from app.modules.payroll.engine.jurisdictions.malaysia import pcb

    def stub(pack, **kw):
        pack.block("MY_PCB_SPEC_NOT_ARCHIVED", "stub")

    monkeypatch.setattr(pcb, "compute", stub)
    out = [f for f in _report(db, 0, "MY")["missing"] if f["key"] == "my.spec.pcb"]
    assert out and out[0]["category"] == "SPEC" and out[0]["fix"]["available"] is False


# ── employee facts from the country's own validator ─────────────────────────

def test_every_country_with_an_employee_validator_has_an_employee_requirement():
    from app.modules.payroll import employee_validation as ev
    from app.modules.payroll import readiness

    for cc in ev._STRATEGIES:
        assert [r for r in readiness.requirements_for(cc, "employee") if r.key == f"{cc.lower()}.employee.compliance_fields"], cc


def test_a_missing_required_identifier_is_one_entry_with_the_validators_words(db, organization):
    from app.modules.payroll import readiness
    from app.modules.payroll.employee_validation import get_employee_validation_strategy
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=organization.id, employee_code="US1", name="No SSN", country_code="US", status="Active",
                        ctc=Decimal("60000"), compliance_fields={})
    db.add(e)
    db.commit()
    rep = readiness.payroll_readiness(db, organization.id, "US", (START, PAY), pay_date=PAY)
    mine = [f for f in rep["employees"] if f["key"] == "us.employee.compliance_fields" and f["employeeId"] == e.id]
    assert len(mine) == 1
    with pytest.raises(Exception) as exc:
        get_employee_validation_strategy("US").validate({})
    assert mine[0]["reason"] in str(exc.value)
    assert mine[0]["fix"]["kind"] == "employee_form" and mine[0]["fix"]["who"]
