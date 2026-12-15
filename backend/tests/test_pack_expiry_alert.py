"""Internal pack-expiry alert (compliance ops): fires inside the 60-day window when no ACTIVE successor exists, never otherwise, alert-only.
Lazy app.* imports (collection-order hazard)."""
from datetime import date


def _pack(db, country, pack_id, frm, to, status="Active"):
    from app.modules.payroll.models import JurisdictionPack

    db.add(JurisdictionPack(pack_id=pack_id, jurisdiction_country=country, pack_type="tax", version="1", status=status,
                            effective_from=frm, effective_to=to, tax_year=str(frm.year)))
    db.commit()


def _countries(db, today):
    from app.modules.payroll import pack_expiry_alert as alert

    return {a["country"]: a["status"] for a in alert.due_alerts(db, today)}


def test_alert_fires_inside_the_window_only_when_no_active_successor_exists(db):
    _pack(db, "JP", "JP-2026", date(2026, 1, 1), date(2026, 12, 31))
    _pack(db, "FR", "FR-2026", date(2026, 1, 1), date(2026, 12, 31))
    _pack(db, "FR", "FR-2027", date(2027, 1, 1), date(2027, 12, 31), status="Active")      # FR has its Active successor
    _pack(db, "ZA", "ZA-2026", date(2026, 3, 1), date(2027, 2, 28))                           # ends 80 days after 2026-12-10: outside 60
    got = _countries(db, date(2026, 12, 10))
    assert got == {"JP": "SUCCESSOR_NEEDED"}, got


def test_a_draft_successor_still_alerts_and_an_active_one_silences_it(db):
    _pack(db, "JP", "JP-2026", date(2026, 1, 1), date(2026, 12, 31))
    _pack(db, "JP", "JP-2027", date(2027, 1, 1), date(2027, 12, 31), status="Draft")
    assert _countries(db, date(2026, 12, 10)) == {"JP": "ACTIVATE_SUCCESSOR"}
    from app.modules.payroll.models import JurisdictionPack
    db.query(JurisdictionPack).filter(JurisdictionPack.pack_id == "JP-2027").update({"status": "Active"})
    db.commit()
    assert _countries(db, date(2026, 12, 10)) == {}


def test_after_the_window_ends_with_no_successor_it_keeps_alerting_as_blocked_now(db):
    _pack(db, "ES", "ES-2026", date(2026, 1, 1), date(2026, 12, 31))          # ES: not a carry-forward country
    assert _countries(db, date(2027, 1, 5)) == {"ES": "BLOCKED_NOW"}


def test_run_sends_one_digest_per_recipient_logs_always_and_is_silent_when_nothing_is_due(db, monkeypatch, caplog):
    from app.config import settings
    from app.modules.payroll import pack_expiry_alert as alert
    from app.services import email_service

    sent = []
    monkeypatch.setattr(email_service, "send_pack_expiry_alert_email", lambda to, alerts, db=None: sent.append((to, [a["country"] for a in alerts])) or True)
    monkeypatch.setattr(settings, "PACK_EXPIRY_ALERT_EMAILS", "ops@example.test, lead@example.test", raising=False)
    _pack(db, "JP", "JP-2026", date(2026, 1, 1), date(2026, 12, 31))
    with caplog.at_level("WARNING", logger="zoiko_payroll.pack_expiry_alert"):
        out = alert.run_pack_expiry_alert(db, date(2026, 12, 10))
    assert out["emailed"] == 2 and sent == [("ops@example.test", ["JP"]), ("lead@example.test", ["JP"])]
    assert any("JP" in r.message and "SUCCESSOR NEEDED" in r.message for r in caplog.records)
    sent.clear()
    assert alert.run_pack_expiry_alert(db, date(2026, 3, 1))["alerts"] == [] and sent == []       # nothing due: no mail


def test_with_no_recipients_configured_it_logs_and_sends_nothing(db, monkeypatch, caplog):
    from app.config import settings
    from app.modules.payroll import pack_expiry_alert as alert

    monkeypatch.setattr(settings, "PACK_EXPIRY_ALERT_EMAILS", "", raising=False)
    _pack(db, "JP", "JP-2026", date(2026, 1, 1), date(2026, 12, 31))
    with caplog.at_level("WARNING", logger="zoiko_payroll.pack_expiry_alert"):
        out = alert.run_pack_expiry_alert(db, date(2026, 12, 10))
    assert out["alerts"] and out["emailed"] == 0 and any("PACK_EXPIRY_ALERT_EMAILS is empty" in r.message for r in caplog.records)


def test_the_alert_changes_no_resolver_behaviour_an_expired_pack_still_resolves_to_nothing(db):
    """Alert-only: ES (not a carry-forward country; JP and SG joined carry-forward on 2026-12-13, ZA and HK on 2026-12-14) still
    fails closed after the window ends."""
    from app.modules.payroll.engine.tax_resolver import resolve_tax_configuration

    _pack(db, "ES", "ES-2026", date(2026, 1, 1), date(2026, 12, 31))
    rates, slabs, pack = resolve_tax_configuration(db, "ES", payroll_date=date(2027, 1, 31))
    assert pack is None and not rates and not slabs
