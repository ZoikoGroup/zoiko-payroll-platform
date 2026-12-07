"""Read-only report of France PAS rows whose day and month may have been swapped (mm/dd vs dd/mm). It must flag the known case
(2026-01-12 stored, 1 December meant), leave plausible rows alone, and never write. Lazy imports (tests/conftest.py)."""
from datetime import date, datetime
from decimal import Decimal


def _row(**kw):
    base = dict(id=1, organization_id=1, employee_id=1, status="ACTIVE", effective_from=date(2026, 12, 1), received_date=date(2026, 11, 25),
                created_at=datetime(2026, 12, 3, 10, 0))
    base.update(kw)
    return base


def test_the_known_case_is_flagged_with_both_readings():
    from scripts.report_pas_date_swaps import suspect_swaps

    out = suspect_swaps([_row(effective_from=date(2026, 1, 12))])
    assert [(s["field"], s["stored"], s["ifSwapped"]) for s in out] == [("effective_from", "2026-01-12", "2026-12-01")]


def test_a_plausible_row_is_not_flagged():
    from scripts.report_pas_date_swaps import suspect_swaps

    assert suspect_swaps([_row()]) == []                                                    # stored date is near the entry date
    assert suspect_swaps([_row(effective_from=date(2026, 12, 25))]) == []                   # day > 12 cannot have been swapped
    assert suspect_swaps([_row(effective_from=date(2026, 3, 3), created_at=datetime(2026, 12, 3))]) == []   # day == month: nothing to swap


def test_swapped_helper_only_when_possible():
    from scripts.report_pas_date_swaps import swapped

    assert swapped(date(2026, 1, 12)) == date(2026, 12, 1)
    assert swapped(date(2026, 12, 25)) is None and swapped(date(2026, 5, 5)) is None and swapped(None) is None


def test_run_reads_a_database_and_writes_nothing(tmp_path):
    from sqlalchemy import create_engine, text

    from scripts.report_pas_date_swaps import run

    eng = create_engine(f"sqlite:///{tmp_path / 'pas.db'}")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE payroll_fr_pas_rates (id INTEGER PRIMARY KEY, organization_id INT, employee_id INT, status TEXT, "
                       "effective_from DATE, received_date DATE, created_at DATETIME)"))
        c.execute(text("INSERT INTO payroll_fr_pas_rates VALUES (1,1,1,'ACTIVE','2026-01-12','2026-11-25','2026-12-03 10:00:00'),"
                       "(2,1,2,'ACTIVE','2026-12-01','2026-11-25','2026-12-03 10:00:00')"))
    before = eng.connect().execute(text("SELECT count(*), group_concat(effective_from) FROM payroll_fr_pas_rates")).first()
    rep = run(eng)
    after = eng.connect().execute(text("SELECT count(*), group_concat(effective_from) FROM payroll_fr_pas_rates")).first()
    assert rep["rowsChecked"] == 2 and [s["id"] for s in rep["suspects"]] == [1]
    assert tuple(before) == tuple(after)                                                    # nothing changed
