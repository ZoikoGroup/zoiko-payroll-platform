"""/health/ready is public and exposes only ok/unavailable (cached 10 s); /health/version is Super Admin only. Lazy app.* imports."""


def test_ready_body_is_status_only(monkeypatch):
    import json

    import app.main as main

    monkeypatch.setattr(main, "_ready_probe", lambda: True)
    assert main.health_ready() == {"status": "ok"}
    monkeypatch.setattr(main, "_ready_probe", lambda: False)
    resp = main.health_ready()
    assert resp.status_code == 503 and json.loads(resp.body) == {"status": "unavailable"}


def test_ready_probe_is_cached_for_ten_seconds(monkeypatch):
    import app.main as main

    calls = []

    def heads():
        calls.append(1)
        raise RuntimeError("no database in this test")

    monkeypatch.setattr(main, "_code_migration_heads", heads)
    monkeypatch.setattr(main, "_ready_cache", {"at": 0.0, "ok": None})
    assert main._ready_probe() is False and main._ready_probe() is False and main._ready_probe() is False
    assert len(calls) == 1                                         # three anonymous calls, one probe
    main._ready_cache["at"] -= main._READY_TTL_SECONDS + 1          # the cache expires after 10 s
    main._ready_probe()
    assert len(calls) == 2


def test_version_requires_super_admin_and_ready_is_public():
    import app.main as main
    from app.core.dependencies import get_current_super_admin

    by_path = {(r.path, tuple(sorted(r.methods))): r for r in main.app.routes if hasattr(r, "methods")}
    for path in ("/health/version", "/api/health/version"):
        deps = [d.call for d in by_path[(path, ("GET",))].dependant.dependencies]
        assert get_current_super_admin in deps
    for path in ("/health/ready", "/api/health/ready"):
        names = {getattr(d.call, "__name__", "") for d in by_path[(path, ("GET",))].dependant.dependencies}
        assert not any(n.startswith("get_current_") for n in names), names      # only the app-wide background-task binder
