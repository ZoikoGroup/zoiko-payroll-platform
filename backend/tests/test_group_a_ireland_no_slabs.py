"""Group A fix, Step 1 (2026-12-04): Ireland's income tax never comes from TaxSlab rows.

ireland.py takes PAYE from the Revenue Payroll Notification (cut-off point and credits per
employee) plus the pack's rate keys (standard / higher rate, USC, PRSI). The live IE pack
(IR-PAYROLL-2026) therefore has rates but no tax slabs, and the shared readiness gate used to
refuse every Irish employee with "No statutory configuration found for 'tax slabs' (IE)".
"""
from datetime import date
from decimal import Decimal

import pytest

from app.modules.payroll import service
from app.modules.payroll.engine.countries import shared
from app.modules.payroll.models import ContributionRate, JurisdictionPack


def test_ireland_with_rates_and_no_slabs_is_ready():
    service._assert_jurisdiction_ready({}, [], "IE", 1)


def test_ireland_is_listed_with_the_other_no_slab_countries():
    assert "IE" in service._NO_TAX_SLAB_COUNTRIES
    assert {"CH", "NL"} <= set(service._NO_TAX_SLAB_COUNTRIES)


def test_a_slab_country_with_no_slabs_still_refuses():
    assert "SE" in shared._VALIDATION_ENABLED_COUNTRIES
    assert "SE" not in service._NO_TAX_SLAB_COUNTRIES
    with pytest.raises(shared.MissingComplianceConfigurationError):
        service._assert_jurisdiction_ready({}, [], "SE", 1)


def test_ireland_org_copied_from_a_rates_only_pack_resolves(db, organization):
    """The real shape: an Active IE pack with rates and no slabs, and an organisation that is
    not assigned (reads its own copy, seeded from that pack on first use)."""
    pack = JurisdictionPack(pack_id="IR-PAYROLL-2026", jurisdiction_country="IE", pack_type="tax",
                            version="1.0", status="Active", effective_from=date(2026, 1, 1),
                            effective_to=date(2026, 12, 31))
    db.add(pack)
    db.commit()
    db.add(ContributionRate(organization_id=None, jurisdiction_country="IE", jurisdiction_pack_id=pack.id,
                            component_key="ie_standard_rate_pct", label="PAYE standard rate",
                            employee_share="20%", employer_share="-", total="20%",
                            employee_rate_pct=Decimal("20.0000")))
    db.commit()

    rate_map, slabs, _canonical, _pack = service._resolve_effective_rate_inputs(
        db, organization.id, "IE", date(2026, 12, 31), org_opted_in=False)

    assert slabs == []
    assert "ie_standard_rate_pct" in rate_map


def _ie_pack(db):
    pack = JurisdictionPack(pack_id="IR-PAYROLL-2026", jurisdiction_country="IE", pack_type="tax",
                            version="1.0", status="Active", effective_from=date(2026, 1, 1),
                            effective_to=date(2026, 12, 31))
    db.add(pack)
    db.commit()
    db.add(ContributionRate(organization_id=None, jurisdiction_country="IE", jurisdiction_pack_id=pack.id,
                            component_key="ie_standard_rate_pct", label="PAYE standard rate",
                            employee_share="20%", employer_share="-", total="20%",
                            employee_rate_pct=Decimal("20.0000")))
    db.commit()
    return pack


def test_run_creation_guard_does_not_demand_tax_slabs_from_ireland(db, organization):
    """2026-12-09 production bug: the Ireland preview calculated every employee, but Confirm & Create failed with
    "No statutory configuration found for 'tax slabs' (IE)". create_payroll_run's up-front guard
    (check_jurisdiction_readiness) demanded slabs from every country; it now uses the same no-slab rule as the
    calculation's own gate, and the run's pay date."""
    from app.modules.payroll.schemas import PayrollRunCreate

    _ie_pack(db)
    out = service.check_jurisdiction_readiness(db, organization.id, "IE", payroll_date=date(2026, 12, 31))
    assert out["missingSlabs"] is False
    assert out["ready"] is (not out["missingKeys"])
    # The guard passes the run's pay date (create_payroll_run itself needs Postgres advisory locks, so it is
    # checked through its source here; the readiness answer above is what the guard acts on).
    import inspect
    src = inspect.getsource(service.create_payroll_run)
    assert 'payroll_date=getattr(data, "pay_date", None) or data.period_end' in src

