"""
tests/test_org_delete_endpoint.py
-----------------------------------
Coverage for the real Super Admin organization delete endpoint
(DELETE /api/organizations/{id}) exercised through the actual API,
not a hand-copied replica of its cascade-delete order.

Promoted 2026-09-18 (platform infrastructure fix plan, Tier 1.5) from a
standalone root-level script (`_test_org_delete_endpoint.py`). Updated to
pass country="IN" on creation -- create_organization now calls
get_jurisdiction_onboarding_block_reason(), which rejects a country-less
org (added after the original script was written).
"""

import os
import sys
import tempfile

tmp = tempfile.mkdtemp()
DB = os.path.join(tmp, "test_org_delete_api.sqlite3")
os.environ["PAYROLL_DATABASE_URL"] = f"sqlite:///{DB}"
os.environ["ENVIRONMENT"] = "development"

_saved_app_modules = {
    key: mod for key, mod in sys.modules.items()
    if key == "app" or key.startswith("app.")
}
for key in list(_saved_app_modules):
    del sys.modules[key]

from sqlalchemy import text  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.core.dependencies import (
    get_current_super_admin,
    get_current_org_scoped_principal,
)  # noqa: E402
from app.database import Base, engine, SessionLocal  # noqa: E402
from decimal import Decimal  # noqa: E402
from app.modules.payroll.models import JurisdictionPack, ContributionRate  # noqa: E402
from app.modules.payroll.policy.models import PayrollPolicy  # noqa: E402

Base.metadata.create_all(bind=engine)

# create_organization now calls get_jurisdiction_onboarding_block_reason(),
# which requires a real Active tax pack WITH at least one rate/slab row for
# the country -- seed one so IN is a supported jurisdiction in this fresh
# test database (same pattern test_registration_jurisdiction_gate.py uses).
_seed_db = SessionLocal()
_pack = JurisdictionPack(
    pack_id="IN-TEST", jurisdiction_country="IN", pack_type="tax", version="1.0", status="Active",
)
_seed_db.add(_pack)
_seed_db.commit()
_seed_db.refresh(_pack)
_seed_db.add(ContributionRate(
    organization_id=None, jurisdiction_country="IN", jurisdiction_pack_id=_pack.id,
    component_key="pf", label="PF", employee_share="—", employer_share="—", total="—",
    employee_rate_pct=Decimal("12.00"),
))
_seed_db.commit()
_seed_db.close()


class FakeSuperAdmin:
    id = 1
    email = "sa@zoiko-dev.example.com"
    role = "super_admin"
    organization_id = None


app.dependency_overrides[get_current_super_admin] = lambda: FakeSuperAdmin()
# The PDP (ZP-PRIV A04) resolves the principal through this dependency too.
app.dependency_overrides[get_current_org_scoped_principal] = lambda: FakeSuperAdmin()

client = TestClient(app)
db = SessionLocal()

# Restore pre-purge app modules so other test files don't bind to this
# file's private app/engine objects (same pattern test_checkout_flow.py
# uses) -- this file's own names above already hold direct references to
# its own objects, so this only affects modules imported AFTER this point.
for key in list(sys.modules):
    if key == "app" or key.startswith("app."):
        del sys.modules[key]
sys.modules.update(_saved_app_modules)
del _saved_app_modules


def test_org_delete_endpoint_cascades_and_is_idempotent_404():
    # Create org through the real API.
    r = client.post("/api/organizations/", json={"organization_name": "Acme Widgets", "country": "IN"})
    assert r.status_code == 200, r.text
    oid = r.json()["id"]

    # Seed a few org-scoped rows directly.
    db.execute(text("INSERT INTO payroll_employees (organization_id, employee_code, name, status, employment_type) "
                    "VALUES (:o,:c,:n,:s,:et)"), {"o": oid, "c": "E1", "n": "One", "s": "active", "et": "full_time"})
    from datetime import date
    db.add(PayrollPolicy(organization_id=oid, name="P", status="active", is_default=True,
                          effective_date=date(2026, 1, 1)))
    db.commit()

    # Delete through the real endpoint.
    r = client.delete(f"/api/organizations/{oid}")
    assert r.status_code == 200, r.text
    assert "deleted" in r.json()["message"], r.json()

    # Nothing left.
    for t in ["organizations", "payroll_employees", "payroll_policies"]:
        n = db.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar()
        assert n == 0, f"{t} still has {n} rows"

    # Second delete -> 404.
    r = client.delete(f"/api/organizations/{oid}")
    assert r.status_code == 404, r.text


