"""Org-level 'Company setup' items, once saved, never come back because a later period or a NEW payroll run was started. They are stored per
organisation and effective-dated (no run id, no per-period key, no cache): a record with no end date covers every later pay date. The only way a
card returns is the data's own dates (a record that starts after, or ends before, the pay date). Lazy app.* imports."""
from datetime import date, timedelta

PERIODS = [(date(2026, 3, 1), date(2026, 3, 31)), (date(2026, 12, 1), date(2026, 12, 31)), (date(2027, 6, 1), date(2027, 6, 30)),
           (date(2028, 1, 1), date(2028, 1, 31))]


def _org_keys(db, org, country, period):
    from app.modules.payroll import readiness

    out = readiness.payroll_readiness(db, org.id, country, period, pay_date=period[1])
    return {f["key"] for f in out["org"]}


def _new_run(db, org, period):
    from app.modules.payroll.models import PayrollRun

    db.add(PayrollRun(organization_id=org.id, period_label=period[0].isoformat(), period_start=period[0], period_end=period[1], pay_date=period[1]))
    db.commit()


def test_za_registration_saved_once_stays_cleared_for_every_later_period_and_new_run(db, organization):
    from app.modules.payroll.models import PayrollZaEmployerRegistration as R

    assert "za.org.employer_registration" in _org_keys(db, organization, "ZA", PERIODS[1])
    db.add(R(organization_id=organization.id, effective_from=date(2026, 1, 1), paye_reference="7000000000", uif_reference="U000000000",
             sdl_reference="L000000000", sdl_liable=True, eti_registered=False, status="ACTIVE"))
    db.commit()
    for period in PERIODS:
        _new_run(db, organization, period)
        assert "za.org.employer_registration" not in _org_keys(db, organization, "ZA", period), period


def test_jp_registration_saved_once_stays_cleared_for_every_later_period_and_new_run(db, organization):
    from app.modules.payroll.models import PayrollJpEmployerRegistration as R

    assert "jp.org.employer_registration" in _org_keys(db, organization, "JP", PERIODS[1])
    db.add(R(organization_id=organization.id, effective_from=date(2026, 1, 1), health_insurer_type="KYOKAI_KENPO", health_insurer_prefecture="13",
             ei_industry_class="GENERAL", withholding_payer_status="STANDARD", status="ACTIVE"))
    db.commit()
    for period in PERIODS:
        _new_run(db, organization, period)
        assert "jp.org.employer_registration" not in _org_keys(db, organization, "JP", period), period


def test_fr_establishment_rates_saved_once_stay_cleared_for_every_later_period_and_new_run(db, organization):
    from app.modules.payroll.models import FranceEstablishmentRatePack as P, PayrollEmployee
    from decimal import Decimal

    db.add(PayrollEmployee(organization_id=organization.id, employee_code="FR1", name="Fr 1", country_code="FR", status="Active",
                           date_of_joining=date(2020, 1, 1), compliance_fields={}))
    db.commit()
    assert "fr.org.establishment_rates" in _org_keys(db, organization, "FR", PERIODS[1])
    db.add(P(organization_id=organization.id, siret="12345678901234", commune_insee="45234", at_mp_rate_pct=Decimal("1.5"), vm_rate_pct=Decimal("0"),
             vm_threshold_applies=False, fnal_class="UNDER_50", cfp_class="UNDER_11", effective_from=date(2026, 1, 1)))
    db.commit()
    for period in PERIODS:
        _new_run(db, organization, period)
        assert "fr.org.establishment_rates" not in _org_keys(db, organization, "FR", period), period


def test_the_only_way_the_card_returns_is_the_records_own_dates(db, organization):
    """Pinned so nobody mistakes it for a persistence bug: a registration that starts later than the pay date does not cover it."""
    from app.modules.payroll.models import PayrollZaEmployerRegistration as R

    db.add(R(organization_id=organization.id, effective_from=date(2026, 12, 1), paye_reference="7000000000", uif_reference="U000000000",
             sdl_reference="L000000000", sdl_liable=True, eti_registered=False, status="ACTIVE"))
    db.commit()
    assert "za.org.employer_registration" in _org_keys(db, organization, "ZA", PERIODS[0])            # March 2026: not yet registered
    assert "za.org.employer_registration" not in _org_keys(db, organization, "ZA", PERIODS[1])        # December 2026 onward: covered
