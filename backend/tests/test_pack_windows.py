"""Group B Part 5: the per-country pack windows / year-end report. The fixture recreates the production pack facts read on 2026-12-04
(pgAdmin, read only) with synthetic packs and checks every status the logic produces. Lazy app.* imports (tests/conftest.py)."""
from datetime import date

import pytest

AS_OF = date(2026, 12, 4)
Y26 = (date(2026, 1, 1), date(2026, 12, 31))


def _add(db, country, pack_id, status="Active", frm=Y26[0], to=Y26[1], state=None):
    from app.modules.payroll.models import JurisdictionPack

    db.add(JurisdictionPack(pack_id=pack_id, jurisdiction_country=country, pack_type="tax", version="1", status=status,
                            effective_from=frm, effective_to=to, tax_year=str(frm.year) if frm else "", jurisdiction_state=state))


def _production_shaped(db):
    _add(db, "ES", "ES-PAYROLL-2026", status="Draft")                                              # BLOCKED NOW
    for cc in ("US", "CA", "DE", "FR", "IE", "PL", "NL", "JP", "MY", "SA", "BR"):                  # end 2026-12-31, no successor
        _add(db, cc, f"{cc}-PAYROLL-2026")
    _add(db, "MX", "MX-A", frm=date(2026, 1, 1)); _add(db, "MX", "MX-B", frm=date(2026, 2, 1))     # two Active, not HK: no overlap flag
    _add(db, "CH", "CH-FEDERAL-2026")                                                              # Jan-Jun 2027 GAP
    _add(db, "CH", "CH-FEDERAL-2027H2", status="Draft", frm=date(2027, 7, 1), to=date(2027, 12, 31))
    _add(db, "BE", "BE-PAYROLL-2026")                                                              # successor Approved
    _add(db, "BE", "BE-PAYROLL-2027", status="Approved", frm=date(2027, 1, 1), to=date(2027, 12, 31))
    _add(db, "IN", "IN-PAYROLL-2026", frm=date(2026, 4, 1), to=date(2027, 3, 31))                  # successor Draft
    _add(db, "IN", "IN-PAYROLL-2027", status="Draft", frm=date(2027, 4, 1), to=date(2028, 3, 31))
    _add(db, "ZA", "ZA-PAYROLL-2027", frm=date(2026, 3, 1), to=date(2027, 2, 28))                  # spring: needs a successor
    _add(db, "HK", "HK-PAYROLL-2026", frm=date(2026, 4, 1), to=date(2027, 3, 31))
    _add(db, "UK", "UK-PAYROLL-2026", frm=date(2026, 4, 6), to=date(2027, 4, 5))
    _add(db, "NZ", "NZ-PAYROLL-2026", frm=date(2026, 4, 1), to=date(2027, 3, 31))                  # successor with a wrong date
    _add(db, "NZ", "NZ-PAYROLL-2028", status="Draft", frm=date(2028, 8, 6), to=date(2029, 3, 31))
    _add(db, "AU", "AU-PAYROLL-2026", frm=date(2025, 7, 1), to=date(2027, 6, 30))                  # beyond the horizon: OK
    for cc in ("SE", "SG"):                                                                        # ready: Active from 2027-01-01
        _add(db, cc, f"{cc}-PAYROLL-2026")
        _add(db, cc, f"{cc}-PAYROLL-2027", frm=date(2027, 1, 1), to=date(2027, 12, 31))
    for cc in ("AE", "BB", "BS", "DO", "GY", "KY", "PR", "TT"):                                    # no end date
        _add(db, cc, f"{cc}-PAYROLL", to=None)
    _add(db, "SE", "SE-STATE-X", state="X", to=date(2026, 12, 31))                                 # state packs are not evaluated
    db.commit()


def _by_country(rows):
    return {r["country"]: r for r in rows}


def test_the_production_list_is_recomputed_from_the_logic(db):
    from app.modules.payroll import pack_windows as pw

    _production_shaped(db)
    rows = pw.pack_windows(db, AS_OF, people_countries=["LK"])
    st = {r["country"]: r["status"] for r in rows}
    assert st["ES"] == "BLOCKED_NOW"
    assert st["LK"] == "NO_PACK"
    for cc in ("US", "CA", "DE", "FR", "IE", "PL", "NL", "MX", "JP", "MY", "SA", "BR"):
        assert st[cc] == "SUCCESSOR_NEEDED", cc
    assert st["ZA"] == st["HK"] == st["UK"] == "SUCCESSOR_NEEDED"
    assert st["CH"] == "GAP" and st["BE"] == st["IN"] == "ACTIVATE_SUCCESSOR" and st["NZ"] == "CHECK_SUCCESSOR_DATES"
    assert st["AU"] == "OK" and st["SE"] == st["SG"] == "OK"
    for cc in ("AE", "BB", "BS", "DO", "GY", "KY", "PR", "TT"):
        assert st[cc] == "NO_END_DATE", cc


