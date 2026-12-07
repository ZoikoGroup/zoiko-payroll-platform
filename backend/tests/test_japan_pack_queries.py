"""docs/japan/japan_pack_readonly_queries.sql: every statement is a SELECT and runs against the real models (so the table and column names
are the real ones). Lazy imports only (tests/conftest.py documents why)."""
from pathlib import Path

SQL = Path(__file__).resolve().parents[2] / "docs" / "japan" / "japan_pack_readonly_queries.sql"


def _statements():
    text = "\n".join(line for line in SQL.read_text(encoding="utf-8").splitlines() if not line.strip().startswith("--"))
    return [s.strip() for s in text.split(";") if s.strip()]


def test_the_file_has_five_select_only_statements():
    statements = _statements()
    assert len(statements) == 5
    for s in statements:
        assert s.upper().startswith("SELECT"), s[:40]
        for word in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER ", "TRUNCATE ", "CREATE "):
            assert word not in s.upper(), word


def test_every_statement_runs_and_reports_the_seeded_japan_pack(db):
    from sqlalchemy import text

    from app.modules.payroll.models import JurisdictionPack

    db.add(JurisdictionPack(pack_id="JP-PAYROLL-TEST", jurisdiction_country="JP", version="1.0", status="Draft"))
    db.commit()
    results = [db.execute(text(s)).fetchall() for s in _statements()]
    assert [r[1] for r in results[0]] == ["JP-PAYROLL-TEST"]                # query 1 sees the pack
    assert len(results[1]) == 14                                            # one row per authority rule type, all still empty
    assert all(row[3] == 0 for row in results[1])
