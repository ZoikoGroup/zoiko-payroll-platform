"""
scripts/dev_seed_local_packs.py
===============================
DEV ONLY - NEVER RUN AGAINST PRODUCTION OR STAGING.

Makes a LOCAL development database able to register organizations in India,
Australia and Singapore, using the same application code paths a Super Admin
uses in production - nothing is copied from any real database.

  * India, Australia: production's packs were created by a Super Admin in the
    admin screen and then filled by scripts/populate_canonical_tax_v1.py from
    the default rates hardcoded in app/modules/payroll/hardcoded_defaults.py.
    This script does the same: creates a "Version 1" tax pack through
    upsert_jurisdiction_pack, runs populate_canonical_tax_v1, then walks the
    normal lifecycle (Draft -> In Review -> QA -> Approved -> Active).
    The packs are labelled DEV ONLY in their change summary and owners.
  * Singapore: takes the SG-PAYROLL-2026 pack seeded by
    scripts/seed_singapore_canonical_pack.py through the same lifecycle, then
    opens onboarding with the governed registry step (PLANNED -> AVAILABLE),
    which re-checks Singapore's readiness requirements server-side.
  * Switzerland: deliberately not touched (it has not passed gate G1).

Approval is four-eyes, as in production: two local Super Admin accounts are
created (dev-author@example.com, dev-approver@example.com) with random
passwords written to %LOCALAPPDATA%\\ZoikoPayroll\\dev-superadmins.txt so you
can also sign in as them locally.

Refuses to run unless PAYROLL_DATABASE_URL is a loopback/SQLite database
(no override) and ENVIRONMENT is not production. Idempotent: re-running
skips work that is already done.

Usage (from backend/):
    python -m scripts.dev_seed_local_packs
"""

from __future__ import annotations

import os
import secrets
import sys
from datetime import date
from pathlib import Path

from scripts._local_db_guard import describe_target, is_local_database

DEV_MARK = "DEV ONLY - local development seed (scripts/dev_seed_local_packs.py); never use in production"
AUTHOR_EMAIL = "dev-author@example.com"
APPROVER_EMAIL = "dev-approver@example.com"

# Mirrors the values populate_canonical_tax_v1 fills in for the original
# jurisdictions (tax year / currency), so the packs look like production's V1.
DEV_PACKS = {
    "IN": {"packId": "IN-PAYROLL-DEV-V1", "taxYear": "2025-26", "currency": "INR",
           "effectiveFrom": date(2025, 4, 1), "authority": "Income Tax Department / EPFO / ESIC"},
    "AU": {"packId": "AU-PAYROLL-DEV-V1", "taxYear": "2025-26", "currency": "AUD",
           "effectiveFrom": date(2025, 7, 1), "authority": "Australian Taxation Office"},
}
LIFECYCLE = ("In Review", "QA")


def _refuse_unless_local() -> None:
    env = (os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "").strip().lower()
    if env in ("production", "prod", "staging") or not is_local_database():
        print(f"[dev_seed_local_packs] REFUSING: this is a DEV ONLY seed. Target: {describe_target()}; "
              f"ENVIRONMENT={env or '(unset)'}. It only runs against a local database.", file=sys.stderr)
        raise SystemExit(2)


def _dev_super_admin(db, email: str, first: str, passwords: dict):
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole

    user = db.query(User).filter(User.email == email).first()
    if user is None:
        password = secrets.token_urlsafe(18)
        user = User(email=email, hashed_password=hash_password(password), role=UserRole.SUPER_ADMIN,
                    organization_id=None, first_name=first, last_name="(dev)", phone="",
                    is_active=True, is_verified=True)
        db.add(user)
        db.commit()
        db.refresh(user)
        passwords[email] = password
        print(f"  created local Super Admin {email} (id={user.id})")
    return user


def _write_passwords(passwords: dict) -> None:
    if not passwords:
        return
    root = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ZoikoPayroll"
    root.mkdir(parents=True, exist_ok=True)
    path = root / "dev-superadmins.txt"
    with path.open("a", encoding="utf-8") as fh:
        for email, password in passwords.items():
            fh.write(f"{email}  {password}\n")
    print(f"  passwords for new local Super Admins appended to {path}")


def _activate(db, pack, author, approver) -> None:
    """Draft -> In Review -> QA -> Approved (by a different person) -> Active,
    through the same service functions the Super Admin screens call."""
    from app.modules.payroll import service

    if pack.status == "Active":
        print(f"  {pack.pack_id} v{pack.version} already Active")
        return
    for status in LIFECYCLE:
        if pack.status in ("Draft", "In Review") and status != pack.status:
            pack = service.set_jurisdiction_pack_status(db, pack.id, status, actor_id=author.id,
                                                        reason="dev seed: local review step")
    pack = service.set_jurisdiction_pack_approver(db, pack.id, actor_id=approver.id)
    pack = service.set_jurisdiction_pack_status(db, pack.id, "Active", actor_id=author.id,
                                                reason="dev seed: activate for local testing")
    print(f"  {pack.pack_id} v{pack.version} -> {pack.status}")


