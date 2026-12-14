"""Group A (IE, SE, IT, CH, NZ), 2026-12-04: keep calculating like Group C instead of blocking.

A. No Active pack covers the date (a new year's pack not loaded yet): the most recent Active
   pack that has already ended is carried forward, with the rows in force on its last day.
B. A required value (or the tax brackets) is missing from what the calculation resolved:
   it is taken from the newest Active pack that has it.
Values no pack has ever held still block, and countries outside Group A are unchanged.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.modules.payroll import service, switzerland_service
from app.modules.payroll.engine import tax_resolver
from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError
from app.modules.payroll.engine.fallback_registry import get_required_parameter_keys
from app.modules.payroll.models import ContributionRate, JurisdictionPack, TaxSlab

Y26 = (date(2026, 1, 1), date(2026, 12, 31))
Y27 = (date(2027, 1, 1), date(2027, 12, 31))


def _pack(db, country, pack_id, window, status="Active", state=None):
    pack = JurisdictionPack(pack_id=pack_id, jurisdiction_country=country, jurisdiction_state=state,
                            pack_type="tax", version="1.0", status=status,
                            effective_from=window[0], effective_to=window[1])
    db.add(pack)
    db.commit()
    return pack


def _rate(db, country, key, side, value, pack=None, org_id=None, row_window=(None, None)):
    pct = Decimal(str(value))
    row = ContributionRate(
        organization_id=org_id, jurisdiction_country=country,
        jurisdiction_pack_id=pack.id if pack is not None else None,
        component_key=key, label=key, employee_share="-", employer_share="-", total="-",
        employee_rate_pct=pct if side == "employee" else None,
        employer_rate_pct=pct if side == "employer" else None,
        flat_amount=pct if side is None else None,
        effective_from=row_window[0], effective_to=row_window[1])
    db.add(row)
    db.commit()
    return row


def _slab(db, country, pack=None, org_id=None):
    db.add(TaxSlab(organization_id=org_id, jurisdiction_country=country,
                   jurisdiction_pack_id=pack.id if pack is not None else None,
                   min_amount=Decimal("0"), max_amount=None, rate_pct=Decimal("30"),
                   rate_label="30%", tax_formula="30%", rule_type="MARGINAL_RATE", sort_order=1))
    db.commit()


def _all_required(db, country, pack=None, org_id=None, skip=(), value=1):
    for req in get_required_parameter_keys(country):
        if req["key"] not in skip:
            _rate(db, country, req["key"], req["side"], value, pack=pack, org_id=org_id)


# ── A. carry forward the last pack ────────────────────────────────────────────

def test_ended_pack_is_carried_forward_with_its_last_day_rows(db):
    pack = _pack(db, "IE", "IR-PAYROLL-2026", Y26)
    _rate(db, "IE", "ie_standard_rate_pct", "employee", 20, pack=pack)
    _rate(db, "IE", "ie_windowed", None, 5, pack=pack, row_window=(date(2026, 7, 1), date(2026, 12, 31)))

    rates, _slabs, found = tax_resolver.resolve_tax_configuration(db, "IE", payroll_date=date(2027, 1, 15))

    assert found is not None and found.id == pack.id
    assert {r.component_key for r in rates} == {"ie_standard_rate_pct", "ie_windowed"}


def test_the_newest_ended_pack_wins_and_drafts_are_never_used(db):
    _pack(db, "NZ", "NZ-2025-26", (date(2025, 4, 1), date(2026, 3, 31)))
    newest = _pack(db, "NZ", "NZ-2026-27", (date(2026, 4, 1), date(2027, 3, 31)))
    _pack(db, "NZ", "NZ-2027-28-DRAFT", (date(2027, 4, 1), date(2028, 3, 31)), status="Draft")

    assert tax_resolver._find_active_tax_pack(db, "NZ", None, None, date(2027, 5, 1)).id == newest.id


def test_a_pack_in_force_is_still_preferred(db):
    _pack(db, "SE", "SE-2026", Y26)
    se27 = _pack(db, "SE", "SE-2027", Y27)

    assert tax_resolver._find_active_tax_pack(db, "SE", None, None, date(2027, 2, 1)).id == se27.id


def test_countries_outside_group_a_are_not_carried_forward(db):
    _pack(db, "DE", "DE-2026", Y26)
    _pack(db, "ES", "ES-2026", Y26)          # JP and SG joined carry-forward on 2026-12-13, ZA and HK on 2026-12-14; ES has not

    assert tax_resolver._find_active_tax_pack(db, "DE", None, None, date(2027, 1, 15)) is None
    assert tax_resolver._find_active_tax_pack(db, "ES", None, None, date(2027, 1, 15)) is None


def test_swiss_federal_and_canton_packs_carry_forward(db):
    federal = _pack(db, "CH", "CH-PAYROLL-2026", Y26)
    canton = _pack(db, "CH", "CH-ZH-PAYROLL-2026", Y26, state="CH-ZH")
    _rate(db, "CH", "ch_ahv", "employee", Decimal("5.3"), pack=federal,
          row_window=(date(2026, 1, 1), date(2026, 12, 31)))
    on = date(2027, 1, 15)

    assert switzerland_service._active_pack(db, None, on).id == federal.id
    assert switzerland_service._active_pack(db, "CH-ZH", on).id == canton.id
    assert "ch_ahv" in switzerland_service._pack_params(db, federal, on)


# ── B. fill missing values from the newest pack that has them ────────────────

def test_incomplete_new_year_pack_takes_missing_values_from_last_year(db, organization):
    """Sweden on the live DB: the 2027 pack is Active without the 8 employer rates."""
    required = get_required_parameter_keys("SE")
    missing = [r["key"] for r in required][:8]
    se26 = _pack(db, "SE", "SE-PAYROLL-2026", Y26)
    _all_required(db, "SE", pack=se26, value=2)
    _slab(db, "SE", pack=se26)
    se27 = _pack(db, "SE", "SE-PAYROLL-2027", Y27)
    _all_required(db, "SE", pack=se27, skip=missing, value=3)
    _slab(db, "SE", pack=se27)

    rate_map, slabs, _c, pack = service._resolve_effective_rate_inputs(
        db, organization.id, "SE", date(2027, 1, 25), org_opted_in=True)

    assert pack.id == se27.id and slabs
    for key in missing:
        assert rate_map[key].jurisdiction_pack_id == se26.id, key
    kept = next(r["key"] for r in required if r["key"] not in missing)
    assert rate_map[kept].jurisdiction_pack_id == se27.id          # the 2027 values still win


def test_stale_org_copy_takes_keys_added_to_the_pack_later(db, organization):
    """Italy on the live DB: the organisation's own copy misses two keys the pack has."""
    skip = ("it_detrazione_min_permanent", "it_fis_small_employer")
    pack = _pack(db, "IT", "IT-PAYROLL-2026", (date(2026, 1, 1), None))
    _all_required(db, "IT", pack=pack)
    _slab(db, "IT", pack=pack)
    _all_required(db, "IT", org_id=organization.id, skip=skip)
    _slab(db, "IT", org_id=organization.id)

    rate_map, _slabs, _c, _p = service._resolve_effective_rate_inputs(
        db, organization.id, "IT", date(2026, 12, 31), org_opted_in=False)

    for key in skip:
        assert rate_map[key].jurisdiction_pack_id == pack.id


