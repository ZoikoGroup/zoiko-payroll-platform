"""A new UAE pack version that starts later than a past pay period, with the old version Superseded, must not leave that past period with 'no statutory
configuration found for active statutory pack'. Lazy app.* imports (tests/conftest.py)."""
from datetime import date


def _setup(db, new_from):
    from app.modules.payroll.models import JurisdictionPack
    from app.modules.payroll.schemas import JurisdictionPackUpsert
    from app.modules.payroll import service
    from scripts.seed_uae_canonical_pack import seed_uae_pack

    v1 = seed_uae_pack(db)
    v1.status = "Active"
    db.commit()
    data = JurisdictionPackUpsert(packId=v1.pack_id, version="1.1", jurisdictionCountry="AE", packType="tax", status="Draft",
                                  effectiveFrom=new_from, taxYear="2026", currency="AED")
    v2 = service.upsert_jurisdiction_pack(db, data, actor_id=1)
    v1 = db.get(JurisdictionPack, v1.id)
    v1.status = "Superseded"
    v2.status = "Active"
    db.commit()
    return v1, v2


def _resolve(db, on):
    from app.modules.payroll.engine.tax_resolver import resolve_tax_configuration

    rates, slabs, pack = resolve_tax_configuration(db, "AE", payroll_date=on)
    return pack, rates


def test_past_period_before_the_new_version_starts_still_resolves(db):
    v1, v2 = _setup(db, date(2026, 12, 1))
    pack, rates = _resolve(db, date(2026, 8, 31))
    assert pack is not None and pack.id == v1.id and rates          # the version in force then, not 'no pack'
    pack, rates = _resolve(db, date(2026, 12, 15))
    assert pack.id == v2.id and rates                              # from its start date the new version applies


def test_same_start_new_version_resolves_everywhere(db):
    v1, v2 = _setup(db, date(2026, 1, 1))
    pack, rates = _resolve(db, date(2026, 8, 31))
    assert pack.id == v2.id and rates


def test_gcc_readiness_message_names_the_version_and_the_later_start(db):
    from types import SimpleNamespace
    from app.modules.payroll import readiness as r
    from app.modules.payroll.models import ContributionRate

    v1, v2 = _setup(db, date(2026, 12, 1))
    v1.status, v1.effective_to = "Active", date(2026, 11, 30)          # the old version is still in force until the new one starts
    db.add(ContributionRate(jurisdiction_pack_id=v2.id, organization_id=None, component_key="ae_gcc_sa", label="GCC SA", employee_share=0, employer_share=0,
                            total=0, employee_rate_pct=9, employer_rate_pct=9, jurisdiction_country="AE"))
    db.commit()
    ctx = r.Ctx(db=db, org_id=1, country="AE", period_start=date(2026, 8, 1), period_end=date(2026, 8, 31), pay_date=date(2026, 8, 31),
                emp=SimpleNamespace(compliance_fields={"nationality_category": "GCC_NATIONAL", "gcc_country": "SA"}))
    msg = r._ae_gcc_row(ctx)
    assert msg and v1.pack_id in msg and "v1.0" in msg and "Version 1.1" in msg and "2026-12-01" in msg, msg
