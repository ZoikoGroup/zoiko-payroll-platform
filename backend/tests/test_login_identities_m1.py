"""Multi-organization step M1 (2026-12-12): login identities - additive, nothing anyone sees changes.

One LoginIdentity per person (email lower-cased + trimmed); every user row links to it. Emails stay UNIQUE on users;
an identity already used by another user row is NEVER shared (two accounts are never joined in M1); an identity is
deleted with the last user row that uses it (ORM delete, email change and the organization hard delete), so no email
outlives its accounts. Synthetic data only.
"""
import importlib.util
import pathlib

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.modules.auth.models import LoginIdentity, User, UserRole, delete_orphan_identities


def _user(db, org, email, role=UserRole.ORG_ADMIN):
    user = User(email=email, hashed_password="x" * 60, role=role, organization_id=org.id if org else None,
                first_name="Test", last_name="Only", is_active=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _org(db, code):
    from app.modules.organizations.models import Organization

    org = Organization(organization_name=f"Synthetic {code}", organization_code=code)
    db.add(org)
    db.commit()
    return org


def _identities(db):
    return {i.email_normalized: i for i in db.query(LoginIdentity).all()}


def test_a_new_user_gets_its_own_identity(db, organization):
    user = _user(db, organization, "  Alex.Admin@Example.com ")
    ident = db.get(LoginIdentity, user.identity_id)
    assert ident is not None and ident.email_normalized == "alex.admin@example.com"
    assert ident.email == "Alex.Admin@Example.com"


def test_email_is_still_unique_on_users(db, organization):
    _user(db, organization, "dup@example.com")
    other = _org(db, "SYNTH2")
    with pytest.raises(IntegrityError):
        _user(db, other, "dup@example.com")
    db.rollback()


def test_a_case_variant_email_is_never_joined_to_another_account(db, organization):
    # M2: a second row for an existing email (any letter case) is refused unless
    # the multi-organization code joins it on purpose - never silently linked.
    from sqlalchemy.exc import IntegrityError

    first = _user(db, organization, "Same@Example.com")
    assert first.identity_id is not None
    with pytest.raises(IntegrityError):
        _user(db, _org(db, "SYNTH3"), "same@example.com")
    db.rollback()
    assert len(_identities(db)) == 1


def test_an_email_change_moves_to_a_new_identity_and_drops_the_old_one(db, organization):
    user = _user(db, organization, "old@example.com")
    old_identity = user.identity_id
    user.email = "new@example.com"
    db.commit()
    db.refresh(user)
    assert user.identity_id != old_identity
    assert set(_identities(db)) == {"new@example.com"}


def test_deleting_the_user_deletes_its_identity(db, organization):
    user = _user(db, organization, "leaver@example.com")
    db.delete(user)
    db.commit()
    assert _identities(db) == {}


def test_raw_sql_user_delete_cleans_up_through_the_helper(db, organization):
    """Organization hard delete removes users with raw SQL; the helper removes their orphan identities."""
    user = _user(db, organization, "org.member@example.com")
    keep = _user(db, _org(db, "SYNTH4"), "other.member@example.com")
    ids = [user.identity_id, keep.identity_id]
    db.execute(sa.text('DELETE FROM "users" WHERE id = :id'), {"id": user.id})
    assert delete_orphan_identities(db, ids) == 1
    db.commit()
    assert set(_identities(db)) == {"other.member@example.com"}


def test_organization_delete_route_removes_the_identities_of_its_users():
    source = (pathlib.Path(__file__).resolve().parents[1] / "app" / "modules" / "organizations" / "router.py").read_text(
        encoding="utf-8")
    select_at = source.index('SELECT identity_id FROM "users" WHERE organization_id = :org_id')
    delete_at = source.index('DELETE FROM "users" WHERE organization_id = :org_id')
    cleanup_at = source.index("delete_orphan_identities(db, identity_ids)")
    assert select_at < delete_at < cleanup_at


def test_login_is_unchanged_for_a_linked_user(db, organization):
    from app.core.security import hash_password
    from app.modules.auth import service

    user = _user(db, organization, "signin@example.com")
    user.hashed_password = hash_password("Synthetic-Pass-123!")
    db.commit()
    out = service.login_user(db, "signin@example.com", "Synthetic-Pass-123!")
    assert out is not None and user.identity_id is not None


# ── the migration backfill ───────────────────────────────────────────────────────────────────────
def _migration():
    path = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions" / "9d4b6e2f7a1c_login_identities.py"
    spec = importlib.util.spec_from_file_location("m1_login_identities", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_backfill_links_unique_emails_and_leaves_case_variants_unlinked():
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(200) NOT NULL UNIQUE)"))
        conn.execute(sa.text("INSERT INTO users (id, email) VALUES (1, 'a@example.com'), (2, 'B@Example.com'), "
                             "(3, 'b@example.com'), (4, ' c@example.com ')"))
        with Operations.context(MigrationContext.configure(conn)):
            _migration().upgrade()
        rows = dict(conn.execute(sa.text("SELECT id, identity_id FROM users")).fetchall())
        idents = dict(conn.execute(sa.text("SELECT id, email_normalized FROM login_identities")).fetchall())
    assert idents[rows[1]] == "a@example.com" and idents[rows[4]] == "c@example.com"
    assert rows[2] is None and rows[3] is None                     # B@/b@ are never joined
    assert len(idents) == 2


def test_migration_is_additive():
    source = (pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions"
              / "9d4b6e2f7a1c_login_identities.py").read_text(encoding="utf-8")
    upgrade = source.split("def upgrade()")[1].split("def downgrade()")[0]
    assert "drop_" not in upgrade and "alter_column" not in upgrade
    assert "ondelete='RESTRICT'" in upgrade
