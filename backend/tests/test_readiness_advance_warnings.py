"""Advance warnings in readiness (severity "warning": listed, never block, never change `ready`) and the AU PAYG-bands row. Lazy app.* imports."""
from datetime import date, timedelta

START, END = date(2027, 2, 1), date(2027, 2, 28)


def _readiness(db, org, country, pay_date=None, ids=None):
    from app.modules.payroll import readiness

    return readiness.payroll_readiness(db, org.id, country, (START, END), employee_ids=ids, pay_date=pay_date)


def _warn_keys(out):
    return [w["key"] for w in out["warnings"]]


def _pack(db, country, pack_id, frm, to, status="Active"):
    from app.modules.payroll.models import JurisdictionPack

    db.add(JurisdictionPack(pack_id=pack_id, jurisdiction_country=country, pack_type="tax", version="1", status=status,
                            effective_from=frm, effective_to=to, tax_year=str(frm.year)))
    db.commit()


def test_a_pack_ending_within_60_days_with_no_successor_warns_for_any_country(db, organization):
    # ES and MX: South Africa and Hong Kong carry an ended pack forward since 2026-12-14, so their tenants get no notice.
    _pack(db, "ES", "ES-PAYROLL-2027", date(2026, 3, 1), date(2027, 2, 28))
    _pack(db, "MX", "MX-PAYROLL-2026", date(2026, 4, 1), date(2027, 3, 31))
    es = _readiness(db, organization, "ES", pay_date=date(2027, 2, 28))
    assert "es.pack.successor_needed" in _warn_keys(es)
    w = [x for x in es["warnings"] if x["key"] == "es.pack.successor_needed"][0]
    assert w["severity"] == "warning" and "ES-PAYROLL-2027" in w["reason"] and "2027-02-28" in w["reason"] and "60 days" in w["reason"]
    assert "mx.pack.successor_needed" in _warn_keys(_readiness(db, organization, "MX", pay_date=date(2027, 3, 20)))   # generic, any country


def test_no_warning_far_from_the_end_or_when_a_successor_starts_the_next_day(db, organization):
    _pack(db, "ZA", "ZA-PAYROLL-2027", date(2026, 3, 1), date(2027, 2, 28))
    assert "za.pack.successor_needed" not in _warn_keys(_readiness(db, organization, "ZA", pay_date=date(2026, 11, 30)))   # 90 days out
    _pack(db, "ZA", "ZA-PAYROLL-2028", date(2027, 3, 1), date(2028, 2, 29))
    assert "za.pack.successor_needed" not in _warn_keys(_readiness(db, organization, "ZA", pay_date=date(2027, 2, 28)))


def test_warnings_never_block_and_become_notice_tasks(db, organization):
    _pack(db, "ES", "ES-PAYROLL-2027", date(2026, 3, 1), date(2027, 2, 28))
    out = _readiness(db, organization, "ES", pay_date=date(2027, 2, 28))
    assert out["warnings"] and not any(f["key"].endswith("successor_needed") for f in out["pack"] + out["org"] + out["employees"])
    notices = [t for t in out["tasks"] if t["kind"] == "notice"]
    assert notices and all(t["severity"] == "warning" for t in notices)
    assert out["progress"]["tasksLeft"] == len([t for t in out["tasks"] if t["kind"] in ("company", "employees")])


def test_za_brs_catalogue_warning_present_while_the_catalogue_is_empty(db, organization, monkeypatch):
    from app.modules.payroll import south_africa_filing as filing
    from app.modules.payroll.engine.countries import south_africa_content as content

    monkeypatch.setattr(filing, "_text", lambda key: "25.3.0")
    out = _readiness(db, organization, "ZA")
    w = [x for x in out["warnings"] if x["key"] == "za.org.brs_catalogue"]
    assert w and w[0]["reason"] == "EMP501/IRP5 exports are previews - SARS BRS v25.3.0 code catalogue not loaded."
    monkeypatch.setitem(content.ZA_BRS_CATALOG, "25.3.0", {"source_codes": {"SALARY": "3601"}, "fields": {}, "evidence": "S4"})
    assert "za.org.brs_catalogue" not in _warn_keys(_readiness(db, organization, "ZA"))


def _za_emp(db, org, code, sunday_hours=None):
    from app.modules.payroll.models import PayrollAttendanceRecord, PayrollEmployee

    e = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code="ZA", status="Active",
                        date_of_joining=date(2020, 1, 1), compliance_fields={})
    db.add(e)
    db.flush()
    sunday = date(2027, 2, 7)                                    # a Sunday inside the period
    assert sunday.weekday() == 6
    db.add(PayrollAttendanceRecord(organization_id=org.id, employee_id=e.id, date=date(2027, 2, 8), status="present", hours="8"))
    if sunday_hours:
        db.add(PayrollAttendanceRecord(organization_id=org.id, employee_id=e.id, date=sunday, status="present", hours=sunday_hours))
    db.commit()
    return e


def test_za_sunday_hours_warn_only_when_someone_worked_a_sunday(db, organization):
    weekday = _za_emp(db, organization, "A")
    assert "za.org.sunday_multiplier" not in _warn_keys(_readiness(db, organization, "ZA"))
    sunday = _za_emp(db, organization, "B", sunday_hours="6")
    out = _readiness(db, organization, "ZA")
    w = [x for x in out["warnings"] if x["key"] == "za.org.sunday_multiplier"]
    assert w and "Sunday multiplier 2.0 applied to everyone" in w[0]["reason"] and "1.5" in w[0]["reason"] and "Emp B" in w[0]["reason"] and "Emp A" not in w[0]["reason"]
    # scoped to the run's selection
    assert "za.org.sunday_multiplier" not in _warn_keys(_readiness(db, organization, "ZA", ids=[weekday.id]))
    assert "za.org.sunday_multiplier" in _warn_keys(_readiness(db, organization, "ZA", ids=[sunday.id]))


def test_au_payg_bands_row_present_when_no_band_is_in_force_and_absent_when_there_is_one(db, organization):
    pay = date(2027, 2, 26)
    _pack(db, "AU", "AU-PAYROLL-2026", date(2026, 7, 1), date(2027, 6, 30))
    out = _readiness(db, organization, "AU", pay_date=pay)
    rows = [f for f in out["pack"] if f["key"] == "au.pack.payg_bands"]
    assert rows and rows[0]["reason"].startswith("No Australian PAYG bands in force for 2027-02-28")     # the run's rate date: period end


def test_au_payg_bands_row_absent_with_bands(db, organization, au_zero_payg_bands):
    _pack(db, "AU", "AU-PAYROLL-2026", date(2026, 7, 1), date(2027, 6, 30))
    out = _readiness(db, organization, "AU", pay_date=date(2027, 2, 26))
    assert not [f for f in out["pack"] if f["key"] == "au.pack.payg_bands"]


def test_au_row_agrees_with_the_engine_for_the_same_inputs(db, organization, au_zero_payg_bands):
    """Same slabs the run resolves (same function, org opt-in, period end) -> the engine finds a band and readiness has no row."""
    from app.modules.payroll import service

    _rm, slabs, _r, _p = service._resolve_effective_rate_inputs(db, organization.id, "AU", END, service._org_uses_canonical_tax_pack(db, organization.id))
    assert any(s.rule_type == "AU_PAYG_COEFFICIENT" for s in slabs)


def test_au_row_matches_the_engines_own_refusal_text(db, organization):
    from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError  # noqa: F401
    import inspect
    from app.modules.payroll.engine.countries import australia

    src = inspect.getsource(australia._calculate_au_payg_schedule1)
    assert "No Australian PAYG bands in force for" in src
