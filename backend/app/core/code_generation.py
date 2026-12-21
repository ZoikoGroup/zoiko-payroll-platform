"""
core/code_generation.py
-----------------------
Code generators for the standalone Payroll Platform — a slimmed copy of
the main platform's core/code_generation.py holding only what the Payroll
module uses (generate_business_code, generate_employee_code,
derive_organization_code, generate_organization_code, get_org_code).

References the platform's OWN Organization model (modules/organizations),
never app.modules.hr.models. The old generate_employee_code counted both
the HR Employee table and payroll's table; here payroll's table is the
only employee master, so only it is counted.
"""

import re
from datetime import datetime
from typing import Optional, Type

from sqlalchemy import func, text
from sqlalchemy.orm import Session


def derive_organization_code(name: str) -> str:
    """Derive 2-letter org code from org name (same rules as main platform)."""
    alpha_only = re.sub(r"[^A-Za-z]", "", name or "")
    if len(alpha_only) >= 2:
        return alpha_only[:2].upper()
    if len(alpha_only) == 1:
        return (alpha_only + "X").upper()
    return "OR"


def generate_organization_code(name: str, db: Session) -> str:
    """Generate a 2-letter organization code from name, deduplicated."""
    from app.modules.organizations.models import Organization

    base_code = derive_organization_code(name)
    code = base_code
    suffix = 1
    while db.query(Organization).filter(Organization.organization_code == code).first():
        code = f"{base_code}{suffix}"
        suffix += 1
    return code


def generate_employee_code(db: Session, organization_id: int) -> str:
    """Generate employee code: {OrgCode}E{seq:05d}.

    In the standalone platform the payroll employee table is the only
    employee master, so the sequence counts from it alone (the old version
    counted both HR Employee and payroll rows).
    """
    from app.modules.organizations.models import Organization
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll.models import PayrollEmployee

    db.execute(
        text("SELECT pg_advisory_xact_lock(:org_key)"),
        {"org_key": organization_id + 9000000},
    )

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    org_code = org.organization_code if org and org.organization_code else "UNK"

    payroll_count = db.query(PayrollEmployee.id).filter(
        PayrollEmployee.organization_id == organization_id,
        PayrollEmployee.employee_code.isnot(None),
        PayrollEmployee.employee_code.like(f"{org_code}E%"),
    ).count()

    # The count is only a starting point: a deleted employee, or a company's
    # own employee ID that happens to look like a generated one, can leave
    # count+1 already in use. Skip forward to the first free code
    # (compared case-insensitively, as employee IDs are).
    seq = payroll_count + 1
    while True:
        candidate = f"{org_code}E{seq:05d}"
        taken = organization_scoped(db, PayrollEmployee, organization_id).with_entities(PayrollEmployee.id).filter(
            func.upper(PayrollEmployee.employee_code) == candidate.upper(),
        ).first()
        if not taken:
            return candidate
        seq += 1


def generate_business_code(
    db: Session,
    organization_id: int,
    prefix: str,
    table: Type,
    code_column: str,
    date_format: Optional[str] = None,
    seq_width: int = 3,
) -> str:
    """Generic per-org business code generator (same contract as the main
    platform's, but resolving the org code from our own Organization table)."""
    from app.modules.organizations.models import Organization

    db.execute(
        text("SELECT pg_advisory_xact_lock(:org_key)"),
        {"org_key": organization_id + 8000000 + hash(prefix) % 1000000},
    )

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    org_code = org.organization_code if org and org.organization_code else "UNK"

    date_part = ""
    if date_format:
        date_part = datetime.now().strftime(date_format)

    # Bug 22 (2026-12-16): the next number is the highest number already used with this prefix + 1, never "count + 1". Deleting a
    # run removes its payslips, so the count dropped while later numbers stayed: count + 1 was then a number already in use, the
    # insert failed on the unique payslip number and creating a run answered 500 ("Something went wrong on the server").
    stem = f"{org_code}{prefix}{date_part}"
    column = getattr(table, code_column)
    highest = 0
    for (code,) in db.query(column).filter(table.organization_id == organization_id, column.like(f"{stem}%")):
        tail = (code or "")[len(stem):]
        if tail.isdigit():
            highest = max(highest, int(tail))

    return f"{stem}{(highest + 1):0{seq_width}d}"


def get_org_code(db: Session, organization_id: int) -> str:
    """Get the organization abbreviation code, or 'UNK' if not found."""
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    return org.organization_code if org and org.organization_code else "UNK"