def test_missing_tax_brackets_come_from_the_newest_pack_with_brackets(db, organization):
    pack = _pack(db, "NZ", "NZ-PAYROLL-2026-27", (date(2026, 4, 1), date(2027, 3, 31)))
    _slab(db, "NZ", pack=pack)
    _rate(db, "NZ", "nz_acc_levy", "employee", Decimal("1.6"), org_id=organization.id)

    _rm, slabs, _c, _p = service._resolve_effective_rate_inputs(
        db, organization.id, "NZ", date(2026, 12, 31), org_opted_in=False)

    assert slabs and slabs[0].jurisdiction_pack_id == pack.id


def test_a_value_no_pack_has_ever_held_still_blocks(db, organization):
    # a MANDATORY (withholding) key: employer-only keys are skipped since 2026-12-06 (component skip)
    key = "se_sink"
    se26 = _pack(db, "SE", "SE-PAYROLL-2026", Y26)
    _all_required(db, "SE", pack=se26, skip=(key,))
    _slab(db, "SE", pack=se26)

    with pytest.raises(MissingComplianceConfigurationError) as exc:
        service._resolve_effective_rate_inputs(db, organization.id, "SE", date(2026, 6, 25), org_opted_in=True)
    assert exc.value.key == key


def test_gap_fill_never_touches_countries_outside_group_a():
    rate_map, slabs = {}, []
    assert service._fill_group_a_gaps(None, "IN", rate_map, slabs, date(2026, 6, 1), 1) == (rate_map, slabs)
    assert service._fill_group_a_gaps(None, "ES", rate_map, slabs, date(2026, 6, 1), 1) == (rate_map, slabs)


def test_south_africa_and_hong_kong_carry_their_tax_year_pack_forward(db):
    # Skip-and-continue (2026-12-14): ZA's tax year ends 28 Feb, HK's year of assessment 31 Mar.
    za = _pack(db, "ZA", "ZA-2026", (date(2026, 3, 1), date(2027, 2, 28)))
    hk = _pack(db, "HK", "HK-2026", (date(2026, 4, 1), date(2027, 3, 31)))
    assert tax_resolver._find_active_tax_pack(db, "ZA", None, None, date(2027, 3, 31)).id == za.id
    assert tax_resolver._find_active_tax_pack(db, "HK", None, None, date(2027, 4, 30)).id == hk.id


def test_a_past_south_africa_month_still_uses_the_superseded_version_in_force_then(db):
    old = _pack(db, "ZA", "ZA-2025", (date(2025, 3, 1), date(2026, 2, 28)), status="Superseded")
    _pack(db, "ZA", "ZA-2026", (date(2026, 3, 1), date(2027, 2, 28)))
    assert tax_resolver._find_active_tax_pack(db, "ZA", None, None, date(2025, 9, 30)).id == old.id