def test_messages_name_the_dates_and_the_deadline(db):
    from app.modules.payroll import pack_windows as pw

    _production_shaped(db)
    by = _by_country(pw.pack_windows(db, AS_OF, people_countries=["LK"]))
    assert "GAP 2027-01-01 to 2027-06-30" in by["CH"]["message"]
    assert by["ZA"]["neededBy"] == "2027-02-28" and by["UK"]["neededBy"] == "2027-04-05" and by["HK"]["neededBy"] == "2027-03-31"
    assert by["BE"]["successorStatus"] == "Approved" and by["IN"]["successorStatus"] == "Draft"
    assert "2028-08-06" in by["NZ"]["message"] and "12 months" in by["NZ"]["message"]
    assert "2027" in by["AE"]["message"] and by["AE"]["daysUntilBlock"] is None
    assert by["ES"]["daysUntilBlock"] == 0 and by["US"]["daysUntilBlock"] == 28                   # 2026-12-04 -> 2027-01-01


def test_the_list_is_sorted_by_urgency(db):
    from app.modules.payroll import pack_windows as pw

    _production_shaped(db)
    rows = pw.pack_windows(db, AS_OF, people_countries=["LK"])
    assert [r["country"] for r in rows[:2]] == ["ES", "LK"]                                        # blocked now, then no pack
    keys = [(r["rank"], r["daysUntilBlock"] if r["daysUntilBlock"] is not None else 10 ** 6) for r in rows]
    assert keys == sorted(keys)
    assert rows[-1]["status"] in ("OK", "NO_END_DATE")


def test_state_packs_are_not_evaluated(db):
    from app.modules.payroll import pack_windows as pw

    _add(db, "SE", "SE-ONLY-STATE", state="X", to=date(2026, 12, 31))
    db.commit()
    assert pw.pack_windows(db, AS_OF) == []


def test_two_active_packs_where_the_engine_refuses_are_an_overlap(db):
    from app.modules.payroll import pack_windows as pw

    _add(db, "HK", "HK-PAYROLL-2025", frm=date(2025, 1, 1), to=date(2026, 12, 31))
    _add(db, "HK", "HK-PAYROLL-2026")
    db.commit()
    hk = _by_country(pw.pack_windows(db, AS_OF))["HK"]
    assert hk["status"] == "OVERLAP" and "end-date one" in hk["message"] and "HK-PAYROLL-2025" in hk["message"]


def test_the_horizon_is_a_parameter(db):
    from app.modules.payroll import pack_windows as pw

    _add(db, "AU", "AU-PAYROLL-2026", frm=date(2025, 7, 1), to=date(2027, 6, 30))
    db.commit()
    assert _by_country(pw.pack_windows(db, AS_OF))["AU"]["status"] == "OK"
    assert _by_country(pw.pack_windows(db, AS_OF, horizon_days=250))["AU"]["status"] == "SUCCESSOR_NEEDED"


def test_an_active_successor_that_starts_late_is_a_gap_not_ok(db):
    from app.modules.payroll import pack_windows as pw

    _add(db, "DE", "DE-2026")
    _add(db, "DE", "DE-2027", frm=date(2027, 2, 1), to=date(2027, 12, 31))
    db.commit()
    de = _by_country(pw.pack_windows(db, AS_OF))["DE"]
    assert de["status"] == "GAP" and "2027-01-01 to 2027-01-31" in de["message"]


def test_the_country_panel_data_comes_from_the_same_function(db):
    from app.modules.payroll import readiness

    _production_shaped(db)
    out = readiness.pack_completeness(db, "CH", AS_OF)
    assert [w["status"] for w in out["windows"]] == ["GAP"]
    assert readiness.pack_completeness(db, "AU", AS_OF)["windows"] == []                            # OK is not a warning


def test_the_cli_reads_without_writing_and_exits_non_zero_when_action_is_needed(db):
    from sqlalchemy import text

    from scripts import report_pack_windows as rpt

    _production_shaped(db)
    before = db.execute(text("SELECT count(*) FROM payroll_jurisdiction_packs")).scalar()
    report = rpt.run(db.get_bind(), AS_OF)
    assert db.execute(text("SELECT count(*) FROM payroll_jurisdiction_packs")).scalar() == before
    assert report["needAction"] >= 15 and {r["country"]: r["status"] for r in report["countries"]}["ES"] == "BLOCKED_NOW"
    text_csv = rpt._csv(report)
    assert text_csv.splitlines()[0].startswith("country,countryName,status") and "ES,Spain,BLOCKED_NOW" in text_csv.replace("Spain", "Spain")


@pytest.mark.parametrize("country", ["XX"])
def test_a_country_with_employees_and_only_a_draft_pack_is_blocked_now_not_no_pack(db, country):
    from app.modules.payroll import pack_windows as pw

    _add(db, country, "XX-DRAFT", status="Draft")
    db.commit()
    assert _by_country(pw.pack_windows(db, AS_OF, people_countries=[country]))[country]["status"] == "BLOCKED_NOW"
