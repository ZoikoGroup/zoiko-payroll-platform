"""
tests/test_switzerland_resolver.py
----------------------------------
CH Step 6 — resolve_ch_calc_inputs fails closed: a fully configured "world"
resolves READY, and every individual gap yields exactly its own structured
{key, reason} block. Work, residence and QST cantons are independent and come
only from the explicit ch_* fields. Also qst_resolve (advisory, read-only) and
rules_effective, over HTTP.

Every pack value, tariff, scheme rate and salary here is SYNTHETIC.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from tests.test_hong_kong_governance import _http

ON = date(2026, 3, 31)
COMPONENTS = ("ch_ahv", "ch_iv", "ch_eo", "ch_alv", "ch_uvg", "ch_bvg", "ch_ktg", "ch_qst")


def _pack(db, canton, pack_id, params=None, status="Active"):
    from app.modules.payroll.models import ContributionRate, JurisdictionPack

    pack = JurisdictionPack(pack_id=pack_id, jurisdiction_country="CH", jurisdiction_state=canton, version="1.0", pack_type="tax",
                            status=status, effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31))
    db.add(pack)
    db.flush()
    for key, (amount, text) in (params or {}).items():
        db.add(ContributionRate(jurisdiction_pack_id=pack.id, jurisdiction_country="CH", jurisdiction_state=canton,
                                component_key=key, label=f"TEST {key}", employee_share="—", employer_share="—",
                                total="—", flat_amount=amount, text_value=text))
    db.flush()
    return pack


def _scheme(db, org_id, scheme_type, code, rules, status="LIVE"):
    from app.modules.payroll.models import ChSchemeProfile

    s = ChSchemeProfile(organization_id=org_id, scheme_type=scheme_type, scheme_code=code, name=f"TEST {code}",
                        rules=rules, version="1.0", status=status, effective_from=date(2026, 1, 1))
    db.add(s)
    db.flush()
    return s


@pytest.fixture()
def world(db, organization):
    """Work ZH, residence BE, QST GE — three different cantons, all governed."""
    from app.modules.payroll.models import (
        ChEntityProfile, ChQstTariffFile, EmployeeStatutoryProfile, PayrollEmployee, TaxabilityRule,
    )

    org = organization
    federal = _pack(db, None, "CH-FEDERAL-TEST", {"ch_bvg_entry_threshold": (Decimal("22680"), None)})
    tariff = ChQstTariffFile(canton="CH-GE", file_sha256="a" * 64, status="ACTIVE", row_count=0,
                             effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31))
    db.add(tariff)
    db.flush()
    zh = _pack(db, "CH-ZH", "CH-ZH-TEST")
    be = _pack(db, "CH-BE", "CH-BE-TEST")
    ge = _pack(db, "CH-GE", "CH-GE-TEST", {"ch_qst_model": (None, "ANNUAL"),
                                            "ch_qst_tariff_file_id": (None, str(tariff.id))})
    comp = _scheme(db, None, "COMPENSATION_OFFICE", "SVA-TEST", {"admin_cost_pct": "1"})   # catalog scheme
    fak = _scheme(db, org.id, "FAK", "FAK-TEST", {"employer_pct": "1.2"})
    bvg = _scheme(db, org.id, "BVG_PLAN", "BVG-TEST", {"bands": []})
    uvg = _scheme(db, org.id, "UVG_POLICY", "UVG-TEST", {"insurer": "T", "risk_classes": [{"code": "A1"}]})
    ktg = _scheme(db, org.id, "KTG_POLICY", "KTG-TEST", {"rate_pct": "1"})
    db.add(ChEntityProfile(organization_id=org.id, uid="CHE-123.456.789", seat_canton="CH-ZH",
                           compensation_office_scheme_id=comp.id, fak_scheme_id=fak.id,
                           effective_from=date(2026, 1, 1)))
    employee = PayrollEmployee(organization_id=org.id, employee_code="CH1", name="Test Worker", ctc=Decimal("96000"),
                               date_of_birth=date(1990, 5, 1), date_of_joining=date(2025, 1, 1),
                               work_state="CH-BE", pay_frequency="Monthly")
    db.add(employee)
    db.flush()
    profile = EmployeeStatutoryProfile(
        employee_id=employee.id, organization_id=org.id, country_code="CH", effective_from=date(2026, 1, 1),
        ch_work_canton="CH-ZH", ch_residence_canton="CH-BE", ch_residence_country="CH", ch_qst_canton="CH-GE",
        ch_qst_subject="YES", ch_qst_tariff_code="A", ch_children_count=0, ch_church_tax=False,
        ch_bvg_plan_scheme_id=bvg.id, ch_uvg_policy_scheme_id=uvg.id, ch_uvg_risk_class="A1",
        ch_ktg_policy_scheme_id=ktg.id)
    db.add(profile)
    for component in COMPONENTS:
        db.add(TaxabilityRule(jurisdiction_country="CH", earning_type="base_salary", tax_component=component,
                              is_taxable=True, status="Approved", effective_from=date(2026, 1, 1)))
    db.commit()
    return SimpleNamespace(org=org, employee=employee, profile=profile, federal=federal, zh=zh, be=be, ge=ge,
                           tariff=tariff, comp=comp, fak=fak, bvg=bvg, uvg=uvg, ktg=ktg)


def _resolve(db, w, on=ON):
    from app.modules.payroll.switzerland_service import resolve_ch_calc_inputs

    return resolve_ch_calc_inputs(db, w.org.id, w.employee, on)


def _keys(result):
    return [b["key"] for b in result["blocked"]]


def test_fully_configured_worker_resolves_ready(db, world):
    out = _resolve(db, world)
    assert out["ready"] is True and out["blocked"] == []
    i = out["inputs"]
    assert i["cantons"] == {"work": "CH-ZH", "residence": "CH-BE", "residenceCountry": "CH", "qst": "CH-GE"}
    assert i["workCantonPack"]["id"] == world.zh.id and i["qst"]["packId"] == world.ge.id
    assert i["qst"]["tariffFileId"] == world.tariff.id and i["qst"]["model"] == "ANNUAL"
    assert i["federalPack"]["parameters"]["ch_bvg_entry_threshold"]["amount"] == Decimal("22680")
    assert i["bvgEligible"] is True
    assert i["schemes"] == {"COMPENSATION_OFFICE": world.comp.id, "FAK": world.fak.id, "BVG_PLAN": world.bvg.id,
                            "UVG_POLICY": world.uvg.id, "KTG_POLICY": world.ktg.id}
    assert set(i["taxability"]) == set(COMPONENTS)
    assert i["ytd"]["ch_ahv"] == {"wages": Decimal("0"), "withheld": Decimal("0"), "recorded": False}


def _raw_delete(db, model):
    db.execute(sa.delete(model.__table__))      # bypasses the ORM no-delete guards (test setup only)


def _set(attr, value):
    return lambda db, w: setattr(w.profile, attr, value)


def _status(target, value):
    return lambda db, w: setattr(getattr(w, target), "status", value)


def _raw_status(target, value):
    # a LIVE scheme cannot be moved back through the ORM (the immutability
    # guard refuses it), so a non-LIVE state is written straight to the table
    def mutate(db, w):
        from app.modules.payroll.models import ChSchemeProfile

        table = ChSchemeProfile.__table__
        db.execute(sa.update(table).where(table.c.id == getattr(w, target).id).values(status=value))
    return mutate


def _no_rule(component):
    def mutate(db, w):
        from app.modules.payroll.models import TaxabilityRule

        db.query(TaxabilityRule).filter(TaxabilityRule.tax_component == component).update({"status": "Draft"})
    return mutate


def _no_entity(db, w):
    from app.modules.payroll.models import ChEntityProfile

    _raw_delete(db, ChEntityProfile)


def _no_profile(db, w):
    w.profile.effective_from = date(2026, 6, 1)        # nothing in force on ON


def _no_threshold(db, w):
    from app.modules.payroll.models import ContributionRate

    db.query(ContributionRate).filter(ContributionRate.jurisdiction_pack_id == w.federal.id).delete()


def _no_model(db, w):
    from app.modules.payroll.models import ContributionRate

    db.query(ContributionRate).filter(ContributionRate.jurisdiction_pack_id == w.ge.id,
                                      ContributionRate.component_key == "ch_qst_model").update({"text_value": None})


def _wrong_floor(db, w):
    from app.modules.payroll.models import CollectiveAgreement

    a = CollectiveAgreement(jurisdiction_country="CH", jurisdiction_state="CH-ZH", agreement_code="CH-ZH-FLOOR",
                            name="TEST", agreement_type="CH_CANTON_MINIMUM", version="1.0", status="Approved",
                            effective_from=date(2026, 1, 1), modules={"wage_floor": {"basis": "HOURLY", "amount": "1"}})
    db.add(a)
    db.flush()
    w.profile.ch_wage_floor_agreement_id = a.id


def test_an_empty_qst_model_takes_the_documented_canton_model(db, world):
    """Owner decision 2026-12-05: GE is an annual-model canton in the content document (S9)."""
    _no_model(db, world)
    db.commit()
    out = _resolve(db, world)
    assert "ch_qst_model" not in _keys(out)
    assert out["inputs"]["qst"]["model"] == "ANNUAL"
    assert any("ANNUAL used" in n for n in out["inputs"]["derivedNotes"])


@pytest.mark.parametrize("note, mutate", [
    ("Family-allowance fund contribution not calculated", _raw_status("fak", "APPROVED")),
    ("Sickness allowance insurance (KTG) not calculated", _status("ktg", "RETIRED")),
])
def test_employer_only_and_optional_schemes_are_listed_not_blocking(db, world, note, mutate):
    """Since 2026-12-06 a missing FAK fund (employer-only) or KTG policy (optional) is skipped and listed."""
    mutate(db, world)
    db.commit()
    out = _resolve(db, world)
    assert not {"ch_fak_scheme", "ch_ktg_policy"} & set(_keys(out))
    assert any(note in n for n in out["inputs"]["derivedNotes"])


@pytest.mark.parametrize("expected, mutate", [
    ("ch_qst_subject_review", _set("ch_qst_subject", "REVIEW_REQUIRED")),
    ("ch_federal_pack", _status("federal", "Draft")),
    ("ch_work_canton_pack", _status("zh", "Draft")),
    ("ch_qst_canton_pack", _status("ge", "Draft")),
    ("ch_bvg_entry_threshold", _no_threshold),
    ("ch_annual_salary", lambda db, w: setattr(w.employee, "ctc", Decimal("0"))),
    ("ch_wage_floor", _wrong_floor),
    *[(f"ch_taxability:{c}", _no_rule(c)) for c in COMPONENTS],
    ("ch_pay_frequency", lambda db, w: setattr(w.employee, "pay_frequency", "Weekly")),
])
def test_each_gap_blocks_with_exactly_its_own_key(db, world, expected, mutate):
    mutate(db, world)
    db.commit()
    out = _resolve(db, world)
    assert out["ready"] is False
    keys = _keys(out)
    assert expected in keys, out["blocked"]
    assert keys == [expected], out["blocked"]           # a gap never cascades into unrelated blocks
    assert all(b["reason"] for b in out["blocked"])


# ── skip-and-continue (owner decisions 2026-12-10) ─────────────────────────
@pytest.mark.parametrize("note, mutate", [
    ("No Switzerland employer profile in force", _no_entity),
    ("No Switzerland statutory profile in force", _no_profile),
    ("the employer's seat canton CH-ZH used", _set("ch_work_canton", None)),
    ("Residence country not recorded", _set("ch_residence_country", None)),
    ("Residence canton not recorded", _set("ch_residence_canton", "BE")),
    ("Tax at source not recorded", _set("ch_qst_subject", None)),
    ("Tax-at-source canton not recorded", _set("ch_qst_canton", None)),
    ("A0N used", _set("ch_qst_tariff_code", None)),
    ("Children not recorded", _set("ch_children_count", None)),
    ("Church tax not recorded", _set("ch_church_tax", None)),
    ("Compensation-office admin cost not calculated", _status("comp", "RETIRED")),
    ("BVG not calculated: date of birth not recorded", lambda db, w: setattr(w.employee, "date_of_birth", None)),
    ("UVG not calculated", _set("ch_uvg_risk_class", "Z9")),
])
def test_each_former_gap_falls_back_or_is_skipped_with_a_note(db, world, note, mutate):
    mutate(db, world)
    db.commit()
    out = _resolve(db, world)
    assert out["ready"] is True, out["blocked"]
    assert any(note in n for n in out["inputs"]["derivedNotes"]), out["inputs"]["derivedNotes"]


def test_no_profile_uses_the_facts_on_the_employee_record(db, world):
    _no_profile(db, world)
    world.employee.compliance_fields = {"ch_work_canton": "ch-zh", "ch_nationality": "FR", "ch_permit_type": "B",
                                        "ch_residence_country": "CH", "ch_residence_canton": "CH-GE"}
    db.commit()
    out = _resolve(db, world)
    assert out["ready"] is True, out["blocked"]
    facts = out["inputs"]["effectiveFacts"]
    assert (facts["ch_work_canton"], facts["ch_residence_canton"]) == ("CH-ZH", "CH-GE")
    # a foreign B-permit holder is taxed at source in the residence canton on A0N
    assert out["inputs"]["qstSubject"] == "YES" and out["inputs"]["cantons"]["qst"] == "CH-GE"
    assert out["inputs"]["qst"]["tariffCode"] == "A" and out["inputs"]["qst"]["children"] == 0


@pytest.mark.parametrize("nationality, permit, expected", [
    ("CH", None, "NO"), ("FR", "C", "NO"), (None, None, "NO"), ("FR", "B", "YES"), ("DE", "G", "YES"), ("IT", None, "YES"),
])
def test_tax_at_source_rule_from_nationality_and_permit(nationality, permit, expected):
    from app.modules.payroll.switzerland_service import ch_qst_subject_by_rule

    assert ch_qst_subject_by_rule(nationality, permit) == expected


def test_imported_file_in_force_wins_and_otherwise_the_estv_tariff_in_code_is_used(db, world):
    # An ACTIVE imported file of the QST canton in force on the date is used as before.
    out = _resolve(db, world)
    assert out["inputs"]["qst"]["tariffFileId"] == world.tariff.id and out["inputs"]["qst"]["builtinTariff"] is None
    # Without one (wrong canton, superseded, not started, ended) ESTV's 2026 tariff held in code is used: no block.
    for mutate in (dict(canton="CH-VD"), dict(status="SUPERSEDED"), dict(effective_from=date(2026, 4, 1)),
                   dict(effective_to=date(2026, 2, 28))):
        for key, value in mutate.items():
            setattr(world.tariff, key, value)
        db.commit()
        out = _resolve(db, world)
        assert out["ready"] is True, mutate
        assert out["inputs"]["qst"]["builtinTariff"] == "ESTV:2026:CH-GE" and out["inputs"]["qst"]["tariffFileId"] is None
        world.tariff.canton, world.tariff.status = "CH-GE", "ACTIVE"
        world.tariff.effective_from, world.tariff.effective_to = date(2026, 1, 1), date(2026, 12, 31)
        db.commit()
    # 2027: no 2027 tariffs in code yet, so the 2026 ESTV tariff carries forward.
    assert _resolve(db, world, on=date(2027, 1, 31))["inputs"]["qst"]["builtinTariff"] == "ESTV:2026:CH-GE"


def test_tariff_file_must_be_the_qst_cantons_own_and_in_force(db, world, monkeypatch):
    """Without ESTV tariffs in code (a year before any is built in), the imported-file rules apply unchanged."""
    from app.modules.payroll.engine.jurisdictions.switzerland import qst_tariffs

    monkeypatch.setattr(qst_tariffs, "latest_year", lambda year: None)
    world.tariff.canton = "CH-VD"
    db.commit()
    out = _resolve(db, world)
    assert _keys(out) == ["ch_qst_tariff_file"] and "belongs to CH-VD" in out["blocked"][0]["reason"]
    world.tariff.canton, world.tariff.effective_from = "CH-GE", date(2026, 4, 1)      # not started yet: blocks
    db.commit()
    assert "not in force" in _resolve(db, world)["blocked"][0]["reason"]
    # An ENDED file is carried forward (Group A, 2026-12-09) instead of blocking.
    world.tariff.effective_from, world.tariff.effective_to = date(2026, 1, 1), date(2026, 2, 28)
    db.commit()
    out = _resolve(db, world)
    assert out["ready"] is True and out["inputs"]["qst"]["tariffFileId"] == world.tariff.id


def _dated_scheme(db, org_id, scheme_type, code, rules, effective_from, effective_to=None, version="1.0"):
    from app.modules.payroll.models import ChSchemeProfile

    s = ChSchemeProfile(organization_id=org_id, scheme_type=scheme_type, scheme_code=code, name=f"TEST {code}",
                        rules=rules, version=version, status="LIVE", effective_from=effective_from,
                        effective_to=effective_to)
    db.add(s)
    db.flush()
    return s


def _assign_2026_only_schemes(db, w):
    """LIVE schemes (and the employer profile version) are immutable, so the year-dated versions are separate rows
    assigned on the worker profile in place of the open ones (the same resolver serves the employer's schemes)."""
    end = date(2026, 12, 31)
    w.uvg26 = _dated_scheme(db, w.org.id, "UVG_POLICY", "UVG-26", {"insurer": "T", "risk_classes": [{"code": "A1"}]},
                            date(2026, 1, 1), end)
    w.bvg26 = _dated_scheme(db, w.org.id, "BVG_PLAN", "BVG-26", {"bands": []}, date(2026, 1, 1), end)
    w.profile.ch_uvg_policy_scheme_id, w.profile.ch_bvg_plan_scheme_id = w.uvg26.id, w.bvg26.id
    db.commit()


def test_2027_carries_ended_packs_schemes_and_tariff_file_forward(db, world):
    """Group A carry-forward (owner decision 2026-12-09): on a 2027 date with every pack, the schemes and the tariff
    file dated to 31 December 2026, the worker still resolves with last year's items instead of blocking."""
    _assign_2026_only_schemes(db, world)
    out = _resolve(db, world, on=date(2027, 1, 31))
    assert out["ready"] is True and out["blocked"] == []
    i = out["inputs"]
    assert i["federalPack"]["id"] == world.federal.id and i["workCantonPack"]["id"] == world.zh.id
    assert i["qst"]["builtinTariff"] == "ESTV:2026:CH-GE"          # the ended imported file yields to ESTV in code
    assert i["schemes"]["UVG_POLICY"] == world.uvg26.id
    assert i["schemes"]["BVG_PLAN"] == world.bvg26.id


def test_a_newer_live_scheme_version_in_force_wins_over_the_ended_one(db, world):
    _assign_2026_only_schemes(db, world)
    newer = _dated_scheme(db, world.org.id, "UVG_POLICY", "UVG-26", {"insurer": "T", "risk_classes": [{"code": "A1"}]},
                          date(2027, 1, 1), version="2.0")
    db.commit()
    out = _resolve(db, world, on=date(2027, 1, 31))
    assert out["ready"] is True and out["inputs"]["schemes"]["UVG_POLICY"] == newer.id
    # A scheme that has not started yet on the date is not used: UVG is skipped and listed (2026-12-10).
    later = _dated_scheme(db, world.org.id, "UVG_POLICY", "UVG-LATER", {"insurer": "T", "risk_classes": [{"code": "A1"}]},
                          date(2026, 6, 1))
    world.profile.ch_uvg_policy_scheme_id = later.id
    db.commit()
    out = _resolve(db, world)
    assert out["ready"] is True and out["inputs"]["uvgSkipReason"]


def test_bvg_and_ktg_are_only_required_when_they_apply(db, world):
    world.employee.ctc = Decimal("20000")                   # below the entry threshold
    world.profile.ch_bvg_plan_scheme_id = None
    world.profile.ch_ktg_policy_scheme_id = None
    db.commit()
    out = _resolve(db, world)
    assert out["ready"] is True and out["inputs"]["bvgEligible"] is False
    assert "ch_bvg" not in out["inputs"]["taxability"] and "ch_ktg" not in out["inputs"]["taxability"]
    world.employee.ctc, world.employee.date_of_birth = Decimal("96000"), date(2009, 6, 1)   # turns 17 in 2026
    db.commit()
    assert _resolve(db, world)["inputs"]["bvgEligible"] is False


def test_qst_facts_are_not_required_when_not_liable(db, world):
    p = world.profile
    p.ch_qst_subject, p.ch_qst_canton, p.ch_qst_tariff_code, p.ch_children_count, p.ch_church_tax = (
        "NO", None, None, None, None)
    world.ge.status = "Draft"
    db.commit()
    out = _resolve(db, world)
    assert out["ready"] is True and out["inputs"]["qst"] is None and "ch_qst" not in out["inputs"]["taxability"]


# ── canton independence ─────────────────────────────────────────────────

def test_work_residence_and_qst_cantons_resolve_independently(db, world):
    world.zh.status = "Draft"                               # only the WORK canton's pack is missing
    db.commit()
    assert _keys(_resolve(db, world)) == ["ch_work_canton_pack"]
    world.zh.status, world.be.status = "Active", "Draft"    # residence pack is not a calculation input
    db.commit()
    assert _resolve(db, world)["ready"] is True
    world.ge.status = "Draft"                               # only the QST canton's pack is missing
    db.commit()
    assert _keys(_resolve(db, world)) == ["ch_qst_canton_pack"]


def test_a_missing_work_canton_takes_the_seat_canton_then_the_work_location_then_the_default(db, world):
    """Owner decision 2026-12-10: nothing blocks on the employer profile. Work canton: the employee's, else the
    employer's seat canton, else the employee's work location, else Zurich / the first canton with an Active pack."""
    from app.modules.payroll.models import ChEntityProfile, JurisdictionPack

    world.profile.ch_work_canton = None
    world.profile.ch_residence_canton = None
    world.employee.work_state = "Geneva"                    # the seat canton still comes first
    db.commit()
    out = _resolve(db, world)
    assert out["ready"] is True and out["inputs"]["cantons"]["work"] == "CH-ZH"      # the employer's seat canton
    db.query(ChEntityProfile).filter(ChEntityProfile.organization_id == world.org.id).update({"seat_canton": None})
    db.commit()
    out = _resolve(db, world)
    assert out["inputs"]["cantons"]["work"] == "CH-GE"      # the employee's work location, by canton name
    assert any("work location CH-GE" in n for n in out["inputs"]["derivedNotes"])
    world.employee.work_state = None
    db.commit()
    out = _resolve(db, world)
    assert out["inputs"]["cantons"]["work"] == "CH-ZH"      # the default canton with an Active pack
    assert any("default canton" in n for n in out["inputs"]["derivedNotes"])
    db.query(JurisdictionPack).filter(JurisdictionPack.jurisdiction_country == "CH",
                                      JurisdictionPack.jurisdiction_state.isnot(None)).update({"status": "Draft"})
    db.commit()
    assert "ch_work_canton" in _keys(_resolve(db, world))   # no canton pack is Active at all


def test_canton_from_text_and_the_default_canton(db, world):
    from app.modules.payroll import switzerland_service as svc

    assert [svc.ch_canton_from_text(v) for v in ("CH-BE", "be", "Bern", "zurich", "", None, "Texas")] == [
        "CH-BE", "CH-BE", "CH-BE", "CH-ZH", None, None, None]
    assert svc.ch_default_work_canton(db) == "CH-ZH"


def test_a_canton_pack_never_falls_back_to_the_federal_pack(db, world):
    world.zh.status = "Draft"
    db.commit()
    out = _resolve(db, world)
    assert out["inputs"]["workCantonPack"] is None and out["inputs"]["federalPack"]["id"] == world.federal.id


def test_cross_border_worker_needs_no_residence_canton(db, world):
    world.profile.ch_residence_country, world.profile.ch_residence_canton = "FR", None
    db.commit()
    assert _resolve(db, world)["ready"] is True


def test_resolver_is_read_only(db, world):
    from app.modules.payroll.models import PayrollYtdAccumulator, TaxConfigurationAudit

    before = (db.query(TaxConfigurationAudit).count(), db.query(PayrollYtdAccumulator).count())
    _resolve(db, world)
    assert not db.new and not db.dirty and not db.deleted
    assert (db.query(TaxConfigurationAudit).count(), db.query(PayrollYtdAccumulator).count()) == before


def test_ytd_reads_recorded_ch_totals(db, world):
    from app.modules.payroll.models import PayrollYtdAccumulator

    db.add(PayrollYtdAccumulator(employee_id=world.employee.id, tax_year="CH-CY-2026", tax_component="ch_qst",
                                 ytd_taxable_wages=Decimal("16000"), ytd_tax_withheld=Decimal("880")))
    db.add(PayrollYtdAccumulator(employee_id=world.employee.id, tax_year="CH-CY-2025", tax_component="ch_qst",
                                 ytd_taxable_wages=Decimal("1"), ytd_tax_withheld=Decimal("1")))
    db.commit()
    ytd = _resolve(db, world)["inputs"]["ytd"]
    assert ytd["ch_qst"] == {"wages": Decimal("16000"), "withheld": Decimal("880"), "recorded": True}


# ── qst_resolve (advisory) + rules_effective, over HTTP ─────────────────

@pytest.fixture()
def admin(organization):
    return SimpleNamespace(id=501, organization_id=organization.id, role="org_admin", is_active=True)


@pytest.mark.parametrize("facts, applicability", [
    ({"nationality": "CH", "residenceCountry": "CH"}, "NOT_SUBJECT"),
    ({"nationality": "DE", "residenceCountry": "CH", "permitType": "C"}, "NOT_SUBJECT"),
    ({"nationality": "DE", "residenceCountry": "CH", "permitType": "B"}, "SUBJECT"),
    ({"nationality": "DE", "residenceCountry": "CH", "permitType": "B", "maritalStatus": "MARRIED",
      "spouseSwissOrPermitC": True}, "NOT_SUBJECT"),
    ({"nationality": "DE", "residenceCountry": "CH", "permitType": "B", "maritalStatus": "MARRIED"},
     "REVIEW_REQUIRED"),
    ({"nationality": "FR", "residenceCountry": "FR", "permitType": "G"}, "REVIEW_REQUIRED"),
    ({"nationality": "ES", "residenceCountry": "ES"}, "SUBJECT"),
    ({"nationality": "DE"}, "UNDETERMINED"),
    ({"nationality": "DE", "residenceCountry": "CH"}, "UNDETERMINED"),
])
def test_qst_resolve_applicability_is_advisory(db, admin, facts, applicability):
    with _http(db, admin) as c:
        res = c.post("/api/payroll/switzerland/qst/resolve", json=facts)
    body = res.json()
    assert res.status_code == 200 and body["applicability"] == applicability and body["advisory"] is True


def test_qst_resolve_lists_required_and_missing_tariff_facts(db, admin):
    with _http(db, admin) as c:
        body = c.post("/api/payroll/switzerland/qst/resolve", json={
            "nationality": "IT", "residenceCountry": "CH", "permitType": "B", "maritalStatus": "MARRIED",
            "spouseSwissOrPermitC": False, "childrenCount": 2, "qstCanton": "CH-TI"}).json()
    assert body["applicability"] == "SUBJECT"
    assert body["requiredTariffFacts"] == ["qst_canton", "marital_status", "children_count", "church_tax",
                                           "spouse_employed"]
    assert body["missingFacts"] == ["church_tax", "spouse_employed"]
    assert body["model"] == {"value": "ANNUAL", "source": "reference list (S9) — no Active canton pack sets it",
                             "authoritative": False, "conflict": False}


def test_qst_model_prefers_the_active_canton_pack_and_flags_a_conflict(db, world, admin):
    world.ge.effective_from = date(2025, 1, 1)
    _pack(db, "CH-ZH", "CH-ZH-QST-TEST", {"ch_qst_model": (None, "ANNUAL")})    # ZH is a monthly-model canton
    world.zh.status = "Draft"
    db.commit()
    with _http(db, admin) as c:
        body = c.post("/api/payroll/switzerland/qst/resolve", json={
            "nationality": "DE", "residenceCountry": "ES", "qstCanton": "CH-ZH", "onDate": "2026-03-31"}).json()
    assert body["model"]["value"] == "ANNUAL" and body["model"]["authoritative"] is True
    assert body["model"]["conflict"] is True


def test_qst_resolve_rejects_unknown_fields_and_writes_nothing(db, admin):
    from app.modules.payroll.models import TaxConfigurationAudit

    with _http(db, admin) as c:
        assert c.post("/api/payroll/switzerland/qst/resolve", json={"qstSubject": "YES"}).status_code == 422
        assert c.post("/api/payroll/switzerland/qst/resolve", json={"qstCanton": "GE"}).json()["missingFacts"] \
            == ["nationality", "qst_canton", "residence_country"]
    assert db.query(TaxConfigurationAudit).count() == 0


def test_rules_effective_reports_what_is_in_force(db, world, admin):
    with _http(db, admin) as c:
        seat = c.get("/api/payroll/switzerland/rules/effective", params={"on": "2026-03-31"}).json()
        ge = c.get("/api/payroll/switzerland/rules/effective", params={"on": "2026-03-31", "canton": "CH-GE"}).json()
        assert c.get("/api/payroll/switzerland/rules/effective", params={"canton": "GE"}).status_code == 400
        later = c.get("/api/payroll/switzerland/rules/effective", params={"on": "2027-03-31"}).json()
    assert seat["canton"] == "CH-ZH" and seat["cantonPack"]["id"] == world.zh.id and seat["qstTariffFiles"] == []
    assert seat["federalPack"]["id"] == world.federal.id
    assert {s["id"] for s in seat["schemes"]} == {world.comp.id, world.fak.id, world.bvg.id, world.uvg.id, world.ktg.id}
    assert seat["taxability"]["ch_ahv"] == {"base_salary": True}
    assert ge["cantonPack"]["id"] == world.ge.id and [t["id"] for t in ge["qstTariffFiles"]] == [world.tariff.id]
    # Group A carry-forward: with no 2027 pack loaded, the packs that ended on 31 December 2026 keep applying.
    assert later["federalPack"]["id"] == world.federal.id and later["cantonPack"]["id"] == world.zh.id


def test_an_imported_full_tariff_code_resolves_without_separate_fields(db, world):
    """2026-12-09: the import / bulk edit record "A0N"; the panel records "A" + children + church tax. Both resolve."""
    world.profile.ch_qst_tariff_code, world.profile.ch_children_count, world.profile.ch_church_tax = "A0N", None, None
    db.commit()
    out = _resolve(db, world)
    assert out["ready"] is True, out["blocked"]
    q = out["inputs"]["qst"]
    assert (q["tariffCode"], q["children"], q["churchTax"]) == ("A", 0, False)



def test_an_unassigned_employee_uses_the_employers_only_live_policy_and_risk_class(db, world):
    """Owner decision 2026-12-09 (like the Netherlands' documented defaults): no BVG plan / UVG policy / risk class on
    the profile -> the employer's ONLY live plan / policy and the policy's ONLY risk class are used."""
    p = world.profile
    p.ch_bvg_plan_scheme_id, p.ch_uvg_policy_scheme_id, p.ch_uvg_risk_class = None, None, None
    db.commit()
    out = _resolve(db, world)
    assert out["ready"] is True, out["blocked"]
    assert out["inputs"]["schemes"]["UVG_POLICY"] == world.uvg.id and out["inputs"]["schemes"]["BVG_PLAN"] == world.bvg.id
    assert out["inputs"]["uvgRiskClass"] == "A1"


def test_with_two_live_policies_nothing_is_guessed(db, world):
    _scheme(db, world.org.id, "UVG_POLICY", "UVG-SECOND", {"insurer": "T", "risk_classes": [{"code": "A1"}]})
    world.profile.ch_uvg_policy_scheme_id = None
    db.commit()
    out = _resolve(db, world)                               # nothing guessed: UVG skipped and listed (2026-12-10)
    assert out["ready"] is True and out["inputs"]["schemes"]["UVG_POLICY"] is None and out["inputs"]["uvgSkipReason"]