def _org_with_audited_user(name):
    """An organisation whose admin wrote one configuration-audit row (G5 F-6)."""
    r = client.post("/api/organizations/", json={"organization_name": name, "country": "IN"})
    assert r.status_code == 200, r.text
    oid = r.json()["id"]
    from app.modules.auth.models import User, UserRole

    user = User(email=f"{name.lower().replace(' ', '-')}@zoikotest.example.com", hashed_password="x",
                role=UserRole.ORG_ADMIN, organization_id=oid, first_name="T", last_name="User", is_active=True)
    db.add(user)
    db.commit()
    uid = user.id
    db.execute(text("INSERT INTO payroll_tax_configuration_audit (actor_id, action, entity_type, entity_id) "
                    "VALUES (:u, 'update', 'jurisdiction_pack', 1)"), {"u": uid})
    db.commit()
    return oid, uid


def _audit_rows(uid):
    return db.execute(text("SELECT COUNT(*) FROM payroll_tax_configuration_audit WHERE actor_id = :u"), {"u": uid}).scalar()


def test_org_hard_delete_purges_audit_rows_only_when_explicitly_enabled(monkeypatch):
    """ZP-PRIV E02 / decision 7: purging is OFF by default; an operator who
    explicitly enables it gets the previous behaviour (audited purge scope)."""
    import app.config as app_config

    assert app_config.settings.AUDIT_PURGE_ON_ORG_HARD_DELETE is False
    monkeypatch.setattr(app_config.settings, "AUDIT_PURGE_ON_ORG_HARD_DELETE", True)
    oid, uid = _org_with_audited_user("Purge Enabled Org")
    r = client.delete(f"/api/organizations/{oid}")
    assert r.status_code == 200, r.text
    assert _audit_rows(uid) == 0


def test_org_hard_delete_is_refused_when_audit_purge_is_disabled(monkeypatch):
    import app.config as app_config

    oid, uid = _org_with_audited_user("Purge Disabled Org")
    assert app_config.settings.AUDIT_PURGE_ON_ORG_HARD_DELETE is False  # the default
    r = client.delete(f"/api/organizations/{oid}")
    assert r.status_code == 409 and "AUDIT_PURGE_ON_ORG_HARD_DELETE" in r.text, r.text
    assert _audit_rows(uid) == 1
    assert db.execute(text("SELECT COUNT(*) FROM organizations WHERE id = :o"), {"o": oid}).scalar() == 1


def test_org_delete_removes_payslip_templates():
    """Payslip templates (f3a9c1d7e2b4): templates, versions and assignments
    go with the org, after the payslips that point at a version."""
    r = client.post("/api/organizations/", json={"organization_name": "Template Org", "country": "IN"})
    assert r.status_code == 200, r.text
    oid = r.json()["id"]
    db.execute(text("INSERT INTO payroll_payslip_templates (organization_id, code, name, is_archived) "
                    "VALUES (:o, 'T1', 'T', 0)"), {"o": oid})
    tid = db.execute(text("SELECT id FROM payroll_payslip_templates WHERE organization_id = :o"), {"o": oid}).scalar()
    db.execute(text("INSERT INTO payroll_payslip_template_versions (organization_id, template_id, version_number, "
                    "status, html_content) VALUES (:o, :t, 1, 'Active', '<p></p>')"), {"o": oid, "t": tid})
    vid = db.execute(text("SELECT id FROM payroll_payslip_template_versions WHERE template_id = :t"), {"t": tid}).scalar()
    db.execute(text("INSERT INTO payroll_payslip_template_assignments (organization_id, jurisdiction_country, "
                    "scope_type, scope_key, template_id, version_id) VALUES (:o, 'ALL', 'ORG_DEFAULT', 'ORG_DEFAULT', "
                    ":t, :v)"), {"o": oid, "t": tid, "v": vid})
    db.commit()

    r = client.delete(f"/api/organizations/{oid}")
    assert r.status_code == 200, r.text
    for t in ["payroll_payslip_templates", "payroll_payslip_template_versions", "payroll_payslip_template_assignments"]:
        n = db.execute(text(f'SELECT COUNT(*) FROM "{t}" WHERE organization_id = :o'), {"o": oid}).scalar()
        assert n == 0, f"{t} still has {n} rows"
