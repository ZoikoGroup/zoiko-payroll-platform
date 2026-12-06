"""Group A, 2026-12-05 (owner decisions): document values instead of blocks, always shown as a row warning.

- New Zealand: an organisation copy made before the text-setting fix holds empty settings; payroll takes them from the pack.
- Italy: no recorded opening balances -> zero, with a warning on the preview row.
Swiss (QST model, federal-minimum family allowance) and NZ (documented annualisation) fallbacks are covered next to their
engines (test_switzerland_resolver, test_switzerland_fak_floor_absence, test_nz_engine*). Synthetic data only."""
from datetime import date

from app.modules.payroll import service
from app.modules.payroll.models import ContributionRate, JurisdictionPack
from tests.test_italy_service_integration import _employee as _it_employee, italy_org  # noqa: F401  (fixture)


def _nz_pack(db):
    pack = JurisdictionPack(pack_id="NZ-PAYROLL-2026-27", jurisdiction_country="NZ", pack_type="tax", version="1.0",
                            status="Active", effective_from=date(2026, 4, 1), effective_to=date(2027, 3, 31))
    db.add(pack)
    db.commit()
    return pack


def _rate(db, org_id, pack, key, text=None):
    db.add(ContributionRate(organization_id=org_id, jurisdiction_country="NZ",
                            jurisdiction_pack_id=pack.id if pack is not None else None,
                            component_key=key, label=key, employee_share="-", employer_share="-", total="-",
                            text_value=text))
    db.commit()


def test_empty_settings_in_an_old_organisation_copy_come_from_the_pack(db, organization):
    pack = _nz_pack(db)
    _rate(db, None, pack, "nz_paye_rounding", "NEAREST_CENT_HALF_UP")
    _rate(db, organization.id, pack, "nz_paye_rounding", None)          # the copy lost the text setting

    rate_map = {r.component_key: r for r in db.query(ContributionRate)
                .filter(ContributionRate.organization_id == organization.id).all()}
    filled, _slabs = service._fill_group_a_gaps(db, "NZ", rate_map, [object()], date(2026, 11, 30), organization.id)

    assert filled["nz_paye_rounding"].text_value == "NEAREST_CENT_HALF_UP"
    assert filled["nz_paye_rounding"].organization_id is None


def test_a_pack_row_with_no_value_is_left_alone(db, organization):
    pack = _nz_pack(db)
    _rate(db, None, pack, "nz_filing_payload_version", None)            # genuinely empty in the pack itself
    rate_map = {r.component_key: r for r in db.query(ContributionRate).all()}

    filled, _slabs = service._fill_group_a_gaps(db, "NZ", rate_map, [object()], date(2026, 11, 30), organization.id)

    assert filled is rate_map or filled == rate_map


def test_italy_preview_row_shows_the_zero_opening_balance_warning(db, italy_org):  # noqa: F811
    emp = _it_employee(db, italy_org)

    row = service.preview_payroll_run(db, italy_org.id, [emp.id], "IT", date(2026, 3, 1), date(2026, 3, 31),
                                      pay_date=date(2026, 3, 31))["employees"][0]

    assert not row.get("blocked"), row.get("blockedReasonMessage")
    assert any("Opening balances" in w and "taken as zero" in w for w in row["warnings"])
