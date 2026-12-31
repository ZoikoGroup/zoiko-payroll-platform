"""IE / SE / IT / CH / NZ keep calculating on the last ended Active pack (tax_resolver.CARRY_FORWARD_COUNTRIES). The pack-window report, the readiness
warning and the compliance-ops alert must say that, never "BLOCKED NOW" / "blocks". Every other country still blocks and still says so.
Each test pairs the wording with the resolver's real behaviour. Lazy app.* imports."""
from datetime import date

import pytest

CARRY = ["IE", "SE", "IT", "CH", "NZ", "JP", "SG"]
END = date(2026, 12, 31)
AFTER, WITHIN = date(2027, 1, 15), date(2026, 12, 10)


def _pack(db, country, status="Active", frm=date(2026, 1, 1), to=END):
    from app.modules.payroll.models import JurisdictionPack

    db.add(JurisdictionPack(pack_id=f"{country}-2026", jurisdiction_country=country, pack_type="tax", version="1", status=status,
                            effective_from=frm, effective_to=to, tax_year="2026"))
    db.commit()


def _row(db, country, on):
    from app.modules.payroll import pack_windows as pw

    return [r for r in pw.pack_windows(db, on, 60, countries=[country])][0]


def _resolves(db, country, on):
    from app.modules.payroll.engine.tax_resolver import resolve_tax_configuration

    return resolve_tax_configuration(db, country, payroll_date=on)[2]


@pytest.mark.parametrize("cc", CARRY)
def test_after_the_end_the_report_says_running_on_the_expired_pack_and_the_engine_really_does(db, cc):
    _pack(db, cc)
    pack = _resolves(db, cc, AFTER)
    assert pack is not None and pack.pack_id == f"{cc}-2026"                       # behaviour: the expired pack IS used
    r = _row(db, cc, AFTER)
    assert r["status"] == "CARRIED_FORWARD" and r["label"] == "RUNNING ON EXPIRED PACK"
    assert "carried forward" in r["message"] and "SUCCESSOR NEEDED" in r["message"] and f"{cc}-2026" in r["message"]
    assert "BLOCKED NOW" not in r["message"] and "blocks" not in r["message"]
    assert r["currentTo"] == END.isoformat()


@pytest.mark.parametrize("cc", CARRY)
def test_before_the_end_the_successor_warning_does_not_claim_payroll_will_block(db, cc):
    _pack(db, cc)
    r = _row(db, cc, WITHIN)
    assert r["status"] == "SUCCESSOR_NEEDED"
    assert "carried forward" in r["message"] and "blocks" not in r["message"]


@pytest.mark.parametrize("cc", CARRY)
def test_with_no_ended_active_pack_to_carry_it_really_is_blocked_and_says_so(db, cc):
    _pack(db, cc, status="Draft")                                                   # nothing Active to carry forward
    assert _resolves(db, cc, AFTER) is None                                         # behaviour: blocked
    r = _row(db, cc, AFTER)
    assert r["status"] == "BLOCKED_NOW" and "BLOCKED NOW" in r["message"]


def test_a_country_that_does_not_carry_forward_still_blocks_and_still_says_so(db):
    # Japan and Singapore carry forward since 2026-12-13, South Africa and Hong Kong since 2026-12-14; Spain still does not.
    _pack(db, "ES")
    assert _resolves(db, "ES", AFTER) is None
    assert _row(db, "ES", AFTER)["status"] == "BLOCKED_NOW"
    within = _row(db, "ES", WITHIN)
    assert within["status"] == "SUCCESSOR_NEEDED" and "onward blocks" in within["message"] and "carried forward" not in within["message"]


@pytest.mark.parametrize("cc", ["NZ", "CH"])
def test_the_tenant_readiness_shows_no_pack_notice_for_a_carry_forward_country(db, organization, cc):
    """Owner decision 2026-12-09 (on main): these countries keep calculating on the ended pack, so the tenant sees no "payroll
    blocks" notice at all. The accurate wording lives on the Super Admin report and the compliance-ops alert (tests above/below)."""
    from app.modules.payroll import readiness

    _pack(db, cc)
    for pay_date in (WITHIN, AFTER):
        out = readiness.payroll_readiness(db, organization.id, cc, (date(2026, 12, 1), date(2026, 12, 31)), pay_date=pay_date)
        assert not [x for x in out["warnings"] if x["key"] == f"{cc.lower()}.pack.successor_needed"], pay_date


def test_a_blocking_country_still_gets_the_tenant_notice_and_says_blocks(db, organization):
    from app.modules.payroll import readiness

    _pack(db, "ES")
    out = readiness.payroll_readiness(db, organization.id, "ES", (date(2026, 12, 1), date(2026, 12, 31)), pay_date=WITHIN)
    w = [x for x in out["warnings"] if x["key"] == "es.pack.successor_needed"]
    assert w and "blocks" in w[0]["reason"] and "carried forward" not in w[0]["reason"]


def test_the_compliance_ops_alert_covers_the_carried_forward_state(db):
    from app.modules.payroll import pack_expiry_alert as alert

    _pack(db, "NZ")
    assert {a["country"]: a["status"] for a in alert.due_alerts(db, AFTER)} == {"NZ": "CARRIED_FORWARD"}


def test_reading_the_report_does_not_log_a_carry_forward_use(db, caplog):
    _pack(db, "SE")
    with caplog.at_level("WARNING"):
        _row(db, "SE", AFTER)
    assert not any("pack-carry-forward" in r.getMessage() for r in caplog.records)
    with caplog.at_level("WARNING"):
        _resolves(db, "SE", AFTER)                                                    # the engine's own use IS still logged
    assert any("pack-carry-forward" in r.getMessage() for r in caplog.records)


def test_user_messages_name_the_country_not_the_nationality():
    """2026-12-30: messages say "Belgium payslip" / "Switzerland Employer Profile", never "Belgian payslip" / "Swiss Employer Profile".
    Nationality words stay where they describe a person, a currency or an official name (Swiss resident, Swedish Kronor), which never sit
    before these nouns. Docstrings, logs, route summaries and *_content.py seed data are not messages and are not checked."""
    import io
    import pathlib
    import re
    import tokenize

    nationality_before_noun = re.compile(
        r"\b(Belgian|Swiss|Polish|Malaysian|Mexican|Saudi|South African|Dutch|German|Irish|Brazilian|Italian|Swedish|Spanish|French|Canadian|"
        r"Australian|Japanese|Singaporean) (payroll|payslip|Payslip|Employer Profile|employer profile|IBAN|tenant|organisation|organization|"
        r"statutory|Statutory|compliance|Compliance|employer|Employer|tax pack|pack|setup|Setup|classification|GOSI)\b")
    starts = (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.NL)
    found = []
    for path in sorted((pathlib.Path(__file__).resolve().parents[1] / "app").rglob("*.py")):
        if "__pycache__" in path.parts or path.name.endswith("_content.py"):
            continue
        src = path.read_text(encoding="utf-8")
        lines, prev = src.splitlines(), None
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.STRING and tok.start[0] == tok.end[0] and prev is not None and prev.type not in starts:
                line = lines[tok.start[0] - 1]
                if not re.search(r"logger\.|log\.|summary=|description=", line) and nationality_before_noun.search(tok.string):
                    found.append(f"{path.name}:{tok.start[0]}: {tok.string[:100]}")
            if tok.type not in (tokenize.COMMENT, tokenize.NL):
                prev = tok
    assert not found, "use the country name: " + "; ".join(found)