def _india_australia(db, author, approver) -> None:
    from app.modules.payroll import service
    from app.modules.payroll.models import JurisdictionPack
    from app.modules.payroll.schemas import JurisdictionPackUpsert

    for country, spec in DEV_PACKS.items():
        pack = (db.query(JurisdictionPack)
                .filter(JurisdictionPack.pack_id == spec["packId"]).order_by(JurisdictionPack.id.desc()).first())
        if pack is None:
            pack = service.upsert_jurisdiction_pack(db, JurisdictionPackUpsert(
                packId=spec["packId"], jurisdictionCountry=country, packType="tax", version="1.0",
                status="Draft", effectiveFrom=spec["effectiveFrom"], taxYear=spec["taxYear"],
                regulatoryAuthority=spec["authority"], complianceOwner="DEV ONLY",
                engineeringOwner="DEV ONLY", changeSummary=DEV_MARK,
            ), actor_id=author.id)
            print(f"  created {pack.pack_id} (id={pack.id}) as Draft")

    # Production's step two: fill every V1 tax pack's canonical rates from the
    # in-code defaults (idempotent; only countries that have defaults change).
    from scripts import populate_canonical_tax_v1

    populate_canonical_tax_v1.run()

    for country, spec in DEV_PACKS.items():
        pack = (db.query(JurisdictionPack)
                .filter(JurisdictionPack.pack_id == spec["packId"]).order_by(JurisdictionPack.id.desc()).first())
        db.refresh(pack)
        _activate(db, pack, author, approver)


def _singapore(db, author, approver) -> None:
    from app.modules.billing.models import JurisdictionServiceRegistry
    from app.modules.payroll import service
    from app.modules.payroll.models import JurisdictionPack

    pack = (db.query(JurisdictionPack)
            .filter(JurisdictionPack.pack_id == "SG-PAYROLL-2026").order_by(JurisdictionPack.id.desc()).first())
    if pack is None:
        print("  SG-PAYROLL-2026 not found - run `python -m scripts.seed_singapore_canonical_pack` first")
        return
    from app.modules.payroll.models import TestCertificationRun

    latest = (db.query(TestCertificationRun).filter(TestCertificationRun.jurisdiction_country == "SG")
              .order_by(TestCertificationRun.run_at.desc(), TestCertificationRun.id.desc()).first())
    if pack.status != "Active" and (latest is None or latest.status != "PASS"):
        # Production rule: an SG pack goes Active only after a PASSING golden-vector
        # certification run (Super Admin -> Test Certification). Run it the same way.
        run = service.run_golden_test_certification(db, "SG", actor_id=approver.id)
        print(f"  SG golden-vector certification run #{run.id}: {run.status} "
              f"({getattr(run, 'passed_cases', '?')} passed, {getattr(run, 'failed_cases', '?')} failed)")
        if run.status != "PASS":
            print("  Singapore NOT activated - certification did not pass; nothing forced.")
            return
    from app.core.exceptions import BadRequestException

    try:
        _activate(db, pack, author, approver)
    except BadRequestException as exc:
        # e.g. gate G1 (signed independent CPF comparison, reviewed by a second
        # Super Admin). That is real compliance evidence: never fabricated here.
        db.rollback()
        print(f"  Singapore NOT activated - a governance gate refused it (nothing forced):\n    {exc.message}")
        return
    row = db.query(JurisdictionServiceRegistry).filter(JurisdictionServiceRegistry.country == "SG").first()
    if row is not None and row.availability == "AVAILABLE":
        print("  SG registry already AVAILABLE")
        return
    row = service.transition_jurisdiction_service_registry(
        db, "SG", "AVAILABLE", "dev seed: open Singapore onboarding on a local database", actor_id=approver.id)
    print(f"  SG registry -> {row.availability}")


INDIA_FORMS = ("IN-FORM-123", "IN-FORM-130", "IN-FORM-138")


def _publish_india_forms(db, author, approver) -> None:
    """Publish India's three statutory form templates (seeded as Draft by
    scripts/seed_statutory_report_templates.py) through the Super Admin
    template lifecycle: Draft -> Review -> Approved (second person) -> Published.
    The Reports page lists only Published/Active forms."""
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service
    from app.modules.payroll.models import ReportTemplate

    for key in INDIA_FORMS:
        row = (db.query(ReportTemplate).filter(ReportTemplate.template_key == key)
               .order_by(ReportTemplate.id.desc()).first())
        if row is None:
            print(f"  {key} not found - run `python -m scripts.seed_statutory_report_templates` first")
            continue
        if row.status in ("Published", "Active"):
            print(f"  {key} v{row.version} already {row.status}")
            continue
        try:
            if row.status == "Draft":
                row = service.set_report_template_status(db, row.id, "Review", actor_id=author.id,
                                                         reason="dev seed: local review step")
            row = service.set_report_template_approver(db, row.id, actor_id=approver.id)
            if row.status != "Approved":
                row = service.set_report_template_status(db, row.id, "Approved", actor_id=approver.id,
                                                         reason="dev seed: approve for local testing")
            row = service.set_report_template_status(db, row.id, "Published", actor_id=author.id,
                                                     reason="dev seed: publish for local testing")
            print(f"  {key} v{row.version} -> {row.status}")
        except BadRequestException as exc:
            db.rollback()
            print(f"  {key} NOT published - a governance check refused it (nothing forced):\n    {exc.message}")


def main() -> None:
    _refuse_unless_local()
    from app.database import SessionLocal

    print(f"[dev_seed_local_packs] DEV ONLY - target: {describe_target()}")
    db = SessionLocal()
    passwords: dict = {}
    try:
        author = _dev_super_admin(db, AUTHOR_EMAIL, "Dev Author", passwords)
        approver = _dev_super_admin(db, APPROVER_EMAIL, "Dev Approver", passwords)
        _write_passwords(passwords)
        print("India / Australia:")
        _india_australia(db, author, approver)
        print("Singapore:")
        _singapore(db, author, approver)
        print("Switzerland: skipped (not past gate G1).")
        print("India statutory forms:")
        _publish_india_forms(db, author, approver)
    finally:
        db.close()


if __name__ == "__main__":
    main()
