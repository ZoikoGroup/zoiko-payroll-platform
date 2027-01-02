"""
scripts/seed_statutory_report_templates.py
--------------------------------------------
Seeds concrete, named Report Templates for the statutory forms explicitly
named in the India/UK configuration packs (Form 130 TDS certificate, Form
138 quarterly TDS statement + its Q1-Q4 filing calendar, UK P60, and a UK
EPS/FPS-style employer summary) — Phase 3 of the Report Template system.
Later additions: Canada (T4/RL-1/ROE/PD7A), US (W-2/941/940), Australia
(STP/SuperStream/8 state payroll-tax returns), and Germany (DE-LSTB
Lohnsteuerbescheinigung + DE-PAYROLL-SUMMARY aggregate).
Netherlands (ZP-NL-ENG-001 §16): payroll register, loonstrook (payslip data),
employer cost, loonaangifte reconciliation summary and journal — see
seed_netherlands().

This is NOT hardcoded business logic: every row is created by calling the
same validated service functions (upsert_report_template/_component/
_field, upsert_filing_calendar_entry) a Super Admin's own UI action calls,
so the real-column allow-list, component catalog, and versioning all still
apply. This script only removes the burden of typing out ~15-20 field
mappings by hand for a first-run pilot.

Seeded templates land in "Draft" status — they still require a distinct
Super Admin to Approve, Publish and Activate them through the normal
lifecycle before an Organization can generate against them. This script
does not bypass maker-checker.

Idempotent: safe to re-run (upsert_report_template/_component/_field all
look up by natural key when no id is given, so re-running updates the
existing seeded rows rather than duplicating or erroring).

Usage:
    python -m scripts.seed_statutory_report_templates
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal
from app.modules.payroll import service
from app.modules.payroll.engine.jurisdictions.singapore import statutory_summary as sg_catalog
from app.modules.payroll.models import ReportTemplate, ReportTemplateComponent, ReportTemplateComponentField
from app.modules.payroll.schemas import (
    ReportTemplateUpsert, ReportTemplateComponentUpsert, ReportTemplateFieldUpsert, FilingCalendarUpsert,
)


def _same(a, b):
    return (None if a == "" else a) == (None if b == "" else b)


def _existing_template_rows(db, template):
    """The template's components keyed by component_key, and its fields keyed
    by (component_id, field_key). Two queries."""
    components = {c.component_key: c for c in
                  db.query(ReportTemplateComponent).filter(ReportTemplateComponent.report_template_id == template.id)}
    fields = {}
    if components:
        ids = [c.id for c in components.values()]
        for f in db.query(ReportTemplateComponentField).filter(ReportTemplateComponentField.component_id.in_(ids)):
            fields[(f.component_id, f.field_key)] = f
    return components, fields


def _version_key(version):
    """"1.10" sorts after "1.9"; a version that is not numeric sorts first."""
    try:
        return tuple(int(part) for part in str(version).split("."))
    except ValueError:
        return (-1,)


def _next_version(versions):
    """The next minor version after the highest numeric one: ["1.0"] -> "1.1", ["1.0", "1.1"] -> "1.2"."""
    highest = max((_version_key(v) for v in versions if _version_key(v) != (-1,)), default=(1, 0))
    major, minor = (highest + (0,))[:2]
    return f"{major}.{minor + 1}"


def _expected_template_columns(name, report_type, country, state, reporting_year, document_scope, description,
                               regulatory_authority, effective_from, source_references):
    return {"name": name, "report_type": report_type, "jurisdiction_country": country, "jurisdiction_state": state,
            "reporting_year": reporting_year, "document_scope": document_scope, "description": description,
            "regulatory_authority": regulatory_authority, "effective_from": effective_from,
            "source_references": source_references}


def _template_lacks_sections(db, template, components):
    """True when `template` is missing a section or a field this definition has
    (e.g. an early India Form 130 with one section). Names, labels and order a
    Super Admin changed on a released version never count: the seed proposes a
    new version only to ADD content, never to undo a person's edit."""
    have_components, have_fields = _existing_template_rows(db, template)
    for component_key, _label, fields in components:
        component = have_components.get(component_key)
        if component is None:
            return True
        have = {field_key for (component_id, field_key) in have_fields if component_id == component.id}
        if any(field[0] not in have for field in fields):
            return True
    return False


# Templates deliberately retired: a Superseded version of these is never re-seeded as a new Draft.
# BS-NIB (per-employee NIB statement) is replaced by BS-C10, the employer NIB return in the 2026-12-17 catalogue.
RETIRED_TEMPLATE_KEYS = frozenset({"BS-NIB"})


def _seed_template(db, *, template_key, name, report_type, country, reporting_year, document_scope, components, state=None,
                   description=None, regulatory_authority=None, effective_from=None, source_references=None):
    """`components` = [(component_key, label, [(field_key, label, field_type, data_source_kind, source_column, aggregation), ...])]

    Genuinely idempotent (matching this module's own docstring, which
    upsert_report_template alone does NOT guarantee): once a real Super
    Admin has moved a previously-seeded template past Draft/Review/
    Approved in production, upsert_report_template's own editability
    guard correctly refuses to silently rewrite it in place — but that
    means a straight re-run of this whole script would crash on the
    FIRST such promoted template and never reach any jurisdiction seeded
    after it. Checked here via the exact same (template_key, version)
    natural-key lookup upsert_report_template itself uses, so an
    already-promoted row is skipped with a clear message instead of
    raising — no template is ever edited in place either way; a
    genuinely new version still upserts normally.

    Review/Approved are skipped too (Phase 5.6): upserting them passes
    status="Draft" and approvedById=None, which silently demoted a
    reviewed template and cleared its approver on every re-run. Only a
    template still in Draft is refreshed from this script.

    New version (2026-12-21): when the latest version is Published or Active
    and lacks a section or field of this definition, the definition is seeded as
    the NEXT version (1.0 -> 1.1, ...) in Draft, linked to the released one,
    which is never touched. Released templates seeded before sections were
    added (e.g. India Forms 130 / 138 / 123) get the current sections this
    way; a Super Admin approves and activates the new version as usual
    (supersede the old Active one first). A released version that already
    has every section and field (renamed or relabelled by a Super Admin or
    not), a Superseded one that a later version replaced (or that is listed in
    RETIRED_TEMPLATE_KEYS) and a Draft a person edited are left alone. A
    Superseded version with no Published/Active version gets the next version
    in Draft (2026-12-30), because otherwise the form is gone for good.
    """
    versions = db.query(ReportTemplate).filter(ReportTemplate.template_key == template_key).all()
    latest = max(versions, key=lambda t: (_version_key(t.version), t.id)) if versions else None
    version, existing = "1.0", None
    if latest is not None:
        if latest.status == "Draft":
            if latest.version != "1.0" and latest.content_editor_id is not None:
                print(f"  SKIP {template_key} v{latest.version} — a Draft edited by a person (id={latest.id}); not re-seeding.")
                return latest
            version, existing = latest.version, latest
        elif latest.status in ("Published", "Active") and _template_lacks_sections(db, latest, components):
            version = _next_version([t.version for t in versions])
            print(f"  NEW VERSION {template_key} v{version} (Draft) — v{latest.version} is {latest.status} and lacks "
                  f"sections of the current definition; v{latest.version} is not changed.")
        elif (latest.status == "Superseded" and template_key not in RETIRED_TEMPLATE_KEYS
              and not any(t.status in ("Published", "Active") for t in versions)):
            # 2026-12-30 (Bahamas C10): the only released version was superseded and nothing replaced it, so the
            # form had gone from every organisation and Superseded is final. Seed the next version in Draft for a
            # Super Admin to approve and activate; the superseded version stays as history.
            version = _next_version([t.version for t in versions])
            print(f"  NEW VERSION {template_key} v{version} (Draft) — v{latest.version} is Superseded with no live "
                  f"version; v{latest.version} is not changed.")
        else:
            print(f"  SKIP {template_key} v{latest.version} — already {latest.status} (id={latest.id}); not re-seeding.")
            return latest
    # Only rows that are missing or differ from this definition are written.
    # Each write still goes through the same validated service upsert (Draft-
    # only editability, component allow-list, field validation, audit), but
    # an unchanged template / component / field is not re-upserted: doing so
    # cost one commit plus several round trips per row, so a re-run against a
    # remote database took minutes per template and wrote an audit row for
    # every no-op.
    expected = _expected_template_columns(name, report_type, country, state, reporting_year, document_scope, description,
                                          regulatory_authority, effective_from, source_references)
    have_components, have_fields = _existing_template_rows(db, existing) if existing is not None else ({}, {})
    edited_by_person = existing is not None and existing.content_editor_id is not None   # read before any write
    writes = 0
    if existing is not None and all(_same(getattr(existing, col), val) for col, val in expected.items()):
        template = existing
    else:
        template = service.upsert_report_template(
            db, ReportTemplateUpsert(
                templateKey=template_key, name=name, reportType=report_type, version=version,
                jurisdictionCountry=country, jurisdictionState=state, reportingYear=reporting_year, documentScope=document_scope,
                changeSummary="Seeded via scripts/seed_statutory_report_templates.py" + (
                    f" (new version: v{latest.version} was {latest.status} with older content)"
                    if existing is None and latest is not None else ""),
                description=description, regulatoryAuthority=regulatory_authority, effectiveFrom=effective_from,
                sourceReferences=source_references,
            ), actor_id=None,
        )
        writes += 1
    for sort_order, (component_key, label, fields) in enumerate(components):
        component = have_components.get(component_key)
        if component is None or not _same(component.label, label) or component.sort_order != sort_order:
            component = service.upsert_report_component(
                db, template.id, ReportTemplateComponentUpsert(componentKey=component_key, label=label, sortOrder=sort_order),
                actor_id=None,
            )
            writes += 1
        for field_sort_order, (field_key, field_label, field_type, data_source_kind, source_column, aggregation) in enumerate(fields):
            field = have_fields.get((component.id, field_key))
            if field is not None and field.sort_order == field_sort_order and all(_same(getattr(field, col), val) for col, val in (
                    ("label", field_label), ("field_type", field_type), ("data_source_kind", data_source_kind),
                    ("source_column", source_column), ("aggregation", aggregation))):
                continue
            service.upsert_report_field(
                db, component.id, ReportTemplateFieldUpsert(
                    fieldKey=field_key, label=field_label, fieldType=field_type,
                    dataSourceKind=data_source_kind, sourceColumn=source_column, aggregation=aggregation,
                    sortOrder=field_sort_order,
                ), actor_id=None,
            )
            writes += 1
    # A section the definition no longer has is removed from a Draft no person edited (2026-12-30: the Bahamas
    # wage register became a monthly form); a hand-edited Draft keeps everything.
    if existing is not None and not edited_by_person:
        wanted = {c[0] for c in components}
        for component_key, component in have_components.items():
            if component_key not in wanted:
                service.delete_report_component(db, component.id, actor_id=None)
                writes += 1
    if existing is not None and writes == 0:
        print(f"  unchanged {template_key} v{template.version} (id={template.id}, Draft); already up to date.")
    else:
        print(f"  seeded {template_key} v{template.version} (id={template.id}, status={template.status}, {writes} row(s) written)")
    return template


def gy_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for Guyana's 2026 filings, per the 2026 specimen pack
    (Caribbean reports 2 P6, 2026-12-28): Form 5 on the 14th and the NIS F200F2 / F200F6 / F200F3 on the 15th of
    the next month, Form 2 by 31 January; weekend dates move to the Monday, the same dates the reports show
    (service.gy_form5_due_date / gy_nis_due_date / gy_form2_due_date). Form 7B stays 28 February."""
    import calendar as _calendar

    rows = []
    for month in range(1, 13):
        label = date(2026, month, _calendar.monthrange(2026, month)[1]).strftime("%B 2026")
        rows.append(("GY_FORM_5", f"2026-{month:02d}", label, service.gy_form5_due_date(2026, month)))
        for report_type in ("GY_NIS_SCHEDULE", "GY_NIS_F200F6", "GY_NIS_F200F3"):
            rows.append((report_type, f"2026-{month:02d}", label, service.gy_nis_due_date(2026, month)))
    rows.append(("GY_FORM_2", "ANNUAL", "Calendar year 2026", service.gy_form2_due_date(2026)))
    rows.append(("FORM_7B", "ANNUAL", "Calendar year 2026", date(2027, 2, 28)))
    return rows


def jm_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for Jamaica's 2026 filings (Caribbean reports 2 P6,
    2026-12-28): SO1 with NHT and HEART by the 14th of the next month; SO2, NIS contribution history and the C7
    certificates by 31 March 2027; weekend dates move to the Monday (service.jm_monthly_due_date /
    jm_annual_due_date)."""
    import calendar as _calendar

    rows = []
    for month in range(1, 13):
        label = date(2026, month, _calendar.monthrange(2026, month)[1]).strftime("%B 2026")
        for report_type in ("JM_S01", "JM_NHT", "JM_HEART"):
            rows.append((report_type, f"2026-{month:02d}", label, service.jm_monthly_due_date(2026, month)))
    for report_type in ("JM_S02", "JM_NIS_HISTORY", "JM_C7"):
        rows.append((report_type, "ANNUAL", "Calendar year 2026", service.jm_annual_due_date(2026)))
    return rows


def za_filing_calendar_2026_27():
    """(report_type, period_key, period_label, due_date) for South Africa's 2026/27 tax year (1 March 2026 - 28
    February 2027; South Africa reports P1, 2026-12-30), per the specimen pack: EMP201, the UIF declaration and UI-19
    by the 7th of the next month, moved back to the preceding business day (no 7th in this year is a public holiday,
    so only weekends move it); the interim EMP501 by 31 October 2026; the annual EMP501 and the IRP5 / IT3(a)
    certificates by 31 May 2027. The reports work out the same dates (south_africa_reports)."""
    from app.modules.payroll import south_africa_reports as zr

    rows = []
    for year, month in zr.tax_year_months(2027):
        for report_type in ("ZA_EMP201", "ZA_UIF_DECLARATION", "ZA_UI19"):
            rows.append((report_type, f"{year}-{month:02d}", zr.month_label(year, month),
                         zr.monthly_due_date(year, month)))
    rows.append(("ZA_EMP501_INTERIM", "INTERIM", "March - August 2026", zr.emp501_interim_due(2027)))
    for report_type in ("ZA_EMP501_ANNUAL", "ZA_IRP5"):
        rows.append((report_type, "ANNUAL", "Tax year 2027 (March 2026 - February 2027)", zr.emp501_annual_due(2027)))
    return rows


def bs_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for The Bahamas's
    2026 C10 returns: the C10 for month M (and its NIB payment) is due on
    the 15th of month M+1 — see the call site in run()."""
    import calendar as _calendar

    rows = []
    for month in range(1, 13):
        label = date(2026, month, _calendar.monthrange(2026, month)[1]).strftime("%B 2026")
        for report_type in ("BS_C10", "BS_NIB_ARREARS"):     # arrears reconciled with the same payment (P6, 2026-12-27)
            rows.append((report_type, f"2026-{month:02d}", label, date(2026 + (month == 12), month % 12 + 1, 15)))
    return rows


def ky_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for the Cayman Islands' 2026 pension filings (Caribbean
    reports P6, 2026-12-27): the pension remittance schedule and its reconciliation for month M by the 15th of M+1
    (a weekend moves to the next working day), the same date the reports print. Health premiums are due on the
    insurer's own terms, so they have no calendar rows."""
    import calendar as _calendar

    from app.modules.payroll import service

    rows = []
    for month in range(1, 13):
        label = date(2026, month, _calendar.monthrange(2026, month)[1]).strftime("%B 2026")
        for report_type in ("KY_PENSION_SUBMISSION", "KY_PENSION_RECON"):
            rows.append((report_type, f"2026-{month:02d}", label, service.ky_pension_due_date(2026, month)))
    return rows


def _next_business_day(day):
    """A due date on a Saturday or Sunday moves to the Monday (owner decision
    for Puerto Rico, 2026-12-15; public holidays are not modelled)."""
    from datetime import timedelta

    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def pr_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for Puerto Rico's
    2026 filings (ZP-PR-ENG-001 §1): 499 R-1B, 941 and DTRH quarterly, due
    the last day of the month after the quarter; 940, W-2PR (Hacienda and
    SSA copies) and W-3PR by 31 January; 499 R-3 by 28 February. Weekend
    dates move to the next business day — see the call site in run()."""
    quarter_due = {1: date(2026, 4, 30), 2: date(2026, 7, 31), 3: date(2026, 10, 31), 4: date(2027, 1, 31)}
    rows = []
    for report_type in ("PR_499R1B", "PR_941", "PR_DTRH_QUARTERLY"):
        for quarter, due in quarter_due.items():
            rows.append((report_type, f"Q{quarter}", f"Q{quarter} 2026", _next_business_day(due)))
    for report_type in ("PR_940", "PR_W2PR", "PR_W2PR_SSA", "PR_W3PR"):
        rows.append((report_type, "ANNUAL", "Calendar year 2026", _next_business_day(date(2027, 1, 31))))
    rows.append(("PR_499R3", "ANNUAL", "Calendar year 2026", _next_business_day(date(2027, 2, 28))))
    # 499 R-1A monthly deposit, the 15th of the next month (Caribbean reports 2 P6, 2026-12-28).
    for month in range(1, 13):
        label = date(2026, month, 1).strftime("%B 2026")
        rows.append(("PR_499R1A", f"2026-{month:02d}", label, service.pr_499r1a_due_date(2026, month)))
    return rows


def _pr_templates():
    """Puerto Rico forms added for ZP-PR-ENG-001 §1 (2026-12-15). Values are
    computed by their own generators (generate_pr_withholding_certificate,
    generate_pr_499r3, generate_pr_w3pr, generate_pr_w2pr); source columns
    are real-column placeholders, the same convention as PR-499R1B."""
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_hacienda_ein", "Hacienda Employer Identification Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
    ])
    employee = ("employee_info", "Employee Information", [
        ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
    ])
    certificate = ("certificate", "Withholding Exemption Certificate", [
        ("personalExemption", "Personal Exemption", "currency", "PAYSLIP_ITEM", "tds", None),
        ("dependentsCount", "Number of Dependents", "number", "PAYSLIP_ITEM", "tds", None),
        ("dependentsExemptionTotal", "Exemption for Dependents", "currency", "PAYSLIP_ITEM", "tds", None),
        ("deductionAllowance", "Allowance for Deductions", "currency", "PAYSLIP_ITEM", "tds", None),
        ("additionalWithholding", "Additional Withholding Requested", "currency", "PAYSLIP_ITEM", "tds", None),
    ])
    w2pr = [
        employer,
        employee,
        ("box_wages", "Wages & PR Tax Withheld", [
            ("box_wages", "Total Wages Paid", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
            ("box_pr_tax_withheld", "Puerto Rico Income Tax Withheld", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
        ]),
        ("box_ss_medicare", "Social Security & Medicare", [
            ("box_ss_wages", "Social Security Wages (wage-base capped)", "currency", "PAYSLIP_ITEM", "social_security", "SUM_YTD"),
            ("box_ss_tax", "Social Security Tax Withheld", "currency", "PAYSLIP_ITEM", "social_security", "SUM_YTD"),
            ("box_medicare_wages", "Medicare Wages", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
            ("box_medicare_tax", "Medicare Tax Withheld (incl. Additional Medicare)", "currency", "PAYSLIP_ITEM", "medicare", "SUM_YTD"),
        ]),
        ("box_sinot", "SINOT", [
            ("box_sinot", "SINOT Withheld (Employee)", "currency", "PAYSLIP_ITEM", "state_disability_insurance", "SUM_YTD"),
        ]),
    ]
    return [
        # Caribbean reports 2 P2 (2026-12-28): 499R-1A monthly deposit (generate_pr_499r1a).
        dict(template_key="PR-499R1A", name="Form 499R-1A - Monthly Deposit of Income Tax Withheld",
             report_type="PR_499R1A", document_scope="AGGREGATE", regulatory_authority="Hacienda",
             description="Monthly: Puerto Rico income tax withheld from salaries in the month, by employee, matched "
                         "to the deposit made with Hacienda. Due the 15th of the next month.",
             components=[
                 ("employer_info", "Employer Information", [
                     ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                     ("employer_hacienda_ein", "Hacienda Employer Identification Number", "text", "EMPLOYER_PROFILE",
                      "tax_no", None),
                 ]),
                 ("withholding", "Wages, Withholding & Deposit", [
                     ("employee_count", "Number of Employees", "number", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_wages", "Total Wages Paid", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                     ("total_pr_withholding", "Puerto Rico Income Tax Withheld", "currency", "PAYSLIP_ITEM", "tds",
                      "SUM_RUN"),
                     ("paid_to_hacienda", "Deposited with Hacienda", "currency", "PAYSLIP_ITEM", "tds", None),
                 ]),
             ]),
        dict(template_key="PR-499R4", name="Form 499 R-4 - Employee Withholding Exemption Certificate",
             report_type="PR_499R4", document_scope="PER_EMPLOYEE", regulatory_authority="Hacienda",
             description="Onboarding / when changed: statement of the employee's Approved withholding exemption "
                         "certificate (default personal exemption when none is on file).",
             components=[employer, employee, certificate]),
        dict(template_key="PR-499R4-1", name="Form 499 R-4.1 - Employee Withholding Exemption Certificate",
             report_type="PR_499R4_1", document_scope="PER_EMPLOYEE", regulatory_authority="Hacienda",
             description="Onboarding / when changed: statement of the employee's Approved withholding exemption "
                         "certificate (R-4.1 variant).",
             components=[employer, employee, certificate]),
        dict(template_key="PR-499R3", name="Form 499 R-3 - Employer Reconciliation of Income Tax Withheld",
             report_type="PR_499R3", document_scope="AGGREGATE", regulatory_authority="Hacienda",
             description="Annual: wages and Puerto Rico income tax withheld for the year, reconciled quarter by "
                         "quarter against the generated 499 R-1B returns.",
             components=[employer, ("totals", "Annual Wages & Withholding", [
                 ("employee_count", "Number of Employees", "number", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_wages", "Total Wages Paid", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_pr_withholding", "Puerto Rico Income Tax Withheld", "currency", "PAYSLIP_ITEM", "tds", None),
                 ("total_r1b_withholding", "Withholding Reported on 499 R-1B (Q1-Q4)", "currency", "PAYSLIP_ITEM", "tds", None),
             ])]),
        dict(template_key="PR-W3PR", name="W-3(PR) - Transmittal of Wage and Tax Statements",
             report_type="PR_W3PR", document_scope="AGGREGATE", regulatory_authority="SSA",
             description="Annual: totals of the year's W-2PR statements, with a check that every employee paid in "
                         "the year has one.",
             components=[employer, ("totals", "Totals of W-2PR Statements", [
                 ("statement_count", "Number of W-2PR Statements", "number", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_wages", "Total Wages", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_pr_tax_withheld", "Puerto Rico Income Tax Withheld", "currency", "PAYSLIP_ITEM", "tds", None),
                 ("total_ss_wages", "Social Security Wages", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_ss_tax", "Social Security Tax Withheld", "currency", "PAYSLIP_ITEM", "social_security", None),
                 ("total_medicare_wages", "Medicare Wages", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_medicare_tax", "Medicare Tax Withheld", "currency", "PAYSLIP_ITEM", "medicare", None),
             ])]),
        dict(template_key="PR-W2PR-SSA", name="W-2PR - Puerto Rico Wage and Tax Statement (SSA)",
             report_type="PR_W2PR_SSA", document_scope="PER_EMPLOYEE", regulatory_authority="SSA",
             description="Annual, per employee: the W-2PR as filed with SSA — the same statement as Form "
                         "499R-2/W-2PR (one form since 2021), generated by the same calculation.",
             components=w2pr),
    ]


def do_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for the Dominican Republic's 2026 filings (ZP-DO-ENG-001 §10,
    consolidated catalogue; Bug 16, 2026-12-16): IR-3 and IR-4 for month M by the 10th of M+1; TSS/SUIR, the TSS
    payment and INFOTEP by the 3rd business day of M+1; IR-13 by 28 February 2027. Weekend dates move to the next
    business day (public holidays are not modelled). TSS novelties are event-driven, so they have no calendar rows.
    The dates come from the same service helpers the reports print."""
    import calendar as _calendar

    from app.modules.payroll import service

    rows = []
    for month in range(1, 13):
        label = date(2026, month, _calendar.monthrange(2026, month)[1]).strftime("%B 2026")
        for report_type in ("DO_IR3", "DO_IR4", "DO_IR17"):      # IR-17 added in Caribbean reports P6 (2026-12-27)
            rows.append((report_type, f"2026-{month:02d}", label, service.do_ir3_due_date(2026, month)))
        for report_type in ("DO_TSS_SUIR", "DO_TSS_PAYMENT", "DO_INFOTEP"):
            rows.append((report_type, f"2026-{month:02d}", label, service.do_tss_payment_due_date(2026, month)))
    rows.append(("IR13", "ANNUAL", "Calendar year 2026", _next_business_day(date(2027, 2, 28))))
    return rows


def _do_templates():
    """Dominican Republic outputs added for the consolidated catalogue (Bug 15, 2026-12-16). IR-4, TSS novelties, TSS
    payment and INFOTEP are monthly (their own generators; source columns are real-column placeholders, the same
    convention as DO-IR3); payslip, bank payment and journal are per payroll run (generic payslip-column generator),
    the same as The Bahamas. Not built (need data the platform does not store): IR-10 election record, final pay /
    termination statement, Christmas salary record, profit participation statement."""
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_rnc", "RNC", "text", "EMPLOYER_PROFILE", "tax_no", None),
    ])
    employee = ("employee_info", "Employee Information", [
        ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
        ("designation", "Designation", "text", "PAYSLIP_ITEM", "designation", None),
    ])
    period = [
        ("period_label", "Pay Period", "text", "PAYROLL_RUN", "period_label", None),
        ("pay_date", "Pay Date", "date", "PAYROLL_RUN", "pay_date", None),
    ]
    run_totals = ("totals", "Run Totals", [
        ("total_gross", "Total Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
        ("total_isr", "Total ISR", "currency", "PAYSLIP_ITEM", "tds", "SUM_RUN"),
        ("total_sfs_employee", "Total SFS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", "SUM_RUN"),
        ("total_pension_employee", "Total Pension (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", "SUM_RUN"),
        ("total_deductions", "Total Deductions", "currency", "PAYSLIP_ITEM", "total_deductions", "SUM_RUN"),
        ("total_net_pay", "Total Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", "SUM_RUN"),
        ("total_sfs_employer", "Total SFS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", "SUM_RUN"),
        ("total_pension_employer", "Total Pension (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", "SUM_RUN"),
        ("total_srl_employer", "Total SRL (Employer)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", "SUM_RUN"),
        ("total_infotep_employer", "Total INFOTEP (Employer)", "currency", "PAYSLIP_ITEM", "employer_ni", "SUM_RUN"),
    ])

    def placeholders(*fields):      # (key, label, type): values computed by the DO generator; column is a placeholder
        return [(k, label, kind, "PAYSLIP_ITEM", "gross_pay", None) for k, label, kind in fields]

    return [
        dict(template_key="DO-IR4", name="DGII IR-4 — Monthly Salary Withholding Detail", report_type="DO_IR4",
             document_scope="AGGREGATE", regulatory_authority="DGII",
             description="Monthly, before IR-3 (due the 10th of the next month): per-employee gross, SFS and pension "
                         "deducted, taxable base and ISR withheld — the detail IR-3 totals.",
             components=[employer, ("totals", "Employer Totals (ISR Withholding Detail)", placeholders(
                 ("total_employee_count", "Employee Count", "number"), ("total_gross_pay", "Total Gross Pay", "currency"),
                 ("total_sfs_employee", "Total SFS (Employee)", "currency"),
                 ("total_pension_employee", "Total Pension (Employee)", "currency"),
                 ("total_taxable_base", "Total Taxable Base", "currency"), ("total_isr_withheld", "Total ISR Withheld", "currency")))]),
        dict(template_key="DO-TSS-NOVELTIES", name="TSS Novelties — Hires and Exits", report_type="DO_TSS_NOVELTIES",
             document_scope="AGGREGATE", regulatory_authority="TSS",
             description="Hires and exits in the month, each to be reported to TSS by the next business day after the event.",
             components=[employer, ("totals", "Hires and Exits", placeholders(
                 ("total_hires", "Hires", "number"), ("total_exits", "Exits", "number")))]),
        dict(template_key="DO-TSS-PAYMENT", name="TSS Notification and Payment", report_type="DO_TSS_PAYMENT",
             document_scope="AGGREGATE", regulatory_authority="TSS",
             description="Monthly: SFS, pension, SRL and INFOTEP due, the due date (3rd business day of the next month) "
                         "and lines for the payment date and TSS receipt reference.",
             components=[employer, ("totals", "TSS Due for the Month", placeholders(
                 ("total_employee_count", "Employee Count", "number"), ("total_sfs", "SFS (Employee + Employer)", "currency"),
                 ("total_pension", "Pension (Employee + Employer)", "currency"), ("total_srl", "SRL (Employer)", "currency"),
                 ("total_infotep", "INFOTEP (Employer)", "currency"), ("total_due", "Total TSS Due", "currency")))]),
        dict(template_key="DO-INFOTEP", name="INFOTEP Contribution Statement", report_type="DO_INFOTEP",
             document_scope="AGGREGATE", regulatory_authority="INFOTEP",
             description="Monthly: the employer's 1% INFOTEP contribution per employee and in total.",
             components=[employer, ("totals", "INFOTEP (Employer 1%)", placeholders(
                 ("total_employee_count", "Employee Count", "number"), ("total_gross_pay", "Total Gross Pay", "currency"),
                 ("total_infotep_employer", "Total INFOTEP (Employer)", "currency")))]),
        # Caribbean reports P2 (2026-12-27): supplementary payments and benefits typed in as IR-17 items.
        dict(template_key="DO-IR17", name="DGII IR-17 — Other Withholdings", report_type="DO_IR17",
             document_scope="AGGREGATE", regulatory_authority="DGII",
             description="Monthly, when there is something to declare (due the 10th of the next month): payments and "
                         "benefits outside salary recorded as IR-17 items, with their value, rate and tax.",
             components=[employer, ("totals", "IR-17 Totals", placeholders(
                 ("total_items", "Items", "number"), ("total_value", "Total Value", "currency"),
                 ("total_tax", "Total Tax Withheld", "currency")))]),
        dict(template_key="DO-PAYSLIP", name="Employee Payslip", report_type="DO_PAYSLIP", document_scope="PER_EMPLOYEE",
             regulatory_authority="Ministerio de Trabajo",
             description="Every pay run: pay period, gross pay, ISR, SFS and pension deducted, net pay and the employer's "
                         "SFS / pension / SRL / INFOTEP.",
             components=[
                 ("employer_info", "Employer Information", employer[2] + period),
                 employee,
                 ("earnings", "Earnings", [
                     ("basic_salary", "Basic Pay", "currency", "PAYSLIP_ITEM", "basic_salary", None),
                     ("overtime", "Overtime", "currency", "PAYSLIP_ITEM", "overtime", None),
                     ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ]),
                 ("deductions", "ISR, SFS and Pension (Employee)", [
                     ("tds", "ISR", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("social_security", "SFS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                     ("employee_pension", "Pension / SVDS (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                 ]),
                 ("employer_contributions", "SFS / Pension / SRL / INFOTEP (Employer)", [
                     ("employer_social_security", "SFS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                     ("employer_pension", "Pension / SVDS (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                     ("employer_payroll_tax", "SRL (Employer)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", None),
                     ("employer_ni", "INFOTEP (Employer)", "currency", "PAYSLIP_ITEM", "employer_ni", None),
                 ]),
                 ("net_pay", "Deductions and Net Pay", [
                     ("total_deductions", "Total Deductions", "currency", "PAYSLIP_ITEM", "total_deductions", None),
                     ("net_pay", "Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", None),
                 ]),
             ]),
        dict(template_key="DO-BANK-PAYMENT", name="Employee Bank Payment File", report_type="DO_BANK_PAYMENT",
             document_scope="AGGREGATE", regulatory_authority="Employer",
             description="Every pay run: net pay per employee and the bank paid into (account masked to the last 4 digits). "
                         "Bank-specific file layouts are not specified.",
             components=[
                 ("employer_info", "Employer Information", employer[2] + period),
                 employee,
                 ("payment", "Payment", [
                     ("bank_name", "Bank", "text", "PAYSLIP_ITEM", "bank_name", None),
                     ("bank_account", "Account (last 4)", "text", "PAYSLIP_ITEM", "bank_account", None),
                     ("net_pay", "Net Pay Paid", "currency", "PAYSLIP_ITEM", "net_pay", None),
                 ]),
                 ("totals", "Run Totals", [
                     ("total_net_pay", "Total Net Pay Paid", "currency", "PAYSLIP_ITEM", "net_pay", "SUM_RUN"),
                 ]),
             ]),
        dict(template_key="DO-PAYROLL-JOURNAL", name="Payroll Accounting Journal", report_type="DO_PAYROLL_JOURNAL",
             document_scope="AGGREGATE", regulatory_authority="Employer",
             description="Every committed pay run: totals for the accounting journal — gross pay, ISR, employee and "
                         "employer SFS / pension, SRL, INFOTEP and net pay.",
             components=[("employer_info", "Employer Information", employer[2] + period), run_totals]),
    ]


def tt_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for Trinidad and Tobago's 2026 filings (ZP-TT-ENG-001 §9,
    consolidated catalogue; Bug 18, 2026-12-16): the monthly PAYE / Health Surcharge return, NIBTT contribution data
    and the NIS remittance for month M by the 15th of M+1; the PAYE annual return / TD4 summary and the TD4
    certificates by the end of February 2027. Weekend dates move to the Monday (public holidays are not modelled).
    TD1 (on hire / change) and the per-run statement have no due date. Same dates as the reports print."""
    import calendar as _calendar

    from app.modules.payroll import service

    rows = []
    for month in range(1, 13):
        label = date(2026, month, _calendar.monthrange(2026, month)[1]).strftime("%B 2026")
        for report_type in ("TT_MONTHLY_RETURN", "TT_NIBTT_DATA", "TT_NIS_REMITTANCE"):
            rows.append((report_type, f"2026-{month:02d}", label, service.tt_monthly_due_date(2026, month)))
    for report_type in ("TT_PAYE_ANNUAL_RETURN", "TD4"):
        rows.append((report_type, "ANNUAL", "Calendar year 2026", service.tt_annual_due_date(2026)))
    return rows


def _tt_templates():
    """Trinidad and Tobago outputs added for the consolidated catalogue (Bug 17, 2026-12-16). The PAYE annual return /
    TD4 summary (yearly) and the NIS remittance (monthly) have their own generators (source columns are real-column
    placeholders, the same convention as TT-MONTHLY-RETURN); payslip, bank payment and journal are per payroll run
    (generic payslip-column generator), the same as The Bahamas. Not built (data not stored / content not specified):
    TD1 declaration, IT76, NI184 / NI187."""
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_bir_number", "BIR File Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
    ])
    employee = ("employee_info", "Employee Information", [
        ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
        ("designation", "Designation", "text", "PAYSLIP_ITEM", "designation", None),
    ])
    period = [
        ("period_label", "Pay Period", "text", "PAYROLL_RUN", "period_label", None),
        ("pay_date", "Pay Date", "date", "PAYROLL_RUN", "pay_date", None),
    ]

    def placeholders(*fields):      # (key, label, type): values computed by the TT generator; column is a placeholder
        return [(k, label, kind, "PAYSLIP_ITEM", "gross_pay", None) for k, label, kind in fields]

    return [
        dict(template_key="TT-PAYE-ANNUAL-RETURN", name="PAYE Annual Return / TD4 Summary", report_type="TT_PAYE_ANNUAL_RETURN",
             document_scope="AGGREGATE", regulatory_authority="Board of Inland Revenue",
             description="Annual, due by the end of February: one row per employee (emoluments, PAYE, Health Surcharge, "
                         "NIS) — the TD4 figures — and the employer totals.",
             components=[employer, ("totals", "Employer Totals for the Year", placeholders(
                 ("total_employee_count", "Employee Count", "number"), ("total_salary_wages", "Total Salary / Wages", "currency"),
                 ("total_paye_tax_deducted", "Total PAYE Tax Deducted", "currency"),
                 ("total_health_surcharge", "Total Health Surcharge", "currency"),
                 ("total_nis_employee", "Total NIS (Employee)", "currency"),
                 ("total_nis_employer", "Total NIS (Employer)", "currency")))]),
        dict(template_key="TT-NIS-REMITTANCE", name="NIS Remittance", report_type="TT_NIS_REMITTANCE",
             document_scope="AGGREGATE", regulatory_authority="National Insurance Board of Trinidad and Tobago",
             description="Monthly: NIS employee and employer amounts due, the due date (month end, grace to the 15th of "
                         "the next month) and lines for the payment date and NIBTT receipt reference.",
             components=[("employer_info", "Employer Information", employer[2][:1]), ("totals", "NIS Due for the Month", placeholders(
                 ("total_employee_count", "Employee Count", "number"), ("total_nis_employee", "NIS (Employee)", "currency"),
                 ("total_nis_employer", "NIS (Employer)", "currency"), ("total_nis_due", "Total NIS Due", "currency")))]),
        dict(template_key="TT-PAYSLIP", name="Employee Payslip", report_type="TT_PAYSLIP", document_scope="PER_EMPLOYEE",
             regulatory_authority="Ministry of Labour",
             description="Every pay run: pay period, gross pay, PAYE, Health Surcharge and NIS deducted, net pay and the "
                         "employer's NIS.",
             components=[
                 ("employer_info", "Employer Information", employer[2] + period),
                 employee,
                 ("earnings", "Earnings", [
                     ("basic_salary", "Basic Pay", "currency", "PAYSLIP_ITEM", "basic_salary", None),
                     ("overtime", "Overtime", "currency", "PAYSLIP_ITEM", "overtime", None),
                     ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ]),
                 ("deductions", "PAYE, Health Surcharge and NIS (Employee)", [
                     ("tds", "PAYE", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("professional_tax", "Health Surcharge", "currency", "PAYSLIP_ITEM", "professional_tax", None),
                     ("social_security", "NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                 ]),
                 ("employer_contributions", "NIS (Employer)", [
                     ("employer_social_security", "NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                 ]),
                 ("net_pay", "Deductions and Net Pay", [
                     ("total_deductions", "Total Deductions", "currency", "PAYSLIP_ITEM", "total_deductions", None),
                     ("net_pay", "Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", None),
                 ]),
             ]),
        dict(template_key="TT-BANK-PAYMENT", name="Employee Bank Payment File", report_type="TT_BANK_PAYMENT",
             document_scope="AGGREGATE", regulatory_authority="Employer",
             description="Every pay run: net pay per employee and the bank paid into (account masked to the last 4 digits). "
                         "Bank-specific file layouts are not specified.",
             components=[
                 ("employer_info", "Employer Information", employer[2] + period),
                 employee,
                 ("payment", "Payment", [
                     ("bank_name", "Bank", "text", "PAYSLIP_ITEM", "bank_name", None),
                     ("bank_account", "Account (last 4)", "text", "PAYSLIP_ITEM", "bank_account", None),
                     ("net_pay", "Net Pay Paid", "currency", "PAYSLIP_ITEM", "net_pay", None),
                 ]),
                 ("totals", "Run Totals", [
                     ("total_net_pay", "Total Net Pay Paid", "currency", "PAYSLIP_ITEM", "net_pay", "SUM_RUN"),
                 ]),
             ]),
        dict(template_key="TT-PAYROLL-JOURNAL", name="Payroll Accounting Journal", report_type="TT_PAYROLL_JOURNAL",
             document_scope="AGGREGATE", regulatory_authority="Employer",
             description="Every committed pay run: totals for the accounting journal — gross pay, PAYE, Health Surcharge, "
                         "NIS employee and employer, deductions and net pay.",
             components=[("employer_info", "Employer Information", employer[2] + period), ("totals", "Run Totals", [
                 ("total_gross", "Total Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                 ("total_paye", "Total PAYE", "currency", "PAYSLIP_ITEM", "tds", "SUM_RUN"),
                 ("total_health_surcharge", "Total Health Surcharge", "currency", "PAYSLIP_ITEM", "professional_tax", "SUM_RUN"),
                 ("total_nis_employee", "Total NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", "SUM_RUN"),
                 ("total_deductions", "Total Deductions", "currency", "PAYSLIP_ITEM", "total_deductions", "SUM_RUN"),
                 ("total_net_pay", "Total Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", "SUM_RUN"),
                 ("total_nis_employer", "Total NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", "SUM_RUN"),
             ])]),
    ]


def uk_filing_calendar_2026_27():
    """(report_type, period_key, period_label, due_date) for the UK 2026-27 tax year (ZP-TAX-UK-2026-27-001 §18,
    consolidated catalogue; Bug 20, 2026-12-16): EPS by the 19th and the PAYE / NIC payment (electronic) by the 22nd
    after each tax month (a payment due on a weekend moves EARLIER, to the last working day before; bank holidays
    are not modelled); P60s by 31 May 2027. FPS (on or before each payday) and P45 (on leaving) have no fixed date.
    The dates come from the same service helpers the reports print."""
    from app.modules.payroll import service

    rows = []
    for month in range(1, 13):
        start, end = service.uk_tax_month_range("2026-27", month)
        label = f"Tax month {month} ({start:%d %b} - {end:%d %b %Y})"
        rows.append(("EPS", f"M{month:02d}", label, service.uk_eps_due_date("2026-27", month)))
        rows.append(("UK_PAYE_PAYMENT", f"M{month:02d}", label, service.uk_paye_payment_due_date("2026-27", month)))
    rows.append(("P60", "ANNUAL", "Tax year 2026-27", service.uk_p60_due_date("2026-27")))
    return rows


def _uk_templates():
    """UK outputs from the consolidated catalogue (Bug 19, 2026-12-16). FPS, EPS and P45 already had generators
    (generate_report_from_template / generate_uk_eps / generate_uk_employee_report) and RTI XML output but were never
    seeded; the PAYE / NIC payment (per tax month) and statutory pay records (per tax year) have their own generators;
    the pension auto-enrolment schedule is per payroll run. Not built: Class 1A / 1B (no benefits-in-kind / PSA records
    are stored) and tax-code notices (inbound HMRC instructions, not an output)."""
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_paye_reference", "Employer PAYE Reference", "text", "EMPLOYER_PROFILE", "paye_reference", None),
    ])

    def placeholders(*fields):      # (key, label, type): values computed by the UK generator; column is a placeholder
        return [(k, label, kind, "PAYSLIP_ITEM", "gross_pay", None) for k, label, kind in fields]

    return [
        dict(template_key="UK-FPS", name="Full Payment Submission (FPS)", report_type="FPS", document_scope="AGGREGATE",
             regulatory_authority="HMRC",
             description="On or before every payday: each employee's pay, PAYE, National Insurance and year-to-date "
                         "figures for the pay run (RTI XML available from Report History).",
             components=[
                 employer,
                 ("employee_info", "Employee Information", [
                     ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                     ("nino", "National Insurance Number", "text", "PAYROLL_EMPLOYEE", "nino", None),
                     ("tax_code", "Tax Code", "text", "PAYROLL_EMPLOYEE", "tax_code", None),
                     ("ni_category", "NI Category", "text", "PAYROLL_EMPLOYEE", "ni_category", None),
                     ("start_date", "Start Date", "date", "PAYROLL_EMPLOYEE", "date_of_joining", None),
                     ("leaving_date", "Leaving Date", "date", "PAYROLL_EMPLOYEE", "date_of_leaving", None),
                     ("starter_declaration", "Starter Declaration", "text", "PAYROLL_EMPLOYEE", "starter_declaration", None),
                 ]),
                 ("earnings", "Earnings", [
                     ("taxable_pay", "Taxable Pay in Period", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ]),
                 ("tax", "Tax", [
                     ("paye", "Tax Deducted", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("student_loan", "Student Loan Deduction", "currency", "PAYSLIP_ITEM", "study_loan_deduction", None),
                     ("postgraduate_loan", "Postgraduate Loan Deduction", "currency", "PAYSLIP_ITEM", "postgrad_loan_deduction", None),
                 ]),
                 ("contributions", "National Insurance", [
                     ("ni_employee", "Employee NICs", "currency", "PAYSLIP_ITEM", "ni_employee", None),
                 ]),
                 ("employer_contributions", "Employer Contributions", [
                     ("employer_ni", "Employer NICs", "currency", "PAYSLIP_ITEM", "employer_ni", None),
                 ]),
                 ("ytd", "Year-to-Date", [
                     ("taxable_pay_ytd", "Taxable Pay (Year-to-Date)", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                     ("paye_ytd", "Tax Deducted (Year-to-Date)", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
                     ("ni_employee_ytd", "Employee NICs (Year-to-Date)", "currency", "PAYSLIP_ITEM", "ni_employee", "SUM_YTD"),
                 ]),
             ]),
        dict(template_key="UK-EPS", name="Employer Payment Summary (EPS)", report_type="EPS", document_scope="AGGREGATE",
             regulatory_authority="HMRC",
             description="By the 19th after a tax month where applicable: Employment Allowance claim, statutory pay "
                         "recovered, no employees paid, final submission for the year (RTI XML available).",
             components=[employer]),
        dict(template_key="UK-P45", name="P45 - Details of Employee Leaving Work", report_type="P45",
             document_scope="PER_EMPLOYEE", regulatory_authority="HMRC",
             description="When an employee leaves: leaving date, tax code and pay and tax to date in this employment.",
             components=[
                 employer,
                 ("employee_info", "Employee Information", [
                     ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                     ("nino", "National Insurance Number", "text", "PAYROLL_EMPLOYEE", "nino", None),
                     ("leaving_date", "Leaving Date", "date", "PAYROLL_EMPLOYEE", "date_of_leaving", None),
                 ]),
                 ("tax", "Tax", [
                     ("tax_code", "Tax Code at Leaving", "text", "PAYROLL_EMPLOYEE", "tax_code", None),
                 ]),
                 ("ytd", "Year-to-Date", [
                     ("total_pay_ytd", "Total Pay to Date", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                     ("total_tax_ytd", "Total Tax to Date", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
                 ]),
             ]),
        dict(template_key="UK-PAYE-PAYMENT", name="HMRC PAYE / NIC Payment", report_type="UK_PAYE_PAYMENT",
             document_scope="AGGREGATE", regulatory_authority="HMRC",
             description="Every tax month (6th - 5th): PAYE, employee and employer NICs and student loan deductions due, "
                         "the due date (22nd, electronic) and lines for the payment date and reference.",
             components=[employer, ("totals", "PAYE / NIC Due for the Tax Month", placeholders(
                 ("total_employee_count", "Employee Count", "number"), ("total_paye", "PAYE", "currency"),
                 ("total_ni_employee", "Employee NICs", "currency"), ("total_ni_employer", "Employer NICs", "currency"),
                 ("total_student_loan", "Student / Postgraduate Loan", "currency"), ("total_due", "Total Due", "currency")))]),
        dict(template_key="UK-PENSION-AE", name="Pension Auto-Enrolment Contribution Schedule", report_type="UK_PENSION_AE",
             document_scope="AGGREGATE", regulatory_authority="The Pensions Regulator",
             description="Every pay period: each employee's auto-enrolment status, pay and employee / employer pension "
                         "contributions for the pension provider (the provider's own file / API format is not specified).",
             components=[
                 ("employer_info", "Employer Information", employer[2] + [
                     ("period_label", "Pay Period", "text", "PAYROLL_RUN", "period_label", None),
                     ("pay_date", "Pay Date", "date", "PAYROLL_RUN", "pay_date", None),
                 ]),
                 ("employee_info", "Employee Information", [
                     ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
                     ("auto_enrolment_status", "Auto-Enrolment Status", "text", "PAYSLIP_ITEM", "auto_enrolment_status", None),
                 ]),
                 ("contributions", "Pension Contributions", [
                     ("gross_pay", "Pay in Period", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("employee_pension", "Employee Contribution", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                     ("employer_pension", "Employer Contribution", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                 ]),
                 ("totals", "Run Totals", [
                     ("total_employee_pension", "Total Employee Contributions", "currency", "PAYSLIP_ITEM", "employee_pension", "SUM_RUN"),
                     ("total_employer_pension", "Total Employer Contributions", "currency", "PAYSLIP_ITEM", "employer_pension", "SUM_RUN"),
                 ]),
             ]),
        dict(template_key="UK-STATUTORY-PAY-RECORDS", name="Statutory Pay Records", report_type="UK_STATUTORY_PAY_RECORDS",
             document_scope="AGGREGATE", regulatory_authority="HMRC",
             description="Per tax year: every SMP / SPP / SAP / ShPP / SPBP / SNCP claim with its dates, status and the "
                         "amount fixed at approval — the records behind the FPS payments and EPS recovery.",
             components=[("employer_info", "Employer Information", employer[2][:1]), ("totals", "Statutory Pay for the Tax Year", placeholders(
                 ("total_records", "Records", "number"), ("total_statutory_pay", "Total Statutory Pay", "currency")))]),
        # UK/CA reports Phase 4 (2026-12-18): built by generate_uk_p32 / generate_uk_p11d.
        dict(template_key="UK-P32", name="P32 - Employer Payment Record", report_type="UK_P32",
             document_scope="AGGREGATE", regulatory_authority="HMRC",
             description="Per tax year: PAYE, student / postgraduate loans and Class 1 NIC for each tax month from "
                         "finalized payroll, the amount due and its due date (the 22nd, electronic).",
             components=[employer, ("totals", "Payments Due for the Tax Year", placeholders(
                 ("total_paye", "PAYE Tax", "currency"), ("total_student_loan", "Student / Postgraduate Loans", "currency"),
                 ("total_ni_employee", "Employee NI", "currency"), ("total_ni_employer", "Employer NI", "currency"),
                 ("total_due", "Total Due", "currency")))]),
        dict(template_key="UK-P11D", name="P11D / P11D(b) - Benefits and Class 1A NICs", report_type="UK_P11D",
             document_scope="AGGREGATE", regulatory_authority="HMRC",
             description="Per tax year, due 6 July: each employee's benefits and expenses (cash equivalents entered "
                         "under Statutory records) and the P11D(b) Class 1A NICs return (payment due 22 July).",
             components=[employer, ("totals", "P11D(b) Totals", placeholders(
                 ("total_p11d_forms", "Number of P11D Forms", "number"),
                 ("total_benefits", "Total Benefits Liable to Class 1A", "currency"),
                 ("class_1a_nic", "Class 1A NICs Payable", "currency")))]),
    ]


def bb_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for Barbados' 2026 filings (Bug 29, 2026-12-16; dates confirmed
    by the owner): the TAMIS monthly PAYE return, NIS earnings schedule and NIS payment record for month M by the 15th of
    M+1; the annual PAYE third-party return by 31 March 2027. Weekend dates move to the next working day. Same dates as
    the reports print."""
    import calendar as _calendar

    from app.modules.payroll import service

    rows = []
    for month in range(1, 13):
        label = date(2026, month, _calendar.monthrange(2026, month)[1]).strftime("%B 2026")
        for report_type in ("BB_TAMIS_MONTHLY_PAYE", "BB_NIS_EARNINGS_SCHEDULE", "BB_NIS_PAYMENT_RECORD"):
            rows.append((report_type, f"2026-{month:02d}", label, service.bb_monthly_due_date(2026, month)))
    rows.append(("BB_ANNUAL_PAYE_RETURN", "ANNUAL", "Calendar year 2026", service.bb_annual_due_date(2026)))
    return rows


def _bb_templates():
    """Barbados outputs added for the catalogue (Bug 28, 2026-12-16): the annual PAYE third-party return (per year), the
    NIS contribution payment record (per month) and the NIS termination / layoff certificate (per employee), each with
    its own generator (source columns are real-column placeholders, the same convention as BB-TAMIS-MONTHLY-PAYE). Not
    built: the employee tax declaration / tax-code record (no declaration fields are stored)."""
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_tamis_tin", "TAMIS TIN", "text", "EMPLOYER_PROFILE", "tax_no", None),
    ])

    def placeholders(*fields):
        return [(k, label, kind, "PAYSLIP_ITEM", "gross_pay", None) for k, label, kind in fields]

    return [
        dict(template_key="BB-ANNUAL-PAYE-RETURN", name="Annual PAYE Third-Party Return", report_type="BB_ANNUAL_PAYE_RETURN",
             document_scope="AGGREGATE", regulatory_authority="Barbados Revenue Authority",
             description="Annually, by 31 March: one row per employee (TAMIS TIN, remuneration, PAYE, NIS) and the "
                         "employer totals for the year.",
             components=[employer, ("totals", "Employer Totals for the Year", placeholders(
                 ("total_employee_count", "Employee Count", "number"), ("total_remuneration", "Total Remuneration", "currency"),
                 ("total_paye_tax_deducted", "Total PAYE Deducted", "currency"),
                 ("total_nis_employee", "Total NIS (Employee)", "currency"),
                 ("total_nis_employer", "Total NIS (Employer)", "currency")))]),
        dict(template_key="BB-NIS-PAYMENT-RECORD", name="NIS Contribution Payment Record", report_type="BB_NIS_PAYMENT_RECORD",
             document_scope="AGGREGATE", regulatory_authority="National Insurance and Social Security Service",
             description="Monthly: NIS employee and employer amounts due, the due date (15th of the next month) and lines "
                         "for the payment date and NISSS receipt reference.",
             components=[("employer_info", "Employer Information", employer[2][:1]), ("totals", "NIS Due for the Month", placeholders(
                 ("total_employee_count", "Employee Count", "number"), ("total_nis_employee", "NIS (Employee)", "currency"),
                 ("total_nis_employer", "NIS (Employer)", "currency"), ("total_nis_due", "Total NIS Due", "currency")))]),
        dict(template_key="BB-NIS-TERMINATION-CERTIFICATE", name="NIS Termination / Layoff Certificate",
             report_type="BB_NIS_TERMINATION_CERTIFICATE", document_scope="PER_EMPLOYEE",
             regulatory_authority="National Insurance and Social Security Service",
             description="When employment ends: employment dates and the insurable earnings and NIS contributions for the "
                         "12 months to the leaving date.",
             components=[employer, ("employee_info", "Employee Information", [
                 ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                 ("start_date", "Start Date", "date", "PAYROLL_EMPLOYEE", "date_of_joining", None),
                 ("leaving_date", "Leaving Date", "date", "PAYROLL_EMPLOYEE", "date_of_leaving", None)])]),
        # Caribbean reports P3 (2026-12-27): the employee's A47:001 declaration, from the A47 fields.
        dict(template_key="BB-A47-001", name="A47:001 — Employee Declaration", report_type="BB_A47_001",
             document_scope="PER_EMPLOYEE", regulatory_authority="Barbados Revenue Authority",
             description="On hiring and whenever it changes: the employee's TAMIS TIN, NIS number and the allowances and "
                         "claims declared on the A47 fields. Payroll does not read them.",
             components=[employer, ("employee_info", "Employee Information", [
                 ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                 ("start_date", "Start Date", "date", "PAYROLL_EMPLOYEE", "date_of_joining", None)])]),
    ]


def ie_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for Ireland's 2026 Revenue deadlines (Bug 31, 2026-12-16;
    owner-confirmed): the monthly statement, the employer monthly return and the liability payment for month M by the
    23rd of M+1 via ROS (the 14th otherwise), a weekend moving to the next working day. The payroll submission (on or
    before each payday) and the RPN record (received from Revenue) have no calendar date."""
    import calendar as _calendar

    from app.modules.payroll import service

    rows = []
    for month in range(1, 13):
        label = date(2026, month, _calendar.monthrange(2026, month)[1]).strftime("%B 2026") + \
            " — by the 23rd via ROS (the 14th otherwise)"
        for report_type in ("IE_REVENUE_STATEMENT_MONTHLY", "IE_MONTHLY_RETURN", "IE_LIABILITY_PAYMENT_RECORD"):
            rows.append((report_type, f"2026-{month:02d}", label, service.ie_monthly_due_date(2026, month)))
    return rows


# NZ / IE / HK / AE forms P6 (2027-01-01): Ireland types no longer seeded - not Category A / B forms of the 2026 specimen
# pack, or replaced by one (PSR, monthly statement, EDS; the liability payment record only printed blank payment lines,
# real payments are IE_REVENUE_PAYMENT records). Their code stays so reports already generated still open; a Super
# Admin supersedes any released copies.
IE_RETIRED_REPORT_TYPES = ("IE_ROS_EMPLOYEE_CERT", "IE_ROS_PAYROLL", "IE_MONTHLY_RETURN", "IE_USC_SCHEDULE",
                           "IE_LPT_SCHEDULE", "IE_RPN_RECORD", "IE_LIABILITY_PAYMENT_RECORD")


def _seed_ie_template(db, **template):
    """seed_ireland's _seed_template: a retired Ireland type is skipped, everything else is seeded as before."""
    if template["report_type"] in IE_RETIRED_REPORT_TYPES:
        print(f"  not seeded: {template['template_key']} (retired, NZ / IE / HK / AE forms P6)")
        return None
    return _seed_template(db, **template)


def ie_form_calendar_2026():
    """Ireland's 2026 due dates for the forms still seeded: the monthly statement (the 23rd of the next month via ROS)
    and the Employment Detail Summary (Revenue shows it to employees from 15 January 2027)."""
    rows = [r for r in ie_filing_calendar_2026() if r[0] not in IE_RETIRED_REPORT_TYPES]
    return rows + [("IE_EDS", "2026", "Tax year 2026 - employees see it in myAccount", date(2027, 1, 15))]


def _ie_templates():
    """Ireland forms under Revenue's catalogue names (Bug 30, 2026-12-16). The monthly statement, monthly return and
    liability payment record (per month) and the RPN record (per employee) have their own generators (source columns
    are real-column placeholders); the payroll submission is per pay run (generic payslip-column generator). Not built:
    the ROS submission file itself (no Revenue spec in the repository) and correction / replacement submissions (no
    submission records are stored)."""
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_tax_no", "Revenue PAYE Reference / Employer Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
    ])
    snap = "ie_calculation_snapshot."

    def monthly(key, name, report_type, description):
        return dict(template_key=key, name=name, report_type=report_type, document_scope="AGGREGATE",
                    regulatory_authority="Revenue", description=description,
                    components=[employer, ("totals", "Revenue Liability for the Month", [
                        (k, label, kind, "PAYSLIP_ITEM", "gross_pay", None) for k, label, kind in (
                            ("total_employee_count", "Employee Count", "number"), ("total_paye", "PAYE", "currency"),
                            ("total_usc", "USC", "currency"), ("total_prsi", "PRSI (Employee + Employer)", "currency"),
                            ("total_lpt", "LPT", "currency"), ("total_revenue_liability", "Total Revenue Liability", "currency"))])])

    return [
        dict(template_key="IE-PAYROLL-SUBMISSION", name="Revenue Payroll Submission", report_type="IE_PAYROLL_SUBMISSION",
             document_scope="AGGREGATE", regulatory_authority="Revenue",
             description="Every employee payment: each employee's pay, the RPN applied, PAYE, USC, PRSI and LPT for the "
                         "pay run (the ROS submission file itself is filed through ROS).",
             components=[
                 ("employer_info", "Employer Information", employer[2] + [
                     ("period_label", "Period", "text", "PAYROLL_RUN", "period_label", None),
                     ("pay_date", "Pay Date", "date", "PAYROLL_RUN", "pay_date", None)]),
                 ("employee_info", "Employee Information", [
                     ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
                     ("rpn_number", "RPN Applied", "text", "PAYSLIP_ITEM_JSON", snap + "rpn.rpn_number", None),
                     ("paye_basis", "Calculation Basis", "text", "PAYSLIP_ITEM_JSON", snap + "paye.basis", None)]),
                 ("earnings", "Pay", [("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None)]),
                 ("deductions", "PAYE, USC, PRSI and LPT", [
                     ("paye", "PAYE", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("usc", "USC", "currency", "PAYSLIP_ITEM_JSON", snap + "usc.amount", None),
                     ("prsi_employee", "PRSI (Employee)", "currency", "PAYSLIP_ITEM_JSON", snap + "prsi.employee", None),
                     ("lpt", "LPT", "currency", "PAYSLIP_ITEM_JSON", snap + "lpt.amount", None)]),
                 ("employer_contributions", "Employer PRSI", [
                     ("prsi_employer", "PRSI (Employer)", "currency", "PAYSLIP_ITEM_JSON", snap + "prsi.employer", None)]),
                 ("totals", "Run Totals", [
                     ("total_paye", "Total PAYE", "currency", "PAYSLIP_ITEM", "tds", "SUM_RUN"),
                     ("total_usc", "Total USC", "currency", "PAYSLIP_ITEM_JSON", snap + "usc.amount", "SUM_RUN"),
                     ("total_prsi_employee", "Total PRSI (Employee)", "currency", "PAYSLIP_ITEM_JSON", snap + "prsi.employee", "SUM_RUN"),
                     ("total_prsi_employer", "Total PRSI (Employer)", "currency", "PAYSLIP_ITEM_JSON", snap + "prsi.employer", "SUM_RUN"),
                     ("total_lpt", "Total LPT", "currency", "PAYSLIP_ITEM_JSON", snap + "lpt.amount", "SUM_RUN")]),
             ]),
        dict(template_key="IE-RPN-RECORD", name="Revenue Payroll Notification (RPN) Record", report_type="IE_RPN_RECORD",
             document_scope="PER_EMPLOYEE", regulatory_authority="Revenue",
             description="On onboarding and whenever Revenue updates it: every RPN held for the employee (tax credits, "
                         "rate band, calculation basis, LPT), the current one marked.",
             components=[employer, ("employee_info", "Employee Information", [
                 ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None)])]),
        monthly("IE-REVENUE-STATEMENT-MONTHLY", "Revenue Monthly Statement", "IE_REVENUE_STATEMENT_MONTHLY",
                "Monthly: the employer's PAYE, USC, PRSI and LPT liability from the month's payroll, to compare with "
                "Revenue's own statement in ROS (by the 23rd of the next month via ROS, the 14th otherwise)."),
        monthly("IE-MONTHLY-RETURN", "Employer Monthly Statutory Return", "IE_MONTHLY_RETURN",
                "Monthly: confirms the employer's statutory liability against Revenue's statement (lines to accept or "
                "amend it)."),
        monthly("IE-LIABILITY-PAYMENT-RECORD", "Revenue Liability Payment Record", "IE_LIABILITY_PAYMENT_RECORD",
                "Monthly: the PAYE, USC, PRSI and LPT due, the due date and lines for the payment date, amount and ROS "
                "reference (quarterly / annual remitters combine months)."),
        # NZ / IE / HK / AE forms P2 (2027-01-01): Employment Detail Summary (Category A), generated by generate_ie_eds.
        dict(template_key="IE-EDS", name="Employment Detail Summary", report_type="IE_EDS", document_scope="PER_EMPLOYEE",
             regulatory_authority="Revenue",
             description="Annual, per employee: the year's pay, PAYE, USC, PRSI, LPT and pension as reported through "
                         "the payroll submissions (employees see it in myAccount from 15 January).",
             components=[employer,
                         ("employee_info", "Employee Information", [
                             ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None)]),
                         ("eds", "Pay and Deductions for the Year", [
                             ("gross_pay_ytd", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                             ("tds_ytd", "PAYE Deducted", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD")])]),
    ]


def _bs_templates():
    """The Bahamas records and payment outputs (ZP-BS-ENG-001 §1, items 3-7).
    Items 3, 4, 6 and 7 are per payroll run (generic payslip-column
    generator); item 5 is monthly (generate_bs_nib_payment_evidence)."""
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
    ])
    employee = ("employee_info", "Employee Information", [
        ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
        ("designation", "Designation", "text", "PAYSLIP_ITEM", "designation", None),
    ])
    period = [
        ("period_label", "Pay Period", "text", "PAYROLL_RUN", "period_label", None),
        ("pay_date", "Pay Date", "date", "PAYROLL_RUN", "pay_date", None),
    ]
    run_totals = ("totals", "Run Totals", [
        ("total_gross", "Total Gross Wages", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
        ("total_nib_employee", "Total NIB (Employee)", "currency", "PAYSLIP_ITEM", "social_security", "SUM_RUN"),
        ("total_deductions", "Total Deductions", "currency", "PAYSLIP_ITEM", "total_deductions", "SUM_RUN"),
        ("total_net_pay", "Total Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", "SUM_RUN"),
        ("total_nib_employer", "Total NIB (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", "SUM_RUN"),
    ])
    return [
        dict(template_key="BS-PAYSLIP", name="Employee Payslip", report_type="BS_PAYSLIP",
             document_scope="PER_EMPLOYEE",
             description="Every wage payment: pay period, gross wages, NIB deducted, net pay and the employer's NIB.",
             components=[
                 ("employer_info", "Employer Information", employer[2] + period),
                 employee,
                 ("earnings", "Earnings", [
                     ("basic_salary", "Basic Pay", "currency", "PAYSLIP_ITEM", "basic_salary", None),
                     ("overtime", "Overtime", "currency", "PAYSLIP_ITEM", "overtime", None),
                     ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ]),
                 ("contributions", "NIB (Employee)", [
                     ("social_security", "NIB (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                 ]),
                 ("employer_contributions", "NIB (Employer)", [
                     ("employer_social_security", "NIB (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                 ]),
                 ("net_pay", "Deductions and Net Pay", [
                     ("total_deductions", "Total Deductions", "currency", "PAYSLIP_ITEM", "total_deductions", None),
                     ("net_pay", "Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", None),
                 ]),
             ]),
        # 2026-12-30 (catalogue Bahamas D): a monthly "payroll wage register and final pay report" built by
        # generate_bs_wage_register (NIB contribution wage apart from gross, final pay of leavers); the fields below
        # are real-column placeholders, same convention as BS-C10.
        dict(template_key="BS-WAGE-REGISTER", name="Payroll Wage Register and Final Pay Report",
             report_type="BS_WAGE_REGISTER", document_scope="AGGREGATE",
             description="Monthly: per employee basic pay, overtime, other pay, gross, the NIB contribution wage apart "
                         "from gross, NIB, deductions and net pay, plus the final pay of employees who left in the "
                         "month (retain at least 3 years).",
             components=[
                 employer,
                 ("register", "Register Totals", [
                     ("total_employee_count", "Employees Paid", "number", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_gross", "Gross Wages", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_nib_wage", "NIB Contribution Wage", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_net", "Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", None),
                     ("leaver_count", "Employees Who Left", "number", "PAYSLIP_ITEM", "gross_pay", None),
                 ]),
             ]),
        dict(template_key="BS-BANK-PAYMENT", name="Employee Bank Payment Statement", report_type="BS_BANK_PAYMENT",
             document_scope="AGGREGATE",
             description="Every payroll payment cycle: net pay per employee and the bank paid into (account masked to "
                         "the last 4 digits).",
             components=[
                 ("employer_info", "Employer Information", employer[2] + period),
                 employee,
                 ("payment", "Payment", [
                     ("bank_name", "Bank", "text", "PAYSLIP_ITEM", "bank_name", None),
                     ("bank_account", "Account (last 4)", "text", "PAYSLIP_ITEM", "bank_account", None),
                     ("net_pay", "Net Pay Paid", "currency", "PAYSLIP_ITEM", "net_pay", None),
                 ]),
                 ("totals", "Run Totals", [
                     ("total_net_pay", "Total Net Pay Paid", "currency", "PAYSLIP_ITEM", "net_pay", "SUM_RUN"),
                 ]),
             ]),
        dict(template_key="BS-PAYROLL-JOURNAL", name="Payroll Accounting Journal", report_type="BS_PAYROLL_JOURNAL",
             document_scope="AGGREGATE",
             description="Every committed payroll run: totals for the accounting journal — gross wages, NIB employee, "
                         "deductions, net pay and the employer's NIB.",
             components=[
                 ("employer_info", "Employer Information", employer[2] + period),
                 run_totals,
             ]),
        dict(template_key="BS-NIB-PAYMENT-EVIDENCE", name="NIB Contribution Payment Evidence",
             report_type="BS_NIB_PAYMENT_EVIDENCE", document_scope="AGGREGATE",
             description="Monthly: NIB employee and employer amounts due, due date (15th of the following month) and "
                         "lines for the payment date and NIB receipt reference.",
             components=[
                 employer,
                 # Real-column placeholders only (schema requires one) — the
                 # values are computed by generate_bs_nib_payment_evidence,
                 # same convention as BS-C10.
                 ("totals", "NIB Due for the Month", [
                     ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_nib_employee", "NIB (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                     ("total_nib_employer", "NIB (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                     ("total_nib_due", "Total NIB Due", "currency", "PAYSLIP_ITEM", "social_security", None),
                 ]),
             ]),
        # Caribbean reports P4 (2026-12-27): payment and arrears reconciliation per month; annual statement per employee.
        dict(template_key="BS-NIB-ARREARS", name="NIB Payment and Arrears Reconciliation", report_type="BS_NIB_ARREARS",
             document_scope="AGGREGATE",
             description="Monthly: per employee the employee share due and deducted, the employer share and arrears "
                         "(borne by the employer), against the NIB payment recorded.",
             components=[employer, ("totals", "NIB Due and Paid", [
                 ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_nib_due", "Total Due", "currency", "PAYSLIP_ITEM", "social_security", None),
                 ("total_arrears", "Arrears (Employer Borne)", "currency", "PAYSLIP_ITEM", "social_security", None),
                 ("total_paid", "Paid to the NIB", "currency", "PAYSLIP_ITEM", "social_security", None),
             ])]),
        dict(template_key="BS-NIB-ANNUAL-STATEMENT", name="Employee Annual NIB Statement",
             report_type="BS_NIB_ANNUAL_STATEMENT", document_scope="PER_EMPLOYEE",
             description="Yearly, per employee: weeks credited, insurable wages and employee / employer NIB by quarter.",
             components=[employer, ("employee_info", "Employee Information", [
                 ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
             ])]),
    ]


def seed_uk(db):
    """UK: P60, the EPS/FPS summary, the specimen FPS / EPS / P45 / PAYE payment / pension / statutory pay
    templates and the UK due dates (all Draft). Canada's dates are seeded separately by run()."""
    print("Seeding UK P60 (End of Year Certificate, per-employee)...")
    _seed_template(
        db, template_key="UK-P60", name="P60 - End of Year Certificate", report_type="P60",
        country="UK", reporting_year="2026-27", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_paye_reference", "Employer PAYE Reference", "text", "EMPLOYER_PROFILE", "paye_reference", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
                ("nino", "National Insurance Number", "text", "PAYROLL_EMPLOYEE", "nino", None),
            ]),
            ("earnings", "Earnings", [
                ("gross_pay", "Total Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("tax", "Tax", [
                ("paye", "PAYE Tax Deducted", "currency", "PAYSLIP_ITEM", "tds", None),
            ]),
            ("contributions", "National Insurance", [
                ("ni_employee", "National Insurance (Employee)", "currency", "PAYSLIP_ITEM", "ni_employee", None),
            ]),
            ("employer_contributions", "Employer Contributions", [
                ("employer_ni", "National Insurance (Employer)", "currency", "PAYSLIP_ITEM", "employer_ni", None),
            ]),
            ("ytd", "Year-to-Date", [
                ("paye_ytd", "PAYE Tax (Year-to-Date)", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
                ("ni_employee_ytd", "National Insurance (Year-to-Date)", "currency", "PAYSLIP_ITEM", "ni_employee", "SUM_YTD"),
            ]),
        ],
    )

    print("Seeding UK EPS/FPS-style employer summary (aggregate)...")
    _seed_template(
        db, template_key="UK-EPS-FPS-SUMMARY", name="Employer Payment Summary (EPS/FPS)", report_type="EPS_FPS",
        country="UK", reporting_year="2026-27", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            ("contributions", "National Insurance", [
                ("total_ni_employee", "Total Employee NI", "currency", "PAYSLIP_ITEM", "ni_employee", "SUM_RUN"),
            ]),
            ("employer_contributions", "Employer Contributions", [
                ("total_employer_ni", "Total Employer NI", "currency", "PAYSLIP_ITEM", "employer_ni", "SUM_RUN"),
            ]),
        ],
    )

    print("Seeding UK FPS, EPS, P45, PAYE / NIC payment, pension auto-enrolment schedule and statutory pay records...")
    for t in _uk_templates():
        _seed_template(db, country="UK", reporting_year="2026-27", **t)

    # Bug 20 (2026-12-16): UK 2026-27 due dates, seeded as Draft for a Super Admin to check and activate.
    print("Seeding UK 2026-27 filing calendar (EPS, PAYE / NIC payment, P60)...")
    uk_rows = uk_filing_calendar_2026_27()
    for report_type, period_key, period_label, due in uk_rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="UK", reportType=report_type, reportingYear="2026-27",
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  seeded {len(uk_rows)} UK due dates (Draft).")
    seed_uk_ca_calendars(db, countries=("UK",))


def _ca_aggregate_template(db, template_key, name, report_type, employer_number, totals_label, totals):
    """Canada employer-wide report: employer name + number, and the totals the generator fills in (the field keys
    match the generator's box values; the generator works the figures out, not these columns)."""
    number_key, number_label, number_source = employer_number
    _seed_template(
        db, template_key=template_key, name=name, report_type=report_type,
        country="CA", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                (number_key, number_label, "text", "EMPLOYER_PROFILE", number_source, None),
            ]),
            ("totals", totals_label, [(k, label, kind, "PAYSLIP_ITEM", "gross_pay", None) for k, label, kind in totals]),
        ],
    )


_CA_PAYROLL_ACCOUNT = ("employer_bn", "Employer's Payroll Account Number (BN + RP)", "ca_payroll_account_number")
_CA_RQ_NUMBER = ("rq_id", "Revenu Québec Identification Number", "ca_rq_identification_number")


def seed_canada(db):
    """Canada (CRA / Revenu Québec): T4, RL-1, ROE, PD7A, T4 Summary, the employee declarations and, from the 2026
    specimen pack (2026-12-22), the Revenu Québec return, RL-1 Summary, CPP / EI reconciliation, T4A, T4A Summary and
    the combined TD1; then the Canada due dates. All Draft."""
    print("Seeding Canada T4 (Statement of Remuneration Paid, per-employee)...")
    _seed_template(
        db, template_key="CA-T4", name="T4 - Statement of Remuneration Paid", report_type="T4",
        country="CA", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_bn", "Employer's Account Number (BN + RP)", "text", "EMPLOYER_PROFILE", "ca_payroll_account_number", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
            ]),
            ("earnings", "Earnings (Year-to-Date)", [
                ("employment_income", "Box 14 - Employment Income", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
            ]),
            ("tax", "Tax (Year-to-Date)", [
                ("income_tax_deducted", "Box 22 - Income Tax Deducted", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
            ]),
            ("cpp", "CPP (Year-to-Date)", [
                ("cpp_contributions", "Box 16 - CPP Contributions", "currency", "PAYSLIP_ITEM", "social_security", "SUM_YTD"),
                ("cpp2_contributions", "Box 16A - CPP2 Contributions", "currency", "PAYSLIP_ITEM", "cpp2", "SUM_YTD"),
            ]),
            ("ei", "EI (Year-to-Date)", [
                ("ei_premiums", "Box 18 - EI Premiums", "currency", "PAYSLIP_ITEM", "esi", "SUM_YTD"),
            ]),
            ("employer_contributions", "Employer Contributions (Year-to-Date, informational)", [
                ("employer_cpp", "Employer CPP", "currency", "PAYSLIP_ITEM", "employer_social_security", "SUM_YTD"),
                ("employer_cpp2", "Employer CPP2", "currency", "PAYSLIP_ITEM", "employer_cpp2", "SUM_YTD"),
                ("employer_ei", "Employer EI", "currency", "PAYSLIP_ITEM", "employer_esi", "SUM_YTD"),
            ]),
        ],
    )
    # Box numbers above match CRA's published T4 layout at the time this
    # template was authored — re-verify against the current T4 guide
    # before relying on box numbers for anything beyond internal display.

    print("Seeding Quebec RL-1 (Relevé 1, per-employee)...")
    _seed_template(
        db, template_key="CA-QC-RL1", name="RL-1 - Releve de renseignements", report_type="RL1",
        country="CA", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_bn", "Revenu Québec Identification Number", "text", "EMPLOYER_PROFILE", "ca_rq_identification_number", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
            ]),
            ("earnings", "Earnings (Year-to-Date)", [
                ("employment_income", "Employment Income", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
            ]),
            ("tax", "Tax (Year-to-Date)", [
                ("quebec_income_tax", "Quebec Income Tax Withheld", "currency", "PAYSLIP_ITEM", "state_income_tax", "SUM_YTD"),
            ]),
            ("qpp_qpip", "QPP / QPIP (Year-to-Date)", [
                ("qpp_contributions", "QPP Contributions", "currency", "PAYSLIP_ITEM", "social_security", "SUM_YTD"),
                ("qpp2_contributions", "QPP2 Contributions", "currency", "PAYSLIP_ITEM", "cpp2", "SUM_YTD"),
                ("qpip_premiums", "QPIP Premiums", "currency", "PAYSLIP_ITEM", "esi", "SUM_YTD"),
            ]),
        ],
    )
    # Field labels use descriptive names rather than asserting exact RL-1
    # box letters (A/B/E/etc.) — verify against Revenu Quebec's current
    # RL-1 form/guide before relying on box lettering specifically.

    print("Seeding Canada ROE (Record of Employment, per-employee, triggered by an interruption of earnings)...")
    _seed_template(
        db, template_key="CA-ROE", name="ROE - Record of Employment", report_type="ROE",
        country="CA", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_bn", "Employer's Payroll Account Number (BN + RP)", "text", "EMPLOYER_PROFILE", "ca_payroll_account_number", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
            ]),
            ("earnings", "Insurable Earnings (Year-to-Date, approximation)", [
                ("insurable_earnings", "Insurable Earnings", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                ("ei_premiums_deducted", "EI Premiums Deducted", "currency", "PAYSLIP_ITEM", "esi", "SUM_YTD"),
            ]),
        ],
    )
    # Block 15C (insurable hours per pay period) is NOT populated — this
    # codebase has no insurable-hours accumulator wired to reports yet;
    # see generate_uk_employee_report's own docstring for this
    # disclosed limitation. The interruption/last-day-worked date is
    # captured generically as rendered_data.asOfDate, not a template field.

    print("Seeding Canada PD7A (Statement of Account for Current Source Deductions, aggregate/period)...")
    _seed_template(
        db, template_key="CA-PD7A", name="PD7A - Statement of Account for Current Source Deductions", report_type="PD7A",
        country="CA", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_bn", "Employer's Payroll Account Number (BN + RP)", "text", "EMPLOYER_PROFILE", "ca_payroll_account_number", None),
            ]),
            ("remittance", "Remittance Totals (Period)", [
                ("income_tax_withheld", "Income Tax Withheld", "currency", "PAYSLIP_ITEM", "tds", "SUM_RUN"),
                ("cpp_employee", "CPP - Employee", "currency", "PAYSLIP_ITEM", "social_security", "SUM_RUN"),
                ("cpp_employer", "CPP - Employer", "currency", "PAYSLIP_ITEM", "employer_social_security", "SUM_RUN"),
                ("cpp2_employee", "CPP2 - Employee", "currency", "PAYSLIP_ITEM", "cpp2", "SUM_RUN"),
                ("cpp2_employer", "CPP2 - Employer", "currency", "PAYSLIP_ITEM", "employer_cpp2", "SUM_RUN"),
                ("ei_employee", "EI - Employee", "currency", "PAYSLIP_ITEM", "esi", "SUM_RUN"),
                ("ei_employer", "EI - Employer", "currency", "PAYSLIP_ITEM", "employer_esi", "SUM_RUN"),
            ]),
        ],
    )
    print("Seeding Canada T4 Summary (aggregate, per calendar year)...")
    _seed_template(
        db, template_key="CA-T4-SUMMARY", name="T4 Summary - Summary of Remuneration Paid", report_type="CA_T4_SUMMARY",
        country="CA", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_bn", "Employer's Payroll Account Number (BN + RP)", "text", "EMPLOYER_PROFILE", "ca_payroll_account_number", None),
            ]),
            ("totals", "T4 Summary Totals", [
                (k, label, kind, "PAYSLIP_ITEM", "gross_pay", None) for k, label, kind in (
                    ("total_slips", "Total Number of T4 Slips (88)", "number"),
                    ("employment_income", "Employment Income (14)", "currency"),
                    ("cpp_employee", "Employees' CPP Contributions (16)", "currency"),
                    ("cpp2_employee", "Employees' Second CPP Contributions (16A)", "currency"),
                    ("cpp_employer", "Employer's CPP Contributions (27)", "currency"),
                    ("cpp2_employer", "Employer's Second CPP Contributions (27A)", "currency"),
                    ("ei_employee", "Employees' EI Premiums (18)", "currency"),
                    ("ei_employer", "Employer's EI Premiums (19)", "currency"),
                    ("income_tax", "Income Tax Deducted (22)", "currency"),
                    ("total_deductions", "Total Deductions Reported (80)", "currency"),
                    ("remittances", "Remittances (82)", "currency"),
                    ("overpayment", "Overpayment (84)", "currency"),
                    ("balance_due", "Balance Due (86)", "currency"),
                )
            ]),
        ],
    )

    # PD7A's own SUM_RUN fields are reinterpreted by generate_ca_pd7a as
    # "sum across every finalized CA payslip in the given date range,"
    # the same cross-run reinterpretation Form 138 uses for SUM_RUN
    # above — service.py's own docstring explains why. totalRemittance
    # (the actual amount owed) is computed directly in that function,
    # not as a mapped field, since it's a sum-of-sums no single
    # PayslipItem column represents.

    # Canada employee declarations (ZP-TAX-CA-2026-001 §6/§18): per-
    # employee, event-driven, no filing calendar. The body comes from
    # the values on the employee record at generation time
    # (service.generate_ca_employee_form), like India Forms 122-124.
    for template_key, report_type, name in [
        ("CA-TD1", "CA_TD1", "TD1 - Personal Tax Credits Return (Federal)"),
        ("CA-TD1-PROV", "CA_TD1_PROVINCIAL", "TD1 - Provincial/Territorial Personal Tax Credits Return"),
        ("CA-TD1X", "CA_TD1X", "TD1X - Statement of Commission Income and Expenses"),
        ("CA-QC-TP1015-3", "QC_TP1015_3", "TP-1015.3-V - Source Deductions Return (Québec)"),
        ("CA-CPT30", "CA_CPT30", "CPT30 - Election to Stop/Revoke CPP Contributions"),
        ("CA-ADDITIONAL-TAX", "CA_ADDITIONAL_TAX", "Additional Tax Deduction Request"),
        ("CA-TD1-COMBINED", "CA_TD1_COMBINED", "TD1 / TD1 (provincial) - Personal Tax Credits Returns (combined)"),
    ]:
        print(f"Seeding Canada {name} (per-employee)...")
        _seed_template(
            db, template_key=template_key, name=name, report_type=report_type,
            country="CA", reporting_year="2026", document_scope="PER_EMPLOYEE",
            components=[
                ("employer_info", "Employer Information", [
                    ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                    ("employer_bn", "Business Number (BN)", "text", "EMPLOYER_PROFILE", "ca_business_number", None),
                ]),
            ],
        )

    print("Seeding Canada Revenu Québec source deductions return (aggregate, per month)...")
    _ca_aggregate_template(db, "CA-RQ-RETURN", "Revenu Québec - Source Deductions and Employer Contributions Return",
                           "CA_RQ_RETURN", _CA_RQ_NUMBER, "Amounts Due to Revenu Québec", (
                               ("qpp_employee", "QPP - Employee (incl. QPP2)", "currency"),
                               ("qpp_employer", "QPP - Employer (incl. QPP2)", "currency"),
                               ("qpip_employee", "QPIP - Employee", "currency"),
                               ("qpip_employer", "QPIP - Employer", "currency"),
                               ("qc_income_tax", "Québec Income Tax Withheld", "currency"),
                               ("hsf", "Health Services Fund", "currency"),
                               ("cnt", "Labour Standards Contribution (CNT)", "currency"),
                               ("total_due", "Total Due", "currency"),
                           ))
    print("Seeding Canada RL-1 Summary (aggregate, per calendar year)...")
    _ca_aggregate_template(db, "CA-RL1-SUMMARY", "RL-1 Summary (RLZ-1.S) - Summary of Source Deductions and Contributions",
                           "CA_RL1_SUMMARY", _CA_RQ_NUMBER, "RL-1 Summary Totals", (
                               ("total_slips", "Number of RL-1 Slips", "number"),
                               ("employment_income", "Employment Income (box A)", "currency"),
                               ("qpp_employee", "QPP Contributions - Employees (box B)", "currency"),
                               ("qc_income_tax", "Québec Income Tax Withheld (box E)", "currency"),
                               ("qpip_employee", "QPIP Premiums - Employees (box H)", "currency"),
                               ("qpp_employer", "QPP Contributions - Employer", "currency"),
                               ("qpip_employer", "QPIP Premiums - Employer", "currency"),
                               ("hsf", "Health Services Fund", "currency"),
                               ("cnt", "Labour Standards Contribution (CNT)", "currency"),
                               ("total", "Total Source Deductions and Contributions", "currency"),
                               ("remittances", "Remittances", "currency"),
                               ("balance_due", "Balance Due", "currency"),
                           ))
    print("Seeding Canada CPP / QPP, CPP2 and EI / QPIP reconciliation (aggregate, per calendar year)...")
    _ca_aggregate_template(db, "CA-CPP-EI-RECON", "CPP / QPP, CPP2 and EI / QPIP Reconciliation", "CA_CPP_EI_RECON",
                           _CA_PAYROLL_ACCOUNT, "Reconciliation Totals", (
                               ("employee_count", "Employees", "number"),
                               ("pension_employee", "CPP / QPP - Employees", "currency"),
                               ("pension_employer", "CPP / QPP - Employer", "currency"),
                               ("cpp2_employee", "CPP2 / QPP2 - Employees", "currency"),
                               ("cpp2_employer", "CPP2 / QPP2 - Employer", "currency"),
                               ("premium_employee", "EI / QPIP - Employees", "currency"),
                               ("premium_employer", "EI / QPIP - Employer", "currency"),
                           ))
    t4a_totals = (("total_slips", "Number of T4A Slips (88)", "number"), ("fees", "Fees for Services (048)", "currency"),
                  ("commissions", "Self-employed Commissions (020)", "currency"),
                  ("other_income", "Other Income (028)", "currency"), ("income_tax", "Income Tax Deducted (022)", "currency"))
    print("Seeding Canada T4A and T4A Summary (contractor payments, per calendar year)...")
    _ca_aggregate_template(db, "CA-T4A", "T4A - Statement of Pension, Retirement, Annuity, and Other Income", "CA_T4A",
                           _CA_PAYROLL_ACCOUNT, "T4A Totals", t4a_totals)
    _ca_aggregate_template(db, "CA-T4A-SUMMARY", "T4A Summary - Summary of Pension, Retirement, Annuity, and Other Income",
                           "CA_T4A_SUMMARY", _CA_PAYROLL_ACCOUNT, "T4A Summary Totals", t4a_totals)

    seed_uk_ca_calendars(db, countries=("CA",))


def run():
    db = SessionLocal()
    try:
        # India Forms 122/123/124/130/138 + the TDS deposit / Form 130 / Form 138
        # filing calendar (India Standard Prompt, 2026-12-17).
        seed_india(db)

        seed_uk(db)
        seed_canada(db)

        seed_united_states(db)
        seed_australia(db)

        # Caribbean 7 (2026-09-22, Group D gap-closure) — one PER_EMPLOYEE
        # itemized statutory pay-component statement per country, all via
        # the generic field mapper (straight PayslipItem columns for this
        # one committed run, no cross-run aggregation and no bespoke
        # generator). Deliberately NOT the literal government e-filing
        # artifact (TAMIS/GRA Form 5/C10/DGII IR-3/NIBTT upload) — those
        # need real external file schemas the specs themselves say
        # aren't acquired yet. All calendar-year countries, so
        # reporting_year="2026" (matching the US/CA convention above,
        # not AU/IN's fiscal-year "2026-27").

        seed_barbados(db)

        seed_cayman_islands(db)

        seed_dominican_republic(db)

        seed_guyana(db)

        print("Seeding Germany Lohnsteuerbescheinigung (annual wage tax certificate, per-employee)...")
        # Uses PAYROLL_EMPLOYEE for employee_name/steuer_id/iban (not
        # PAYSLIP_ITEM) — same reason as Canada T4/RL1/ROE and US W-2
        # above: this is a non-run-based, generate_uk_employee_report
        # document (see that function's own docstring — the "employee_
        # name" PAYSLIP_ITEM field only resolves inside an actual
        # PayrollRun context). "tax" lists Lohnsteuer/Soli/Kirchensteuer
        # as three separately-persisted PayslipItem columns (tds/soli/
        # church_tax) rather than one folded figure — the real form
        # prints them as distinct lines. The "ytd" component carries the
        # real annual totals a wage-tax certificate is actually about;
        # "earnings"/"tax"/"contributions" mirror UK P60's own convention
        # of also showing the final period's own (non-aggregated) figures.
        _seed_template(
            db, template_key="DE-LSTB", name="Lohnsteuerbescheinigung - Annual Wage Tax Certificate", report_type="LSTB",
            country="DE", reporting_year="2026", document_scope="PER_EMPLOYEE",
            components=[
                ("employer_info", "Employer Information", [
                    ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                    ("employer_tax_no", "Betriebsnummer / Steuernummer", "text", "EMPLOYER_PROFILE", "tax_no", None),
                ]),
                ("employee_info", "Employee Information", [
                    ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                    ("employee_steuer_id", "Tax ID (Steuer-ID)", "text", "PAYROLL_EMPLOYEE", "steuer_id", None),
                    ("employee_iban", "IBAN", "text", "PAYROLL_EMPLOYEE", "iban", None),
                ]),
                ("earnings", "Earnings", [
                    ("gross_pay", "Total Pay (Final Period)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ]),
                ("tax", "Wage Tax (Lohnsteuer / Soli / Kirchensteuer)", [
                    # `tds` is persisted as Lohnsteuer + Solidaritätszuschlag combined
                    # (see engine/countries/germany.py's monthly tds derivation) — there
                    # is no separate pure-Lohnsteuer PayslipItem column. Labeled to match
                    # what the value actually is, not "Lohnsteuer" alone, so a reader who
                    # also sees the separate "Solidaritätszuschlag" field below cannot
                    # double-count Soli by summing the two.
                    ("lohnsteuer", "Lohnsteuer + Solidaritätszuschlag", "currency", "PAYSLIP_ITEM", "tds", None),
                    ("soli", "Solidaritätszuschlag", "currency", "PAYSLIP_ITEM", "soli", None),
                    ("church_tax", "Kirchensteuer", "currency", "PAYSLIP_ITEM", "church_tax", None),
                ]),
                ("contributions", "Social Insurance", [
                    ("pf", "Pension Insurance (Rentenversicherung, Employee)", "currency", "PAYSLIP_ITEM", "pf", None),
                    ("esi", "Health / Unemployment / Care Insurance (Employee)", "currency", "PAYSLIP_ITEM", "esi", None),
                ]),
                ("employer_contributions", "Employer Contributions", [
                    ("employer_pf", "Pension Insurance (Employer)", "currency", "PAYSLIP_ITEM", "employer_pf", None),
                    ("employer_esi", "Health / Unemployment / Care Insurance (Employer)", "currency", "PAYSLIP_ITEM", "employer_esi", None),
                ]),
                ("ytd", "Year-to-Date", [
                    ("gross_pay_ytd", "Total Pay (Year-to-Date)", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                    ("lohnsteuer_ytd", "Lohnsteuer + Solidaritätszuschlag (Year-to-Date)", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
                    ("soli_ytd", "Solidaritätszuschlag (Year-to-Date)", "currency", "PAYSLIP_ITEM", "soli", "SUM_YTD"),
                    ("church_tax_ytd", "Kirchensteuer (Year-to-Date)", "currency", "PAYSLIP_ITEM", "church_tax", "SUM_YTD"),
                ]),
            ],
        )


        seed_jamaica(db)

        def _sg_catalog_meta(key, source_key):
            """Phase 6.4: the three Phase 4/5 Singapore templates predate the
            description/authority/source kwargs and were seeded with none of
            them. Same catalogue fields the Phase 5.6 templates use, plus the
            official source artifact the canonical pack already registers
            (with its SHA-256) for the generator's rules."""
            from scripts.seed_singapore_canonical_pack import SOURCES as SG_SOURCES

            entry = sg_catalog.template_catalog_entry(key)
            publisher, title, url, sha256 = SG_SOURCES[source_key][:4]
            return dict(description=f"[{entry['classification']}] {entry['description']}",
                        regulatory_authority=entry["regulatoryAuthority"], effective_from=date(2026, 1, 1),
                        source_references=f"{publisher} — {title} ({url}; SHA-256 {sha256}). Figures computed by "
                                          f"{entry['generator']}; no official form layout is certified.")

        print("Seeding Singapore IR8A annual employment-income data extract (EXPORT_READY only — computed by generate_sg_ir8a)...")
        _seed_template(
            db, template_key="SG-IR8A", name="IR8A — Employment Income Data Extract (AIS)", report_type="SG_IR8A",
            country="SG", reporting_year="2026", document_scope="AGGREGATE",
            **_sg_catalog_meta("SG-IR8A", "iras_ais"),
            components=[
                ("employer_info", "Employer Information", [
                    ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ]),
                # source_column values are real-column placeholders only (schema
                # requires one) — figures are bespoke-computed by generate_sg_ir8a,
                # same convention as JM-S02 above.
                ("totals", "Employer Totals (Income Year, reported for YA = year + 1)", [
                    ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                    ("total_gross_salary", "Total Gross Salary (OW)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                    ("total_bonus_additional_wages", "Total Bonus / Additional Wages", "currency", "PAYSLIP_ITEM", "additional_compensation", None),
                    ("total_employment_income", "Total Employment Income", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                    ("total_employee_cpf", "Total Employee CPF", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                    ("total_shg_donations", "Total SHG Donations", "currency", "PAYSLIP_ITEM", "professional_tax", None),
                ]),
            ],
        )

        print("Seeding Singapore monthly SDL payable (employer aggregate, rounded down — computed by generate_sg_sdl_monthly)...")
        _seed_template(
            db, template_key="SG-SDL-MONTHLY", name="Skills Development Levy — Monthly Employer Total", report_type="SG_SDL_MONTHLY",
            country="SG", reporting_year="2026", document_scope="AGGREGATE",
            **_sg_catalog_meta("SG-SDL-MONTHLY", "cpf_sdl"),
            components=[
                ("employer_info", "Employer Information", [
                    ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ]),
                # Bespoke-computed by generate_sg_sdl_monthly (CPF Board SDL
                # page: sum each employee's SDL, then round the total down to
                # the nearest dollar); source_column is a real-column placeholder.
                ("totals", "SDL for the calendar month", [
                    ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                    ("total_sdl_before_rounding", "Total SDL (sum of per-employee SDL)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", None),
                    ("total_sdl_payable", "Total SDL Payable (rounded down to the nearest dollar)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", None),
                ]),
            ],
        )

        print("Seeding Singapore CPF EZPay contribution file (CPF Board FTP specification — computed by generate_sg_cpf_ezpay)...")
        _seed_template(
            db, template_key="SG-CPF-EZPAY", name="CPF EZPay Contribution File (FTP specification)", report_type="SG_CPF_EZPAY",
            country="SG", reporting_year="2026", document_scope="AGGREGATE",
            **_sg_catalog_meta("SG-CPF-EZPAY", "cpf_ezpay_ftp_spec"),
            components=[
                ("employer_info", "Employer Information", [
                    ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ]),
                # Bespoke-computed by generate_sg_cpf_ezpay (fixed-length
                # 150-byte records per the CPF Board specification);
                # source_column values are real-column placeholders only.
                ("totals", "CPF EZPay contribution file totals (wage month)", [
                    ("total_cpf", "Total CPF contributions (payment code 01)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                    ("total_shg", "Total SHG contributions (payment codes 02–05)", "currency", "PAYSLIP_ITEM", "professional_tax", None),
                    ("total_sdl", "SDL payable (payment code 11)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", None),
                ]),
            ],
        )

        # Singapore Phase 5.6 — eight more templates. Name, report type,
        # classification text and authority come from the Singapore catalog
        # (engine/jurisdictions/singapore/statutory_summary.SG_REPORT_TEMPLATES).
        # Every field is a real persisted column read at its true meaning —
        # never a placeholder. None is an official form: no source_document_id
        # (that FK is for the government publication a form is based on).
        print("Seeding Singapore internal / submission-support / workspace templates (Draft; none officially certified)...")
        employer = ("employer_info", "Employer Information", [
            ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ("employer_uen", "UEN / Tax Registration Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
        ])
        employee = ("employee_info", "Employee Information", [
            ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
            ("designation", "Designation", "text", "PAYSLIP_ITEM", "designation", None),
        ])
        period = [
            ("period_label", "Period", "text", "PAYROLL_RUN", "period_label", None),
            ("pay_date", "Pay Date", "date", "PAYROLL_RUN", "pay_date", None),
        ]
        sg_templates = {
            "SG-PAYROLL-REGISTER": [
                (employer[0], employer[1], employer[2] + period), employee,
                ("earnings", "Earnings", [
                    ("basic_salary", "Basic Salary", "currency", "PAYSLIP_ITEM", "basic_salary", None),
                    ("overtime", "Overtime Pay", "currency", "PAYSLIP_ITEM", "overtime", None),
                    ("additional_compensation", "Additional Compensation", "currency", "PAYSLIP_ITEM", "additional_compensation", None),
                    ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ]),
                ("contributions", "CPF / SHG (Employee)", [
                    ("employee_cpf", "CPF (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                    ("shg", "SHG Contribution", "currency", "PAYSLIP_ITEM", "professional_tax", None),
                ]),
                ("deductions", "Deductions and Net Pay", [
                    ("total_deductions", "Total Deductions", "currency", "PAYSLIP_ITEM", "total_deductions", None),
                    ("net_pay", "Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", None),
                ]),
                ("employer_contributions", "CPF / SDL / FWL (Employer)", [
                    ("employer_cpf", "CPF (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                    ("sdl", "SDL (Employer)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", None),
                    ("fwl", "Foreign Worker Levy (Employer)", "currency", "PAYSLIP_ITEM", "employer_eht", None),
                ]),
            ],
            "SG-PAYROLL-SUMMARY": [
                (employer[0], employer[1], employer[2] + period + [
                    ("employee_count", "Employee Count", "text", "PAYROLL_RUN", "employee_count", None),
                ]),
                ("earnings", "Earnings", [
                    ("total_gross_pay", "Total Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                    ("total_net_pay", "Total Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", "SUM_RUN"),
                ]),
                ("contributions", "CPF / SHG (Employee)", [
                    ("total_employee_cpf", "Total CPF (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", "SUM_RUN"),
                    ("total_shg", "Total SHG", "currency", "PAYSLIP_ITEM", "professional_tax", "SUM_RUN"),
                ]),
                ("employer_contributions", "CPF / SDL / FWL (Employer)", [
                    ("total_employer_cpf", "Total CPF (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", "SUM_RUN"),
                    ("total_sdl", "Total SDL (sum of per-employee SDL, before the employer rounding)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", "SUM_RUN"),
                    ("total_fwl", "Total Foreign Worker Levy", "currency", "PAYSLIP_ITEM", "employer_eht", "SUM_RUN"),
                ]),
            ],
            "SG-CPF-CONTRIBUTION": [
                (employer[0], employer[1], employer[2] + period), employee,
                ("earnings", "Earnings", [
                    ("gross_pay", "Gross Pay (total — not CPF-subject OW/AW)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ]),
                ("contributions", "CPF (Employee)", [
                    ("employee_cpf", "CPF (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                    ("total_employee_cpf", "Total CPF (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", "SUM_RUN"),
                ]),
                ("employer_contributions", "CPF (Employer)", [
                    ("employer_cpf", "CPF (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                    ("total_employer_cpf", "Total CPF (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", "SUM_RUN"),
                ]),
            ],
            "SG-SHG-MONTHLY": [
                (employer[0], employer[1], employer[2] + period), employee,
                ("contributions", "SHG (Employee)", [
                    ("shg", "SHG Contribution", "currency", "PAYSLIP_ITEM", "professional_tax", None),
                    ("total_shg", "Total SHG", "currency", "PAYSLIP_ITEM", "professional_tax", "SUM_RUN"),
                ]),
            ],
            "SG-FWL-MONTHLY": [
                (employer[0], employer[1], employer[2] + period), employee,
                ("employer_contributions", "Foreign Worker Levy (Employer cost)", [
                    ("fwl", "Foreign Worker Levy (payroll-computed)", "currency", "PAYSLIP_ITEM", "employer_eht", None),
                    ("total_fwl", "Total Foreign Worker Levy", "currency", "PAYSLIP_ITEM", "employer_eht", "SUM_RUN"),
                ]),
            ],
            "SG-PWM-COMPLIANCE": [
                employer, employee,
                ("earnings", "Wages (PWM required gross evaluated by the Compliance Centre, not stored here)", [
                    ("basic_salary", "Basic Salary", "currency", "PAYSLIP_ITEM", "basic_salary", None),
                    ("overtime", "Overtime Pay", "currency", "PAYSLIP_ITEM", "overtime", None),
                    ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ]),
            ],
            "SG-IR21-REGISTER": [
                employer,
                ("employee_info", "Employee and Employment Dates", [
                    ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                    ("date_of_joining", "Start Date", "date", "PAYROLL_EMPLOYEE", "date_of_joining", None),
                    ("date_of_leaving", "Cessation Date", "date", "PAYROLL_EMPLOYEE", "date_of_leaving", None),
                ]),
            ],
            "SG-LQS-COMPLIANCE": [
                employer, employee,
                ("earnings", "Wages (LQS threshold evaluated by the Compliance Centre, not stored here)", [
                    ("basic_salary", "Basic Salary", "currency", "PAYSLIP_ITEM", "basic_salary", None),
                    ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ]),
            ],
            # Bug 35 (2026-12-17). Appendix 8A: values computed by generate_sg_appendix_8a (column is a placeholder).
            "SG-APPENDIX-8A": [
                employer,
                ("totals", "Benefits-in-Kind for the Income Year", [
                    ("total_employees", "Employees with Benefits", "number", "PAYSLIP_ITEM", "gross_pay", None),
                    ("total_taxable_value", "Total Taxable Value", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ]),
            ],
            "SG-PAYSLIP": [
                (employer[0], employer[1], employer[2] + period), employee,
                ("earnings", "Earnings", [
                    ("basic_salary", "Basic Pay", "currency", "PAYSLIP_ITEM", "basic_salary", None),
                    ("allowances", "Allowances", "currency", "PAYSLIP_ITEM", "special_allowance", None),
                    ("overtime", "Overtime Pay", "currency", "PAYSLIP_ITEM", "overtime", None),
                    ("additional_compensation", "Other Additional Payments", "currency", "PAYSLIP_ITEM", "additional_compensation", None),
                    ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ]),
                ("contributions", "CPF / SHG (Employee)", [
                    ("employee_cpf", "CPF (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                    ("shg", "SHG Contribution", "currency", "PAYSLIP_ITEM", "professional_tax", None),
                ]),
                ("deductions", "Deductions and Net Pay", [
                    ("total_deductions", "Total Deductions", "currency", "PAYSLIP_ITEM", "total_deductions", None),
                    ("net_pay", "Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", None),
                ]),
                ("employer_contributions", "CPF (Employer)", [
                    ("employer_cpf", "CPF (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                ]),
            ],
        }
        for key, components in sg_templates.items():
            entry = sg_catalog.template_catalog_entry(key)
            _seed_template(
                db, template_key=key, name=entry["name"], report_type=entry["reportType"],
                country="SG", reporting_year="2026",
                document_scope="PER_EMPLOYEE" if key == "SG-PAYSLIP" else "AGGREGATE", components=components,
                description=f"[{entry['classification']}] {entry['description']}",
                regulatory_authority=entry["regulatoryAuthority"], effective_from=date(2026, 1, 1),
                source_references="Internal Zoiko template (Phase 5.6) — no official form layout; figures are the "
                                  "persisted payslip columns named in each field.",
            )

        seed_bahamas(db)

        seed_trinidad_and_tobago(db)

        seed_puerto_rico(db)

        print("Seeding Germany Payroll Summary (aggregate, per payroll run)...")
        # AGGREGATE, run-based — uses the fully generic
        # service.generate_report_from_template directly (no bespoke
        # generator, same mechanism as UK's EPS/FPS-style summary above).
        _seed_template(
            db, template_key="DE-PAYROLL-SUMMARY", name="Germany Payroll Summary", report_type="DE_PAYROLL_SUMMARY",
            country="DE", reporting_year="2026", document_scope="AGGREGATE",
            components=[
                ("employer_info", "Employer Information", [
                    ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                    ("employer_tax_no", "Betriebsnummer / Steuernummer", "text", "EMPLOYER_PROFILE", "tax_no", None),
                ]),
                ("earnings", "Earnings", [
                    ("total_gross_pay", "Total Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                ]),
                ("tax", "Wage Tax (Lohnsteuer / Soli / Kirchensteuer)", [
                    # Same combined-value labeling fix as DE-LSTB above — `tds` is
                    # Lohnsteuer + Soli, never Lohnsteuer alone.
                    ("total_lohnsteuer", "Total Lohnsteuer + Solidaritätszuschlag", "currency", "PAYSLIP_ITEM", "tds", "SUM_RUN"),
                    ("total_soli", "Total Solidaritätszuschlag", "currency", "PAYSLIP_ITEM", "soli", "SUM_RUN"),
                    ("total_church_tax", "Total Kirchensteuer", "currency", "PAYSLIP_ITEM", "church_tax", "SUM_RUN"),
                ]),
                ("contributions", "Social Insurance", [
                    ("total_pf", "Total Pension Insurance (Employee)", "currency", "PAYSLIP_ITEM", "pf", "SUM_RUN"),
                    ("total_esi", "Total Health / Unemployment / Care Insurance (Employee)", "currency", "PAYSLIP_ITEM", "esi", "SUM_RUN"),
                ]),
                ("employer_contributions", "Employer Contributions", [
                    ("total_employer_pf", "Total Pension Insurance (Employer)", "currency", "PAYSLIP_ITEM", "employer_pf", "SUM_RUN"),
                    ("total_employer_esi", "Total Health / Unemployment / Care Insurance (Employer)", "currency", "PAYSLIP_ITEM", "employer_esi", "SUM_RUN"),
                ]),
            ],
        )
        # DEÜV (social-insurance registration/notification submission) and
        # an ELSTER-transmitted Lohnsteuer-Anmeldung are explicitly NOT
        # seeded here — REQUIRES STATUTORY EVIDENCE. DEÜV has zero code
        # anywhere in this repository (confirmed by search; see docs/
        # GERMANY_JURISDICTION_FINAL_BLOCKER_MATRIX.md's own DEÜV entry —
        # "zero code, correctly blocked on missing specification"). ELSTER
        # already has its own dedicated, more sophisticated transmission-
        # lifecycle subsystem (elster-transmissions/elster-certificate-
        # config — signature/certificate/retry, not a field-mapped
        # document) — folding it into the generic ReportTemplate shape
        # would duplicate, not reuse, that existing architecture.

        seed_hong_kong(db)
        seed_mexico(db)
        seed_netherlands(db)
        seed_south_africa(db)
        for seed_country in SEED_COMING_SOON_COUNTRIES:
            seed_country(db)
        seed_switzerland(db)        # Bugs 42/43 (2026-12-17): QST / AHV-FAK / UVG-KTG templates + filing calendar
        seed_ireland(db)

        print("\nDone. All templates are in Draft status — a Super Admin still needs to review, Approve, Publish, and Activate each one before Organizations can generate against it.")
    finally:
        db.close()


def seed_ireland(db):
    """Ireland statutory report templates (all Draft) and the 2026 ROS due dates. Called by run() and, on its
    own, by the seed button (NZ / IE / HK / AE forms P1, 2027-01-01: Ireland had no button of its own)."""
    # ------------------------------------------------------------------
    # Ireland (ZP-IE-ENG-001) — Revenue Online System (ROS) templates.
    # ------------------------------------------------------------------
    #
    # All DRAFT, like every other template here: a Super Admin must
    # review, Approve, Publish and Activate before an organization can
    # generate against them.
    #
    # The per-head Irish figures (USC, PRSI by sub-class, MyFutureFund,
    # LPT, the applied RPN) are read through the "PAYSLIP_ITEM_JSON"
    # data source — ie_calculation_snapshot.<path> — because they are
    # computed per employee but have no scalar PayslipItem column. They
    # were being discarded entirely before that column existed, so these
    # templates are the first thing in the product able to show them.
    #
    # NOT seeded: a ROS file-format submission itself. Revenue's
    # published ROS file format / upload specification is external
    # evidence not present in this repository, and inventing a field
    # order or layout for it would be exactly the fabrication this
    # module's own Germany/ELSTER comments above refuse. When that spec
    # is available it needs its own transmission path (like DE's ELSTER
    # subsystem note), not a field-mapped ReportTemplate.
    _seed_ie_template(
        db, template_key="IE-ROS-EMP-CERT", name="ROS Employee PAYE Certificate",
        report_type="IE_ROS_EMPLOYEE_CERT", country="IE", reporting_year="2026",
        document_scope="PER_EMPLOYEE", components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_tax_no", "Revenue PAYE Reference / Employer Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            # The RPN actually applied is the reason this certificate can
            # be reconciled against Revenue at all (IE-005/IE-045).
            ("employee_info", "Employee & RPN Reference", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
                ("rpn_number", "RPN Number", "text", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.rpn.rpn_number", None),
                ("paye_basis", "PAYE Basis (RPN / Emergency)", "text", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.paye.basis", None),
                ("tax_year", "Irish Tax Year", "text", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.tax_year", None),
            ]),
            ("earnings", "Earnings", [
                ("gross_pay", "Total Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
            ]),
            ("tax", "PAYE", [
                ("total_paye", "PAYE Deducted", "currency", "PAYSLIP_ITEM", "tds", "SUM_RUN"),
                ("standard_rate_pay", "PAYE Standard-Rate Pay", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.paye.standard_rate_pay", None),
                ("higher_rate_pay", "PAYE Higher-Rate Pay", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.paye.higher_rate_pay", None),
                ("tax_credit", "PAYE Tax Credit Applied", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.paye.tax_credit_applied", None),
            ]),
            ("usc", "Universal Social Charge", [
                ("total_usc", "USC Deducted", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.usc.amount", "SUM_RUN"),
            ]),
            ("prsi", "PRSI", [
                ("prsi_subclass", "PRSI Sub-Class", "text", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.subclass", None),
                ("prsi_employee", "PRSI (Employee)", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.employee", "SUM_RUN"),
                ("prsi_employer", "PRSI (Employer)", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.employer", "SUM_RUN"),
                ("prsi_ax_credit", "PRSI AX Tapered Credit", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.ax_credit", None),
                ("prsi_weeks", "PRSI Contribution Weeks", "text", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.contribution_weeks", None),
            ]),
            ("pension", "PRSC Additional Pension", [
                ("employee_prsc", "PRSC (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", "SUM_RUN"),
                ("employer_prsc", "PRSC (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", "SUM_RUN"),
            ]),
            ("deductions", "Total Deductions", [
                ("total_deductions", "Total Deductions", "currency", "PAYSLIP_ITEM", "total_deductions", "SUM_RUN"),
                ("employee_statutory_total", "Total Employee Statutory Deductions", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.employee_total", "SUM_RUN"),
            ]),
            ("ytd", "Year-to-Date", [
                ("net_pay", "Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", "SUM_RUN"),
            ]),
        ],
    )
    _seed_ie_template(
        db, template_key="IE-ROS-PAYROLL", name="ROS Period Payroll Summary",
        report_type="IE_ROS_PAYROLL", country="IE", reporting_year="2026",
        document_scope="AGGREGATE", components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_tax_no", "Revenue PAYE Reference / Employer Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
                ("period_label", "Period", "text", "PAYROLL_RUN", "period_label", None),
                ("pay_date", "Pay Date", "date", "PAYROLL_RUN", "pay_date", None),
            ]),
            ("earnings", "Earnings", [
                ("total_gross_pay", "Total Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
            ]),
            ("tax", "PAYE", [
                ("total_paye", "PAYE Deducted", "currency", "PAYSLIP_ITEM", "tds", "SUM_RUN"),
            ]),
            ("usc", "Universal Social Charge", [
                ("total_usc", "USC Deducted", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.usc.amount", "SUM_RUN"),
            ]),
            ("prsi", "PRSI", [
                ("prsi_employee", "PRSI (Employee)", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.employee", "SUM_RUN"),
                ("prsi_employer", "PRSI (Employer)", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.employer", "SUM_RUN"),
            ]),
            ("pension", "PRSC Additional Pension", [
                ("employee_prsc", "PRSC (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", "SUM_RUN"),
                ("employer_prsc", "PRSC (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", "SUM_RUN"),
            ]),
            ("totals", "Period Totals", [
                ("total_deductions", "Total Deductions", "currency", "PAYSLIP_ITEM", "total_deductions", "SUM_RUN"),
                ("total_net", "Total Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", "SUM_RUN"),
            ]),
        ],
    )
    # PRSI, USC, MyFutureFund and LPT are each reported PER EMPLOYEE —
    # every one of their distinguishing attributes (PRSI sub-class and
    # weekly reckonable band, the NAERSA-notified MFF status, whether
    # LPT was instructed on that employee's RPN) is a property of an
    # individual, and summing any of them across a run is meaningless.
    # That is also why their currency fields carry no aggregation here,
    # matching DE-LSTB's own convention for PER_EMPLOYEE templates. The
    # period-level roll-up is IE-ROS-PAYROLL above, which is AGGREGATE.
    _seed_ie_template(
        db, template_key="IE-PRSI-SCHEDULE", name="PRSI Return Schedule",
        report_type="IE_PRSI_SCHEDULE", country="IE", reporting_year="2026",
        document_scope="PER_EMPLOYEE", components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_tax_no", "Revenue PAYE Reference / Employer Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("prsi", "PRSI by Sub-Class and Band", [
                ("prsi_subclass", "PRSI Sub-Class", "text", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.subclass", None),
                ("prsi_weekly_reckonable", "PRSI Weekly Reckonable Pay", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.weekly_reckonable", None),
                ("prsi_employee", "PRSI (Employee)", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.employee", None),
                ("prsi_ax_credit", "PRSI AX Tapered Credit", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.ax_credit", None),
                ("prsi_weeks", "PRSI Contribution Weeks", "text", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.contribution_weeks", None),
            ]),
            ("totals", "PRSI Totals", [
                ("prsi_employer", "PRSI (Employer)", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.prsi.employer", None),
            ]),
        ],
    )
    _seed_ie_template(
        db, template_key="IE-USC-SCHEDULE", name="USC Return Schedule",
        report_type="IE_USC_SCHEDULE", country="IE", reporting_year="2026",
        document_scope="PER_EMPLOYEE", components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_tax_no", "Revenue PAYE Reference / Employer Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("usc", "Universal Social Charge", [
                ("total_usc", "USC Deducted", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.usc.amount", None),
            ]),
        ],
    )
    _seed_ie_template(
        db, template_key="IE-MFF-SCHEDULE", name="MyFutureFund Contribution Schedule",
        report_type="IE_MFF_SCHEDULE", country="IE", reporting_year="2026",
        document_scope="PER_EMPLOYEE", components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_tax_no", "Revenue PAYE Reference / Employer Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("myfuturefund", "MyFutureFund Contributions and Status", [
                ("mff_status", "NAERSA-notified Status", "text", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.myfuturefund.status", None),
                ("mff_contributory", "Contributory", "text", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.myfuturefund.contributory", None),
                ("mff_employee", "MyFutureFund (Employee)", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.myfuturefund.employee", None),
                ("mff_employer", "MyFutureFund (Employer)", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.myfuturefund.employer", None),
            ]),
            # Informational only. The 0.5% State contribution is
            # administered by the State/NAERSA and is never deducted from
            # pay (IE-018) — kept in its own component so it cannot be
            # mistaken for a payroll deduction or land in a totals block.
            ("myfuturefund_state", "MyFutureFund State Top-Up (informational — not a deduction)", [
                ("mff_state_topup", "State Top-Up", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.myfuturefund.state_topup", None),
            ]),
        ],
    )
    _seed_ie_template(
        db, template_key="IE-LPT-SCHEDULE", name="Local Property Tax Deduction Schedule",
        report_type="IE_LPT_SCHEDULE", country="IE", reporting_year="2026",
        document_scope="PER_EMPLOYEE", components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_tax_no", "Revenue PAYE Reference / Employer Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            # LPT is deducted only where Revenue instructed it on the RPN
            # (IE-003) — both the amount and the "instructed" flag are
            # carried so a return can show why a head has no LPT line.
            ("lpt", "Local Property Tax", [
                ("lpt_instructed", "Instructed on RPN", "text", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.lpt.instructed", None),
                ("lpt_rate_pct", "Instructed Rate %", "text", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.lpt.rate_pct", None),
                ("lpt_amount", "LPT Deducted", "currency", "PAYSLIP_ITEM_JSON", "ie_calculation_snapshot.lpt.amount", None),
            ]),
        ],
    )

    # Bug 30 / 31 (2026-12-16): Revenue's catalogue forms (seeded from a list, so the six ROS calls above stay
    # what test_ireland_statutory_catalog checks) and the monthly ROS deadlines, Draft.
    print("Seeding Ireland Revenue payroll submission, RPN record, monthly statement, monthly return, payment record...")
    for t in _ie_templates():
        _seed_ie_template(db, country="IE", reporting_year="2026", **t)
    ie_rows = ie_form_calendar_2026()
    for report_type, period_key, period_label, due in ie_rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="IE", reportType=report_type, reportingYear="2026",
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  Ireland filing calendar: {len(ie_rows)} due dates (Draft, upserted).")


def seed_barbados(db):
    """Barbados statutory report templates (all Draft) and their 2026 due dates. Called by run() and,
    on its own, by the seed button (Caribbean reports P1, 2026-12-27)."""
    print("Seeding Barbados PAYE + NIS/R&R statement, per-employee...")
    _seed_template(
        db, template_key="BB-PAYE-NIS", name="PAYE + NIS/R&R Statement", report_type="BB_PAYE_NIS",
        country="BB", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_tamis_tin", "TAMIS TIN", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
            ]),
            ("earnings", "Earnings", [
                ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("tax", "PAYE", [
                ("tds", "PAYE", "currency", "PAYSLIP_ITEM", "tds", None),
            ]),
            ("contributions", "NIS / R&R (Employee)", [
                ("social_security", "NIS (Employee, Code R)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("employee_pension", "Resilience & Regeneration Levy (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
            ]),
            ("employer_contributions", "NIS / R&R (Employer)", [
                ("employer_social_security", "NIS (Employer, Code R)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                ("employer_pension", "Resilience & Regeneration Levy (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
            ]),
        ],
    )

    print("Seeding Barbados TAMIS Monthly PAYE return, employer-wide (real per-employee rows computed by generate_bb_tamis_monthly_paye)...")
    _seed_template(
        db, template_key="BB-TAMIS-MONTHLY-PAYE", name="A47:004 — Monthly PAYE Remittance (TAMIS)", report_type="BB_TAMIS_MONTHLY_PAYE",
        country="BB", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_tamis_tin", "TAMIS TIN", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            # source_column below is a real-column placeholder only (schema requires
            # one) — actual values are bespoke-computed by generate_bb_tamis_monthly_paye,
            # same convention as US-941's own line1_employee_count field.
            ("totals", "Employer Totals (PAYE / NIS / R&R Levy)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_remuneration", "Total Remuneration", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_paye_tax_deducted", "Total PAYE Tax Deducted", "currency", "PAYSLIP_ITEM", "tds", None),
                ("total_nis_employee", "Total NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("total_nis_employer", "Total NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                ("total_rr_levy_employee", "Total R&R Levy (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                ("total_rr_levy_employer", "Total R&R Levy (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
            ]),
        ],
    )

    print("Seeding Barbados NIS Earnings Schedule, employer-wide (real per-employee rows computed by generate_bb_nis_earnings_schedule)...")
    _seed_template(
        db, template_key="BB-NIS-EARNINGS-SCHEDULE", name="NIS Earnings Schedule", report_type="BB_NIS_EARNINGS_SCHEDULE",
        country="BB", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            ("totals", "Employer Totals (Insurable Earnings / NIS)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_insurable_earnings", "Total Insurable Earnings", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_nis_employee", "Total NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("total_nis_employer", "Total NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
            ]),
        ],
    )

    print("Seeding Barbados annual PAYE return, NIS payment record and NIS termination certificate...")
    for t in _bb_templates():
        _seed_template(db, country="BB", reporting_year="2026", **t)

    # Bug 29 (2026-12-16): Barbados due dates (owner-confirmed), seeded as Draft for a Super Admin to activate.
    print("Seeding Barbados 2026 filing calendar (TAMIS PAYE, NIS schedule, NIS payment, annual return)...")
    bb_rows = bb_filing_calendar_2026()
    for report_type, period_key, period_label, due in bb_rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="BB", reportType=report_type, reportingYear="2026",
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  Barbados filing calendar: {len(bb_rows)} due dates (Draft, upserted).")


def seed_cayman_islands(db):
    """Cayman Islands statutory report templates (all Draft) and their 2026 due dates. Called by run() and,
    on its own, by the seed button (Caribbean reports P1, 2026-12-27)."""
    print("Seeding Cayman Islands pension statement, per-employee (no personal income tax)...")
    _seed_template(
        db, template_key="KY-PENSION", name="Mandatory Pension Statement", report_type="KY_PENSION_STATEMENT",
        country="KY", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
            ]),
            ("earnings", "Earnings", [
                ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("contributions", "Mandatory Pension (Employee)", [
                ("employee_pension", "Mandatory Pension (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
            ]),
            ("employer_contributions", "Mandatory Pension (Employer)", [
                ("employer_pension", "Mandatory Pension (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
            ]),
        ],
    )

    print("Seeding Cayman Islands Wage/Gratuity Statement, per-employee, per-run (generic mapper — gratuity itself not populated, no gratuity/tip figure is computed anywhere in cayman_islands.py)...")
    _seed_template(
        db, template_key="KY-WAGE-GRATUITY", name="Wage / Gratuity Statement", report_type="KY_WAGE_GRATUITY_STATEMENT",
        country="KY", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
            ]),
            ("earnings", "Wages", [
                ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("contributions", "Mandatory Pension (Employee)", [
                ("employee_pension", "Mandatory Pension (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
            ]),
            ("employer_contributions", "Mandatory Pension (Employer)", [
                ("employer_pension", "Mandatory Pension (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
            ]),
        ],
    )

    print("Seeding Cayman Islands monthly Pension contribution submission, employer-wide (real per-employee rows computed by generate_ky_pension_submission)...")
    _seed_template(
        db, template_key="KY-PENSION-SUBMISSION", name="Monthly Pension Contribution Submission", report_type="KY_PENSION_SUBMISSION",
        country="KY", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            # source_column below is a real-column placeholder only (schema requires
            # one) — actual values are bespoke-computed by generate_ky_pension_submission,
            # same convention as US-941's own line1_employee_count field.
            ("totals", "Employer Totals (Pensionable Earnings / Pension)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_pensionable_earnings", "Total Pensionable Earnings", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_pension_employee", "Total Pension (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                ("total_pension_employer", "Total Pension (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
            ]),
        ],
    )

    # Caribbean reports P5 (2026-12-27): pension events and reconciliation, health register and premium - one
    # employer-wide document a month each. Values are computed by the generate_ky_* functions; source columns are
    # placeholders (the schema requires one).
    print("Seeding Cayman Islands pension events, pension reconciliation, health register and health premium...")
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
    ])
    for spec in _ky_templates(employer):
        _seed_template(db, country="KY", reporting_year="2026", **spec)

    # Caribbean reports P6 (2026-12-27): pension due dates, seeded as Draft for a Super Admin to activate.
    ky_rows = ky_filing_calendar_2026()
    for report_type, period_key, period_label, due in ky_rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="KY", reportType=report_type, reportingYear="2026",
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  seeded {len(ky_rows)} Cayman Islands due dates (Draft).")


def _ky_templates(employer) -> list:
    return [
        dict(template_key="KY-PENSION-EVENTS", name="Pension Commencements and Terminations",
             report_type="KY_PENSION_EVENTS", document_scope="AGGREGATE",
             description="Monthly: employees whose pension starts (Caymanian from day one, work permit after the "
                         "waiting period) or stops (leaving date).",
             components=[employer, ("totals", "Commencements and Terminations", [
                 ("total_commencements", "Commencements", "number", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_terminations", "Terminations", "number", "PAYSLIP_ITEM", "gross_pay", None),
             ])]),
        dict(template_key="KY-PENSION-RECON", name="Pension Reconciliation", report_type="KY_PENSION_RECON",
             document_scope="AGGREGATE",
             description="Monthly: pension required, deducted on payroll, remitted and allocated by the provider.",
             components=[employer, ("totals", "Required, Deducted and Remitted", [
                 ("total_required", "Required", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                 ("total_deducted", "Deducted on Payroll", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                 ("total_remitted", "Remitted", "currency", "PAYSLIP_ITEM", "employee_pension", None),
             ])]),
        dict(template_key="KY-HEALTH-REGISTER", name="Health Coverage Register", report_type="KY_HEALTH_REGISTER",
             document_scope="AGGREGATE",
             description="Monthly: insurer, policy, cover start and notice date for every employee in employment.",
             components=[employer, ("totals", "Health Cover", [
                 ("total_employee_count", "Employees", "number", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_covered", "Covered", "number", "PAYSLIP_ITEM", "gross_pay", None),
             ])]),
        dict(template_key="KY-HEALTH-PREMIUM", name="Health Premium and Recovery Reconciliation",
             report_type="KY_HEALTH_PREMIUM", document_scope="AGGREGATE",
             description="Monthly: premium, share recovered from the employee, employer cost and premiums paid to the "
                         "insurer. Report only - payroll does not deduct the premium.",
             components=[employer, ("totals", "Premiums and Recovery", [
                 ("total_premium", "Premiums", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_recovered", "Employee Share (to recover)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_employer_cost", "Employer Cost", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_paid", "Paid to the Insurer", "currency", "PAYSLIP_ITEM", "gross_pay", None),
             ])]),
    ]


def seed_dominican_republic(db):
    """Dominican Republic statutory report templates (all Draft) and their 2026 due dates. Called by run() and,
    on its own, by the seed button (Caribbean reports P1, 2026-12-27)."""
    print("Seeding Dominican Republic payroll statement, per-employee...")
    _seed_template(
        db, template_key="DO-PAYROLL", name="ISR + SFS/SVDS/SRL/INFOTEP Statement", report_type="DO_PAYROLL_STATEMENT",
        country="DO", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_rnc", "RNC", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
            ]),
            ("earnings", "Earnings", [
                ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("tax", "ISR", [
                ("tds", "ISR", "currency", "PAYSLIP_ITEM", "tds", None),
            ]),
            ("contributions", "SFS / Pensión (Employee)", [
                ("social_security", "SFS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("employee_pension", "Pensión / SVDS (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
            ]),
            ("employer_contributions", "SFS / Pensión / SRL / INFOTEP (Employer)", [
                ("employer_social_security", "SFS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                ("employer_pension", "Pensión / SVDS (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                ("employer_payroll_tax", "Seguro de Riesgos Laborales — SRL (Employer)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", None),
                ("employer_ni", "INFOTEP (Employer)", "currency", "PAYSLIP_ITEM", "employer_ni", None),
            ]),
        ],
    )

    print("Seeding Dominican Republic DGII IR-3 monthly withholding declaration, employer-wide (real per-employee rows computed by generate_do_ir3)...")
    _seed_template(
        db, template_key="DO-IR3", name="DGII IR-3 — Monthly Withholding Declaration", report_type="DO_IR3",
        country="DO", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_rnc", "RNC", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            # source_column below is a real-column placeholder only (schema requires
            # one) — actual values are bespoke-computed by generate_do_ir3, same
            # convention as US-941's own line1_employee_count field.
            ("totals", "Employer Totals (Gross Pay / ISR)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_gross_pay", "Total Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_isr_withheld", "Total ISR Withheld", "currency", "PAYSLIP_ITEM", "tds", None),
            ]),
        ],
    )

    print("Seeding Dominican Republic TSS/SUIR contribution submission, employer-wide (real per-employee rows computed by generate_do_tss_suir)...")
    _seed_template(
        db, template_key="DO-TSS-SUIR", name="TSS/SUIR Contribution Submission", report_type="DO_TSS_SUIR",
        country="DO", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_rnc", "RNC", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("totals", "Employer Totals (SFS / Pensión / SRL / INFOTEP)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_gross_pay", "Total Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_sfs_employee", "Total SFS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("total_sfs_employer", "Total SFS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                ("total_pension_employee", "Total Pensión / SVDS (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                ("total_pension_employer", "Total Pensión / SVDS (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                ("total_srl_employer", "Total SRL (Employer)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", None),
                ("total_infotep_employer", "Total INFOTEP (Employer)", "currency", "PAYSLIP_ITEM", "employer_ni", None),
            ]),
        ],
    )

    print("Seeding Dominican Republic DGII IR-13 annual withholding declaration, per-employee...")
    _seed_template(
        db, template_key="DO-IR13", name="DGII IR-13 — Annual Withholding Declaration", report_type="IR13",
        country="DO", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_rnc", "RNC", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
            ]),
            ("earnings", "Earnings (Year-to-Date)", [
                ("gross_pay_ytd", "Total Gross Pay (YTD)", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
            ]),
            ("tax", "ISR (Year-to-Date)", [
                ("tds_ytd", "ISR Withheld (YTD)", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
            ]),
        ],
    )

    print("Seeding Dominican Republic IR-4, TSS novelties, TSS payment, INFOTEP, payslip, bank payment and journal...")
    for t in _do_templates():
        _seed_template(db, country="DO", reporting_year="2026", **t)

    # Bug 16 (2026-12-16): due dates from the DO consolidated catalogue, seeded as Draft for a Super Admin to check
    # and activate.
    print("Seeding Dominican Republic 2026 filing calendar (IR-3, IR-4, TSS/SUIR, TSS payment, INFOTEP, IR-13)...")
    do_rows = do_filing_calendar_2026()
    for report_type, period_key, period_label, due in do_rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="DO", reportType=report_type, reportingYear="2026",
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  seeded {len(do_rows)} Dominican Republic due dates (Draft).")


def seed_bahamas(db):
    """The Bahamas statutory report templates (all Draft) and their 2026 due dates. Called by run() and,
    on its own, by the seed button (Caribbean reports P1, 2026-12-27)."""
    print("Seeding The Bahamas NIB statement, per-employee (no personal income tax)...")
    _seed_template(
        db, template_key="BS-NIB", name="NIB Contribution Statement", report_type="BS_NIB_STATEMENT",
        country="BS", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
            ]),
            ("earnings", "Earnings", [
                ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("contributions", "NIB (Employee)", [
                ("social_security", "NIB (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
            ]),
            ("employer_contributions", "NIB (Employer)", [
                ("employer_social_security", "NIB (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
            ]),
        ],
    )

    print("Seeding The Bahamas C10 monthly NIB contribution statement (non-hospitality), employer-wide (real per-employee rows computed by generate_bs_c10)...")
    _seed_template(
        db, template_key="BS-C10", name="C10 — Monthly NIB Contribution Statement (Non-Hospitality)", report_type="BS_C10",
        country="BS", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            # source_column below is a real-column placeholder only (schema requires
            # one) — actual values are bespoke-computed by generate_bs_c10, same
            # convention as US-941's own line1_employee_count field.
            ("totals", "Employer Totals (Insurable Earnings / NIB)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_insurable_earnings", "Total Insurable Earnings", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_nib_employee", "Total NIB (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("total_nib_employer", "Total NIB (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
            ]),
        ],
    )

    print("Seeding The Bahamas payslip, wage register, bank payment statement, journal and NIB payment evidence...")
    for t in _bs_templates():
        _seed_template(db, country="BS", reporting_year="2026", regulatory_authority="National Insurance Board",
                       **t)

    # C10 for month M (and the NIB payment) is due on the 15th of month
    # M+1 (owner-confirmed). Seeded as Draft for a Super Admin to check
    # and activate. The hospitality C10 is not built (gratuity NIB rate,
    # BS-013, unconfirmed).
    print("Seeding The Bahamas 2026 filing calendar (C10)...")
    for report_type, period_key, period_label, due in bs_filing_calendar_2026():
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="BS", reportType=report_type, reportingYear="2026",
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print("  seeded 24 Bahamas due dates (Draft).")


def _gy_templates():
    """Guyana NIS schedules added for the 2026 specimen pack (Caribbean reports 2 P5, 2026-12-28). Values are computed
    by generate_gy_nis_f200f6 / generate_gy_nis_f200f3; source columns are real-column placeholders, the same
    convention as GY-NIS-SCHEDULE."""
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
    ])
    count = ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None)
    return [
        dict(template_key="GY-NIS-F200F6", name="NIS F200F6 Weekly Contribution Schedule", report_type="GY_NIS_F200F6",
             document_scope="AGGREGATE", regulatory_authority="National Insurance Scheme (Guyana)",
             description="Monthly: weekly-paid employees, one line a week; not required in a month with none.",
             components=[employer, ("totals", "NIS Contributions (Weekly-paid)", [
                 count,
                 ("total_nis_employee", "Total NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                 ("total_nis_employer", "Total NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
             ])]),
        dict(template_key="GY-NIS-F200F3", name="NIS F200F3 Contribution Summary", report_type="GY_NIS_F200F3",
             document_scope="AGGREGATE", regulatory_authority="National Insurance Scheme (Guyana)",
             description="Monthly: F200F2 plus F200F6 totals, matched to the NIS payment recorded.",
             components=[employer, ("totals", "NIS Contribution Summary", [
                 count,
                 ("total_nis_due", "Total NIS Due", "currency", "PAYSLIP_ITEM", "social_security", None),
                 ("paid_to_nis", "Paid to the NIS", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
             ])]),
    ]


def seed_guyana(db):
    """Guyana statutory report templates (all Draft) and their 2026 due dates. Called by run() and,
    on its own, by the seed button (Caribbean reports 2 P1, 2026-12-28)."""
    print("Seeding Guyana PAYE + NIS statement, per-employee...")
    _seed_template(
        db, template_key="GY-PAYE-NIS", name="PAYE + NIS Statement", report_type="GY_PAYE_NIS",
        country="GY", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_gra_tin", "GRA TIN", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
            ]),
            ("earnings", "Earnings", [
                ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("tax", "PAYE", [
                ("tds", "PAYE", "currency", "PAYSLIP_ITEM", "tds", None),
            ]),
            ("contributions", "NIS (Employee)", [
                ("social_security", "NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
            ]),
            ("employer_contributions", "NIS (Employer)", [
                ("employer_social_security", "NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
            ]),
        ],
    )

    print("Seeding Guyana GRA Form 5 monthly PAYE return, employer-wide (real per-employee rows computed by generate_gy_form_5)...")
    _seed_template(
        db, template_key="GY-FORM-5", name="GRA Form 5 — Monthly PAYE Return", report_type="GY_FORM_5",
        country="GY", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_gra_tin", "GRA TIN", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            # source_column below is a real-column placeholder only (schema requires
            # one) — actual values are bespoke-computed by generate_gy_form_5, same
            # convention as US-941's own line1_employee_count field above.
            ("totals", "Employer Totals (PAYE / NIS)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_salary_wages", "Total Salary / Wages", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_paye_tax_deducted", "Total PAYE Tax Deducted", "currency", "PAYSLIP_ITEM", "tds", None),
                ("total_nis_employee", "Total NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("total_nis_employer", "Total NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
            ]),
        ],
    )

    print("Seeding Guyana NIS Electronic Schedule, employer-wide (real per-employee rows computed by generate_gy_nis_schedule)...")
    _seed_template(
        db, template_key="GY-NIS-SCHEDULE", name="NIS Electronic Schedule", report_type="GY_NIS_SCHEDULE",
        country="GY", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            # source_column below is a real-column placeholder only (schema requires
            # one) — actual values are bespoke-computed by generate_gy_nis_schedule.
            ("totals", "Employer Totals (Insurable Earnings / NIS)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_insurable_earnings", "Total Insurable Earnings", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_nis_employee", "Total NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("total_nis_employer", "Total NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
            ]),
        ],
    )

    print("Seeding Guyana GRA Form 2 annual employer return, employer-wide (rows + Form 5 check computed by generate_gy_form_2)...")
    _seed_template(
        db, template_key="GY-FORM-2", name="GRA Form 2 — Annual Employer Return", report_type="GY_FORM_2",
        country="GY", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_gra_tin", "GRA TIN", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            # Real-column placeholders only, as for Form 5 above — the values
            # are computed by generate_gy_form_2.
            ("totals", "Employer Totals (Year)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_salary_wages", "Total Salary / Wages", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_paye_tax_deducted", "Total PAYE Tax Deducted", "currency", "PAYSLIP_ITEM", "tds", None),
                ("total_nis_employee", "Total NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("total_nis_employer", "Total NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
            ]),
        ],
    )

    print("Seeding Guyana Form 7B annual employee earnings statement, per-employee...")
    _seed_template(
        db, template_key="GY-FORM-7B", name="Form 7B — Annual Employee Earnings Statement", report_type="FORM_7B",
        country="GY", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_gra_tin", "GRA TIN", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
            ]),
            ("earnings", "Earnings (Year-to-Date)", [
                ("gross_pay_ytd", "Total Salary / Wages (YTD)", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
            ]),
            ("tax", "PAYE (Year-to-Date)", [
                ("tds_ytd", "PAYE Tax Deducted (YTD)", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
            ]),
            ("contributions", "NIS (Year-to-Date)", [
                ("nis_employee_ytd", "NIS Employee (YTD)", "currency", "PAYSLIP_ITEM", "social_security", "SUM_YTD"),
            ]),
        ],
    )

    # Guyana 2026 filing calendar, as printed in ZP-GY-ENG-001: Form 5
    # within 14 days after each income-tax month; NIS Electronic Schedule
    # the 15th of the following month; Form 2 and Form 7B on or before
    # 28 February of the following year. Seeded as Draft for a Super
    # Admin to check and activate.
    print("Seeding Guyana 2026 filing calendar (Form 5, NIS F200F2/F6/F3, Form 2, Form 7B)...")
    for report_type, period_key, period_label, due in gy_filing_calendar_2026():
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="GY", reportType=report_type, reportingYear="2026",
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  seeded {len(gy_filing_calendar_2026())} Guyana due dates (Draft).")

    print("Seeding Guyana NIS F200F6 and F200F3 (Caribbean reports 2)...")
    for t in _gy_templates():
        _seed_template(db, country="GY", reporting_year="2026", **t)



def _jm_templates():
    """Jamaica reports added for the 2026 specimen pack (Caribbean reports 2 P4, 2026-12-28). Values are computed by
    their own generators (generate_jm_nht, generate_jm_heart, generate_jm_nis_history, generate_jm_c7); source columns
    are real-column placeholders, the same convention as JM-S01."""
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
    ])
    count = ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None)
    return [
        dict(template_key="JM-NHT", name="NHT Contribution Report", report_type="JM_NHT", document_scope="AGGREGATE",
             regulatory_authority="National Housing Trust",
             description="Monthly: employee 2% and employer 3% NHT by employee, paid with the SO1.",
             components=[employer, ("totals", "NHT Contributions", [
                 count,
                 ("total_nht_employee", "NHT (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                 ("total_nht_employer", "NHT (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
             ])]),
        dict(template_key="JM-HEART", name="HEART/NSTA Trust Contribution", report_type="JM_HEART",
             document_scope="AGGREGATE", regulatory_authority="HEART/NSTA Trust",
             description="Monthly: the employer's 3% HEART contribution on the payroll, paid with the SO1.",
             components=[employer, ("totals", "HEART/NSTA Trust Contribution", [
                 count,
                 ("total_salary_wages", "Total Payroll", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ("total_heart_employer", "HEART (Employer)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", None),
             ])]),
        dict(template_key="JM-NIS-HISTORY", name="NIS Contribution History", report_type="JM_NIS_HISTORY",
             document_scope="AGGREGATE", regulatory_authority="Ministry of Labour and Social Security (NIS)",
             description="Annual: insurable pay up to J$5,000,000, weeks credited and NIS by employee.",
             components=[employer, ("totals", "NIS Contributions (Annual)", [
                 count,
                 ("total_nis_employee", "NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                 ("total_nis_employer", "NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
             ])]),
        dict(template_key="JM-C7", name="C7 — Employee Certificate of Pay and Tax Deducted", report_type="JM_C7",
             document_scope="PER_EMPLOYEE", regulatory_authority="Tax Administration Jamaica",
             description="Annual, per employee: gross emoluments, PAYE, NIS, NHT and Education Tax for the year. "
                         "Due 31 March.",
             components=[employer,
                         ("employee_info", "Employee Information", [
                             ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None)]),
                         ("c7", "Pay and Deductions for the Year", [
                             ("gross_pay_ytd", "Gross Emoluments", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                             ("tds_ytd", "PAYE Deducted", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
                         ])]),
    ]

def seed_jamaica(db):
    """Jamaica statutory report templates (all Draft) and their 2026 due dates. Called by run() and,
    on its own, by the seed button (Caribbean reports 2 P1, 2026-12-28)."""
    print("Seeding Jamaica payroll statement (PAYE/NIS/NHT/Education Tax/HEART), per-employee...")
    _seed_template(
        db, template_key="JM-PAYROLL", name="PAYE + NIS/NHT/Education Tax Statement", report_type="JM_PAYROLL_STATEMENT",
        country="JM", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
            ]),
            ("earnings", "Earnings", [
                ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("tax", "PAYE / Education Tax", [
                ("tds", "PAYE", "currency", "PAYSLIP_ITEM", "tds", None),
                ("ni_employee", "Education Tax (Employee)", "currency", "PAYSLIP_ITEM", "ni_employee", None),
            ]),
            ("contributions", "NIS / NHT (Employee)", [
                ("social_security", "NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("employee_pension", "NHT (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
            ]),
            ("employer_contributions", "NIS / NHT / HEART (Employer)", [
                ("employer_social_security", "NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                ("employer_pension", "NHT (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                ("employer_ni", "Education Tax (Employer)", "currency", "PAYSLIP_ITEM", "employer_ni", None),
                ("employer_payroll_tax", "HEART (Employer)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", None),
            ]),
        ],
    )

    print("Seeding Jamaica S01 monthly PAYE/NIS/NHT/Education Tax/HEART return, employer-wide (real per-employee rows computed by generate_jm_s01)...")
    _seed_template(
        db, template_key="JM-S01", name="S01 — Monthly Return", report_type="JM_S01",
        country="JM", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            # source_column below is a real-column placeholder only (schema requires
            # one) — actual values are bespoke-computed by generate_jm_s01, same
            # convention as US-941's own line1_employee_count field.
            ("totals", "Employer Totals (PAYE / NIS / NHT / Education Tax / HEART)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_salary_wages", "Total Salary / Wages", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_paye_tax_deducted", "Total PAYE Tax Deducted", "currency", "PAYSLIP_ITEM", "tds", None),
                ("total_nis_employee", "Total NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("total_nis_employer", "Total NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                ("total_nht_employee", "Total NHT (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                ("total_nht_employer", "Total NHT (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                ("total_education_tax_employee", "Total Education Tax (Employee)", "currency", "PAYSLIP_ITEM", "ni_employee", None),
                ("total_education_tax_employer", "Total Education Tax (Employer)", "currency", "PAYSLIP_ITEM", "employer_ni", None),
                ("total_heart_employer", "Total HEART (Employer)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", None),
            ]),
        ],
    )

    print("Seeding Jamaica S02 annual employer return, employer-wide (real per-employee rows computed by generate_jm_s02)...")
    _seed_template(
        db, template_key="JM-S02", name="S02 — Annual Employer Return", report_type="JM_S02",
        country="JM", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            ("totals", "Employer Totals (PAYE / NIS / NHT / Education Tax / HEART, Annual)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_salary_wages", "Total Salary / Wages", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_paye_tax_deducted", "Total PAYE Tax Deducted", "currency", "PAYSLIP_ITEM", "tds", None),
                ("total_nis_employee", "Total NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("total_nis_employer", "Total NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                ("total_nht_employee", "Total NHT (Employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                ("total_nht_employer", "Total NHT (Employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                ("total_education_tax_employee", "Total Education Tax (Employee)", "currency", "PAYSLIP_ITEM", "ni_employee", None),
                ("total_education_tax_employer", "Total Education Tax (Employer)", "currency", "PAYSLIP_ITEM", "employer_ni", None),
                ("total_heart_employer", "Total HEART (Employer)", "currency", "PAYSLIP_ITEM", "employer_payroll_tax", None),
            ]),
        ],
    )

    print("Seeding Jamaica NHT, HEART, NIS history and C7 (Caribbean reports 2)...")
    for t in _jm_templates():
        _seed_template(db, country="JM", reporting_year="2026", **t)

    print("Seeding Jamaica 2026 filing calendar (SO1, NHT, HEART, SO2, NIS history, C7)...")
    jm_rows = jm_filing_calendar_2026()
    for report_type, period_key, period_label, due in jm_rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="JM", reportType=report_type, reportingYear="2026",
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  seeded {len(jm_rows)} Jamaica due dates (Draft).")



def seed_trinidad_and_tobago(db):
    """Trinidad and Tobago statutory report templates (all Draft) and their 2026 due dates. Called by run() and,
    on its own, by the seed button (Caribbean reports 2 P1, 2026-12-28)."""
    print("Seeding Trinidad and Tobago PAYE + Health Surcharge + NIS statement, per-employee...")
    _seed_template(
        db, template_key="TT-PAYE-HS-NIS", name="PAYE + Health Surcharge + NIS Statement", report_type="TT_PAYE_HS_NIS",
        country="TT", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_bir_number", "BIR File Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
            ]),
            ("earnings", "Earnings", [
                ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("tax", "PAYE / Health Surcharge", [
                ("tds", "PAYE", "currency", "PAYSLIP_ITEM", "tds", None),
                ("professional_tax", "Health Surcharge", "currency", "PAYSLIP_ITEM", "professional_tax", None),
            ]),
            ("contributions", "NIS (Employee)", [
                ("social_security", "NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
            ]),
            ("employer_contributions", "NIS (Employer)", [
                ("employer_social_security", "NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
            ]),
        ],
    )

    print("Seeding Trinidad and Tobago Monthly PAYE/Health Surcharge Return, employer-wide (real per-employee rows computed by generate_tt_monthly_return)...")
    _seed_template(
        db, template_key="TT-MONTHLY-RETURN", name="Monthly PAYE / Health Surcharge Return", report_type="TT_MONTHLY_RETURN",
        country="TT", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_bir_number", "BIR File Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            # source_column below is a real-column placeholder only (schema requires
            # one) — actual values are bespoke-computed by generate_tt_monthly_return,
            # same convention as US-941's own line1_employee_count field.
            ("totals", "Employer Totals (PAYE / Health Surcharge / NIS)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_salary_wages", "Total Salary / Wages", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_paye_tax_deducted", "Total PAYE Tax Deducted", "currency", "PAYSLIP_ITEM", "tds", None),
                ("total_health_surcharge", "Total Health Surcharge", "currency", "PAYSLIP_ITEM", "professional_tax", None),
                ("total_nis_employee", "Total NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("total_nis_employer", "Total NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
            ]),
        ],
    )

    print("Seeding Trinidad and Tobago NIBTT contribution data, employer-wide (real per-employee rows computed by generate_tt_nibtt_data)...")
    _seed_template(
        db, template_key="TT-NIBTT-DATA", name="NIBTT Contribution Data", report_type="TT_NIBTT_DATA",
        country="TT", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
            ]),
            ("totals", "Employer Totals (Insurable Earnings / NIS)", [
                ("total_employee_count", "Employee Count", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_insurable_earnings", "Total Insurable Earnings", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_nis_employee", "Total NIS (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("total_nis_employer", "Total NIS (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
            ]),
        ],
    )

    print("Seeding Trinidad and Tobago TD4 annual employee certificate, per-employee...")
    _seed_template(
        db, template_key="TT-TD4", name="TD4 — Annual Employee Certificate", report_type="TD4",
        country="TT", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_bir_number", "BIR File Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
            ]),
            ("earnings", "Earnings (Year-to-Date)", [
                ("gross_pay_ytd", "Total Salary / Wages (YTD)", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
            ]),
            ("tax", "PAYE / Health Surcharge (Year-to-Date)", [
                ("tds_ytd", "PAYE Tax Deducted (YTD)", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
                ("professional_tax_ytd", "Health Surcharge (YTD)", "currency", "PAYSLIP_ITEM", "professional_tax", "SUM_YTD"),
            ]),
            ("contributions", "NIS (Year-to-Date)", [
                ("nis_employee_ytd", "NIS Employee (YTD)", "currency", "PAYSLIP_ITEM", "social_security", "SUM_YTD"),
            ]),
        ],
    )

    print("Seeding Trinidad and Tobago PAYE annual return, NIS remittance, payslip, bank payment and journal...")
    for t in _tt_templates():
        _seed_template(db, country="TT", reporting_year="2026", **t)

    # Bug 18 (2026-12-16): due dates from the TT consolidated catalogue, seeded as Draft for a Super Admin to check
    # and activate.
    print("Seeding Trinidad and Tobago 2026 filing calendar (monthly return, NIBTT data, NIS, annual return, TD4)...")
    tt_rows = tt_filing_calendar_2026()
    for report_type, period_key, period_label, due in tt_rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="TT", reportType=report_type, reportingYear="2026",
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  seeded {len(tt_rows)} Trinidad and Tobago due dates (Draft).")


def seed_puerto_rico(db):
    """Puerto Rico statutory report templates (all Draft) and their 2026 due dates. Called by run() and,
    on its own, by the seed button (Caribbean reports 2 P1, 2026-12-28)."""
    print("Seeding Puerto Rico Withholding + Social Security/Medicare + SINOT statement, per-employee...")
    # Same "generic PER_EMPLOYEE statement, no bespoke generator"
    # baseline every other Caribbean country got first — the real
    # named Hacienda/SSA forms (499 R-1B, 499R-2/W-2PR, Form
    # 940/941-equivalent) are deferred to a follow-up phase, same
    # sequencing KY's own real-forms commit followed its own base
    # country build by.
    _seed_template(
        db, template_key="PR-WITHHOLDING-STATEMENT", name="Withholding + Social Security/Medicare + SINOT Statement",
        report_type="PR_WITHHOLDING_STATEMENT",
        country="PR", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_hacienda_ein", "Hacienda EIN", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
            ]),
            ("earnings", "Earnings", [
                ("gross_pay", "Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("tax", "Hacienda Withholding", [
                ("tds", "Puerto Rico Income Tax Withheld", "currency", "PAYSLIP_ITEM", "tds", None),
            ]),
            ("contributions", "Social Security / Medicare / SINOT (Employee)", [
                ("social_security", "Social Security (Employee)", "currency", "PAYSLIP_ITEM", "social_security", None),
                ("medicare", "Medicare (incl. Additional Medicare, Employee)", "currency", "PAYSLIP_ITEM", "medicare", None),
                ("state_disability_insurance", "SINOT (Employee)", "currency", "PAYSLIP_ITEM", "state_disability_insurance", None),
            ]),
            ("employer_contributions", "Social Security / Medicare / FUTA-equivalent / Unemployment / SINOT (Employer)", [
                ("employer_social_security", "Social Security (Employer)", "currency", "PAYSLIP_ITEM", "employer_social_security", None),
                ("employer_medicare", "Medicare (Employer)", "currency", "PAYSLIP_ITEM", "employer_medicare", None),
                ("employer_futa", "FUTA-equivalent (Employer)", "currency", "PAYSLIP_ITEM", "employer_futa", None),
                ("employer_sui", "DTRH Unemployment (Employer)", "currency", "PAYSLIP_ITEM", "employer_sui", None),
                ("employer_state_program_contributions", "SINOT (Employer)", "currency", "PAYSLIP_ITEM", "employer_state_program_contributions", None),
            ]),
        ],
    )

    print("Seeding Puerto Rico Form 499 R-1B (quarterly Hacienda withholding return, aggregate)...")
    _seed_template(
        db, template_key="PR-499R1B", name="Form 499 R-1B - Puerto Rico Quarterly Withholding Return", report_type="PR_499R1B",
        country="PR", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_hacienda_ein", "Hacienda Employer Identification Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
                ("employee_count", "Number of Employees", "number", "PAYSLIP_ITEM", "gross_pay", None),  # placeholder — bespoke-computed
            ]),
            ("withholding", "Wages & Withholding", [
                ("total_wages", "Total Wages Paid", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                ("total_pr_withholding", "Total Puerto Rico Income Tax Withheld", "currency", "PAYSLIP_ITEM", "tds", "SUM_RUN"),
            ]),
        ],
    )
    # service.generate_pr_499r1b independently sums real committed PR
    # payslips only (never derives from these mapped source_columns
    # directly) — see that function's own docstring for disclosed gaps
    # (no deposit-category classification, no prior-period-correction
    # deltas reflected yet).

    print("Seeding federal Form 941 for Puerto Rico employers (FICA on PR wages, aggregate)...")
    _seed_template(
        db, template_key="PR-941", name="Form 941 - Employer's Quarterly Federal Tax Return (Puerto Rico)", report_type="PR_941",
        country="PR", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information (Line 1 area)", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_ein", "Employer Identification Number (EIN)", "text", "EMPLOYER_PROFILE", "tax_no", None),
                ("line1_employee_count", "Line 1 - Number of Employees", "number", "PAYSLIP_ITEM", "gross_pay", None),  # placeholder — bespoke-computed
            ]),
            ("wages_tax", "Wages & Federal Tax (Line 2-3)", [
                ("line2_wages", "Line 2 - Wages, Tips, Other Compensation", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                ("line3_federal_tax_withheld", "Line 3 - Federal Income Tax Withheld", "currency", "PAYSLIP_ITEM", "gross_pay", None),  # placeholder — always $0, see generate_pr_941's own docstring
            ]),
            ("ss_medicare", "Social Security & Medicare (Line 5a/5c)", [
                ("line5a_ss_wages", "Line 5a - Taxable Social Security Wages (col. 1)", "currency", "PAYSLIP_ITEM", "social_security", "SUM_RUN"),
                ("line5a_ss_tax", "Line 5a - Social Security Tax (col. 2, both shares)", "currency", "PAYSLIP_ITEM", "social_security", "SUM_RUN"),
                ("line5c_medicare_wages", "Line 5c - Taxable Medicare Wages (col. 1)", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                ("line5c_medicare_tax", "Line 5c - Medicare Tax (col. 2, both shares, incl. Additional)", "currency", "PAYSLIP_ITEM", "medicare", "SUM_RUN"),
            ]),
            ("totals", "Totals (Line 6/12)", [
                ("line6_total_taxes_before_adjustments", "Line 6 - Total Taxes Before Adjustments", "currency", "PAYSLIP_ITEM", "social_security", "SUM_RUN"),
                ("line12_total_taxes_after_adjustments_and_credits", "Line 12 - Total Taxes After Adjustments and Credits", "currency", "PAYSLIP_ITEM", "social_security", "SUM_RUN"),
            ]),
        ],
    )
    # Independent from US-941/generate_us_941 — see
    # generate_pr_941's own docstring (Line 3 always $0: PR federal FIT
    # applicability is a separate, undetermined employee-level fact).

    print("Seeding federal Form 940 (FUTA-equivalent) for Puerto Rico employers, aggregate/annual...")
    _seed_template(
        db, template_key="PR-940", name="Form 940 - Employer's Annual Federal Unemployment (FUTA) Tax Return (Puerto Rico)", report_type="PR_940",
        country="PR", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_ein", "Employer Identification Number (EIN)", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("futa", "FUTA-equivalent Wages & Tax", [
                ("total_payments", "Total Payments to All Employees", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                ("futa_taxable_wages", "Total Taxable FUTA-equivalent Wages ($7,000/employee cap)", "currency", "PAYSLIP_ITEM", "employer_futa", "SUM_RUN"),
                ("futa_tax_due", "FUTA-equivalent Tax (before deposits)", "currency", "PAYSLIP_ITEM", "employer_futa", "SUM_RUN"),
                ("employee_count", "Number of Employees Paid", "number", "PAYSLIP_ITEM", "gross_pay", None),  # placeholder — bespoke-computed
            ]),
        ],
    )
    # Independent from US-940/generate_us_940 — see generate_pr_940's
    # own docstring.

    print("Seeding Puerto Rico Form 499R-2/W-2PR (annual employee withholding statement, per-employee)...")
    _seed_template(
        db, template_key="PR-W2PR", name="Form 499R-2/W-2PR - Withholding Statement", report_type="PR_W2PR",
        country="PR", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_hacienda_ein", "Hacienda Employer Identification Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
            ]),
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
            ]),
            ("box_wages", "Wages & PR Tax Withheld", [
                ("box_wages", "Total Wages Paid", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                ("box_pr_tax_withheld", "Puerto Rico Income Tax Withheld", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
            ]),
            ("box_ss_medicare", "Social Security & Medicare", [
                ("box_ss_wages", "Social Security Wages (wage-base capped)", "currency", "PAYSLIP_ITEM", "social_security", "SUM_YTD"),
                ("box_ss_tax", "Social Security Tax Withheld", "currency", "PAYSLIP_ITEM", "social_security", "SUM_YTD"),
                ("box_medicare_wages", "Medicare Wages", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                ("box_medicare_tax", "Medicare Tax Withheld (incl. Additional Medicare)", "currency", "PAYSLIP_ITEM", "medicare", "SUM_YTD"),
            ]),
            ("box_sinot", "SINOT", [
                ("box_sinot", "SINOT Withheld (Employee)", "currency", "PAYSLIP_ITEM", "state_disability_insurance", "SUM_YTD"),
            ]),
        ],
    )
    # Independent from US-W2/generate_us_w2 — see generate_pr_w2pr's
    # own docstring for disclosed gaps (no Act 60 boxes, dependents/
    # deduction-allowance detail not broken out).

    print("Seeding Puerto Rico DTRH quarterly wage/contribution return (PR-020, aggregate)...")
    _seed_template(
        db, template_key="PR-DTRH-QUARTERLY", name="DTRH Quarterly Wage & Contribution Return", report_type="PR_DTRH_QUARTERLY",
        country="PR", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_dtrh_account", "DTRH Employer Account Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
                ("employee_count", "Number of Employees", "number", "PAYSLIP_ITEM", "gross_pay", None),  # placeholder — bespoke-computed
            ]),
            ("unemployment", "Unemployment Wages & Tax", [
                ("total_wages", "Total Wages Paid", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                ("unemployment_taxable_wages", "Taxable Unemployment Wages ($7,000/employee cap)", "currency", "PAYSLIP_ITEM", "employer_sui", "SUM_RUN"),
                ("unemployment_tax_due", "DTRH Unemployment Tax Due", "currency", "PAYSLIP_ITEM", "employer_sui", "SUM_RUN"),
            ]),
            ("sinot", "SINOT Wages & Contributions", [
                ("sinot_taxable_wages", "Taxable SINOT Wages ($9,000/employee cap)", "currency", "PAYSLIP_ITEM", "state_disability_insurance", "SUM_RUN"),
                ("sinot_employee_contribution", "SINOT Employee Contribution", "currency", "PAYSLIP_ITEM", "state_disability_insurance", "SUM_RUN"),
                ("sinot_employer_contribution", "SINOT Employer Contribution", "currency", "PAYSLIP_ITEM", "employer_state_program_contributions", "SUM_RUN"),
            ]),
        ],
    )
    # Independent from every US report_type — see
    # generate_pr_dtrh_quarterly's own docstring for the disclosed
    # this-quarter-only wage-base-capping simplification.

    print("Seeding Puerto Rico 499 R-4, 499 R-4.1, 499 R-3, W-3(PR) and W-2PR (SSA)...")
    for t in _pr_templates():
        _seed_template(db, country="PR", reporting_year="2026", **t)

    # Owner decision 2026-12-15: weekend due dates move to the next
    # business day; 499 R-3 by 28 February. Seeded as Draft for a Super
    # Admin to check and activate.
    print("Seeding Puerto Rico 2026 filing calendar (499 R-1A, 499 R-1B, 941, DTRH, 940, W-2PR, W-3PR, 499 R-3)...")
    pr_rows = pr_filing_calendar_2026()
    for report_type, period_key, period_label, due in pr_rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="PR", reportType=report_type, reportingYear="2026",
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  seeded {len(pr_rows)} Puerto Rico due dates (Draft).")


def seed_hong_kong(db):
    """The ten Hong Kong report templates (seven, plus IR56M and MPF enrolment / termination from NZ / IE / HK / AE forms P4) and the BIR56A / IR56B filing
    calendar rows, seeded through the same validated service functions every
    other jurisdiction uses. Exposed as its own function (rather than inlined
    in run()) so a test can seed Hong Kong in isolation without paying for - or
    polluting its fixtures with - every other country's templates.
    """
    # ── Hong Kong (ZP-HK-ENG-001 §7, §5, HK-011, HK-010) ─────────────
    # Hong Kong's reporting runs through the SAME shared pipeline as every
    # other jurisdiction: these seven templates are ordinary ReportTemplates
    # (versioned, effective dated, maker-checker approved, Activated
    # before use), and each of the five generators below writes a shared
    # GeneratedReport whose rendered_data the shared certificate PDF
    # renders for the per-employee forms.
    #
    # Two things are deliberately true of every one of them:
    #  1. NO "tax" component. Hong Kong has no payroll income tax — Salaries
    #     Tax is employee-assessed and reported to IRD after the year of
    #     assessment, never withheld by the employer. MPF uses the shared
    #     employee/employer pension slots. Same reasoning as Cayman
    #     (KY_PENSION) and The Bahamas (BS_NIB_STATEMENT).
    #  2. The description states, per template, that this is Zoiko's own
    #     INTERNAL layout and not the IRD / eMPF prescribed format. The
    #     official BIR56A / IR56B / IR56E / IR56F / IR56G XML schemas and
    #     the eMPF remittance specification are not archived in this
    #     build, so no official layout is invented and no e-filing is
    #     offered (release gate G2). The source_column values are real
    #     persisted columns or, for bespoke-computed figures, the same
    #     real-column placeholder convention JM-S02 / SG-IR8A use.
    _HK_DISCLOSURE = ("[INTERNAL LAYOUT — NOT THE IRD/eMPF PRESCRIBED FORMAT, gate G2] Zoiko's own field map. "
                      "The official IRD BIR56A/IR56B/IR56E/IR56F/IR56G XML schemas and the eMPF remittance "
                      "specification are not archived in this build, so no official layout is claimed and "
                      "nothing is transmitted to IRD or eMPF. All figures are computed from committed "
                      "payroll; the HK statutory pack (ZP-HK-ENG-001 v1.0) is the source of every value.")
    _hk_employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_address", "Employer Address", "text", "EMPLOYER_PROFILE", "address", None),
        ("employer_br_number", "Business Registration (BR) Number", "text", "EMPLOYER_PROFILE", "tax_no", None),
        ("employer_ird_file_number", "IRD Employer File Number", "text", "EMPLOYER_PROFILE", "ird_employer_file_number", None),
        ("employer_empf_account", "eMPF Employer Account", "text", "EMPLOYER_PROFILE", "empf_employer_account", None),
    ])
    _hk_filing_metadata = ("filing_metadata", "Filing Metadata", [
        ("schema_status", "Filing Status / Schema", "text", "PAYSLIP_ITEM", "gross_pay", None),
    ])

    print("Seeding Hong Kong BIR56A annual employer's return (aggregate)...")
    _seed_template(
        db, template_key="HK-BIR56A", name="BIR56A — Annual Employer's Return (Year of Assessment)",
        report_type="HK_BIR56A", country="HK", reporting_year="2025/26", document_scope="AGGREGATE",
        description=_HK_DISCLOSURE, regulatory_authority="Inland Revenue Department (IRD)",
        effective_from=date(2025, 4, 1),
        source_references="IRD PAM (employer) — annual employer's return for the year of assessment ending "
                          "31 March. Field map computed by hong_kong_service.generate_hong_kong_bir56a; no official "
                          "BIR56A XML layout is certified (G2).",
        components=[
            _hk_employer,
            ("employee_summary", "Employee Summary", [
                ("employee_count", "Employees reported", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("bir56a_case_id", "BIR56A reporting case", "number", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("totals", "Totals", [
                ("employer_ya", "Year of Assessment (1 April – 31 March)", "text", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_remuneration", "Total remuneration reported (IRD fields)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("committed_payroll_gross", "Committed payroll gross (reconciliation target)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            _hk_filing_metadata,
        ],
    )

    print("Seeding Hong Kong IR56B per-employee annual return (employee copy)...")
    _seed_template(
        db, template_key="HK-IR56B", name="IR56B — Employee's Annual Return",
        report_type="HK_IR56B", country="HK", reporting_year="2025/26", document_scope="PER_EMPLOYEE",
        description=_HK_DISCLOSURE + " PER_EMPLOYEE, so the shared certificate PDF renders the employee's own copy.",
        regulatory_authority="Inland Revenue Department (IRD)", effective_from=date(2025, 4, 1),
        source_references="IRD PAM — the employee's annual return for the year of assessment ending 31 March. "
                          "Field map computed by hong_kong_service.generate_hong_kong_ir56b from the employee's "
                          "committed HK payslips and the HK_EARNING_CLASS pack rows.",
        components=[
            _hk_employer,
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                ("employee_hkid", "HKID", "text", "PAYROLL_EMPLOYEE", "hkid", None),
                ("employee_passport_number", "Passport Number", "text", "PAYROLL_EMPLOYEE", "passport_number", None),
            ]),
            ("employment", "Employment Period", [
                ("year_of_assessment", "Year of Assessment", "text", "PAYSLIP_ITEM", "gross_pay", None),
                ("employment_start", "Employment start reported", "date", "PAYROLL_EMPLOYEE", "date_of_joining", None),
                ("employment_end", "Employment end reported", "date", "PAYROLL_EMPLOYEE", "date_of_leaving", None),
            ]),
            ("remuneration", "Remuneration Details", [
                # The per-field breakdown the generator already computes from the
                # case payload (ird_<field>): earning classes mapped to an IR56B
                # field. Internal field names, NOT the IRD prescribed items (G2).
                ("ird_salary_wages", "Salary / wages (internal IRD field)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("ird_other_rewards_allowances", "Other rewards / allowances (internal IRD field)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("ird_unmapped_requires_classification", "Unclassified remuneration (blocks filing until classified)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_remuneration", "Total reportable remuneration", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("mpf_relevant_income_total", "Total MPF relevant income", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("contributions", "MPF (Employee)", [
                ("mpf_employee_total", "MPF mandatory contribution (employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
            ]),
            ("employer_contributions", "MPF (Employer)", [
                ("mpf_employer_total", "MPF mandatory contribution (employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
            ]),
            _hk_filing_metadata,
        ],
    )

    _hk_notification_identity = [
        _hk_employer,
        ("employee_info", "Employee Information", [
            ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
            ("employee_hkid", "HKID", "text", "PAYROLL_EMPLOYEE", "hkid", None),
            ("employee_passport_number", "Passport Number", "text", "PAYROLL_EMPLOYEE", "passport_number", None),
        ]),
    ]
    for _key, _name, _type, _event_label in [
        ("HK-IR56E", "IR56E — Employee's Notification of Commencement of Employment", "HK_IR56E", "Commencement Details"),
        ("HK-IR56F", "IR56F — Employee's Notification of Cessation of Employment", "HK_IR56F", "Cessation Details"),
    ]:
        print(f"Seeding Hong Kong {_key} employee notification (per-employee)...")
        _seed_template(
            db, template_key=_key, name=_name, report_type=_type, country="HK",
            reporting_year="2025/26", document_scope="PER_EMPLOYEE",
            description=_HK_DISCLOSURE, regulatory_authority="Inland Revenue Department (IRD)",
            effective_from=date(2025, 4, 1),
            source_references="IRD PAM — the employee's notification for this event. Field map computed by "
                              "hong_kong_service.generate_hong_kong_ir56_notification from the reporting case, which "
                              "hk_service builds from committed payroll.",
            components=_hk_notification_identity + [
                ("event", _event_label, [
                    ("form_type", "Form", "text", "PAYSLIP_ITEM", "gross_pay", None),
                    ("event_date", "Event date", "date", "PAYSLIP_ITEM", "gross_pay", None),
                    ("due_date", "Notification due by", "date", "PAYSLIP_ITEM", "gross_pay", None),
                    ("income_period_start", "Income period from", "date", "PAYSLIP_ITEM", "gross_pay", None),
                    ("income_period_end", "Income period to", "date", "PAYSLIP_ITEM", "gross_pay", None),
                    ("reported_total", "Remuneration reported", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ]),
                _hk_filing_metadata,
            ],
        )

    print("Seeding Hong Kong IR56G departure notification (per-employee, with the tax-clearance hold)...")
    _seed_template(
        db, template_key="HK-IR56G", name="IR56G — Employee's Notification of Departure from Hong Kong",
        report_type="HK_IR56G", country="HK", reporting_year="2025/26", document_scope="PER_EMPLOYEE",
        description=_HK_DISCLOSURE + " The amount withheld is a LEGAL HOLD under the IR56G tax clearance, not a "
                                      "deduction — net pay is unchanged and the money stays owed to the employee.",
        regulatory_authority="Inland Revenue Department (IRD)", effective_from=date(2025, 4, 1),
        source_references="IRD PAM 46(e) — the departure notification and the one-month tax-clearance hold. "
                          "Field map computed by hong_kong_service.generate_hong_kong_ir56_notification.",
        components=_hk_notification_identity + [
            ("event", "Departure Details", [
                ("form_type", "Form", "text", "PAYSLIP_ITEM", "gross_pay", None),
                ("event_date", "Expected departure date", "date", "PAYSLIP_ITEM", "gross_pay", None),
                ("due_date", "Notification due by", "date", "PAYSLIP_ITEM", "gross_pay", None),
                ("income_period_start", "Income period from", "date", "PAYSLIP_ITEM", "gross_pay", None),
                ("income_period_end", "Income period to", "date", "PAYSLIP_ITEM", "gross_pay", None),
                ("reported_total", "Remuneration reported", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("tax_clearance_hold", "Tax Clearance Hold (amount withheld)", [
                ("hold_state", "Hold state", "text", "PAYSLIP_ITEM", "gross_pay", None),
                ("hold_filing_deadline", "Filing deadline", "date", "PAYSLIP_ITEM", "gross_pay", None),
                ("hold_statutory_expiry", "Statutory hold expiry", "date", "PAYSLIP_ITEM", "gross_pay", None),
                ("amount_withheld", "Amount withheld (legal hold, not a deduction)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            _hk_filing_metadata,
        ],
    )

    print("Seeding Hong Kong eMPF monthly remittance statement (aggregate, per contribution period)...")
    _seed_template(
        db, template_key="HK-EMPF-REMITTANCE", name="eMPF — Monthly Remittance Statement",
        report_type="HK_EMPF_REMITTANCE", country="HK", reporting_year="2026", document_scope="AGGREGATE",
        description=_HK_DISCLOSURE + " Zoiko transmits nothing to eMPF (no certified interface, G2): this "
                                      "statement is the employer's input to its own eMPF submission.",
        regulatory_authority="MPFA / eMPF platform", effective_from=date(2026, 1, 1),
        source_references="MPFA Mandatory Contributions — Employees. Field map computed by "
                          "hong_kong_service.generate_hong_kong_empf_remittance from the prepared eMPF submission.",
        components=[
            _hk_employer,
            ("contributions", "MPF Contributions", [
                ("contribution_period", "Contribution period", "text", "PAYSLIP_ITEM", "gross_pay", None),
                ("contribution_day", "Contribution day", "date", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_relevant_income", "Total relevant income", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_employer_mandatory", "Total mandatory contribution (employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                ("total_employee_mandatory", "Total mandatory contribution (employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
            ]),
            ("members", "Contributing Members", [
                ("member_count", "Contributing members", "number", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("totals", "Period Totals", [
                ("total_relevant_income", "Total relevant income", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_employer_mandatory", "Total employer mandatory contribution", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                ("total_employee_mandatory", "Total employee mandatory contribution", "currency", "PAYSLIP_ITEM", "employee_pension", None),
                ("validation_error_count", "Rows with validation errors", "number", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            _hk_filing_metadata,
        ],
    )

    print("Seeding Hong Kong employee MPF contribution record (per-employee, HK-010)...")
    _seed_template(
        db, template_key="HK-MPF-CONTRIBUTION-RECORD",
        name="MPF Contribution Record (employee's own record)", report_type="HK_MPF_CONTRIBUTION_RECORD",
        country="HK", reporting_year="2026", document_scope="PER_EMPLOYEE",
        description="Employee's own MPF contribution / pay record (HK-010). NOT a filing and not an IRD form — "
                    "there is no e-file layout to disclose. Mandatory employer and employee contributions "
                    "only: MPF voluntary contributions are OUT OF SCOPE for the first release and no "
                    "voluntary-contribution subsystem exists.",
        regulatory_authority="MPFA (employee record)", effective_from=date(2026, 1, 1),
        source_references="MPFA Mandatory Contributions — Employees. Field map computed by "
                          "hong_kong_service.generate_hong_kong_mpf_contribution_record from the employee's committed "
                          "HK payslips, including the statutory pack pinned on each payslip's tax_rule_snapshot.",
        components=[
            _hk_employer,
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                ("employee_hkid", "HKID", "text", "PAYROLL_EMPLOYEE", "hkid", None),
            ]),
            ("contributions", "MPF Contributions", [
                ("contribution_period", "Contribution period", "text", "PAYSLIP_ITEM", "gross_pay", None),
                ("payslip_count", "Payslips in the period", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_relevant_income", "Total relevant income", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_employer_mandatory", "MPF mandatory contribution (employer)", "currency", "PAYSLIP_ITEM", "employer_pension", None),
                ("total_employee_mandatory", "MPF mandatory contribution (employee)", "currency", "PAYSLIP_ITEM", "employee_pension", None),
            ]),
            ("ytd", "Statutory Pack Provenance", [
                ("pack_id", "Statutory pack (HK-PAYROLL-YYYY)", "text", "PAYSLIP_ITEM", "gross_pay", None),
                ("pack_version", "Statutory pack version", "text", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("coverage", "MPF Coverage", [
                ("total_relevant_income", "Total relevant income", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
        ],
    )

    print("Seeding Hong Kong employee termination statement (per-employee, document service)...")
    _seed_template(
        db, template_key="HK-TERMINATION-STATEMENT",
        name="Termination Statement (employee's copy)", report_type="HK_TERMINATION_STATEMENT",
        country="HK", reporting_year="2026", document_scope="PER_EMPLOYEE",
        description="Employee's termination statement rendered from an APPROVED (four-eyes) termination "
                    "calculation: SP / LSP with the 1 May 2025 pre / post transition split, permitted offsets, "
                    "final wages, annual leave pay and holiday pay. NOT a filing — nothing is transmitted.",
        regulatory_authority="Labour Department (employee document)", effective_from=date(2026, 1, 1),
        source_references="Labour Department Concise Guide ch.11 (SP / LSP) and Abolition of the MPF Offsetting "
                          "Arrangement. Field map computed by hong_kong_service.generate_hong_kong_termination_statement "
                          "from the approved HongKongTerminationResult (evidence hash included).",
        components=[
            _hk_employer,
            ("employee_info", "Employee Information", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                ("employee_hkid", "HKID", "text", "PAYROLL_EMPLOYEE", "hkid", None),
            ]),
            ("termination", "Termination", [
                ("termination_date", "Termination date", "text", "PAYSLIP_ITEM", "gross_pay", None),
                ("termination_reason", "Reason", "text", "PAYSLIP_ITEM", "gross_pay", None),
                ("payment_type", "Statutory payment (SP / LSP / none)", "text", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("entitlement", "Severance / Long Service Payment", [
                ("pre_transition_portion", "Pre-transition portion (to 30 Apr 2025)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("post_transition_portion", "Post-transition portion (from 1 May 2025)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("gross_entitlement", "Gross entitlement", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_offsets", "Permitted offsets", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("net_statutory_payment", "Net statutory payment", "currency", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
            ("final_payment", "Final Payment", [
                ("final_wages", "Final wages", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("annual_leave_pay", "Annual leave pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("holiday_pay", "Holiday pay", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("total_final_payment", "Total final payment", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                ("payment_hold", "Payment hold (IR56G)", "text", "PAYSLIP_ITEM", "gross_pay", None),
                ("evidence_hash", "Calculation evidence hash", "text", "PAYSLIP_ITEM", "gross_pay", None),
            ]),
        ],
    )

    # NZ / IE / HK / AE forms P4 (2027-01-01): the three new Category A + B forms of the 2026 specimen pack.
    print("Seeding Hong Kong IR56M, MPF enrolment and MPF termination (2026 specimen pack; Draft)...")
    _seed_template(
        db, template_key="HK-IR56M", name="IR56M - Payments to Persons Other Than Employees",
        report_type="HK_IR56M", country="HK", reporting_year="2026/27", document_scope="AGGREGATE",
        description="Per year of assessment: commission, fees and royalties paid to people who are not employees, from the payees recorded under Statutory records. Filed with the BIR56A.",
        regulatory_authority='Inland Revenue Department (IRD)',
        effective_from=date(2026, 4, 1),
        source_references="Hong Kong specimen pack 2026, Categories A and B",
        components=[_hk_employer, ("payees", "Payments to Non-Employees", [("payee_count", "Payees", "number", "PAYSLIP_ITEM", "gross_pay", None), ("total_amount", "Total paid", "currency", "PAYSLIP_ITEM", "gross_pay", None)])],
    )
    _seed_template(
        db, template_key="HK-MPF-ENROLMENT", name="MPF Enrolment (60-day window)",
        report_type="HK_MPF_ENROLMENT", country="HK", reporting_year="2026", document_scope="AGGREGATE",
        description="Monthly: each new employee, the date to enrol them in an MPF scheme (60 days from the start of employment), and the scheme recorded or the exemption held.",
        regulatory_authority='Mandatory Provident Fund Schemes Authority (MPFA)',
        effective_from=date(2026, 1, 1),
        source_references="Hong Kong specimen pack 2026, Categories A and B",
        components=[_hk_employer, ("enrolment", "MPF Enrolment", [("employee_count", "Employees in the window", "number", "PAYSLIP_ITEM", "gross_pay", None), ("overdue_count", "Overdue", "number", "PAYSLIP_ITEM", "gross_pay", None)])],
    )
    _seed_template(
        db, template_key="HK-MPF-TERMINATION", name="MPF Termination of Employment",
        report_type="HK_MPF_TERMINATION", country="HK", reporting_year="2026", document_scope="AGGREGATE",
        description="Monthly: each employee who left, their last relevant income and contributions, and the date to tell the trustee (the 10th of the next month).",
        regulatory_authority='Mandatory Provident Fund Schemes Authority (MPFA)',
        effective_from=date(2026, 1, 1),
        source_references="Hong Kong specimen pack 2026, Categories A and B",
        components=[_hk_employer, ("leavers", "MPF Termination", [("leaver_count", "Leavers", "number", "PAYSLIP_ITEM", "gross_pay", None)])],
    )

    # Hong Kong filing calendar (ZP-HK-ENG-001 §7, HK-011). BIR56A / IR56B
    # are issued on the first working day of April and are due within one
    # month of issue; the IR56 notification deadlines are themselves
    # resolved from the statutory pack at run time, not hard-coded here, so
    # only the employer-level annual return gets calendar rows (the same
    # restraint India uses — it seeds Form 138's quarters, not per-employee
    # notification deadlines).
    print("Seeding Hong Kong filing calendar (BIR56A / IR56B annual return)...")
    for period_key, period_label, due_date in [
        ("ANNUAL-2025/26", "Year of assessment 2025/26 (issued 1 Apr 2026)", "2026-05-01"),
        ("ANNUAL-2026/27", "Year of assessment 2026/27 (issued 1 Apr 2027)", "2027-05-01"),
    ]:
        year = period_key.split("-")[1]
        for report_type, label in (("HK_BIR56A", "BIR56A"), ("HK_IR56B", "IR56B"),
                                   ("HK_IR56M", "IR56M")):             # NZ / IE / HK / AE forms P6 (2027-01-01)
            entry = service.upsert_filing_calendar_entry(
                db, FilingCalendarUpsert(
                    jurisdictionCountry="HK", reportType=report_type, reportingYear=year,
                    periodKey=period_key, periodLabel=f"{label} — {period_label}", dueDate=due_date,
                ), actor_id=None,
            )
            print(f"  seeded HK {report_type} {period_key} due {due_date} (id={entry.id}, status={entry.status})")


# ── Mexico (ZP-MX-ENG-001) — Phase 2 ─────────────────────────────────────────
# All 18 templates of plan v1.1 §5, DRAFT. Template activation stays refused
# (mexico_service.template_activation_refusal) until the output each one
# describes exists (Phases 6–10). Only the register, employer-cost and journal
# templates have data today, so only they get components; every other
# template is seeded with components=[] and a description naming the phase
# that fills it. One ISN return template per state in scope (CDMX only).
#
# Filing calendar: entries come ONLY from mexico_content.MX_FILING_CALENDAR,
# each rule transcribed from its saved primary-law source — and an entry is
# seeded only when that source is VERIFIED in SOURCES_MANIFEST.csv. Until
# then the Mexico calendar is empty rather than guessed.

MX_TEMPLATE_YEAR = "2026"

_MX_EMPLOYER = ("employer_info", "Employer", [
    ("employer_name", "Employer (razón social)", "text", "EMPLOYER_PROFILE", "name", None),
    ("employer_tax_no", "RFC", "text", "EMPLOYER_PROFILE", "tax_no", None),
])
_MX_PERIOD = [
    ("period_label", "Period", "text", "PAYROLL_RUN", "period_label", None),
    ("pay_date", "Pay Date (FechaPago)", "date", "PAYROLL_RUN", "pay_date", None),
]
_MX_EMPLOYEE = ("employee_info", "Employee", [
    ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
])


_MX_SNAP = "mx_calculation_snapshot.result."


def _mx(field_key, label, path, field_type="currency", aggregation=None):
    """A field bound to the frozen Mexico result (PAYSLIP_ITEM_JSON; W4-1)."""
    return (field_key, label, field_type, "PAYSLIP_ITEM_JSON", _MX_SNAP + path, aggregation)


def _mx_concept(prefix, label, kind):
    return [_mx(f"{prefix}_gross", f"{label} — Gross", f"concepts[kind={kind}].gross"),
            _mx(f"{prefix}_exempt", f"{label} — ISR Exempt", f"concepts[kind={kind}].isr_exempt"),
            _mx(f"{prefix}_taxable", f"{label} — ISR Taxable", f"concepts[kind={kind}].isr_taxable")]


_MX_IMSS_FIELDS = [
    _mx(f"{b.lower()}_{s}", label, f"imss[branch={b},side={s}].amount")
    for b, s, label in (
        ("EM_FIXED_QUOTA", "employer", "E&M Fixed Quota (Employer)"), ("EM_EXCESS", "employer", "E&M Excess (Employer)"),
        ("EM_EXCESS", "employee", "E&M Excess (Employee)"), ("EM_CASH", "employer", "E&M Cash Benefits (Employer)"),
        ("EM_CASH", "employee", "E&M Cash Benefits (Employee)"),
        ("EM_PENSIONER", "employer", "E&M Pensioner Medical (Employer)"),
        ("EM_PENSIONER", "employee", "E&M Pensioner Medical (Employee)"), ("IV", "employer", "Invalidez y Vida (Employer)"),
        ("IV", "employee", "Invalidez y Vida (Employee)"), ("GUARDERIAS", "employer", "Guarderías (Employer)"),
        ("RETIRO", "employer", "Retiro (Employer)"), ("CEAV", "employer", "Cesantía y Vejez (Employer)"),
        ("CEAV", "employee", "Cesantía y Vejez (Employee)"), ("RIESGOS_TRABAJO", "employer", "Riesgos de Trabajo (Employer)"))]
_NOT_OFFICIAL = " NOT AN OFFICIAL FILE: the official layout's source is not saved (gap register C8), so this is a register."


def _mx_templates():
    # W5-1: these have no template-engine components by design — each is built by
    # its dedicated generator (W4-2, mexico_report_service) or, for the receipt,
    # rendered on demand from the stored stamped XML (W4-3b). The description says
    # which, so an empty Components tab is not read as a broken template.
    generated = "No components: generated by the dedicated Mexico report generator (W4-2) from"
    not_official = " NOT AN OFFICIAL FILE: the official layout's source is not saved."
    later = {
        "MX-CFDI-NOMINA-RECEIPT": ("CFDI 4.0 + Nómina 1.2 payroll receipt", "CFDI_RECEIPT", "PER_EMPLOYEE",
                                   "No components: rendered on demand from the stored stamped CFDI XML "
                                   "(CFF Art. 29-A, RMF 2.7.1.7 / 2.7.5.2, Anexo 20 I.D QR) and never stored. NOT AN "
                                   "OFFICIAL FILE until the 2.7.1.7 V chain and the QR total (D-20) are settled."),
        "MX-CFDI-STATUS": ("CFDI stamping / cancellation status", "CFDI_STATUS", "AGGREGATE",
                           f"{generated} the organisation's CFDI lifecycle overview."),
        "MX-ISR-MONTHLY": ("ISR salary-withholding monthly remittance", "ISR_WITHHOLDING", "AGGREGATE",
                           f"{generated} the SAT ISR liability of one month and its source runs.{not_official}"),
        "MX-IDSE-MOVEMENTS": ("IDSE affiliation movements", "IDSE", "AGGREGATE",
                              f"{generated} the recorded IMSS affiliation movements.{not_official}"),
        "MX-SUA-RECON": ("SUA reconciliation", "SUA", "AGGREGATE",
                         f"{generated} the SUA periods recorded for one period, with their detail.{not_official}"),
        "MX-SIPARE": ("SIPARE payment line", "SIPARE", "AGGREGATE",
                      f"{generated} the IMSS and INFONAVIT liabilities of one period.{not_official}"),
        "MX-VACATION-ACCRUAL": ("Vacation and vacation-premium accrual", "VACATION", "AGGREGATE",
                                f"{generated} the vacation ledger (days and premium accrued, taken, paid out)."),
        "MX-PTU-DISTRIBUTION": ("PTU distribution", "PTU", "AGGREGATE",
                                f"{generated} one PTU cycle's per-worker allocation."),
        # Final mile X3 (spec §7, §10, §13, §14, §20)
        "MX-RUN-VARIANCE": ("Run variance vs the prior committed run", "RUN_VARIANCE", "AGGREGATE",
                            f"{generated} two committed runs' payslips; high-value deltas flagged only against the "
                            "approved D-24 threshold."),
        "MX-PREFLIGHT-EXCEPTIONS": ("Preflight exceptions", "PREFLIGHT", "AGGREGATE",
                                    f"{generated} the run's preflight exceptions (code, employee reference, "
                                    "clearing action)."),
        "MX-SBC-MOVEMENTS": ("SBC and IMSS movements", "SBC_MOVEMENTS", "AGGREGATE",
                             f"{generated} the SBC history, the bimester accumulators and the IMSS movements."),
        "MX-WORK-RISK-ANNUAL": ("Work-risk premium history", "WORK_RISK", "AGGREGATE",
                                f"{generated} the premium history per Registro Patronal.{not_official}"),
        "MX-INFONAVIT-NOTICES": ("INFONAVIT credit notices", "INFONAVIT_NOTICES", "AGGREGATE",
                                 f"{generated} the notice register (no notice, no withholding)."),
        "MX-LABOR-COMPLIANCE": ("Labour compliance exceptions", "LABOR_COMPLIANCE", "AGGREGATE",
                                f"{generated} the labour checks recorded on the run's committed payslips."),
        "MX-PAYMENT-WORKLIST": ("Net-pay settlement worklist", "PAYMENT_WORKLIST", "AGGREGATE",
                                f"{generated} the run's payment batches. NOT A BANK FILE (C7)."),
        "MX-IDENTIFIER-ACCESS-AUDIT": ("Identifier access audit", "ID_ACCESS_AUDIT", "AGGREGATE",
                                       f"{generated} the renders of the printed CFDI receipt (who, when)."),
        # Final mile X4 (spec §22 G8)
        "MX-PARALLEL-DIFF": ("Parallel payroll differences", "PARALLEL_DIFF", "AGGREGATE",
                             f"{generated} one imported legacy cycle against the run's committed results."),
    }
    out = {key: dict(name=name, report_type=f"MX_{rtype}", scope=scope, components=[], description=description)
           for key, (name, rtype, scope, description) in later.items()}
    employer = (_MX_EMPLOYER[0], _MX_EMPLOYER[1], _MX_EMPLOYER[2] + _MX_PERIOD)
    # W4-1 (Phase 12a): every figure is read from the frozen engine result — never recomputed.
    out["MX-PAYROLL-REGISTER"] = dict(
        name="Mexico payroll register", report_type="MX_REGISTER", scope="AGGREGATE",
        description="Per-employee payroll register for one run, from the frozen Mexico calculation.",
        components=[employer, _MX_EMPLOYEE,
                    ("earnings", "Perceptions", [_mx("gross", "Gross Pay", "gross"),
                                                 _mx("days_paid", "Days Paid", "days_paid", "text")]),
                    ("deductions", "Deductions and Net Pay", [
                        _mx("isr", "ISR Withheld", "isr_withheld"),
                        _mx("imss_employee", "IMSS (Employee)", "imss_employee"),
                        _mx("infonavit_credit", "INFONAVIT Credit Discount", "infonavit_credit"),
                        ("total_deductions", "Total Deductions", "currency", "PAYSLIP_ITEM", "total_deductions", None),
                        ("net_pay", "Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", None)]),
                    ("other_payments", "Other Payments", [
                        _mx("subsidy_applied", "Employment Subsidy Applied", "subsidy.applied")])])
    out["MX-EMPLOYER-COST"] = dict(
        name="Mexico employer cost", report_type="MX_EMPLOYER_COST", scope="AGGREGATE",
        description="Employer-side statutory cost of one run: IMSS (incl. RCV), INFONAVIT and state ISN, from the "
                    "frozen Mexico calculation.",
        components=[employer,
                    ("employer_contributions", "Employer Cost", [
                        _mx("gross_pay", "Total Gross Pay", "gross", aggregation="SUM_RUN"),
                        _mx("imss_employer", "IMSS (Employer)", "imss_employer", aggregation="SUM_RUN"),
                        _mx("infonavit_employer", "INFONAVIT (Employer)", "infonavit_employer", aggregation="SUM_RUN"),
                        _mx("isn", "State Payroll Tax (ISN)", "isn.amount", aggregation="SUM_RUN"),
                        _mx("employer_total", "Employer Statutory Cost", "employer_total", aggregation="SUM_RUN")])])
    out["MX-SUBSIDY"] = dict(
        name="Employment subsidy (subsidio para el empleo)", report_type="MX_SUBSIDY", scope="AGGREGATE",
        description="Per-employee employment subsidy for one run: due, applied against ISR, and not payable.",
        components=[employer, _MX_EMPLOYEE,
                    ("subsidy", "Employment Subsidy", [
                        _mx("isr_before", "ISR Before Subsidy", "isr"),
                        _mx("subsidy_amount", "Subsidy Due", "subsidy.amount"),
                        _mx("subsidy_applied", "Subsidy Applied", "subsidy.applied"),
                        _mx("subsidy_remainder", "Subsidy Not Payable", "subsidy.remainder"),
                        _mx("isr_withheld", "ISR Withheld", "isr_withheld")])])
    out["MX-IMSS-BRANCH"] = dict(
        name="IMSS contributions by branch", report_type="MX_IMSS", scope="AGGREGATE",
        description="Per-employee IMSS contributions by branch and side for one run." + _NOT_OFFICIAL,
        components=[employer, _MX_EMPLOYEE,
                    ("sbc", "Salario Base de Cotización", [
                        _mx("sbc_fixed", "SBC Fixed Part (daily)", "sbc.components.fixed"),
                        _mx("sbc_variable", "SBC Variable Part (daily)", "sbc.components.variable_daily")]),
                    ("branches", "IMSS Branches", _MX_IMSS_FIELDS),
                    ("totals", "IMSS Totals", [_mx("imss_employee", "IMSS (Employee)", "imss_employee"),
                                               _mx("imss_employer", "IMSS (Employer)", "imss_employer")])])
    out["MX-INFONAVIT"] = dict(
        name="INFONAVIT contributions and credit discounts", report_type="MX_INFONAVIT", scope="AGGREGATE",
        description="Per-employee INFONAVIT employer contribution and credit discount for one run." + _NOT_OFFICIAL,
        components=[employer, _MX_EMPLOYEE,
                    ("infonavit", "INFONAVIT", [
                        _mx("infonavit_employer", "Contribution (Employer, 5%)", "infonavit_employer"),
                        _mx("infonavit_credit", "Credit Discount (Employee)", "infonavit_credit")])])
    out["MX-AGUINALDO"] = dict(
        name="Aguinaldo statement", report_type="MX_AGUINALDO", scope="PER_EMPLOYEE",
        description="Per-employee aguinaldo of an aguinaldo run: days, proportion, exempt and taxable parts, ISR.",
        components=[employer, _MX_EMPLOYEE,
                    ("aguinaldo", "Aguinaldo", [
                        _mx("days", "Aguinaldo Days", "special.detail.days", "text"),
                        _mx("fraction", "Fraction of the Year", "special.detail.fraction", "text"),
                        *_mx_concept("aguinaldo", "Aguinaldo", "AGUINALDO"),
                        _mx("isr_withheld", "ISR Withheld", "isr_withheld"),
                        _mx("rule_source", "Rule Source", "special.rule_source", "text")])])
    out["MX-FINIQUITO"] = dict(
        name="Finiquito / severance statement", report_type="MX_FINIQUITO", scope="PER_EMPLOYEE",
        description="Per-employee finiquito: proportional aguinaldo, vacation owed and its premium, separation "
                    "components with their exempt and taxable parts, ISR and net pay.",
        components=[employer, _MX_EMPLOYEE,
                    ("aguinaldo", "Aguinaldo", _mx_concept("aguinaldo", "Aguinaldo", "AGUINALDO")),
                    ("vacation", "Vacation", [
                        _mx("vacation_days", "Vacation Days Owed", "special.detail.vacation.days", "text"),
                        *_mx_concept("vacation_payout", "Vacation Paid Out", "VACATION_PAYOUT"),
                        *_mx_concept("vacation_premium", "Vacation Premium", "VACATION_PREMIUM")]),
                    ("separation", "Separation", [
                        *_mx_concept("seniority_premium", "Seniority Premium", "SEPARATION_SENIORITY_PREMIUM"),
                        *_mx_concept("separation_payment", "Separation Payment", "SEPARATION_PAYMENT"),
                        *_mx_concept("indemnity", "Indemnity", "SEPARATION_INDEMNITY")]),
                    ("totals", "Withholding and Net Pay", [
                        _mx("isr_withheld", "ISR Withheld", "isr_withheld"),
                        ("net_pay", "Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", None)])])
    out["MX-ANNUAL-ISR-ADJ"] = dict(
        name="Annual ISR adjustment (applied in this run)", report_type="MX_ANNUAL_ISR", scope="AGGREGATE",
        description="Per-employee annual ISR adjustment of an ended fiscal year as applied in this run. The "
                    "employer-year view comes from the annual-adjustment service (W4-2).",
        components=[employer, _MX_EMPLOYEE,
                    ("annual_adjustment", "Annual ISR Adjustment", [
                        _mx("fiscal_year", "Fiscal Year", "annual_adjustment.fiscal_year", "text"),
                        _mx("difference", "Difference (Owed + / Refund −)", "annual_adjustment.difference"),
                        _mx("period_withheld", "Period ISR Before", "annual_adjustment.period_withheld"),
                        _mx("withheld", "ISR Withheld", "annual_adjustment.withheld"),
                        _mx("change", "Applied This Run", "annual_adjustment.change"),
                        _mx("carry_forward", "Carried Forward", "annual_adjustment.carry_forward")])])
    out["MX-JOURNAL"] = dict(
        name="Mexico payroll journal", report_type="MX_JOURNAL", scope="AGGREGATE",
        description="Run totals for the accounting journal (separate statutory liabilities from Phase 10).",
        components=[(_MX_EMPLOYER[0], _MX_EMPLOYER[1], _MX_EMPLOYER[2] + _MX_PERIOD),
                    ("totals", "Run Totals", [
                        ("gross_pay", "Total Gross Pay", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                        ("isr", "Total ISR Withheld", "currency", "PAYSLIP_ITEM", "tds", "SUM_RUN"),
                        ("net_pay", "Total Net Pay", "currency", "PAYSLIP_ITEM", "net_pay", "SUM_RUN")])])
    return out


def seed_mexico(db, manifest=None):
    from app.modules.payroll.engine.countries import mexico_content
    from scripts.seed_mexico_canonical_packs import load_manifest

    print("Seeding Mexico report templates (ZP-MX-ENG-001, Draft)...")
    seeded = []
    for key, t in _mx_templates().items():
        seeded.append(_seed_template(
            db, template_key=key, name=t["name"], report_type=t["report_type"], country="MX",
            reporting_year=MX_TEMPLATE_YEAR, document_scope=t["scope"], components=t["components"],
            description=t["description"], regulatory_authority="SAT / IMSS / INFONAVIT",
            source_references=mexico_content.SPEC))
    for state in mexico_content.MX_ISN_STATES_IN_SCOPE:
        seeded.append(_seed_template(
            db, template_key=f"MX-ISN-RETURN-{state}", name=f"Impuesto Sobre Nóminas return — {state}",
            report_type="MX_ISN_RETURN", country="MX", state=state, reporting_year=MX_TEMPLATE_YEAR,
            document_scope="AGGREGATE", components=[],
            description="No components: generated by the dedicated Mexico report generator (W4-2) from the "
                        "state's ISN liability of one period. NOT AN OFFICIAL FILE: the state return form's "
                        "source is not saved.",
            regulatory_authority=f"{state} state treasury", source_references=mexico_content.SPEC))

    # Due dates are not Draft pack content: only a VERIFIED (directly
    # downloaded) source may seed one — never an archive copy (Phase 11d).
    from app.modules.payroll import mexico_sources

    manifest = load_manifest(statuses=mexico_sources.ACTIVATION_STATUSES) if manifest is None else manifest
    entries = []
    for rule in mexico_content.MX_FILING_CALENDAR:
        if rule.source not in manifest:
            print(f"  SKIP Mexico {rule.report_type}: source {rule.source} is not VERIFIED — no due date seeded")
            continue
        for period_key, period_label, due in _mx_due_dates(rule, int(MX_TEMPLATE_YEAR)):
            entries.append(service.upsert_filing_calendar_entry(
                db, FilingCalendarUpsert(jurisdictionCountry="MX", jurisdictionState=rule.state,
                                         reportType=rule.report_type, reportingYear=MX_TEMPLATE_YEAR,
                                         periodKey=period_key, periodLabel=period_label, dueDate=due),
                actor_id=None))
    print(f"  Mexico filing calendar: {len(entries)} entr{'y' if len(entries) == 1 else 'ies'} "
          f"(from {len(mexico_content.MX_FILING_CALENDAR)} transcribed rule(s))")
    return {"templates": seeded, "calendar": entries}


def _mx_due_dates(rule, year):
    """(period_key, label, due date) for every period of `year` under one
    transcribed rule. MONTHLY / BIMONTHLY rules are due on `due_day` of the
    month after the period; ANNUAL rules on `due_day` of `due_month`."""
    if rule.frequency == "ANNUAL":
        return [(f"ANNUAL-{year}", f"{rule.report_type} {year}", date(year, rule.due_month, rule.due_day))]
    step = 1 if rule.frequency == "MONTHLY" else 2
    out = []
    for month in range(1, 13, step):
        end_month = month + step - 1
        due_year, due_month = (year + 1, 1) if end_month == 12 else (year, end_month + 1)
        out.append((f"{year}-{month:02d}", rule.period_label_format.format(year=year, month=month),
                    date(due_year, due_month, rule.due_day)))
    return out



# ── Netherlands (ZP-NL-ENG-001 §16) ─────────────────────────────────────────
# Five Draft templates over the frozen nl_calculation_snapshot (read through
# PAYSLIP_ITEM_JSON). Employer premiums are their own component — never
# deductions (NL-048 / NL-035). The BSN is not mapped (NL-051). Deliberately
# NOT seeded: the loonaangifte (built by netherlands_filing_service from the
# official Gegevensspecificaties, gate G3) and the jaaropgaaf (generated by
# netherlands_annual_service from committed ledgers, NL-050) — a template
# would be a second, unreconciled copy of a statutory document.
NL_TEMPLATE_YEAR = "2026"
_NL_SNAP = "nl_calculation_snapshot."


def _nl(field_key, label, path, field_type="currency", aggregation=None):
    return (field_key, label, field_type, "PAYSLIP_ITEM_JSON", _NL_SNAP + path, aggregation)


_NL_EMPLOYER = ("employer_info", "Employer", [
    ("employer_name", "Employer", "text", "EMPLOYER_PROFILE", "name", None),
    ("employer_tax_no", "Loonheffingennummer / KVK", "text", "EMPLOYER_PROFILE", "tax_no", None),
    ("period_label", "Period", "text", "PAYROLL_RUN", "period_label", None),
    ("pay_date", "Pay Date", "date", "PAYROLL_RUN", "pay_date", None),
])
_NL_EMPLOYEE = ("employee_info", "Employee", [
    ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
])
_NL_DEDUCTIONS = [
    _nl("wage_tax", "Loonheffing (wage tax + national insurance)", "totals.wageTax"),
    _nl("pension_employee", "Pension (Employee)", "totals.pensionEmployee"),
    _nl("zvw_employee", "Zvw Contribution (Employee)", "totals.zvwEmployee"),
    _nl("whk_employee", "WGA Premium Recovered (Employee)", "totals.whkEmployee"),
    _nl("employee_deductions", "Total Employee Deductions", "totals.employeeDeductions"),
    _nl("net_pay", "Net Pay", "totals.netPay"),
]
_NL_EMPLOYER_COST = [
    _nl("awf", "AWf Premium", "employeeInsurance.awf"),
    _nl("aof", "Aof Premium", "employeeInsurance.aof"),
    _nl("wko", "Wko Surcharge", "employeeInsurance.wko"),
    _nl("whk", "Whk Premium", "employeeInsurance.whk"),
    _nl("zvw_employer", "Zvw Employer Levy", "zvw.employerLevy"),
    _nl("pension_employer", "Pension (Employer)", "totals.pensionEmployer"),
    _nl("employer_cost", "Total Employer Statutory Cost", "totals.employerCost"),
]


def _sum_run(fields):
    return [(key, f"Total {label}", ftype, kind, col, "SUM_RUN") for (key, label, ftype, kind, col, _agg) in fields]


def _nl_templates():
    return {
        "NL-PAYROLL-REGISTER": dict(
            name="Netherlands payroll register", report_type="NL_PAYROLL_REGISTER", scope="AGGREGATE",
            description="Per-employee register for one run: gross, loonheffing, employee deductions and net pay.",
            components=[_NL_EMPLOYER, _NL_EMPLOYEE,
                        ("earnings", "Gross Wage", [_nl("gross", "Gross Wage", "totals.gross")]),
                        ("deductions", "Deductions and Net Pay", _NL_DEDUCTIONS)]),
        "NL-LOONSTROOK": dict(
            name="Netherlands payslip data (loonstrook)", report_type="NL_LOONSTROOK", scope="PER_EMPLOYEE",
            description="Per-employee payslip data incl. the mandatory Dutch items (hours, applicable minimum "
                        "wage, contract / on-call) and a separate employer-cost section (NL-048).",
            components=[_NL_EMPLOYER, _NL_EMPLOYEE,
                        ("earnings", "Gross Wage", [
                            _nl("gross", "Gross Wage", "totals.gross"),
                            _nl("holiday_allowance_accrued", "Holiday Allowance Accrued", "vacationAllowance.accrual"),
                            _nl("expat_allowance", "30% Facility — Tax-Free Allowance", "expat.allowance")]),
                        ("deductions", "Deductions and Net Pay", _NL_DEDUCTIONS),
                        ("labour", "Hours, Minimum Wage and Contract", [
                            _nl("period", "Payroll Period", "periodCode", "text"),
                            _nl("hours", "Working Hours (period)", "minimumWage.hours", "text"),
                            _nl("minimum_wage_hourly", "Applicable Minimum Wage (hourly)", "minimumWage.requiredHourly"),
                            _nl("actual_hourly", "Actual Hourly Wage", "minimumWage.actualHourly"),
                            _nl("contract_term", "Contract Term", "inputs.contract.contract_term", "text"),
                            _nl("on_call", "On-Call Contract", "inputs.contract.on_call", "text"),
                            _nl("tax_credit", "Payroll-Tax Credit Applied", "wageTax.withTaxCredit", "text")]),
                        ("employer_cost", "Employer Cost (not deducted from pay)", _NL_EMPLOYER_COST)]),
        "NL-EMPLOYER-COST": dict(
            name="Netherlands employer statutory cost", report_type="NL_EMPLOYER_COST", scope="AGGREGATE",
            description="Run totals of AWf, Aof, Wko, Whk, employer Zvw and employer pension — employer cost, "
                        "never deducted from employee pay.",
            components=[_NL_EMPLOYER, ("employer_contributions", "Employer Cost", _sum_run(_NL_EMPLOYER_COST))]),
        "NL-LOONAANGIFTE-SUMMARY": dict(
            name="Netherlands payroll-tax return summary (reconciliation)", report_type="NL_LOONAANGIFTE_SUMMARY",
            scope="AGGREGATE",
            description="Run totals to reconcile against the loonaangifte built by the NL filing service. NOT "
                        "the return itself — the return comes from the official Gegevensspecificaties (gate G3).",
            components=[_NL_EMPLOYER, ("totals", "Run Totals for the Return", _sum_run([
                _nl("wage_tax", "Loonheffing", "totals.wageTax"),
                _nl("awf", "AWf", "employeeInsurance.awf"),
                _nl("aof", "Aof", "employeeInsurance.aof"),
                _nl("whk", "Whk", "employeeInsurance.whk"),
                _nl("wko", "Wko", "employeeInsurance.wko"),
                _nl("zvw_employer", "Zvw (Employer Levy)", "zvw.employerLevy"),
                _nl("zvw_employee", "Zvw (Employee Contribution)", "totals.zvwEmployee")]))]),
        "NL-JOURNAL": dict(
            name="Netherlands payroll journal", report_type="NL_JOURNAL", scope="AGGREGATE",
            description="Run totals for the accounting journal: gross, employee deductions, net pay and employer cost.",
            components=[_NL_EMPLOYER, ("totals", "Run Totals", _sum_run([
                _nl("gross", "Gross Wage", "totals.gross"),
                _nl("wage_tax", "Loonheffing", "totals.wageTax"),
                _nl("employee_deductions", "Employee Deductions", "totals.employeeDeductions"),
                _nl("net_pay", "Net Pay", "totals.netPay"),
                _nl("employer_cost", "Employer Statutory Cost", "totals.employerCost")]))]),
    }


def _nl_catalogue_templates():
    """Bug 26 (2026-12-16): the Netherlands catalogue forms under their own names. The Loonaangifte, its correction, the
    Nihilaangifte / Nulaangifte and the Jaaropgaaf are produced by the NL filing module (NL Compliance Centre), so their
    templates carry the employer block only; the Model opgaaf statement is built by generate_nl_model_opgaaf."""
    employer = ("employer_info", "Employer", [
        ("employer_name", "Employer", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_tax_no", "Loonheffingennummer / KVK", "text", "EMPLOYER_PROFILE", "tax_no", None),
    ])
    filing = "Built from committed payroll in the NL Compliance Centre (Loonaangifte)."
    return {
        "NL-LOONAANGIFTE": dict(
            name="Loonaangifte (payroll tax return)", report_type="NL_LOONAANGIFTE", scope="AGGREGATE",
            description="Monthly or 4-weekly: employee wages, payroll tax, insurance premiums and Zvw reported to the "
                        "Belastingdienst, due with the payment by the last day of the following month. " + filing,
            components=[employer]),
        "NL-MODEL-OPGAAF": dict(
            name="Model opgaaf gegevens voor de loonheffingen", report_type="NL_MODEL_OPGAAF", scope="PER_EMPLOYEE",
            description="On joining and when details change: the employee's payroll-tax details and instruction to apply "
                        "the payroll-tax credit (every instruction on file, the current one marked).",
            components=[employer, ("employee_info", "Employee", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                ("date_of_joining", "Start Date", "date", "PAYROLL_EMPLOYEE", "date_of_joining", None)])]),
        "NL-JAAROPGAAF": dict(
            name="Jaaropgaaf (annual income statement)", report_type="NL_JAAROPGAAF", scope="PER_EMPLOYEE",
            description="Annually: fiscal wage, wage tax withheld, credits applied and Zvw wage / contribution from "
                        "committed year-to-date totals. Generated in the NL Compliance Centre.",
            components=[employer]),
        "NL-LOONAANGIFTE-CORRECTION": dict(
            name="Correctie loonaangifte (correction return)", report_type="NL_LOONAANGIFTE_CORRECTION", scope="AGGREGATE",
            description="When required: replaces the period data of a filed return with the latest committed corrected "
                        "position. " + filing,
            components=[employer]),
        "NL-NIHILAANGIFTE": dict(
            name="Nihilaangifte / Nulaangifte (nil / zero return)", report_type="NL_NIHILAANGIFTE", scope="AGGREGATE",
            description="When required: a return with no wages for a filing period (same deadline as the loonaangifte). "
                        + filing,
            components=[employer]),
    }


def nl_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for the Netherlands' 2026 monthly loonaangifte (Bug 27,
    2026-12-16): the last day of the following month, return and payment — the same date the NL filing module gives
    each return (netherlands_filing_service.due_dates_for, which does not move a weekend date). Model opgaaf,
    corrections and nil returns are event-driven; the Jaaropgaaf has no date in the catalogue."""
    import calendar as _calendar

    from app.modules.payroll.netherlands_filing_service import due_dates_for

    rows = []
    for month in range(1, 13):
        label = date(2026, month, _calendar.monthrange(2026, month)[1]).strftime("%B 2026")
        rows.append(("NL_LOONAANGIFTE", f"2026{month:02d}", label, due_dates_for(2026, date(2026, month, 1), "MONTH")[0]))
    return rows


def seed_netherlands(db):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FilingCalendarUpsert

    print("Seeding Netherlands report templates (ZP-NL-ENG-001, Draft)...")
    seeded = []
    for key, t in _nl_templates().items():
        seeded.append(_seed_template(
            db, template_key=key, name=t["name"], report_type=t["report_type"], country="NL",
            reporting_year=NL_TEMPLATE_YEAR, document_scope=t["scope"], components=t["components"],
            description=t["description"], regulatory_authority="Belastingdienst",
            source_references="ZP-NL-ENG-001 v1.0 §16 (S19 payslip content)"))
    for key, t in _nl_catalogue_templates().items():
        seeded.append(_seed_template(
            db, template_key=key, name=t["name"], report_type=t["report_type"], country="NL",
            reporting_year=NL_TEMPLATE_YEAR, document_scope=t["scope"], components=t["components"],
            description=t["description"], regulatory_authority="Belastingdienst",
            source_references="ZP-NL-ENG-001 v1.0"))
    rows = nl_filing_calendar_2026()
    for report_type, period_key, period_label, due in rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(jurisdictionCountry="NL", reportType=report_type, reportingYear=NL_TEMPLATE_YEAR,
                                     periodKey=period_key, periodLabel=period_label, dueDate=due), actor_id=None)
    print(f"  Netherlands filing calendar: {len(rows)} due dates (Draft, upserted).")
    return seeded


# ── South Africa (ZP-ZA-ENG-001 Phase 8) ────────────────────────────────────
# Register / evidence templates over the frozen za_calculation_snapshot
# (service._PAYSLIP_ITEM_JSON_FIELD_CATALOG["ZA"]). SDL and ETI sit in employer
# components only (ZA-010). The statutory EMP201 / EMP501 / IRP5 artefacts are
# produced by south_africa_filing, not by these templates; ZA_EMP501* / ZA_IRP5*
# templates are refused activation while the BRS catalogue is empty.
ZA_TEMPLATE_YEAR = "2027"
_ZA_SNAP = "za_calculation_snapshot."


def _za(field_key, label, path, field_type="currency", aggregation=None):
    return (field_key, label, field_type, "PAYSLIP_ITEM_JSON", _ZA_SNAP + path, aggregation)


_ZA_EMPLOYER = ("employer_info", "Employer", [
    ("employer_name", "Employer", "text", "EMPLOYER_PROFILE", "name", None),
    ("employer_tax_no", "PAYE Reference", "text", "EMPLOYER_PROFILE", "tax_no", None),
    ("period_label", "Period", "text", "PAYROLL_RUN", "period_label", None),
    ("pay_date", "Pay Date", "date", "PAYROLL_RUN", "pay_date", None),
])
_ZA_EMPLOYEE = ("employee_info", "Employee", [
    ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
])
_ZA_EMPLOYEE_DEDUCTIONS = [
    _za("paye", "PAYE", "za_paye"),
    _za("uif_employee", "UIF (Employee)", "za_uif_employee"),
    _za("retirement", "Retirement Fund Contribution", "za_retirement_contribution"),
]
_ZA_EMPLOYER_COST = [
    _za("uif_employer", "UIF (Employer)", "za_uif_employer"),
    _za("sdl", "SDL (Employer)", "za_sdl"),
]


def _za_templates():
    return {
        "ZA-PAYROLL-REGISTER": dict(
            name="South Africa payroll register", report_type="ZA_PAYROLL_REGISTER", scope="AGGREGATE",
            description="Per-employee register: the separate PAYE / UIF / SDL bases, employee deductions and "
                        "the employer's UIF and SDL (never employee deductions).",
            components=[_ZA_EMPLOYER, _ZA_EMPLOYEE,
                        ("earnings", "Remuneration Bases", [
                            _za("paye_remuneration", "PAYE Remuneration", "za_paye_remuneration"),
                            _za("uif_base", "UIF Remuneration", "za_uif_base"),
                            _za("sdl_base", "SDL Remuneration", "za_sdl_base")]),
                        ("deductions", "Employee Deductions", _ZA_EMPLOYEE_DEDUCTIONS),
                        ("employer_contributions", "Employer UIF and SDL", _ZA_EMPLOYER_COST)]),
        "ZA-EMP201-SUMMARY": dict(
            name="South Africa EMP201 run summary", report_type="ZA_EMP201_SUMMARY", scope="AGGREGATE",
            description="Run totals of PAYE, SDL, UIF and the employer's ETI — a reconciliation aid for the "
                        "monthly EMP201 the filing service builds.",
            components=[_ZA_EMPLOYER,
                        ("totals", "PAYE / SDL / UIF / ETI for the Month", [
                            _za("paye", "PAYE", "za_paye", aggregation="SUM_RUN"),
                            _za("sdl", "SDL (Employer)", "za_sdl", aggregation="SUM_RUN"),
                            _za("uif_employee", "UIF (Employee)", "za_uif_employee", aggregation="SUM_RUN"),
                            _za("uif_employer", "UIF (Employer)", "za_uif_employer", aggregation="SUM_RUN"),
                            _za("eti", "ETI (Employer Incentive)", "za_eti_amount", aggregation="SUM_RUN")])]),
        "ZA-IRP5-PREVIEW": dict(
            name="South Africa IRP5 / IT3(a) preview", report_type="ZA_IRP5_PREVIEW", scope="PER_EMPLOYEE",
            description="Per-employee certificate preview with internal line names only — no SARS source codes "
                        "until the BRS v25.3.0 catalogue is archived.",
            components=[_ZA_EMPLOYER, _ZA_EMPLOYEE,
                        ("earnings", "Remuneration", [
                            _za("paye_remuneration", "PAYE Remuneration (YTD)", "za_paye_remuneration",
                                aggregation="SUM_YTD")]),
                        ("deductions", "PAYE, UIF and Retirement", [
                            _za("paye", "PAYE (YTD)", "za_paye", aggregation="SUM_YTD"),
                            _za("uif_employee", "UIF (Employee, YTD)", "za_uif_employee", aggregation="SUM_YTD"),
                            _za("retirement", "Retirement Fund (YTD)", "za_retirement_contribution",
                                aggregation="SUM_YTD")])]),
        "ZA-COIDA-EARNINGS": dict(
            name="South Africa COIDA earnings evidence", report_type="ZA_COIDA_EARNINGS", scope="AGGREGATE",
            description="Earnings evidence for the Compensation Fund return of earnings — no assessment rate.",
            components=[_ZA_EMPLOYER,
                        ("earnings", "COIDA Earnings", [
                            _za("paye_remuneration", "Remuneration (see COIDA classification)",
                                "za_paye_remuneration", aggregation="SUM_RUN")])]),
    }


# South Africa statutory forms, Categories A and B of the 2026/27 specimen pack (South Africa reports P2-P6,
# 2026-12-30). The real per-employee rows, declarations and checks are built by service.generate_za_*; the totals
# fields' source_column is a placeholder (the schema needs one), the same convention as the Caribbean forms.
_ZA_FORM_EMPLOYER = ("employer_info", "Employer Information", [
    ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
])


def _za_total(field_key, label, column="gross_pay", field_type="currency"):
    return (field_key, label, field_type, "PAYSLIP_ITEM", column, None)


def _za_form_templates():
    return {
        "ZA-EMP201": dict(
            name="EMP201 - Monthly Employer Declaration", report_type="ZA_EMP201", scope="AGGREGATE",
            description="PAYE, UIF and SDL for the month per employee, less the Employment Tax Incentive, the total "
                        "payable to SARS by the 7th of the next month, and the payment recorded against it.",
            components=[_ZA_FORM_EMPLOYER,
                        ("totals", "EMP201 Totals for the Month", [
                            _za_total("total_employee_count", "Employee Count", field_type="number"),
                            _za_total("total_paye", "PAYE (before ETI)", "tds"),
                            _za_total("total_eti_utilised", "ETI Utilised"),
                            _za_total("total_uif", "UIF (Employee + Employer)", "esi"),
                            _za_total("total_sdl", "SDL", "employer_payroll_tax"),
                            _za_total("total_amount_due", "Total Payable to SARS")])]),
        **{key: dict(
            name=name, report_type=report_type, scope="AGGREGATE", description=description,
            components=[_ZA_FORM_EMPLOYER,
                        ("totals", label, [
                            _za_total("total_employee_count", "Certificates", field_type="number"),
                            _za_total("total_paye", "PAYE Declared (before ETI)", "tds"),
                            _za_total("total_eti_utilised", "ETI Utilised"),
                            _za_total("total_uif", "UIF (Employee + Employer)", "esi"),
                            _za_total("total_sdl", "SDL", "employer_payroll_tax"),
                            _za_total("total_liability", "EMP201 Liability"),
                            _za_total("total_paid", "Paid to SARS"),
                            _za_total("total_certificate_paye", "PAYE on Certificates", "tds")])])
           for key, name, report_type, label, description in (
               ("ZA-EMP501-INTERIM", "EMP501 - Interim Reconciliation (March - August)", "ZA_EMP501_INTERIM",
                "EMP501 Totals (March - August)",
                "The six EMP201s from March to August against the payments to SARS and the interim IRP5 / IT3(a) "
                "certificates; due by 31 October."),
               ("ZA-EMP501-ANNUAL", "EMP501 - Annual Reconciliation", "ZA_EMP501_ANNUAL",
                "EMP501 Totals for the Tax Year",
                "The twelve EMP201s of the tax year against the payments to SARS and the IRP5 / IT3(a) certificates; "
                "filing season 1 April - 31 May."))},
        "ZA-IRP5": dict(
            name="IRP5 / IT3(a) - Employee Tax Certificate", report_type="ZA_IRP5", scope="PER_EMPLOYEE",
            description="One employee's income by SARS source code, retirement contributions, medical credit, PAYE, "
                        "UIF and SDL for the tax year (IT3(a) when no PAYE was deducted); source codes shown to "
                        "confirm against the SARS list.",
            components=[_ZA_FORM_EMPLOYER,
                        ("employee_info", "Employee Information", [
                            ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None)]),
                        ("earnings", "Remuneration (Tax Year)", [
                            ("gross_pay_ytd", "Total Remuneration", "currency", "PAYSLIP_ITEM", "gross_pay", None)]),
                        ("tax", "PAYE (Tax Year)", [
                            ("tds_ytd", "PAYE Deducted", "currency", "PAYSLIP_ITEM", "tds", None)])]),
        "ZA-EMP601-701": dict(
            name="EMP601 / EMP701 - Cancellations and Declaration Changes", report_type="ZA_EMP601_701",
            scope="AGGREGATE",
            description="Register of the tax year's IRP5 / IT3(a) certificates cancelled or replaced (EMP601) and "
                        "EMP201 / EMP501 declarations replaced by a newer version (EMP701).",
            components=[_ZA_FORM_EMPLOYER,
                        ("totals", "Cancellations and Changes", [
                            _za_total("total_emp601", "Certificate Cancellations (EMP601)", field_type="number"),
                            _za_total("total_emp701", "Declaration Changes (EMP701)", field_type="number")])]),
        "ZA-UIF-DECLARATION": dict(
            name="UIF - Monthly Declaration", report_type="ZA_UIF_DECLARATION", scope="AGGREGATE",
            authority="Department of Employment and Labour (UIF)",
            description="Each employee's UIF remuneration (capped at the monthly ceiling) and the 1% employee and 1% "
                        "employer contributions, with the employees excluded from UIF and why; declared on uFiling "
                        "by the 7th of the next month.",
            components=[_ZA_FORM_EMPLOYER,
                        ("totals", "UIF Totals for the Month", [
                            _za_total("total_employee_count", "Employee Count", field_type="number"),
                            _za_total("total_uif_remuneration", "UIF Remuneration"),
                            _za_total("total_uif_employee", "UIF Employee (1%)", "esi"),
                            _za_total("total_uif_employer", "UIF Employer (1%)", "employer_esi"),
                            _za_total("total_uif", "Total UIF")])]),
        "ZA-UI19": dict(
            name="UI-19 - Employees Who Started or Left", report_type="ZA_UI19", scope="AGGREGATE",
            authority="Department of Employment and Labour (UIF)",
            description="South African employees who started or left in the month, with the date, the month's pay "
                        "and the reason for leaving.",
            components=[_ZA_FORM_EMPLOYER,
                        ("totals", "Starters and Leavers", [
                            _za_total("total_starters", "Employees Who Started", field_type="number"),
                            _za_total("total_leavers", "Employees Who Left", field_type="number")])]),
    }


def seed_south_africa(db):
    print("Seeding South Africa report templates (ZP-ZA-ENG-001, Draft)...")
    seeded = []
    for key, t in _za_templates().items():
        seeded.append(_seed_template(
            db, template_key=key, name=t["name"], report_type=t["report_type"], country="ZA",
            reporting_year=ZA_TEMPLATE_YEAR, document_scope=t["scope"], components=t["components"],
            description=t["description"], regulatory_authority="SARS",
            source_references="ZP-ZA-ENG-001 v1.0 §9 / §12"))
    print("Seeding South Africa statutory forms (2026/27 specimen pack, Categories A and B; Draft)...")
    for key, t in _za_form_templates().items():
        seeded.append(_seed_template(
            db, template_key=key, name=t["name"], report_type=t["report_type"], country="ZA",
            reporting_year=ZA_TEMPLATE_YEAR, document_scope=t["scope"], components=t["components"],
            description=t["description"], regulatory_authority=t.get("authority", "SARS"),
            source_references="South Africa specimen pack 2026/27, Categories A and B"))
    print("Seeding South Africa 2026/27 filing calendar (EMP201, UIF, UI-19, EMP501, IRP5)...")
    za_rows = za_filing_calendar_2026_27()
    for report_type, period_key, period_label, due in za_rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="ZA", reportType=report_type, reportingYear=ZA_TEMPLATE_YEAR,
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  seeded {len(za_rows)} South Africa due dates (Draft).")
    return seeded


# ── BE / FR / IT / JP / MY / NZ / PL / SA (previously "Coming soon") ────────
# Register, run-summary and year-to-date preview templates over each country's
# frozen <cc>_calculation_snapshot (service._PAYSLIP_ITEM_JSON_FIELD_CATALOG).
# None of them is the authority return or certificate itself — each is a
# reconciliation aid for it. The report types are not in
# service._REPORT_COMPONENTS_BY_TYPE, so only the _DEFAULT_REPORT_COMPONENTS
# keys are used. Employer-side amounts sit only in "employer_contributions";
# "deductions" / "tax" / "contributions" carry employee amounts only.
# Activation stays with each country's template_activation_refusal hook.
#
# Japan and Saudi Arabia correction payslips store the FULL corrected result in
# their snapshot (only the scalar columns are deltas), so their year-to-date
# templates read the scalar PayslipItem columns, never the snapshot.
#
# Field tuples: (field_key, label, field_type, data_source_kind, source_column, aggregation).

def _json(snap):
    def make(field_key, label, path, field_type="currency", aggregation=None):
        return (field_key, label, field_type, "PAYSLIP_ITEM_JSON", snap + path, aggregation)
    return make


def _col(field_key, label, column, aggregation=None):
    return (field_key, label, "currency", "PAYSLIP_ITEM", column, aggregation)


def _sum_ytd(fields):
    return [(key, f"{label} (YTD)", ftype, kind, col, "SUM_YTD") for (key, label, ftype, kind, col, _agg) in fields]


def _employer(tax_label):
    return ("employer_info", "Employer", [
        ("employer_name", "Employer", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_tax_no", tax_label, "text", "EMPLOYER_PROFILE", "tax_no", None),
        ("period_label", "Period", "text", "PAYROLL_RUN", "period_label", None),
        ("pay_date", "Pay Date", "date", "PAYROLL_RUN", "pay_date", None),
    ])


_EMPLOYEE = ("employee_info", "Employee", [
    ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
])
_GROSS = _col("gross_pay", "Gross Pay", "gross_pay")


def _register(cc, country_name, employer_tax_label, earnings, deductions, employer_cost, employee_extra=()):
    employee = (_EMPLOYEE[0], _EMPLOYEE[1], _EMPLOYEE[2] + list(employee_extra))
    return {f"{cc}-PAYROLL-REGISTER": dict(
        name=f"{country_name} payroll register", report_type=f"{cc}_PAYROLL_REGISTER", scope="AGGREGATE",
        description="Per-employee register for one run: gross pay, the employee's statutory deductions and the "
                    "employer's statutory cost (never an employee deduction).",
        components=[_employer(employer_tax_label), employee,
                    ("earnings", "Earnings", [_GROSS] + earnings),
                    ("deductions", "Employee Statutory Deductions", deductions),
                    ("employer_contributions", "Employer Statutory Cost", employer_cost)])}


def _run_summary(cc, key, name, report_type, description, employer_tax_label, earnings=(), tax=(),
                 contributions=(), employer_cost=()):
    components = [_employer(employer_tax_label)]
    for component_key, label, fields in (("earnings", "Earnings and Bases", [_GROSS] + list(earnings)),
                                         ("tax", "Income Tax Withheld", list(tax)),
                                         ("contributions", "Employee Contributions", list(contributions)),
                                         ("employer_contributions", "Employer Contributions", list(employer_cost))):
        if fields:
            components.append((component_key, label, _sum_run(fields)))
    return {f"{cc}-{key}": dict(name=name, report_type=report_type, scope="AGGREGATE",
                                description=description, components=components)}


def _ytd_preview(cc, key, name, report_type, description, employer_tax_label, earnings=(), tax=(),
                 contributions=(), employer_cost=()):
    components = [_employer(employer_tax_label), _EMPLOYEE]
    for component_key, label, fields in (("earnings", "Earnings (YTD)", [_GROSS] + list(earnings)),
                                         ("tax", "Income Tax Withheld (YTD)", list(tax)),
                                         ("contributions", "Employee Contributions (YTD)", list(contributions)),
                                         ("employer_contributions", "Employer Contributions (YTD)",
                                          list(employer_cost))):
        if fields:
            components.append((component_key, label, _sum_ytd(fields)))
    return {f"{cc}-{key}": dict(name=name, report_type=report_type, scope="PER_EMPLOYEE",
                                description=description, components=components)}


def _seed_calendar(db, country, rows, reporting_year):
    """Adds the (report_type, period_key, period_label, due) rows a country does not have yet, Draft; they go live with
    the template (a period that already has a date is left alone, so re-seeding never duplicates an Active row)."""
    from app.modules.payroll.models import StatutoryFilingCalendar as Cal

    have = {(c.report_type, c.period_key) for c in db.query(Cal.report_type, Cal.period_key)
            .filter(Cal.jurisdiction_country == country, Cal.jurisdiction_state.is_(None)).all()}
    new = [r for r in rows if (r[0], r[1]) not in have]
    for report_type, period_key, period_label, due in new:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry=country, reportType=report_type, reportingYear=reporting_year,
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  added {len(new)} {country} due dates." if new else f"  {country} due dates already present.")
    db.commit()


def _seed_country(db, country, year, authority, source, templates):
    seeded = []
    for key, t in templates.items():
        seeded.append(_seed_template(
            db, template_key=key, name=t["name"], report_type=t["report_type"], country=country,
            reporting_year=year, document_scope=t["scope"], components=t["components"],
            description=t["description"], regulatory_authority=authority, source_references=source))
    return seeded


# Belgium ─────────────────────────────────────────────────────────────────────
_be = _json("be_calculation_snapshot.")


def _be_templates():
    """The earlier Belgium register and DmfA / 274 run summary. No longer seeded (Belgium forms P6, 2026-12-31: the
    ten Category A + B forms of _be_form_templates replace them); kept as the reference of the Belgium snapshot paths
    the field catalogue offers (tests/test_report_templates_coming_soon.py)."""
    tax_label = "ONSS Employer Number / KBO-BCE"
    withholding = _be("withholding", "Withholding Tax", "be_withholding")
    onss_employee = _be("onss_employee", "ONSS (Employee, net of work bonus)", "be_employee_total")
    exceptional_base = _be("withholding_base_exceptional", "Withholding Base — Exceptional Pay",
                           "bases.WITHHOLDING_EXCEPTIONAL")
    employer_cost = [_be("onss_employer_basic", "ONSS Basic Contribution (Employer)", "be_onss_employer.BASE"),
                     _be("onss_wage_moderation", "ONSS Wage-Moderation Contribution (Employer)",
                         "be_onss_employer.WAGE_MODERATION"),
                     _be("onss_special_160", "ONSS Special Contribution 1.60 % (Employer)",
                         "be_onss_employer.SPECIAL_160"),
                     _be("pension_special", "Special Pension Contribution (Employer)", "be_pension_special"),
                     _be("employer_total", "Total Employer ONSS Cost (Employer)", "be_employer_total")]
    return {
        **_register("BE", "Belgium", tax_label,
                    earnings=[_be("onss_base", "ONSS Employee Base", "bases.ONSS_EMPLOYEE"),
                              _be("withholding_base", "Withholding Base — Regular Pay", "bases.WITHHOLDING_REGULAR"),
                              exceptional_base,
                              _be("overtime_hours", "Overtime Hours", "be_working_time.overtimeHours", "text")],
                    deductions=[withholding, onss_employee, _be("net_pay", "Net Pay", "be_net")],
                    employer_cost=employer_cost),
        **_run_summary("BE", "DMFA-274-SUMMARY", "Belgium DmfA / 274 run summary", "BE_DMFA_274_SUMMARY",
                       "Run totals to reconcile against the quarterly DmfA (ONSS) and the 274 withholding-tax "
                       "return. NOT the declarations themselves — those stay with the certified filing path (G3).",
                       tax_label,
                       earnings=[_be("onss_employer_base", "ONSS Employer Base", "bases.ONSS_EMPLOYER"),
                                 exceptional_base],
                       tax=[withholding, _be("fiscal_work_bonus", "Fiscal Work Bonus", "be_fiscal_work_bonus")],
                       contributions=[onss_employee,
                                      _be("social_work_bonus", "Social Work Bonus", "be_social_work_bonus")],
                       employer_cost=employer_cost),
    }


BE_FORM_YEAR = "2026"
_BE_FORM_EMPLOYER = ("employer_info", "Employer Information", [
    ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
])


def _be_total(field_key, label, column="gross_pay", field_type="currency"):
    return (field_key, label, field_type, "PAYSLIP_ITEM", column, None)


def _be_form_templates():
    """The ten Belgium statutory forms of the 2026 specimen pack, Categories A and B (Belgium forms P1-P6,
    2026-12-31). Employer-level boxes only: the per-employee rows, declarations and checks are built by the
    generate_be_* generators from the committed Belgium ledger. BE-BELCOTAX-281-10 upgrades the earlier
    BELCOTAX_EMPLOYEE_COPY document (kept for the copies already generated)."""
    count = _be_total("total_employee_count", "Employees", field_type="number")

    def form(name, report_type, description, label, fields, scope="AGGREGATE", authority="SPF Finances"):
        return dict(name=name, report_type=report_type, scope=scope, description=description, authority=authority,
                    components=[_BE_FORM_EMPLOYER, ("totals", label, fields)])

    return {
        "BE-WHT-REGISTER": form(
            "Withholding Tax Register", "BE_WHT_REGISTER",
            "Per employee, the taxable pay and the professional withholding tax kept back in the month (regular and "
            "exceptional), from approved payroll. The source of form 274.",
            "Register Totals for the Month",
            [count, _be_total("total_taxable", "Taxable Remuneration"),
             _be_total("total_withholding", "Withholding Tax", "tds")]),
        "BE-274": form(
            "Form 274 - Withholding Tax Return (Finprof)", "BE_274",
            "The professional withholding tax due for the month (regular and exceptional pay), the Finprof filing's "
            "status and the payment recorded against it; due by the 15th of the next month.",
            "Form 274 Totals",
            [count, _be_total("total_taxable", "Taxable Remuneration"),
             _be_total("total_withholding", "Withholding Tax Due", "tds"),
             _be_total("filing_status", "Filing Status", field_type="text")]),
        "BE-BELCOTAX-281-10": form(
            "Form 281.10 - Employee Tax Certificate (Belcotax)", "BE_281_10",
            "One employee's remuneration, social security, work bonus and withholding tax for the income year, as "
            "sent to Belcotax; due by the end of February after the year.",
            "Form 281.10 Amounts",
            [_be_total("gross", "Gross Remuneration"), _be_total("onss_employee", "Employee Social Security", "esi"),
             _be_total("taxable", "Taxable Remuneration"), _be_total("withholding", "Withholding Tax", "tds"),
             _be_total("fiscal_work_bonus", "Fiscal Work Bonus")],
            scope="PER_EMPLOYEE"),
        "BE-325-10": form(
            "Form 325.10 - Belcotax Summary", "BE_325_10",
            "The control totals of all 281.10 certificates for the income year, checked against the withholding tax "
            "declared on the twelve forms 274; due by the end of February after the year.",
            "Form 325.10 Control Totals",
            [_be_total("total_fiches", "Number of 281.10 Certificates", field_type="number"),
             _be_total("total_taxable", "Taxable Remuneration"),
             _be_total("total_withholding", "Withholding Tax", "tds"),
             _be_total("total_onss_employee", "Employee Social Security", "esi")]),
        "BE-ONSS-EMPLOYEE": form(
            "Employee ONSS Contributions", "BE_ONSS_EMPLOYEE",
            "Per employee the ONSS base (108% of gross pay for blue-collar workers), the 13.07% employee "
            "contribution and the social work bonus, from approved payroll.",
            "Employee ONSS Totals",
            [count, _be_total("total_onss_base", "ONSS Base"), _be_total("total_onss_employee", "Employee ONSS", "esi"),
             _be_total("total_social_work_bonus", "Social Work Bonus")],
            authority="ONSS"),
        "BE-ONSS-EMPLOYER": form(
            "Employer ONSS Contributions", "BE_ONSS_EMPLOYER",
            "Per employee the employer ONSS base, the basic contribution, wage moderation, the special 1.60% "
            "contribution, fund contributions and the 5.57% quarterly holiday contribution for blue-collar workers.",
            "Employer ONSS Totals",
            [count, _be_total("total_employer_base", "Employer ONSS Base"),
             _be_total("total_employer_onss", "Employer ONSS", "esi"),
             _be_total("total_holiday_fund", "Holiday Fund (Quarterly)")],
            authority="ONSS"),
        "BE-DMFA": form(
            "DmfA - Quarterly Social Security Declaration", "BE_DMFA",
            "Per worker line the quarter's ONSS base, employee and employer contributions, from approved payroll "
            "(corrections in the quarter they relate to), and the DmfA filing's status; due by the last day of the "
            "month after the quarter.",
            "DmfA Totals for the Quarter",
            [count, _be_total("total_onss_employee", "Employee ONSS", "esi"),
             _be_total("total_employer_onss", "Employer ONSS"), _be_total("total_due", "Total Due to ONSS"),
             _be_total("filing_status", "Filing Status", field_type="text")],
            authority="ONSS"),
        "BE-ONSS-PAYMENT": form(
            "ONSS Payment Reconciliation", "BE_ONSS_PAYMENT",
            "The quarter's ONSS liability (employee and employer), the monthly provisions (advances) and the payments "
            "recorded, and what is still outstanding.",
            "ONSS Payment Totals",
            [_be_total("total_liability", "ONSS Liability"), _be_total("total_advances", "Provisions (Advances)"),
             _be_total("total_paid", "Paid"), _be_total("total_outstanding", "Outstanding")],
            authority="ONSS"),
        "BE-HOLIDAY-CONTRIBUTION": form(
            "Annual Holiday Contribution (Blue-collar)", "BE_HOLIDAY_CONTRIBUTION",
            "Per blue-collar worker the 5.57% quarterly holiday contribution declared with the DmfA, and the 10.27% "
            "annual contribution from ONSS's yearly notice (shown as Not recorded until it is recorded).",
            "Holiday Contribution Totals",
            [_be_total("total_manual_workers", "Blue-collar Workers", field_type="number"),
             _be_total("total_holiday_base", "Holiday Base (108%)"),
             _be_total("total_quarterly_holiday", "Quarterly Contribution (5.57%)")],
            authority="ONSS"),
        "BE-SPECIAL-CONTRIBUTIONS": form(
            "Special Social Security Contributions", "BE_SPECIAL_CONTRIBUTIONS",
            "The month's special contributions: wage moderation, the special 1.60% contribution, the special "
            "pension contribution, fund contributions and the social work bonus. The special social security "
            "contribution (BSZB / CSSS) is settled on the tax assessment and shown as not calculated by payroll.",
            "Special Contribution Totals",
            [_be_total("total_wage_moderation", "Wage Moderation"), _be_total("total_special_160", "Special 1.60%"),
             _be_total("total_pension_special", "Special Pension Contribution"),
             _be_total("total_funds", "Fund Contributions")],
            authority="ONSS"),
    }


def be_filing_calendar_2026_2027():
    """(report_type, period_key, period_label, due_date) for Belgium's 2026 and 2027 filings (Belgium forms P1,
    2026-12-31), per the specimen pack's rules: form 274 (Finprof withholding) by the 15th of the month after payment;
    DmfA and the ONSS quarter balance by the last day of the month after the quarter; Belcotax 281.10 / 325.10 by the
    end of February after the income year. Seeded without a source document: the Belgium filing pipeline uses a date
    only once a Super Admin has checked it and attached its source (belgium_filing.due_on); until then each form shows
    the rule date and says it is not yet confirmed."""
    from app.modules.payroll import belgium_statutory_forms as bsf

    rows = []
    for year in (2026, 2027):
        for month in range(1, 13):
            due = bsf.rule_due("274", year, month)
            for report_type in ("BE_FINPROF", "BE_274"):
                rows.append((report_type, bsf.month_key(year, month), bsf.month_label(year, month), due))
        for quarter in range(1, 5):
            due = bsf.rule_due("DMFA", year, quarter)
            for report_type in ("BE_DMFA", "BE_ONSS_PAYMENT"):
                rows.append((report_type, bsf.quarter_key(year, quarter), bsf.quarter_label(year, quarter), due))
        due = bsf.rule_due("325_10", year)
        for report_type in ("BE_BELCOTAX", "BE_325_10"):
            rows.append((report_type, str(year), f"Income year {year}", due))
    return rows


def seed_belgium(db):
    """The ten Belgium statutory forms of the 2026 specimen pack, Categories A and B (Belgium forms P6, 2026-12-31),
    Draft, and the 2026 / 2027 due dates. The earlier register / DmfA-274 run summary (_be_templates) and the employee
    documents of belgium_reports (individual account, Belcotax employee copy, holiday certificate) are no longer
    seeded: they are not Category A / B forms (the 281.10 replaces the Belcotax employee copy). Their code stays, so
    reports already generated from them still open; a Super Admin supersedes any released copies."""
    print("Seeding Belgium statutory forms (2026 specimen pack, Categories A and B; Draft)...")
    seeded = []
    for key, t in _be_form_templates().items():
        seeded.append(_seed_template(
            db, template_key=key, name=t["name"], report_type=t["report_type"], country="BE",
            reporting_year=BE_FORM_YEAR, document_scope=t["scope"], components=t["components"],
            description=t["description"], regulatory_authority=t["authority"],
            source_references="Belgium specimen pack 2026, Categories A and B"))
    print("Seeding Belgium 2026 / 2027 filing calendar (274, DmfA, ONSS quarter, Belcotax; no source yet)...")
    from app.modules.payroll.models import StatutoryFilingCalendar as Cal

    # A period that already has a date (Draft, Published or Active, perhaps already sourced by a Super Admin) is left
    # alone, so re-seeding never adds a second row next to an Active one.
    have = {(r.report_type, r.period_key) for r in db.query(Cal.report_type, Cal.period_key)
            .filter(Cal.jurisdiction_country == "BE", Cal.jurisdiction_state.is_(None)).all()}
    be_rows = [r for r in be_filing_calendar_2026_2027() if (r[0], r[1]) not in have]
    for report_type, period_key, period_label, due in be_rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(
                jurisdictionCountry="BE", reportType=report_type, reportingYear=period_key[:4],
                periodKey=period_key, periodLabel=period_label, dueDate=due,
            ), actor_id=None,
        )
    print(f"  added {len(be_rows)} Belgium due dates." if be_rows else "  Belgium due dates already present.")
    db.commit()
    return seeded


# France ──────────────────────────────────────────────────────────────────────
_fr = _json("fr_calculation_snapshot.")


def _fr_family_lines(side):
    """One field per contribution family the engine can make non-zero on that
    side (service._FR_EMPLOYEE_FAMILIES / _FR_EMPLOYER_FAMILIES). Employer lines
    are before the RGDU relief, so they do not add up to employer_total."""
    from app.modules.payroll import service

    if side == "ee":
        return [_fr(f"fr_ee_{f}", f"{label} (Employee)", f"contributions[family={f}].ee")
                for f, label in service._FR_EMPLOYEE_FAMILIES]
    return [_fr(f"fr_er_{f}", f"{label} before RGDU (Employer)", f"contributions[family={f}].er")
            for f, label in service._FR_EMPLOYER_FAMILIES]


def _fr_templates():
    tax_label = "SIRET / SIREN"
    pas = _fr("pas_withheld", "PAS Withheld", "pas.withheld")
    employee_total = _fr("employee_total", "Employee Contributions incl. PAS", "employee_total")
    employer_total = _fr("employer_total", "Employer Contributions after RGDU (Employer)", "employer_total")
    return {
        **_register("FR", "France", tax_label,
                    earnings=[_fr("net_imposable", "Net Imposable", "net_imposable")],
                    deductions=[pas, employee_total, _fr("net_social", "Net Social", "net_social"),
                                _fr("net_a_payer", "Net à Payer", "net_a_payer")],
                    employer_cost=[employer_total]),
        **_run_summary("FR", "DSN-SUMMARY", "France DSN run summary", "FR_DSN_SUMMARY",
                       "Run totals of the contribution bases, PAS and employee / employer contributions to "
                       "reconcile against the monthly DSN. NOT the DSN itself.",
                       tax_label,
                       earnings=[_fr("base_vieillesse_capped", "Base — Old-Age Capped", "bases.vieillesse_capped"),
                                 _fr("base_chomage", "Base — Unemployment / AGS", "bases.chomage_ags_4x_pass"),
                                 _fr("base_csg_crds", "Base — CSG / CRDS", "bases.csg_crds"),
                                 _fr("base_pas", "Base — PAS", "bases.pas")],
                       tax=[pas], contributions=[employee_total] + _fr_family_lines("ee"),
                       employer_cost=[employer_total] + _fr_family_lines("er")),
        **_ytd_preview("FR", "NET-IMPOSABLE-YTD", "France net imposable year-to-date", "FR_NET_IMPOSABLE_YTD",
                       "Per-employee year-to-date net imposable and PAS withheld — the cumulative figures the "
                       "payslip and the annual income-tax pre-fill rely on.",
                       tax_label,
                       earnings=[_fr("net_imposable", "Net Imposable", "net_imposable")], tax=[pas]),
    }


def _fr_catalogue_templates():
    """Bug 24 (2026-12-16): France catalogue outputs, kept apart from the generic register / run summary / YTD preview
    set above (those follow the "coming soon" template rules). The PAS statement (per month) and certificat de travail
    (per employee) are built by generate_fr_pas_statement / generate_fr_certificat_travail; the bulletin de paie is per
    run. Not built: solde de tout compte, attestation employeur, DSN signalements / CRM / corrections."""
    tax_label = "SIRET / SIREN"
    pas = _fr("pas_withheld", "PAS Withheld", "pas.withheld")
    employee_total = _fr("employee_total", "Employee Contributions incl. PAS", "employee_total")
    employer_total = _fr("employer_total", "Employer Contributions after RGDU (Employer)", "employer_total")
    return {
        "FR-PAS-MONTHLY": dict(
            name="PAS statement (prélèvement à la source)", report_type="FR_PAS_MONTHLY", scope="AGGREGATE",
            description="Monthly: per employee the net imposable, PAS base, rate type and rate and PAS withheld, and the "
                        "totals declared in the DSN (by the 15th of the next month, the 5th for M5 employers).",
            components=[("employer_info", "Employer", [
                            ("employer_name", "Employer", "text", "EMPLOYER_PROFILE", "name", None),
                            ("employer_tax_no", tax_label, "text", "EMPLOYER_PROFILE", "tax_no", None)]),
                        # Real-column placeholders only: values computed by generate_fr_pas_statement.
                        ("totals", "PAS for the Month", [
                            ("total_employee_count", "Employees", "number", "PAYSLIP_ITEM", "gross_pay", None),
                            ("total_net_imposable", "Net Imposable", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                            ("total_pas_base", "PAS Base", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                            ("total_pas_withheld", "PAS Withheld", "currency", "PAYSLIP_ITEM", "tds", None)])]),
        "FR-BULLETIN-DE-PAIE": dict(
            name="Bulletin de paie", report_type="FR_PAYSLIP", scope="PER_EMPLOYEE",
            description="Every payroll: the employee's gross pay, contributions, PAS, net social and net à payer (the "
                        "payslip PDF with its French details page is also available from Payslips).",
            components=[_employer(tax_label), _EMPLOYEE,
                        ("earnings", "Earnings", [_GROSS, _fr("net_imposable", "Net Imposable", "net_imposable")]),
                        ("deductions", "Employee Deductions", [employee_total, pas,
                                                                _fr("net_social", "Net Social", "net_social"),
                                                                _fr("net_a_payer", "Net à Payer", "net_a_payer")]),
                        ("employer_contributions", "Employer Contributions", [employer_total])]),
        "FR-CERTIFICAT-DE-TRAVAIL": dict(
            name="Certificat de travail", report_type="FR_CERTIFICAT_TRAVAIL", scope="PER_EMPLOYEE",
            description="When employment ends: the employer, the employee, the employment start and end dates and the "
                        "job title.",
            components=[("employer_info", "Employer", [
                            ("employer_name", "Employer", "text", "EMPLOYER_PROFILE", "name", None),
                            ("employer_tax_no", tax_label, "text", "EMPLOYER_PROFILE", "tax_no", None)]),
                        ("employee_info", "Employee", [
                            ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                            ("start_date", "Start Date", "date", "PAYROLL_EMPLOYEE", "date_of_joining", None),
                            ("end_date", "End Date", "date", "PAYROLL_EMPLOYEE", "date_of_leaving", None)])]),
    }


def fr_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for France's 2026 monthly DSN deadline (Bug 25, 2026-12-16):
    the DSN run summary and the PAS statement for month M by the 15th of M+1 — the 5th for M5 employers, whose own DSN
    submission uses that date — a weekend moving to the next working day. Same dates as the reports print."""
    import calendar as _calendar

    from app.modules.payroll import service

    rows = []
    for month in range(1, 13):
        label = date(2026, month, _calendar.monthrange(2026, month)[1]).strftime("%B 2026") + \
            " — by the 15th (the 5th for M5 employers)"
        for report_type in ("FR_DSN_SUMMARY", "FR_PAS_MONTHLY"):
            rows.append((report_type, f"2026-{month:02d}", label, service.fr_dsn_due_date(2026, month)))
    return rows


def seed_france(db):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FilingCalendarUpsert

    print("Seeding France report templates (ZP-FR-ENG-001, Draft)...")
    seeded = _seed_country(db, "FR", "2026", "URSSAF / DGFiP", "ZP-FR-ENG-001 v1.0", _fr_templates())
    _seed_country(db, "FR", "2026", "URSSAF / DGFiP", "ZP-FR-ENG-001 v1.0", _fr_catalogue_templates())
    rows = fr_filing_calendar_2026()
    for report_type, period_key, period_label, due in rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(jurisdictionCountry="FR", reportType=report_type, reportingYear="2026",
                                     periodKey=period_key, periodLabel=period_label, dueDate=due), actor_id=None)
    print(f"  France filing calendar: {len(rows)} due dates (Draft, upserted).")
    return seeded


# Italy ───────────────────────────────────────────────────────────────────────
_it = _json("it_calculation_snapshot.")


def _it_templates():
    tax_label = "Codice Fiscale / Partita IVA"
    irpef = _it("irpef_withheld", "IRPEF Withheld", "irpef.withheld")
    local_tax = [_it("regional_surtax", "Regional Surtax (saldo)", "localTax.regionalSaldo"),
                 _it("municipal_surtax_saldo", "Municipal Surtax (saldo)", "localTax.municipalSaldo"),
                 _it("municipal_surtax_acconto", "Municipal Surtax (acconto)", "localTax.municipalAcconto"),
                 _it("termination_surtax", "Local Surtax Withheld at Termination", "localTax.terminationWithheld")]
    inps_employee = _it("inps_employee", "INPS (Employee)", "inps.employee")
    inps_base = _it("inps_base", "INPS Contributory Base", "inps.base")
    return {
        **_register("IT", "Italy", tax_label, earnings=[inps_base],
                    deductions=[inps_employee, irpef] + local_tax,
                    employer_cost=[_it("inps_employer", "INPS (Employer)", "inps.employer"),
                                   _it("tfr_accrual", "TFR Gross Accrual (Employer)", "tfr.accrual")]),
        **_run_summary("IT", "F24-SUMMARY", "Italy F24 run summary", "IT_F24_SUMMARY",
                       "Run totals of IRPEF, regional / municipal surtax and INPS to reconcile against the F24 "
                       "payment. NOT the F24 itself.",
                       tax_label, earnings=[inps_base],
                       tax=[irpef, _it("irpef_refund", "IRPEF Refunded", "irpef.refund")] + local_tax,
                       contributions=[inps_employee],
                       employer_cost=[_it("inps_employer", "INPS (Employer)", "inps.employer")]),
        **_ytd_preview("IT", "CU-PREVIEW", "Italy Certificazione Unica preview", "IT_CU_PREVIEW",
                       "Per-employee year-to-date figures for the Certificazione Unica — internal labels only, "
                       "not the CU form layout.",
                       tax_label,
                       tax=[irpef, _it("detrazione", "Employment Tax Credit (detrazione)", "irpef.detrazione")]
                       + local_tax,
                       contributions=[inps_employee]),
    }


def seed_italy(db):
    print("Seeding Italy report templates (ZP-IT-ENG-001, Draft)...")
    return _seed_country(db, "IT", "2026", "INPS / Agenzia delle Entrate", "ZP-IT-ENG-001 v1.0", _it_templates())


# Japan ───────────────────────────────────────────────────────────────────────
_jp = _json("jp_calculation_snapshot.")


def _jp_templates():
    tax_label = "Corporate Number / Withholding Agent No."
    wht = _jp("wht_total", "Withholding Income Tax", "jp_wht_total")
    resident = _jp("resident_tax", "Resident Tax (special collection)", "jp_resident_tax")
    si_employee = [_jp("health_employee", "Health Insurance (Employee)", "jp_health_employee"),
                   _jp("care_employee", "Long-Term Care Insurance (Employee)", "jp_care_employee"),
                   _jp("epi_employee", "Employees' Pension (Employee)", "jp_epi_employee"),
                   _jp("child_support_employee", "Child-Support Contribution (Employee)",
                       "jp_child_support_employee"),
                   _jp("ei_employee", "Employment Insurance (Employee)", "jp_ei_employee")]
    si_employer = [_jp("health_employer", "Health Insurance (Employer)", "jp_health_employer"),
                   _jp("care_employer", "Long-Term Care Insurance (Employer)", "jp_care_employer"),
                   _jp("epi_employer", "Employees' Pension (Employer)", "jp_epi_employer"),
                   _jp("child_support_employer", "Child-Support Contribution (Employer)",
                       "jp_child_support_employer"),
                   _jp("ei_employer", "Employment Insurance (Employer)", "jp_ei_employer")]
    # Present only on a payslip that carries a bonus (jp_bonus is null otherwise).
    bonus_employee = [_jp("bonus_si_employee", "Bonus Social Insurance (Employee)",
                          "jp_bonus.jp_bonus_si_employee_total"),
                      _jp("bonus_ei_employee", "Bonus Employment Insurance (Employee)", "jp_bonus.jp_bonus_ei_employee")]
    bonus_employer = [_jp("bonus_si_employer", "Bonus Social Insurance (Employer)",
                          "jp_bonus.jp_bonus_si_employer_total"),
                      _jp("bonus_ei_employer", "Bonus Employment Insurance (Employer)", "jp_bonus.jp_bonus_ei_employer")]
    return {
        **_register("JP", "Japan", tax_label,
                    earnings=[_jp("ei_base", "Employment Insurance Wage Base", "jp_ei_base")],
                    deductions=[wht] + si_employee + [resident] + bonus_employee,
                    employer_cost=si_employer + bonus_employer
                    + [_jp("employer_total", "Total Employer SI / EI (Employer)", "jp_employer_total")],
                    employee_extra=[
                        _jp("resident_tax_municipality", "Resident Tax Municipality Code",
                            "jp_resident_tax_notice.municipality", "text"),
                        _jp("resident_tax_notice_year", "Resident Tax Notice Year",
                            "jp_resident_tax_notice.noticeYear", "text")]),
        **_run_summary("JP", "WHT-SI-SUMMARY", "Japan withholding and social insurance run summary",
                       "JP_WHT_SI_SUMMARY",
                       "Run totals of withholding income tax, resident tax and social / employment insurance to "
                       "reconcile against the monthly withholding remittance and the social-insurance notice.",
                       tax_label, tax=[wht, resident],
                       contributions=[_jp("si_employee_total", "Social Insurance (Employee)", "jp_si_employee_total"),
                                      _jp("ei_employee", "Employment Insurance (Employee)", "jp_ei_employee")]
                       + bonus_employee,
                       employer_cost=[_jp("si_employer_total", "Social Insurance (Employer)", "jp_si_employer_total"),
                                      _jp("ei_employer", "Employment Insurance (Employer)", "jp_ei_employer")]
                       + bonus_employer),
        # Scalar columns only: a JP correction payslip's snapshot holds the full
        # corrected result, its gross_pay / tds columns hold the delta.
        **_ytd_preview("JP", "GENSEN-PREVIEW", "Japan Gensen Choshuhyo preview", "JP_GENSEN_PREVIEW",
                       "Per-employee year-to-date payment and withholding income tax for the Gensen Choshuhyo "
                       "(withholding slip) — internal labels only, not the NTA form layout.",
                       tax_label, tax=[_col("tds", "Withholding Income Tax", "tds")]),
    }


def _jp_catalogue_templates():
    """Bug 39 (2026-12-17): the Japan catalogue's employee tax declarations, built by generate_jp_declaration_record
    (per employee and tax year), kept apart from the generic register / summary / Gensen preview set. Not built: the
    basic-exemption and income-adjustment declarations (no such declarations are stored)."""
    employer = ("employer_info", "Employer", [("employer_name", "Employer", "text", "EMPLOYER_PROFILE", "name", None)])
    employee = ("employee_info", "Employee", [("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None)])

    def form(key, name, report_type, description):
        return {key: dict(name=name, report_type=report_type, scope="PER_EMPLOYEE", description=description,
                          components=[employer, employee])}

    return {
        **form("JP-DEPENDENTS-DECLARATION", "Application for (Change in) Exemption for Dependents (扶養控除等申告書)",
               "JP_DEPENDENTS_DECLARATION",
               "On onboarding and when circumstances change: residency, primary / secondary declaration, date received "
               "and dependants — every effective-dated version, the approved one marked."),
        **form("JP-SPOUSE-DECLARATION", "Application for Exemption for Spouse (配偶者控除等申告書)", "JP_SPOUSE_DECLARATION",
               "Annual / change-driven: the spouse income declared for the year-end adjustment, every version."),
        **form("JP-INSURANCE-DECLARATION", "Application for Deduction for Insurance Premiums (保険料控除申告書)",
               "JP_INSURANCE_DECLARATION",
               "Annual year-end adjustment: life, earthquake and social insurance premiums declared, every version."),
        **form("JP-HOUSING-LOAN-DECLARATION", "Application for Special Credit for Loans Related to a Dwelling "
               "(住宅借入金等特別控除申告書)", "JP_HOUSING_LOAN_DECLARATION",
               "Annual, where eligible: the housing-loan special credit declared, every version."),
    }


def jp_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for Japan's 2026 deadlines with a fixed legal rule (Bug 39,
    2026-12-17): withholding income tax deducted in month M by the 10th of M+1, shown on the withholding / social
    insurance run summary; the withholding slips / salary payment reports by 31 January 2027, shown on the Gensen
    preview. Weekend dates move to the next working day (public holidays are not modelled). Draft for review — the
    obligations module keeps due_on empty until its rule is signed."""
    import calendar as _calendar

    from app.modules.payroll import service

    rows = []
    for month in range(1, 13):
        label = date(2026, month, _calendar.monthrange(2026, month)[1]).strftime("%B 2026") + " — withholding tax"
        rows.append(("JP_WHT_SI_SUMMARY", f"2026-{month:02d}", label, service.jp_withholding_due_date(2026, month)))
    rows.append(("JP_GENSEN_PREVIEW", "ANNUAL", "Calendar year 2026 — withholding slips / salary payment reports",
                 service.do_next_business_day(date(2027, 1, 31))))
    return rows


def seed_japan(db):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FilingCalendarUpsert

    print("Seeding Japan report templates (ZP-JP-ENG-001, Draft)...")
    seeded = _seed_country(db, "JP", "2026", "National Tax Agency / Japan Pension Service", "ZP-JP-ENG-001 v1.0",
                           _jp_templates())
    _seed_country(db, "JP", "2026", "National Tax Agency", "ZP-JP-ENG-001 v1.0", _jp_catalogue_templates())
    rows = jp_filing_calendar_2026()
    for report_type, period_key, period_label, due in rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(jurisdictionCountry="JP", reportType=report_type, reportingYear="2026",
                                     periodKey=period_key, periodLabel=period_label, dueDate=due), actor_id=None)
    print(f"  Japan filing calendar: {len(rows)} due dates (Draft, upserted).")
    return seeded


# Malaysia ────────────────────────────────────────────────────────────────────
_my = _json("my_calculation_snapshot.")


def _my_templates():
    tax_label = "Employer No. (E) / EPF / SOCSO"
    pcb = _my("pcb", "PCB / MTD", "my_pcb")
    employee = [_my("epf_employee", "EPF (Employee)", "my_epf.employee"),
                _my("socso_employee", "SOCSO (Employee)", "my_socso.employee"),
                _my("eis_employee", "EIS (Employee)", "my_eis.employee")]
    employer = [_my("epf_employer", "EPF (Employer)", "my_epf.employer"),
                _my("socso_employer", "SOCSO (Employer)", "my_socso.employer"),
                _my("eis_employer", "EIS (Employer)", "my_eis.employer"),
                _my("hrd", "HRD Levy (Employer)", "my_hrd")]
    return {
        **_register("MY", "Malaysia", tax_label,
                    earnings=[_my("epf_wage", "EPF Wage", "trace.bases.EPF.base")],
                    deductions=[pcb] + employee, employer_cost=employer),
        **_run_summary("MY", "STATUTORY-SUMMARY", "Malaysia PCB / EPF / SOCSO / EIS run summary",
                       "MY_STATUTORY_SUMMARY",
                       "Run totals of PCB and each contribution scheme, reported separately, to reconcile against "
                       "the e-PCB, EPF, PERKESO (SOCSO + EIS) and HRD remittances.",
                       tax_label,
                       earnings=[_my("epf_wage", "EPF Wage", "trace.bases.EPF.base"),
                                 _my("socso_wage", "SOCSO Wage", "trace.bases.SOCSO.base"),
                                 _my("eis_wage", "EIS Wage", "trace.bases.EIS.base")],
                       tax=[pcb], contributions=employee, employer_cost=employer),
        **_ytd_preview("MY", "EA-PREVIEW", "Malaysia EA form preview", "MY_EA_PREVIEW",
                       "Per-employee year-to-date remuneration, PCB and employee contributions for the EA form — "
                       "internal labels only, not the LHDN form layout.",
                       tax_label, tax=[pcb], contributions=employee),
    }


def seed_malaysia(db):
    print("Seeding Malaysia report templates (ZP-MY-ENG-001, Draft)...")
    return _seed_country(db, "MY", "2026", "LHDN / KWSP / PERKESO", "ZP-MY-ENG-001 v1.0", _my_templates())


# New Zealand ─────────────────────────────────────────────────────────────────
# Reporting year "2027" = the IR tax year 1 Apr 2026 – 31 Mar 2027 (same
# tax-year-end convention as ZA_TEMPLATE_YEAR).
_nz = _json("nz_calculation_snapshot.")


def _nz_templates():
    tax_label = "IRD Number (Employer)"
    paye = _nz("paye_total", "PAYE incl. ACC Earners' Levy", "obligations.payeTotal")
    employee = [_nz("student_loan", "Student-Loan Deduction", "obligations.studentLoan"),
                _nz("ks_employee", "KiwiSaver (Employee)", "obligations.ksEmployee"),
                _nz("child_support", "Child-Support Deduction", "obligations.childSupport")]
    employer = [_nz("ks_employer_net", "KiwiSaver Net of ESCT (Employer)", "obligations.ksEmployerNet"),
                _nz("esct", "ESCT on Employer KiwiSaver (Employer)", "obligations.esct")]
    # Breakdowns of a total already listed: shown beside it, never added to it.
    student_loan_split = [
        _nz("student_loan_standard", "Student Loan — of which Standard", "obligations.studentLoanStandard"),
        _nz("student_loan_extra", "Student Loan — of which Extra (SLE)", "obligations.studentLoanExtra"),
        _nz("student_loan_extra_pay", "Student Loan — of which on Extra Pay", "obligations.studentLoanExtraPay")]
    ks_employer_gross = _nz("ks_employer_gross", "KiwiSaver Gross = Net + ESCT (Employer)",
                            "obligations.ksEmployerGross")
    return {
        **_register("NZ", "New Zealand", tax_label,
                    earnings=[_nz("paye_gross", "PAYE Gross Earnings", "bases.PAYE")],
                    deductions=[paye] + employee + student_loan_split,
                    employer_cost=[ks_employer_gross] + employer),
        **_run_summary("NZ", "EI-SUMMARY", "New Zealand Employment Information run summary", "NZ_EI_SUMMARY",
                       "Run totals to reconcile against the payday-filing Employment Information. NOT the "
                       "filing itself — that stays with the certified payday-filing path (G3).",
                       tax_label, earnings=[_nz("paye_gross", "PAYE Gross Earnings", "bases.PAYE")],
                       tax=[paye], contributions=employee + student_loan_split,
                       employer_cost=[ks_employer_gross] + employer),
    }


def _nz_form_templates():
    """NZ / IE / HK / AE forms P3 (2027-01-01): the New Zealand Category A + B forms of the 2026 specimen pack, each
    with its own generator (generate_nz_*). Employer-level boxes only (the Belgium pattern): the per-employee rows
    and checks are built by the generators from the frozen NZ snapshot."""
    employer = _BE_FORM_EMPLOYER

    def total(key, label, column="gross_pay", field_type="currency"):
        return (key, label, field_type, "PAYSLIP_ITEM", column, None)

    gross = total("total_gross", "Gross Earnings")
    paye = total("total_paye", "PAYE incl. ACC Earners' Levy", "tds")
    ks = [total("total_ks_employee", "KiwiSaver (Employee)"), total("total_ks_employer", "KiwiSaver Gross (Employer)"),
          total("total_esct", "ESCT")]
    return {
        "NZ-EMPLOYMENT-INFORMATION": dict(
            name="Employment Information (payday filing)", report_type="NZ_EMPLOYMENT_INFORMATION", scope="AGGREGATE",
            description="Monthly view of the payday filings: every employee paid on each payday, gross earnings and "
                        "each deduction, the filing status and the due date (2 working days after payday, electronic).",
            components=[employer, ("totals", "Month Totals", [gross, paye])]),
        "NZ-IR348": dict(
            name="IR348 Employer monthly schedule", report_type="NZ_IR348", scope="AGGREGATE",
            description="The month's Employment Information per employee and the employer deductions (IR345) due to "
                        "Inland Revenue by the 20th of the next month (15 January for December).",
            components=[employer, ("deductions", "Employer Deductions", [
                gross, paye, total("total_deductions", "Total Employer Deductions")])]),
        "NZ-IR349": dict(
            name="IR349 Amended Employment Information", report_type="NZ_IR349", scope="AGGREGATE",
            description="Every amended payday filing in the month, figure by figure against the filing it corrects.",
            components=[employer, ("amendments", "Amended Employment Information", [
                total("total_amendments", "Amendments", field_type="number")])]),
        "NZ-IR346K": dict(
            name="IR346K New employee details and KiwiSaver", report_type="NZ_IR346K", scope="PER_EMPLOYEE",
            description="Per new employee: start date, IRD number, tax code and KiwiSaver status, rates and opt-out "
                        "window, reported with the first payday's Employee Details.",
            components=[employer, ("employee_info", "New Employee", [
                ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None)])]),
        "NZ-KIWISAVER-RECON": dict(
            name="KiwiSaver and ESCT reconciliation", report_type="NZ_KIWISAVER_RECON", scope="AGGREGATE",
            description="Monthly, per employee: KiwiSaver pay, employee deduction, employer gross contribution, ESCT "
                        "and the employer net, checked gross = net + ESCT.",
            components=[employer, ("totals", "Month Totals", ks)]),
        "NZ-ACC-EARNINGS": dict(
            name="ACC liable earnings", report_type="NZ_ACC_EARNINGS", scope="AGGREGATE",
            description="Tax year (1 April to 31 March): each employee's ACC liable earnings up to the maximum, the "
                        "earners' levy deducted and the employer's classification unit.",
            components=[employer, ("acc", "Liable Earnings", [
                total("total_acc_liable", "Total Liable Earnings")])]),
    }


def nz_form_calendar_2027():
    """New Zealand tax year 2027 (April 2026 - March 2027): the IR348 employer deductions and the KiwiSaver / ESCT
    reconciliation for each month, due the 20th of the next month (15 January for December)."""
    from app.modules.payroll import service

    rows = []
    for year, month in [(2026, m) for m in range(4, 13)] + [(2027, m) for m in range(1, 4)]:
        label = date(year, month, 1).strftime("%B %Y")
        for report_type in ("NZ_IR348", "NZ_KIWISAVER_RECON"):
            rows.append((report_type, f"{year}-{month:02d}", label, service.nz_ir348_due_date(year, month)))
    return rows


def seed_new_zealand(db):
    """The six New Zealand Category A + B forms of the 2026 specimen pack (NZ / IE / HK / AE forms P3-P6, 2027-01-01),
    Draft, and their due dates. The earlier payroll register and Employment Information run summary (_nz_templates)
    are no longer seeded; their code stays so reports already generated still open."""
    print("Seeding New Zealand statutory forms (2026 specimen pack, Categories A and B; Draft)...")
    seeded = _seed_country(db, "NZ", "2027", "Inland Revenue", "New Zealand specimen pack 2026, Categories A and B",
                           _nz_form_templates())
    _seed_calendar(db, "NZ", nz_form_calendar_2027(), "2027")
    return seeded


# Poland ──────────────────────────────────────────────────────────────────────
_pl = _json("pl_calculation_snapshot.")


def _pl_templates():
    tax_label = "NIP / REGON"
    pit = _pl("pit_advance", "PIT Advance (zaliczka)", "pl_pit_advance")
    zus_employee = [_pl("zus_pension_employee", "ZUS Pension (Employee)", "pl_zus_employee.EMERYTALNE"),
                    _pl("zus_disability_employee", "ZUS Disability (Employee)", "pl_zus_employee.RENTOWE"),
                    _pl("zus_sickness_employee", "ZUS Sickness (Employee)", "pl_zus_employee.CHOROBOWE"),
                    _pl("health", "Health Insurance (zdrowotne)", "pl_health")]
    ppk_employee = [_pl("ppk_basic_employee", "PPK Basic (Employee)", "pl_ppk_employee.BASIC"),
                    _pl("ppk_additional_employee", "PPK Additional (Employee)", "pl_ppk_employee.ADDITIONAL")]
    zus_employer = [_pl("zus_pension_employer", "ZUS Pension (Employer)", "pl_zus_employer.EMERYTALNE"),
                    _pl("zus_disability_employer", "ZUS Disability (Employer)", "pl_zus_employer.RENTOWE"),
                    _pl("zus_accident_employer", "ZUS Accident (Employer)", "pl_zus_employer.WYPADKOWE"),
                    _pl("fp_fs", "Labour Fund / Solidarity Fund (Employer)", "pl_funds.FP_FS"),
                    _pl("fgsp", "FGŚP (Employer)", "pl_funds.FGSP"),
                    _pl("fep", "Bridging Pension Fund FEP (Employer)", "pl_funds.FEP")]
    ppk_employer = [_pl("ppk_basic_employer", "PPK Basic (Employer)", "pl_ppk_employer.BASIC"),
                    _pl("ppk_additional_employer", "PPK Additional (Employer)", "pl_ppk_employer.ADDITIONAL")]
    return {
        **_register("PL", "Poland", tax_label,
                    earnings=[_pl("pit_base", "PIT Base", "pl_pit_base")],
                    deductions=[pit] + zus_employee + ppk_employee,
                    employer_cost=zus_employer + ppk_employer),
        **_run_summary("PL", "ZUS-DRA-SUMMARY", "Poland ZUS DRA run summary", "PL_ZUS_DRA_SUMMARY",
                       "Run totals of employee and employer ZUS, health insurance and the FP / FS, FGŚP and FEP "
                       "funds to reconcile against the monthly ZUS DRA. NOT the declaration itself.",
                       tax_label, contributions=zus_employee, employer_cost=zus_employer),
        **_ytd_preview("PL", "PIT11-PREVIEW", "Poland PIT-11 preview", "PL_PIT11_PREVIEW",
                       "Per-employee year-to-date revenue, PIT advances, ZUS and health insurance for the PIT-11 — "
                       "internal labels only, not the official form layout.",
                       tax_label, tax=[pit], contributions=zus_employee),
    }


def seed_poland(db):
    print("Seeding Poland report templates (ZP-PL-ENG-001, Draft)...")
    return _seed_country(db, "PL", "2026", "ZUS / KAS", "ZP-PL-ENG-001 v1.0", _pl_templates())


# Saudi Arabia ────────────────────────────────────────────────────────────────
# GOSI amounts from the scalar PayslipItem columns (correction payslips carry
# deltas there; their snapshot carries the full corrected result).
_sa = _json("sa_calculation_snapshot.")


def _sa_templates():
    tax_label = "GOSI Establishment No. / CR"
    wage = _sa("contributory_wage", "GOSI Contributory Wage", "sa_contributory_wage")
    employee = [_col("annuities_employee", "GOSI Annuities (Employee)", "employee_pension"),
                _col("saned_employee", "SANED Unemployment Insurance (Employee)", "social_security")]
    employer = [_col("annuities_employer", "GOSI Annuities (Employer)", "employer_pension"),
                _col("saned_employer", "SANED Unemployment Insurance (Employer)", "employer_social_security"),
                _col("occupational_hazard", "Occupational Hazards (Employer)", "employer_occupational_hazard")]
    return {
        **_register("SA", "Saudi Arabia", tax_label,
                    earnings=[wage, _sa("contributory_wage_source", "Contributory Wage Source",
                                        "sa_contributory_wage_source", "text")],
                    deductions=employee, employer_cost=employer),
        **_run_summary("SA", "GOSI-SUMMARY", "Saudi Arabia GOSI run summary", "SA_GOSI_SUMMARY",
                       "Run totals of the contributory wage and each GOSI branch (employee and employer shares) to "
                       "reconcile against the monthly GOSI invoice.",
                       tax_label, earnings=[wage], contributions=employee, employer_cost=employer),
        **_ytd_preview("SA", "GOSI-STATEMENT", "Saudi Arabia GOSI contribution statement", "SA_GOSI_STATEMENT",
                       "Per-employee year-to-date GOSI contributions by branch, employee and employer shares "
                       "shown separately.",
                       tax_label, contributions=employee, employer_cost=employer),
    }


def _sa_catalogue_templates():
    """Bug 40 (2026-12-17): the Saudi catalogue's outputs, kept apart from the generic register / GOSI summary /
    statement set. The WPS wage file, GOSI register, joiner / leaver notice and wage amendment record are monthly
    (their own generators; totals columns are placeholders the generator fills, the same convention as the Dominican
    Republic); the final settlement statement is per employee; the payslip is per payroll run (generic generator)."""
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_tax_no", "GOSI Establishment No. / CR", "text", "EMPLOYER_PROFILE", "tax_no", None),
    ])
    month_employer = ("employer_info", "Employer Information", employer[2] + [
        ("gosi_employer_code", "GOSI Employer Code", "text", "PAYSLIP_ITEM", "gross_pay", None),
        ("gosi_branch_code", "GOSI Branch", "text", "PAYSLIP_ITEM", "gross_pay", None),
    ])

    def placeholders(*fields):      # (key, label, type): values computed by the SA generator; column is a placeholder
        return [(k, label, kind, "PAYSLIP_ITEM", "gross_pay", None) for k, label, kind in fields]

    def month(key, name, report_type, description, totals_label, *totals):
        return {key: dict(name=name, report_type=report_type, scope="AGGREGATE", description=description,
                          components=[month_employer, ("totals", totals_label, placeholders(*totals))])}

    return {
        **month("SA-WPS-WAGE-FILE", "WPS / Mudad Wage File", "SA_WPS_WAGE_FILE",
                "Per wage month: net pay per employee from committed payroll only (never a preview), bank details "
                "masked, and the WPS file status and observations recorded for each run.",
                "Wage Month Totals", ("total_employee_count", "Employees", "number"), ("total_runs", "Payroll Runs", "number"),
                ("total_gross_pay", "Total Gross Pay", "currency"), ("total_net_pay", "Total Net Pay", "currency")),
        **month("SA-GOSI-REGISTER", "GOSI Monthly Contribution Register / Liability", "SA_GOSI_REGISTER",
                "Monthly, due within the first 15 days of the following month (paid via SADAD): employee and employer "
                "shares by branch and employee — annuities, SANED and occupational hazards.",
                "GOSI Contributions for the Month", ("total_employee_count", "Employees", "number"),
                ("total_contributory_wage", "Total Contributory Wage", "currency"),
                ("total_employee_share", "Employee Share", "currency"),
                ("total_employer_share", "Employer Share", "currency"), ("total_due", "Total GOSI Due", "currency")),
        **month("SA-GOSI-JOINER-LEAVER", "GOSI Joiner / Leaver Notice", "SA_GOSI_JOINER_LEAVER",
                "On event: workers who joined or left in the month and their GOSI registration status — an operational "
                "task, payroll commit does not register a worker.",
                "Joiners and Leavers", ("total_joiners", "Joiners", "number"), ("total_leavers", "Leavers", "number")),
        **month("SA-GOSI-WAGE-AMENDMENT", "GOSI Wage Amendment Record", "SA_GOSI_WAGE_AMENDMENT",
                "On event: each change of the registered contributory wage, effective-dated with the GOSI reference.",
                "Contributory Wage Changes", ("total_amendments", "Wage Amendments", "number"),
                ("total_missing_reference", "Without GOSI Reference", "number")),
        "SA-PAYSLIP": dict(
            name="Payslip", report_type="SA_PAYSLIP", scope="PER_EMPLOYEE",
            description="Every pay run (Arabic / English capable): basic, housing, variable pay, deductions, employee "
                        "GOSI and net pay, plus the employer's GOSI cost.",
            components=[
                ("employer_info", "Employer Information", employer[2] + [
                    ("period_label", "Pay Period", "text", "PAYROLL_RUN", "period_label", None),
                    ("pay_date", "Pay Date", "date", "PAYROLL_RUN", "pay_date", None)]),
                ("employee_info", "Employee Information", [
                    ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
                    ("designation", "Designation", "text", "PAYSLIP_ITEM", "designation", None)]),
                ("earnings", "Earnings", [
                    _col("basic_salary", "Basic Salary", "basic_salary"),
                    _col("housing_allowance", "Housing Allowance", "hra"),
                    _col("other_allowances", "Other Allowances", "special_allowance"),
                    _col("overtime", "Overtime", "overtime"),
                    _col("variable_pay", "Variable Pay", "additional_compensation"),
                    _col("gross_pay", "Gross Pay", "gross_pay")]),
                ("contributions", "GOSI (Employee)", [
                    _col("annuities_employee", "GOSI Annuities (Employee)", "employee_pension"),
                    _col("saned_employee", "SANED Unemployment Insurance (Employee)", "social_security")]),
                ("deductions", "Deductions and Net Pay", [
                    _col("total_deductions", "Total Deductions", "total_deductions"),
                    _col("net_pay", "Net Pay", "net_pay")]),
                ("employer_contributions", "Employer Cost (GOSI)", [
                    _col("annuities_employer", "GOSI Annuities (Employer)", "employer_pension"),
                    _col("saned_employer", "SANED Unemployment Insurance (Employer)", "employer_social_security"),
                    _col("occupational_hazard", "Occupational Hazards (Employer)", "employer_occupational_hazard")]),
            ]),
        "SA-FINAL-SETTLEMENT": dict(
            name="Final Settlement Statement", report_type="SA_FINAL_SETTLEMENT", scope="PER_EMPLOYEE",
            description="On event: salary, leave and end-of-service award from the recorded final settlement — within one "
                        "week of an employer termination, two weeks of a resignation.",
            components=[employer, ("employee_info", "Employee", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None)])]),
    }


def sa_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for Saudi Arabia's 2026 GOSI contributions (Bug 41,
    2026-12-17): month M by the 15th of M+1, a Friday / Saturday moving back to the Thursday (owner decision: within the
    first 15 days). Shown on the GOSI register. WPS has no fixed date in the catalogue, so it has no rows. Draft for
    review."""
    import calendar as _calendar

    from app.modules.payroll import service

    return [("SA_GOSI_REGISTER", f"2026-{m:02d}",
             date(2026, m, _calendar.monthrange(2026, m)[1]).strftime("%B 2026") + " — GOSI contributions",
             service.sa_gosi_due_date(2026, m)) for m in range(1, 13)]


def seed_saudi_arabia(db):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FilingCalendarUpsert

    print("Seeding Saudi Arabia report templates (ZP-SA-ENG-001, Draft)...")
    seeded = _seed_country(db, "SA", "2026", "GOSI", "ZP-SA-ENG-001 v1.0", _sa_templates())
    _seed_country(db, "SA", "2026", "GOSI / MHRSD", "ZP-SA-ENG-001 v1.0", _sa_catalogue_templates())
    rows = sa_filing_calendar_2026()
    for report_type, period_key, period_label, due in rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(jurisdictionCountry="SA", reportType=report_type, reportingYear="2026",
                                     periodKey=period_key, periodLabel=period_label, dueDate=due), actor_id=None)
    print(f"  Saudi Arabia filing calendar: {len(rows)} due dates (Draft, upserted).")
    return seeded


# United Arab Emirates ───────────────────────────────────────────────────────
# engine/countries/uae.py `ae_result`. No income tax. The employee pension, the
# employer cash pension and the end-of-service cost are read from the scalar
# columns; the pension gross share, government support and gratuity figures
# only exist in the snapshot.
_ae = _json("ae_calculation_snapshot.")


def _ae_templates():
    tax_label = "MOHRE Establishment ID"
    contribution_salary = _ae("pension_salary", "Pension Contribution Salary (after cap)", "pension.salary_used")
    employee = [_col("pension_employee", "Pension (Employee)", "employee_pension")]
    pension_employer = [
        _ae("pension_employer_gross", "Pension Gross Share (Employer)", "pension.employer_gross"),
        _ae("government_support", "Government Pension Support (Employer)", "pension.government_support"),
        _col("pension_employer_cash", "Pension Cash after Government Support (Employer)", "employer_pension"),
    ]
    end_of_service = _col("end_of_service", "End-of-Service Cost (Employer)", "employer_payroll_tax")
    gratuity_liability = {"AE-GRATUITY-LIABILITY": dict(
        name="United Arab Emirates gratuity liability", report_type="AE_GRATUITY_LIABILITY", scope="AGGREGATE",
        description="Per-employee end-of-service position for one run: completed service, entitlement to date, "
                    "this period's accrual (traditional gratuity) or savings-scheme subscription. Employer cost, "
                    "never an employee deduction.",
        components=[
            _employer(tax_label),
            (_EMPLOYEE[0], _EMPLOYEE[1], _EMPLOYEE[2] + [
                _ae("eos_regime", "End-of-Service Regime", "inputs.eos_regime", "text"),
                _ae("service_years", "Completed Service (years)", "end_of_service.service_years", "text"),
                _ae("entitlement_days", "Gratuity Entitlement (days)", "end_of_service.entitlement_days", "text"),
                _ae("unpaid_absence_days", "Unpaid Absence Excluded (days)", "end_of_service.unpaid_absence_days",
                    "text"),
            ]),
            ("earnings", "Wage Bases", [_ae("basic_wage", "Basic Wage", "wages.basic_wage"),
                                        _ae("total_wage", "Total Wage", "wages.total_wage")]),
            ("employer_contributions", "End-of-Service (Employer)", [
                _ae("gratuity_entitlement", "Gratuity Entitlement to Date (Employer)", "end_of_service.entitlement"),
                _ae("gratuity_accrual", "Gratuity Accrual this Period (Employer)", "end_of_service.accrual"),
                _ae("savings_subscription", "Savings Scheme Subscription (Employer)", "end_of_service.subscription"),
                end_of_service,
            ]),
        ])}
    return {
        **_register("AE", "United Arab Emirates", tax_label,
                    earnings=[_ae("basic_wage", "Basic Wage", "wages.basic_wage"),
                              _ae("total_wage", "Total Wage", "wages.total_wage"), contribution_salary],
                    deductions=employee + [_ae("unpaid_leave", "Unpaid Leave Deduction",
                                               "wages.unpaid_leave_deduction")],
                    employer_cost=pension_employer + [end_of_service],
                    employee_extra=[_ae("nationality", "Nationality Category", "inputs.nationality_category", "text"),
                                    _ae("pension_scheme", "Pension Scheme", "inputs.pension_scheme", "text")]),
        **_run_summary("AE", "PENSION-SUMMARY", "United Arab Emirates pension contribution summary",
                       "AE_PENSION_SUMMARY",
                       "Run totals of the pension contribution salary and the employee, employer, government-support "
                       "and employer-cash shares (GPSSA / ADPF) to reconcile against the monthly pension payment.",
                       tax_label, earnings=[contribution_salary], contributions=employee,
                       employer_cost=pension_employer),
        **gratuity_liability,
    }


def _ae_form_templates():
    """NZ / IE / HK / AE forms P5 (2027-01-01): the UAE Category A + B forms of the 2026 specimen pack, each with its own
    generator (generate_ae_*). Employer-level boxes only (the Belgium pattern)."""
    def total(key, label, column="gross_pay", field_type="currency"):
        return (key, label, field_type, "PAYSLIP_ITEM", column, None)

    return {
        "AE-GPSSA-PENSION": dict(
            name="Pension contributions (GPSSA / ADPF)", report_type="AE_GPSSA_PENSION", scope="AGGREGATE",
            description="Monthly, for UAE and GCC nationals: contribution salary, the employee, employer and State "
                        "shares, joiners and leavers to report to the fund, and the payment recorded.",
            components=[_BE_FORM_EMPLOYER, ("totals", "Pension Contributions", [
                total("total_salary", "Contribution Salary"),
                total("total_employee", "Employee Share", "employee_pension"),
                total("total_employer", "Employer Share Paid", "employer_pension"),
                total("total_state", "State Share"), total("total_due", "Total to Pay")])]),
        "AE-HEALTH-REGISTER": dict(
            name="Health insurance register", report_type="AE_HEALTH_REGISTER", scope="AGGREGATE",
            description="At the end of a month, per emirate: each employee's insurer, policy and member numbers, "
                        "cover dates, dependants and annual premium (report-only; no pay effect).",
            components=[_BE_FORM_EMPLOYER, ("totals", "Health Insurance", [
                total("employee_count", "Employees", field_type="number"),
                total("total_premium", "Annual Premiums")])]),
    }


def ae_form_calendar_2026():
    """UAE pension contributions for each month of 2026, due the 15th of the next month."""
    from app.modules.payroll import service

    return [("AE_GPSSA_PENSION", f"2026-{m:02d}", date(2026, m, 1).strftime("%B %Y"), service.ae_gpssa_due_date(2026, m))
            for m in range(1, 13)]


def seed_united_arab_emirates(db):
    """The two UAE Category A + B forms of the 2026 specimen pack (NZ / IE / HK / AE forms P5-P6, 2027-01-01), Draft,
    and the pension due dates. The earlier register, pension summary and gratuity liability (_ae_templates) are no
    longer seeded; their code stays so reports already generated still open."""
    print("Seeding United Arab Emirates statutory forms (2026 specimen pack, Categories A and B; Draft)...")
    seeded = _seed_country(db, "AE", "2026", "GPSSA / ADPF / emirate health authorities",
                           "UAE specimen pack 2026, Categories A and B", _ae_form_templates())
    _seed_calendar(db, "AE", ae_form_calendar_2026(), "2026")
    return seeded


# Spain ──────────────────────────────────────────────────────────────────────
# engine/countries/spain.py `es_result`. IRPF, the employee Social Security total
# (incl. solidarity), employer Social Security, AT/EP and the short-contract
# surcharge are read from the scalar columns; bases, per-family lines and the
# solidarity tranches only exist in the snapshot.
_es = _json("es_calculation_snapshot.")
_ES_FAMILY_LABELS = (("common_contingencies", "Common Contingencies"), ("mei", "MEI"),
                     ("unemployment", "Unemployment"), ("training", "Training"), ("overtime", "Overtime Contribution"))


def _es_templates():
    tax_label = "NIF"
    bases = [_es("common_base", "Common-Contingency Base", "bases.common"),
             _es("at_ep_base", "AT/EP Base", "bases.at_ep"),
             _es("excess_over_maximum", "Remuneration above the Maximum Base", "bases.excess_over_maximum")]
    employee_ss = _col("social_security", "Social Security (Employee, incl. solidarity)", "social_security")
    irpf = _col("irpf", "IRPF Withheld", "tds")
    employer = [_col("employer_social_security", "Social Security (Employer, incl. solidarity)",
                     "employer_social_security"),
                _col("at_ep", "AT/EP (Employer)", "employer_occupational_hazard"),
                _col("short_contract_surcharge", "Short-Contract Surcharge (Employer)", "employer_payroll_tax")]
    family_employee = [_es(f"{f}_employee", f"{label} (Employee)", f"social_security.lines[family={f}].employee")
                       for f, label in _ES_FAMILY_LABELS]
    family_employer = [_es(f"{f}_employer", f"{label} (Employer)", f"social_security.lines[family={f}].employer")
                       for f, label in _ES_FAMILY_LABELS + (("fogasa", "FOGASA"),)]
    return {
        **_register("ES", "Spain", tax_label, earnings=bases, deductions=[employee_ss, irpf], employer_cost=employer,
                    employee_extra=[_es("contract_type", "Contract Type", "inputs.contract_type", "text"),
                                    _es("contribution_group", "Contribution Group", "inputs.contribution_group",
                                        "text")]),
        **_run_summary("ES", "SS-SUMMARY", "Spain Social Security summary", "ES_SS_SUMMARY",
                       "Run totals of the contribution bases and each Social Security family (employee and employer "
                       "shares), the solidarity contribution, AT/EP and the short-contract surcharge, to reconcile "
                       "against the TGSS liquidation (RLC). Not a SILTRA / SLD file.",
                       tax_label, earnings=bases,
                       contributions=family_employee + [_es("solidarity_employee", "Solidarity Contribution (Employee)",
                                                            "solidarity.employee_total")],
                       employer_cost=family_employer + [_es("solidarity_employer", "Solidarity Contribution (Employer)",
                                                            "solidarity.employer_total")] + employer[1:]),
        **_run_summary("ES", "IRPF-SUMMARY", "Spain IRPF withholding summary", "ES_IRPF_SUMMARY",
                       "Run totals of gross pay and IRPF withheld, as the working figures for the employer's "
                       "Modelo 111 self-assessment. Not an AEAT filing file.",
                       tax_label, tax=[irpf]),
    }


def seed_spain(db):
    print("Seeding Spain report templates (ZP-ES-ENG-001, Draft)...")
    return _seed_country(db, "ES", "2026", "TGSS / AEAT", "ZP-ES-ENG-001 v1.0", _es_templates())


# Switzerland ─────────────────────────────────────────────────────────────────
# The Lohnausweis keeps its own dedicated template (CH-LOHNAUSWEIS, Ziffern 1-15); these are the catalogue's ELM-domain
# reports (Bugs 42/43, 2026-12-17). Totals columns are placeholders the generator fills, the same convention as the
# Dominican Republic. Not built: statistics / other ELM receivers (feature-gated in the catalogue).

def _ch_catalogue_templates():
    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_uid", "UID (CHE-)", "text", "EMPLOYER_PROFILE", "tax_no", None),
    ])

    def placeholders(*fields):
        return [(k, label, kind, "PAYSLIP_ITEM", "gross_pay", None) for k, label, kind in fields]

    def form(key, name, report_type, description, totals_label, *totals):
        return {key: dict(name=name, report_type=report_type, scope="AGGREGATE", description=description,
                          components=[employer, ("totals", totals_label, placeholders(*totals))])}

    return {
        **form("CH-QST-DECLARATION", "QST (Tax-at-Source) Declaration per Canton", "CH_QST_DECLARATION",
               "Monthly (or the canton's annual model), only for employees subject to tax at source: QST withheld per "
               "canton with the tariff code and version, corrections linked to the original month, and each canton's "
               "ELM acknowledgement.",
               "Source Tax for the Month", ("total_cantons", "Cantons", "number"),
               ("total_employee_count", "Employees Subject to QST", "number"),
               ("total_qst_withheld", "Total QST Withheld", "currency")),
        **form("CH-AHV-FAK-ANNUAL", "AHV / FAK Compensation-Office Report", "CH_AHV_FAK_ANNUAL",
               "Annual compensation-office output: AHV / IV / EO / ALV employee and employer contributions per "
               "compensation office, FAK contributions and family allowances per fund, with the ELM status.",
               "AHV / FAK for the Year", ("total_employee_count", "Employees", "number"),
               ("total_ahv_employee", "AHV / IV / EO / ALV (Employee)", "currency"),
               ("total_ahv_employer", "AHV / IV / EO / ALV (Employer)", "currency"),
               ("total_fak_contributions", "FAK Contributions", "currency"),
               ("total_family_allowances", "Family Allowances Paid", "currency")),
        **form("CH-UVG-KTG-ANNUAL", "UVG / KTG Accident and Sickness Insurance Report", "CH_UVG_KTG_ANNUAL",
               "Conditional, insurer-facing: UVG and KTG premiums per insurer, only once the insurer's policy receiver "
               "is mapped; employees without a mapped policy are listed as unmapped.",
               "UVG / KTG for the Year", ("total_uvg_employee", "UVG (Employee)", "currency"),
               ("total_uvg_employer", "UVG (Employer)", "currency"), ("total_ktg_employee", "KTG (Employee)", "currency"),
               ("total_ktg_employer", "KTG (Employer)", "currency"),
               ("total_unmapped", "Employees Without a Mapped Insurer", "number")),
    }


def ch_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for Switzerland's 2026 deadlines (Bug 43, 2026-12-17; owner
    decision): the QST declaration for month M within 30 days after the month ends, and the AHV / FAK annual wage
    statement by 30 January 2027. Weekend dates move to the Monday. Draft for review — cantons with an annual QST
    model, and public holidays, are not modelled."""
    import calendar as _calendar

    from app.modules.payroll import service

    rows = [("CH_QST_DECLARATION", f"2026-{m:02d}",
             date(2026, m, _calendar.monthrange(2026, m)[1]).strftime("%B 2026") + " - QST declaration",
             service.ch_qst_due_date(2026, m)) for m in range(1, 13)]
    rows.append(("CH_AHV_FAK_ANNUAL", "ANNUAL", "Calendar year 2026 - AHV / FAK annual wage statement",
                 service.ch_ahv_annual_due_date(2026)))
    return rows


def seed_switzerland(db):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FilingCalendarUpsert

    print("Seeding Switzerland QST / AHV-FAK / UVG-KTG report templates (Draft)...")
    seeded = _seed_country(db, "CH", "2026", "Cantonal tax offices / compensation offices", "ZP-CH-ENG-001 v1.0",
                           _ch_catalogue_templates())
    rows = ch_filing_calendar_2026()
    for report_type, period_key, period_label, due in rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(jurisdictionCountry="CH", reportType=report_type, reportingYear="2026",
                                     periodKey=period_key, periodLabel=period_label, dueDate=due), actor_id=None)
    print(f"  Switzerland filing calendar: {len(rows)} due dates (Draft, upserted).")
    return seeded


# ── India: Forms 122 / 123 / 124 / 130 / 138 + filing calendar ─────────────
# Every value is computed by the backend generator (service.generate_india_form_*)
# and matched to a field by its field_key; the source columns below are the
# schema's required placeholders. Super Admin can relabel, reorder or hide a
# field, never change the figure.

_IN_SOURCE_RULES = "Income-tax Act 2025; Income-tax Rules 2026 (G.S.R. 198(E), 20 March 2026)"


def _in_catalogue_templates():
    employer_fields = [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_tax_no", "TAN", "text", "EMPLOYER_PROFILE", "tax_no", None),
        ("employer_pan", "Employer PAN", "text", "EMPLOYER_PROFILE", "tax_no", None),
        ("employer_address", "Employer Address", "text", "EMPLOYER_PROFILE", "name", None),
    ]
    employer = ("employer_info", "Employer Information", employer_fields)
    # The person responsible for deducting tax signs Forms 130 / 123 / 138
    # (Company Compliance → tax identifiers; blank until entered).
    signatory = [
        ("signatory_name", "Authorised Signatory", "text", "EMPLOYER_PROFILE", "name", None),
        ("signatory_designation", "Signatory Designation", "text", "EMPLOYER_PROFILE", "name", None),
        ("signatory_place", "Place", "text", "EMPLOYER_PROFILE", "name", None),
    ]

    def employer_with(*extra):
        return ("employer_info", "Employer Information", employer_fields + list(extra))
    employee_fields = [
        ("employee_name", "Employee Name", "text", "PAYSLIP_ITEM", "employee_name", None),
        ("employee_pan", "PAN (masked)", "text", "PAYSLIP_ITEM", "pan", None),
        ("employee_code", "Employee ID", "text", "PAYSLIP_ITEM", "employee_name", None),
        ("designation", "Designation", "text", "PAYSLIP_ITEM", "employee_name", None),
        ("employee_address", "Employee Address", "text", "PAYSLIP_ITEM", "employee_name", None),
        ("tax_year", "Tax Year", "text", "EMPLOYER_PROFILE", "name", None),
    ]
    employee = ("employee_info", "Employee Information", employee_fields)

    def employee_with(*extra):
        return ("employee_info", "Employee Information", employee_fields + list(extra))
    return [
        dict(template_key="IN-FORM-130", name="Salary TDS Certificate (Form 130)", report_type="FORM_130",
             document_scope="PER_EMPLOYEE",
             description="Annual salary TDS certificate for one employee and tax year (successor to Form 16): "
                         "month-by-month TDS from finalized payroll, the challans that deposited it, and the "
                         "salary and tax computation. Due by 15 June after the tax year. Internal working copy - "
                         "Part A is downloaded from TRACES.",
             components=[
                 employer_with(("cit_tds_address", "CIT (TDS) Address", "text", "EMPLOYER_PROFILE", "name", None),
                               *signatory),
                 employee_with(
                     ("certificate_no", "Certificate No.", "text", "EMPLOYER_PROFILE", "name", None),
                     ("period_with_employer", "Period with Employer", "text", "EMPLOYER_PROFILE", "name", None),
                 ),
                 ("earnings", "Salary", [
                     ("gross_pay", "Gross Salary Paid", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                 ]),
                 ("tax", "Tax Deducted", [
                     ("tds", "Total TDS Deducted", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("surcharge", "of which Surcharge", "currency", "PAYSLIP_ITEM", "surcharge", None),
                     ("cess", "of which Health & Education Cess", "currency", "PAYSLIP_ITEM", "cess", None),
                     ("tds_deposited", "TDS Deposited (challans)", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("tds_deposited_in_words", "TDS Deposited (in words)", "text", "PAYSLIP_ITEM", "employee_name", None),
                 ]),
                 ("part_b", "Part B - Salary and Tax Computation", [
                     ("tax_regime", "Tax Regime", "text", "PAYSLIP_ITEM", "employee_name", None),
                     ("standard_deduction", "Standard Deduction", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("taxable_income", "Total Taxable Income", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("annual_tax", "Tax on Total Income (after rebate)", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("rebate_87a", "Rebate", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("total_tax_liability", "Total Tax incl. Surcharge and Cess", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("gross_salary_total", "1(d) Gross Salary (incl. perquisites)", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("income_under_salaries", "6 Income under the head Salaries", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("gross_total_income", "8 Gross Total Income", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("chapter_via_total", "9 Deductions under Chapter VI-A", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("tax_payable", "14 Tax Payable", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("net_tax_payable", "16 Net Tax Payable", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("tds_per_part_a", "17 Tax Deducted at Source (Part A)", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("tax_payable_or_refundable", "18 Tax Payable / (Refundable)", "currency", "PAYSLIP_ITEM", "tds", None),
                 ]),
                 ("ytd", "Year-to-Date", [
                     ("tds_ytd", "TDS (Year-to-Date)", "currency", "PAYSLIP_ITEM", "tds", None),
                 ]),
             ]),
        dict(template_key="IN-FORM-138", name="Quarterly Salary TDS Statement (Form 138)", report_type="FORM_138",
             document_scope="AGGREGATE",
             description="Quarterly salary TDS statement (successor to Form 24Q): a deductee row per finalized "
                         "payslip, employer totals, the challans deposited and a reconciliation; Q4 adds the annual "
                         "salary annexure. Due 31 Jul / 31 Oct / 31 Jan / 31 May. Internal working copy - file "
                         "through the Income Tax Department's utility.",
             components=[
                 ("employer_info", "Deductor Information", [
                     ("employer_name", "Name of Deductor", "text", "EMPLOYER_PROFILE", "name", None),
                     ("employer_tax_no", "TAN", "text", "EMPLOYER_PROFILE", "tax_no", None),
                     ("employer_pan", "PAN", "text", "EMPLOYER_PROFILE", "tax_no", None),
                     ("employer_address", "Address", "text", "EMPLOYER_PROFILE", "name", None),
                     ("deductor_category", "Category of Deductor", "text", "EMPLOYER_PROFILE", "name", None),
                     *signatory,
                 ]),
                 ("tax", "Tax", [
                     ("total_amount_paid", "Total Amount Paid", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                     ("total_tds", "Total TDS Deducted", "currency", "PAYSLIP_ITEM", "tds", "SUM_RUN"),
                     ("total_surcharge", "of which Surcharge", "currency", "PAYSLIP_ITEM", "surcharge", "SUM_RUN"),
                     ("total_cess", "of which Cess", "currency", "PAYSLIP_ITEM", "cess", "SUM_RUN"),
                     ("deductee_count", "Number of Deductees", "number", "PAYSLIP_ITEM", "tds", None),
                 ]),
                 ("reconciliation", "Deposits and Reconciliation", [
                     ("total_deposited", "TDS Deposited (challans)", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("total_outstanding", "Not Yet Deposited", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("interest_fee_paid", "Interest / Late Fee Paid", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("match_status", "Reconciliation Status", "text", "PAYSLIP_ITEM", "employee_name", None),
                 ]),
             ]),
        dict(template_key="IN-FORM-123", name="Employer Perquisite Statement (Form 123)", report_type="FORM_123",
             document_scope="PER_EMPLOYEE",
             description="Perquisites and profits in lieu of salary for one employee and tax year, from the "
                         "employer's issued valuations; states when there are none, only exempt ones, or valuations "
                         "still pending.",
             components=[
                 employer_with(*signatory), employee,
                 ("benefits", "Perquisites & Benefits", [
                     ("salary_excluding_perquisites", "Salary Paid (excluding perquisites)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_perquisites_chargeable", "Value of Perquisites (chargeable)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("profits_in_lieu", "Profits in Lieu of Salary", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_gross_salary", "Total Gross Salary", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_value_as_per_rules", "Total Value as per Rules", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_amount_recovered", "Total Recovered from Employee", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_taxable_value", "Total Taxable Value", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_exempt_value", "Total Exempt Value", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("benefit_state", "Status", "text", "PAYSLIP_ITEM", "employee_name", None),
                 ]),
             ]),
        dict(template_key="IN-FORM-122", name="Employee Salary TDS Particulars (Form 122)", report_type="FORM_122",
             document_scope="PER_EMPLOYEE",
             description="The employee's approved declaration of salary from a previous employer, TDS already "
                         "deducted, other income and house-property loss, with its version and regime.",
             components=[
                 employer,
                 employee_with(
                     ("date_of_joining", "Date of Joining", "text", "PAYSLIP_ITEM", "employee_name", None),
                     ("declaration_date", "Date of Declaration", "text", "PAYSLIP_ITEM", "employee_name", None),
                     ("uan", "UAN", "text", "PAYSLIP_ITEM", "employee_name", None),
                 ),
                 ("declaration", "Declared Particulars", [
                     ("prior_employer_salary", "Salary from Previous Employer", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("prior_employer_tds", "TDS by Previous Employer", "currency", "PAYSLIP_ITEM", "tds", None),
                     ("other_income", "Other Income", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("house_property_loss", "Loss from House Property", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("net_other_income", "Net Amount Used for TDS", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("declaration_version", "Declaration Version", "number", "PAYSLIP_ITEM", "tds", None),
                     ("tax_regime", "Tax Regime", "text", "PAYSLIP_ITEM", "employee_name", None),
                 ]),
                 ("previous_employer", "Previous Employer", [
                     ("prev_employer_name", "Name", "text", "PAYSLIP_ITEM", "employee_name", None),
                     ("prev_employer_tan", "TAN", "text", "PAYSLIP_ITEM", "employee_name", None),
                     ("prev_employer_address", "Address", "text", "PAYSLIP_ITEM", "employee_name", None),
                     ("prev_employment_period", "Period of Employment", "text", "PAYSLIP_ITEM", "employee_name", None),
                 ]),
                 ("income_details", "Income and Tax Details from Previous Employer", [
                     ("prev_gross_salary", "Gross Salary", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("income_chargeable_salaries", "Income Chargeable under Salaries (used for TDS)", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("prior_employer_tds", "Tax Deducted by Previous Employer", "currency", "PAYSLIP_ITEM", "tds", None),
                 ]),
             ]),
        dict(template_key="IN-FORM-124", name="Employee Salary TDS Claims & Evidence (Form 124)", report_type="FORM_124",
             document_scope="PER_EMPLOYEE",
             description="Every deduction / exemption claim of the tax year with its evidence, status, amount claimed "
                         "and amount accepted; claims reduce TDS only under the old regime.",
             components=[
                 employer, employee,
                 ("claims", "Claims & Evidence", [
                     ("total_claimed", "Total Claimed", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_approved_claims", "Total Accepted", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("total_chapter_via", "Total Chapter VI-A Declared", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("landlord_name", "Name of Landlord", "text", "PAYSLIP_ITEM", "employee_name", None),
                     ("landlord_pan", "PAN of Landlord (masked)", "text", "PAYSLIP_ITEM", "employee_name", None),
                     ("monthly_rent", "Rent per Month", "currency", "PAYSLIP_ITEM", "gross_pay", None),
                     ("tax_regime", "Tax Regime", "text", "PAYSLIP_ITEM", "employee_name", None),
                 ]),
             ]),
    ]


# Official sources behind the India due dates. Seeded as unreviewed source
# records; a Super Admin reviews them before activating the calendar rows.
_IN_CALENDAR_SOURCES = {
    "IN_TDS_DEPOSIT": ("CBDT", "Income-tax Rules 2026, rule 218 - time and mode of payment of tax deducted (FAQ: "
                               "same timelines as old rule 30)", "Rule 218",
                       "https://www.incometaxindia.gov.in/tax-calendar"),
    "FORM_138": ("CBDT", "Income-tax Rules 2026, rule 219 - quarterly statement of TDS on salary (Form 138, "
                         "successor to Form 24Q)", "Form 138",
                 "https://www.incometaxindia.gov.in/documents/d/guest/fn-138"),
    "FORM_130": ("CBDT", "Income-tax Rules 2026, rule 215 - certificate of TDS on salary (Form 130, successor to "
                         "Form 16)", "Form 130", "https://www.incometaxindia.gov.in/tax-calendar"),
}


# UK / Canada reports Phase 5 (2026-12-18): the P11D / Class 1A dates and the Canada remittance and slip dates, each
# linked to the official page that states it. Pages that could not be read when seeding (CRA T4 filing page, Revenu
# Québec) are marked "pending verification" for the Super Admin who activates the row.
_UK_CA_CALENDAR_SOURCES = {
    ("UK", "UK_P11D"): ("HMRC", "Expenses and benefits for employers: deadlines (P11D, P11D(b), Class 1A)", "P11D(b)",
                        "https://www.gov.uk/employer-reporting-expenses-benefits/deadlines", True),
    ("CA", "PD7A"): ("CRA", "When to remit (pay) source deductions - regular remitters: the 15th of the next month",
                     "PD7A", "https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/"
                             "remitting-source-deductions/how-when-remit-due-dates.html", True),
    ("CA", "T4"): ("CRA", "T4 - Information for employers (filing deadline)", "T4",
                   "https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/"
                   "completing-filing-information-returns/t4-information-employers.html", False),
    ("CA", "CA_T4_SUMMARY"): ("CRA", "T4 - Information for employers (filing deadline)", "T4 Summary",
                              "https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/"
                              "completing-filing-information-returns/t4-information-employers.html", False),
    ("CA", "RL1"): ("Revenu Québec", "RL-1 slips and RLZ-1.S summary (filing deadline)", "RL-1",
                    "https://www.revenuquebec.ca/en/businesses/rl-slips-and-summaries/", False),
    # Canada specimen pack (2026-12-22).
    ("CA", "CA_RL1_SUMMARY"): ("Revenu Québec", "RL-1 slips and RLZ-1.S summary (filing deadline)", "RLZ-1.S",
                               "https://www.revenuquebec.ca/en/businesses/rl-slips-and-summaries/", False),
    ("CA", "CA_RQ_RETURN"): ("Revenu Québec", "Source deductions and employer contributions: remittance due dates",
                             "TPZ-1015.R.14",
                             "https://www.revenuquebec.ca/en/businesses/source-deductions-and-employer-contributions/",
                             False),
    ("CA", "CA_T4A"): ("CRA", "T4A - Information for payers (filing deadline)", "T4A",
                       "https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/"
                       "completing-filing-information-returns/t4a-information-payers.html", False),
    ("CA", "CA_T4A_SUMMARY"): ("CRA", "T4A - Information for payers (filing deadline)", "T4A Summary",
                               "https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/"
                               "completing-filing-information-returns/t4a-information-payers.html", False),
}

_PENDING_VERIFICATION = ("Pending verification against the official page (it could not be read when seeding): last day "
                         "of February, moved to the next business day when that is a weekend.")


def uk_ca_extra_calendar_rows():
    """dict rows for FilingCalendarUpsert: UK P11D / P11D(b) for 2026-27 (6 July 2027, Class 1A paid by 22 July) and
    Canada 2026: PD7A for each month (regular remitter, the 15th of the next month; a weekend moves to the next
    business day, as the CRA accepts payment then), T4 / T4 Summary and RL-1 (last day of February 2027 - a Sunday,
    so 1 March). ROE (within 5 days of the interruption) and FPS (each payday) have no fixed date."""
    from app.modules.payroll import ca_reports, service

    rows = [dict(country="UK", reportingYear="2026-27", reportType="UK_P11D", periodKey="ANNUAL",
                 periodLabel="Tax year 2026-27 - P11D and P11D(b)", dueDate=date(2027, 7, 6),
                 paymentDueDate=date(2027, 7, 22),
                 variation="Class 1A NICs: pay by 22 July electronically (19 July by cheque).")]
    for month in range(1, 13):
        rows.append(dict(country="CA", reportingYear="2026", reportType="PD7A", periodKey=f"2026-{month:02d}",
                         periodLabel=date(2026, month, 1).strftime("%B %Y") + " - source deductions",
                         dueDate=ca_reports.remittance_due_date(2026, month),
                         variation="Regular (monthly) remitter. Quarterly and accelerated remitters have other dates."))
    slips_due = service.ca_t4_summary_due_date(2026)
    for report_type, label in (("T4", "T4 slips for 2026"), ("CA_T4_SUMMARY", "T4 Summary for 2026"),
                               ("RL1", "RL-1 slips and RLZ-1.S summary for 2026"),
                               ("CA_RL1_SUMMARY", "RL-1 Summary (RLZ-1.S) for 2026"),
                               ("CA_T4A", "T4A slips for 2026"), ("CA_T4A_SUMMARY", "T4A Summary for 2026")):
        rows.append(dict(country="CA", reportingYear="2026", reportType=report_type, periodKey="ANNUAL",
                         periodLabel=label, dueDate=slips_due, variation=_PENDING_VERIFICATION))
    # Revenu Québec, regular (monthly) remitter: the 15th of the next month, like the CRA (specimen 2026-12-22).
    for month in range(1, 13):
        rows.append(dict(country="CA", reportingYear="2026", reportType="CA_RQ_RETURN", periodKey=f"2026-{month:02d}",
                         periodLabel=date(2026, month, 1).strftime("%B %Y") + " - Revenu Québec source deductions",
                         dueDate=ca_reports.remittance_due_date(2026, month),
                         variation="Pending verification against the Revenu Québec page: regular (monthly) "
                                   "remitter, the 15th of the next month, moved to the next business day at a weekend."))
    return rows


def _calendar_source_artifact(db, country, report_type):
    from app.modules.payroll.models import SourceArtifact

    agency, title, form_number, url, _verified = _UK_CA_CALENDAR_SOURCES[(country, report_type)]
    row = db.query(SourceArtifact).filter(SourceArtifact.title == title).first()
    if row is None:
        row = SourceArtifact(agency=agency, title=title, form_number=form_number, source_url=url)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row.id


_AU_CALENDAR_SOURCES = {
    "AU_BAS": ("ATO", "Due dates for lodging and paying your BAS", "BAS",
               "https://www.ato.gov.au/businesses-and-organisations/preparing-lodging-and-paying/"
               "business-activity-statements-bas/due-dates-for-lodging-and-paying-your-bas"),
    "AU_STP_FINALISATION": ("ATO", "Single Touch Payroll - finalising STP data", "STP finalisation",
                            "https://www.ato.gov.au/businesses-and-organisations/hiring-and-paying-your-workers/"
                            "single-touch-payroll/finalising-stp-data"),
    "AU_PAYROLL_TAX_RETURN": ("Revenue NSW", "Payroll tax - lodge and pay", "Payroll tax return (NSW)",
                              "https://www.revenue.nsw.gov.au/taxes-duties-levies-royalties/payroll-tax"),
}


def au_calendar_rows():
    """dict rows for FilingCalendarUpsert, Australia 2026-27: the quarterly BAS (28 Oct, 28 Feb, 28 Apr, 28 Jul,
    moved to the next business day at a weekend), the STP Finalisation (14 July 2027) and NSW payroll tax (monthly
    return by the 7th of the next month, the June return replaced by the annual reconciliation by 28 July). Each is
    pending verification against its official page, which could not be read when seeding. Payday Super is due 7
    business days after each payday and has no fixed date; other states' payroll-tax dates are not seeded."""
    from app.modules.payroll import au_reports

    pending = "Pending verification against the official page. "
    rows = []
    for quarter in range(1, 5):
        span = au_reports.bas_period("2026-27", "QUARTERLY", quarter)
        rows.append(dict(country="AU", reportingYear="2026-27", reportType="AU_BAS", periodKey=span["key"],
                         periodLabel=span["label"] + " - BAS PAYG withholding", dueDate=span["dueDate"],
                         variation=pending + "Quarterly withholder; monthly withholders lodge by the 21st of the next "
                                             "month. A weekend moves the date to the next business day."))
    rows.append(dict(country="AU", reportingYear="2026-27", reportType="AU_STP_FINALISATION", periodKey="ANNUAL",
                     periodLabel="2026-27 - STP finalisation", dueDate=au_reports.finalisation_due_date("2026-27"),
                     variation=pending + "14 July after the financial year (closely held payees: 30 September)."))
    for n in range(1, 12):
        span = au_reports.bas_period("2026-27", "MONTHLY", n)
        end = span["end"]
        due = au_reports._next_business_day(date(end.year + (end.month == 12), end.month % 12 + 1, 7))
        rows.append(dict(country="AU", state="NSW", reportingYear="2026-27", reportType="AU_PAYROLL_TAX_RETURN",
                         periodKey=span["key"], periodLabel=span["label"] + " - NSW payroll tax", dueDate=due,
                         variation=pending + "Monthly return and payment by the 7th of the next month."))
    rows.append(dict(country="AU", state="NSW", reportingYear="2026-27", reportType="AU_PAYROLL_TAX_RETURN",
                     periodKey="ANNUAL", periodLabel="2026-27 - NSW payroll tax annual reconciliation",
                     dueDate=au_reports._next_business_day(date(2027, 7, 28)),
                     variation=pending + "The annual reconciliation replaces the June monthly return."))
    return rows


def seed_au_calendar(db):
    from app.modules.payroll import service
    from app.modules.payroll.models import SourceArtifact
    from app.modules.payroll.schemas import FilingCalendarUpsert

    rows = au_calendar_rows()
    for row in rows:
        row = dict(row)
        country, state = row.pop("country"), row.pop("state", None)
        agency, title, form_number, url = _AU_CALENDAR_SOURCES[row["reportType"]]
        source = db.query(SourceArtifact).filter(SourceArtifact.title == title).first()
        if source is None:
            source = SourceArtifact(agency=agency, title=title, form_number=form_number, source_url=url)
            db.add(source)
            db.commit()
            db.refresh(source)
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(jurisdictionCountry=country, jurisdictionState=state, **row,
                                     sourceDocumentId=source.id), actor_id=None)
    print(f"  seeded {len(rows)} Australia due dates (each with its source, pending verification).")


def seed_australia(db):
    """Australia statutory reports, Categories A and B of the 2026-27 specimen pack (Australia reports P1-P6,
    2026-12-24): STP Pay Event, BAS PAYG withholding, SuperStream, the 8 state payroll-tax returns, Payday Super,
    SG charge exceptions, STP Update Event and Finalisation, income statement and TFN declaration (all Draft), and
    their due dates."""
    print("Seeding Australia STP (Single Touch Payroll) pay-event submission, aggregate...")
    _seed_template(
        db, template_key="AU-STP", name="Single Touch Payroll (STP) Pay Event", report_type="STP",
        country="AU", reporting_year="2026-27", document_scope="AGGREGATE",
        # Australia reports P1 (2026-12-24, specimen page 5): generated by service.generate_au_stp_pay_event,
        # which fills each field by its key (the mapped columns below are documentation). Qualifying earnings
        # YTD comes from the Payday Super liabilities, so it is reported now. An Active v1.0 is not changed:
        # this definition is seeded as the next version in Draft.
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_abn", "Australian Business Number (ABN)", "text", "EMPLOYER_PROFILE", "au_abn", None),
                ("bms_id", "Software / BMS ID", "text", "EMPLOYER_PROFILE", "au_bms_id", None),
            ]),
            ("pay_event", "Pay Event", [
                ("pay_date", "Pay Date", "text", "PAYROLL_RUN", "pay_date", None),
                ("payees", "Payees Included", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("pay_events_ytd", "Pay Events This Financial Year", "number", "PAYSLIP_ITEM", "gross_pay", None),
                ("gross_this_event", "Gross Payments (this pay event)", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_RUN"),
                ("payg_this_event", "PAYG Withholding (this pay event)", "currency", "PAYSLIP_ITEM", "tds", "SUM_RUN"),
                ("sg_this_event", "Super Liability (this pay event)", "currency", "PAYSLIP_ITEM", "employer_pension", "SUM_RUN"),
            ]),
            ("ytd", "Payee Amounts - Year to Date (all payees)", [
                ("gross_ytd", "Gross YTD", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                ("payg_ytd", "PAYG YTD", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
                ("super_liability_ytd", "Super Liability YTD", "currency", "PAYSLIP_ITEM", "employer_pension", "SUM_YTD"),
                ("qualifying_earnings_ytd", "Qualifying Earnings YTD", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
            ]),
        ],
    )
    print("Seeding Australia BAS PAYG withholding (W1 / W2), aggregate...")
    _seed_template(
        db, template_key="AU-BAS-PAYG", name="BAS PAYG Withholding (W1 / W2)", report_type="AU_BAS",
        country="AU", reporting_year="2026-27", document_scope="AGGREGATE",
        # Australia reports P2 (2026-12-24, specimen A4): generated by service.generate_au_bas_payg for one month
        # or quarter of the financial year, which fills each field by its key (the mapped columns below are
        # documentation), reconciles to the STP Pay Events and shows the ATO payments recorded.
        components=[
            ("employer_info", "Employer Information", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_abn", "Australian Business Number (ABN)", "text", "EMPLOYER_PROFILE", "au_abn", None),
            ]),
            ("bas", "PAYG Withholding", [
                ("w1", "W1 Total Salary, Wages and Other Payments", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                ("w2", "W2 Amounts Withheld", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
                ("stsl_component", "of which STSL Repayments", "currency", "PAYSLIP_ITEM", "study_loan_deduction", "SUM_YTD"),
                ("paid_to_ato", "Paid to the ATO (recorded)", "currency", "PAYSLIP_ITEM", "tds", None),
            ]),
        ],
    )

    # The 8 states' payroll-tax returns and the SuperStream contribution
    # message are seeded below.

    print("Seeding Australia SuperStream contribution message, aggregate (bespoke generator)...")
    # No components/fields registered — service.generate_au_
    # superstream_report is a bespoke generator (same reasoning as
    # generate_uk_eps) that reads SuperGuaranteeLiability directly,
    # never the generic ReportTemplateComponentField mapping. This
    # template row exists purely to carry status/version/lifecycle —
    # the same minimal-template pattern EPS's own declaration fields
    # already established for data the field-mapper can't reach.
    _seed_template(
        db, template_key="AU-SUPERSTREAM", name="SuperStream Contribution Message", report_type="SUPERSTREAM",
        country="AU", reporting_year="2026-27", document_scope="AGGREGATE", components=[],
    )

    print("Seeding Australia state/territory payroll-tax returns, one per jurisdiction (bespoke generator)...")
    # No components/fields registered — service.generate_au_state_
    # payroll_tax_return is a bespoke generator (same reasoning as
    # SuperStream above) that sums PayslipItem.employer_payroll_tax
    # directly, never the generic field-mapper. One template row per
    # state, matching the document's own AU-NSW-2026-27/AU-VIC-2026-
    # 27/... package-per-state model (§3) — jurisdiction_state scopes
    # generate_au_state_payroll_tax_return to exactly that state.
    for state_code, state_name in [
        ("NSW", "New South Wales"), ("VIC", "Victoria"), ("QLD", "Queensland"), ("WA", "Western Australia"),
        ("SA", "South Australia"), ("TAS", "Tasmania"), ("ACT", "Australian Capital Territory"), ("NT", "Northern Territory"),
    ]:
        _seed_template(
            db, template_key=f"AU-PAYROLL-TAX-{state_code}", name=f"{state_name} Payroll Tax Return",
            report_type="AU_PAYROLL_TAX_RETURN", country="AU", state=state_code,
            reporting_year="2026-27", document_scope="AGGREGATE", components=[],
        )

    _employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_abn", "Australian Business Number (ABN)", "text", "EMPLOYER_PROFILE", "au_abn", None),
    ])
    # Australia reports P3-P5 (2026-12-24, specimen B1, B3, A3, A6, A7, A1): bespoke generators in service.py fill
    # each field by its key (the mapped columns are documentation).
    print("Seeding Australia Payday Super liability and SG charge exceptions, aggregate...")
    _seed_template(
        db, template_key="AU-PAYDAY-SUPER", name="Payday Super Liability Report", report_type="AU_PAYDAY_SUPER",
        country="AU", reporting_year="2026-27", document_scope="AGGREGATE",
        components=[_employer, ("super", "Payday Super", [
            ("sg_total", "Super Guarantee Due", "currency", "PAYSLIP_ITEM", "employer_pension", "SUM_YTD"),
            ("exception_count", "Contributions with an Exception", "number", "PAYSLIP_ITEM", "employer_pension", None),
        ])],
    )
    _seed_template(
        db, template_key="AU-SG-EXCEPTIONS", name="SG Charge Exceptions", report_type="AU_SG_EXCEPTIONS",
        country="AU", reporting_year="2026-27", document_scope="AGGREGATE",
        components=[_employer, ("exceptions", "SG Charge Exceptions", [
            ("exception_count", "Exceptions", "number", "PAYSLIP_ITEM", "employer_pension", None),
            ("shortfall_total", "Shortfall", "currency", "PAYSLIP_ITEM", "employer_pension", "SUM_YTD"),
        ])],
    )
    _ytd = [
        ("payees", "Payees", "number", "PAYSLIP_ITEM", "gross_pay", None),
        ("gross_ytd", "Gross YTD", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
        ("payg_ytd", "PAYG YTD", "currency", "PAYSLIP_ITEM", "tds", "SUM_YTD"),
        ("super_liability_ytd", "Super Liability YTD", "currency", "PAYSLIP_ITEM", "employer_pension", "SUM_YTD"),
    ]
    print("Seeding Australia STP Update Event and STP Finalisation, per financial year...")
    _seed_template(
        db, template_key="AU-STP-UPDATE", name="STP Update Event", report_type="AU_STP_UPDATE",
        country="AU", reporting_year="2026-27", document_scope="AGGREGATE",
        components=[_employer, ("ytd", "Year-to-Date", _ytd)],
    )
    _seed_template(
        db, template_key="AU-STP-FINALISATION", name="STP Finalisation", report_type="AU_STP_FINALISATION",
        country="AU", reporting_year="2026-27", document_scope="AGGREGATE",
        components=[_employer, ("ytd", "Final Year-to-Date", _ytd)],
    )
    print("Seeding Australia income statement and TFN declaration, per employee...")
    _seed_template(
        db, template_key="AU-INCOME-STATEMENT", name="Income Statement", report_type="AU_INCOME_STATEMENT",
        country="AU", reporting_year="2026-27", document_scope="PER_EMPLOYEE", components=[_employer],
    )
    _seed_template(
        db, template_key="AU-TFN-DECLARATION", name="TFN Declaration", report_type="AU_TFN_DECLARATION",
        country="AU", reporting_year="2026-27", document_scope="PER_EMPLOYEE", components=[_employer],
    )

    seed_au_calendar(db)


def seed_uk_ca_calendars(db, countries=("UK", "CA")):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FilingCalendarUpsert

    rows = [row for row in uk_ca_extra_calendar_rows() if row["country"] in countries]
    for row in rows:
        country = row.pop("country")
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(jurisdictionCountry=country, **row,
                                     sourceDocumentId=_calendar_source_artifact(db, country, row["reportType"])),
            actor_id=None)
    print(f"  seeded {len(rows)} UK P11D / Canada due dates (Draft, each with its source).")


def in_filing_calendar_2026():
    """(report_type, period_key, period_label, due_date) for India tax year 2026-27:
    the monthly TDS deposit (rule 218: the 7th of the next month, March by 30 April
    2027), the four Form 138 quarters and the Form 130 certificate (15 June 2027).
    Statutory dates as written - India does not move them for weekends; an
    extension is recorded as an adjusted date with its source. Forms 122 / 123 /
    124 are event-driven and have no due date."""
    from app.modules.payroll import service

    rows = []
    for year, month in [(2026, m) for m in range(4, 13)] + [(2027, m) for m in range(1, 4)]:
        rows.append(("IN_TDS_DEPOSIT", f"{year}-{month:02d}",
                     date(year, month, 1).strftime("%B %Y") + " - TDS deposit",
                     service.india_tds_due_date(year, month)))
    rows += [
        ("FORM_138", "Q1", "April-June", date(2026, 7, 31)),
        ("FORM_138", "Q2", "July-September", date(2026, 10, 31)),
        ("FORM_138", "Q3", "October-December", date(2027, 1, 31)),
        ("FORM_138", "Q4", "January-March", date(2027, 5, 31)),
        ("FORM_130", "ANNUAL", "Tax year 2026-27 - salary TDS certificates", date(2027, 6, 15)),
    ]
    return rows


def _in_source_artifact(db, report_type):
    from app.modules.payroll.models import SourceArtifact

    agency, title, form_number, url = _IN_CALENDAR_SOURCES[report_type]
    row = db.query(SourceArtifact).filter(SourceArtifact.title == title).first()
    if row is None:
        row = SourceArtifact(agency=agency, title=title, form_number=form_number, source_url=url)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row.id


def seed_india(db):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import FilingCalendarUpsert

    print("Seeding India Forms 122/123/124/130/138 report templates (Draft)...")
    templates = {t["template_key"]: {"name": t["name"], "report_type": t["report_type"], "scope": t["document_scope"],
                                     "components": t["components"], "description": t["description"]}
                 for t in _in_catalogue_templates()}
    seeded = _seed_country(db, "IN", "2026-27", "Income Tax Department (CBDT)", _IN_SOURCE_RULES, templates)
    rows = in_filing_calendar_2026()
    for report_type, period_key, period_label, due in rows:
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(jurisdictionCountry="IN", reportType=report_type, reportingYear="2026-27",
                                     periodKey=period_key, periodLabel=period_label, dueDate=due,
                                     sourceDocumentId=_in_source_artifact(db, report_type)), actor_id=None)
    print(f"  India filing calendar: {len(rows)} due dates (Draft, upserted, each linked to its source).")
    return seeded


SEED_COMING_SOON_COUNTRIES = (seed_belgium, seed_france, seed_italy, seed_japan, seed_malaysia, seed_new_zealand,
                              seed_poland, seed_saudi_arabia, seed_united_arab_emirates, seed_spain)


_US_CALENDAR_SOURCES = {
    "941": ("IRS", "About Form 941, Employer's Quarterly Federal Tax Return", "Form 941",
            "https://www.irs.gov/forms-pubs/about-form-941"),
    "940": ("IRS", "About Form 940, Employer's Annual Federal Unemployment (FUTA) Tax Return", "Form 940",
            "https://www.irs.gov/forms-pubs/about-form-940"),
    "W2": ("SSA", "Employer W-2 Filing Instructions & Information", "Form W-2",
           "https://www.ssa.gov/employer/"),
    "W3": ("SSA", "Employer W-2 Filing Instructions & Information", "Form W-3",
           "https://www.ssa.gov/employer/"),
    "US_STATE_WH_RETURN": ("PA Department of Revenue", "Employer withholding", "PA-W3 / state withholding return",
                           "https://www.revenue.pa.gov/TaxTypes/EmployerWithholding/"),
    "US_STATE_WH_ANNUAL": ("PA Department of Revenue", "Employer withholding", "REV-1667",
                           "https://www.revenue.pa.gov/TaxTypes/EmployerWithholding/"),
    "US_LOCAL_EIT_RETURN": ("PA DCED", "Act 32 Earned Income Tax Collection", "Act 32 quarterly return",
                            "https://dced.pa.gov/local-government/act-32/"),
    "US_LOCAL_EIT_ANNUAL": ("PA DCED", "Act 32 Earned Income Tax Collection", "Act 32 annual reconciliation",
                            "https://dced.pa.gov/local-government/act-32/"),
}


def us_calendar_rows():
    """dict rows for FilingCalendarUpsert, United States 2026: Form 941 per quarter (the last day of the month after
    the quarter), Form 940, W-2 and W-3 (31 January, moved past a weekend or federal holiday), the state withholding
    return per quarter and the annual reconciliation (Pennsylvania REV-1667), and the Pennsylvania Act 32 local return
    per quarter and its annual reconciliation (last day of February). Each is pending verification against its
    official page. Deposit due dates depend on each payday and are shown on Schedule B, not here."""
    from app.modules.payroll import us_reports

    pending = "Pending verification against the official page. "
    rows = []
    for q in (1, 2, 3, 4):
        label = f"Q{q} 2026"
        rows.append(dict(country="US", reportingYear="2026", reportType="941", periodKey=f"2026-Q{q}",
                         periodLabel=f"{label} - Form 941", dueDate=us_reports.form_941_due_date(2026, q),
                         variation=pending + "The last day of the month after the quarter; moved to the next business "
                                             "day at a weekend or federal holiday."))
        rows.append(dict(country="US", reportingYear="2026", reportType="US_STATE_WH_RETURN", periodKey=f"2026-Q{q}",
                         periodLabel=f"{label} - state withholding return",
                         dueDate=us_reports.local_quarter_due_date(2026, q),
                         variation=pending + "Pennsylvania (PA-W3): the last day of the month after the quarter. Each "
                                             "state sets its own date."))
        rows.append(dict(country="US", state="PA", reportingYear="2026", reportType="US_LOCAL_EIT_RETURN",
                         periodKey=f"2026-Q{q}", periodLabel=f"{label} - Act 32 local earned income tax return",
                         dueDate=us_reports.local_quarter_due_date(2026, q),
                         variation=pending + "The last day of the month after the quarter."))
    annual = us_reports.annual_due_date(2026)
    for report_type, label in (("940", "Form 940 for 2026"), ("W2", "Forms W-2 for 2026 (to employees and the SSA)"),
                               ("W3", "Form W-3 for 2026")):
        rows.append(dict(country="US", reportingYear="2026", reportType=report_type, periodKey="ANNUAL",
                         periodLabel=label, dueDate=annual,
                         variation=pending + "31 January after the year, moved past a weekend or federal holiday."))
    rows.append(dict(country="US", reportingYear="2026", reportType="US_STATE_WH_ANNUAL", periodKey="ANNUAL",
                     periodLabel="2026 annual state withholding reconciliation (PA REV-1667)", dueDate=annual,
                     variation=pending + "Pennsylvania: 31 January with the W-2s. Each state sets its own date."))
    rows.append(dict(country="US", state="PA", reportingYear="2026", reportType="US_LOCAL_EIT_ANNUAL",
                     periodKey="ANNUAL", periodLabel="2026 Act 32 annual local earned income tax reconciliation",
                     dueDate=us_reports.local_annual_due_date(2026),
                     variation=pending + "The last day of February after the year."))
    return rows


def seed_us_calendar(db):
    from app.modules.payroll import service
    from app.modules.payroll.models import SourceArtifact
    from app.modules.payroll.schemas import FilingCalendarUpsert

    rows = us_calendar_rows()
    for row in rows:
        row = dict(row)
        country, state = row.pop("country"), row.pop("state", None)
        agency, title, form_number, url = _US_CALENDAR_SOURCES[row["reportType"]]
        source = db.query(SourceArtifact).filter(SourceArtifact.title == title,
                                                 SourceArtifact.form_number == form_number).first()
        if source is None:
            source = SourceArtifact(agency=agency, title=title, form_number=form_number, source_url=url)
            db.add(source)
            db.commit()
            db.refresh(source)
        service.upsert_filing_calendar_entry(
            db, FilingCalendarUpsert(jurisdictionCountry=country, jurisdictionState=state, **row,
                                     sourceDocumentId=source.id), actor_id=None)
    print(f"  seeded {len(rows)} United States due dates (each with its source, pending verification).")


def seed_united_states(db):
    """United States statutory reports, Category A of the 2026 specimen pack (US reports P1-P6, 2026-12-24): Form 941
    with Schedule B, the Forms 944 / 943 check, Form 940, the state withholding return and annual reconciliation,
    the Pennsylvania Act 32 local return and reconciliation, W-2, W-3, W-2c, W-3c and the W-4 record (all Draft), and
    their due dates. Bespoke generators in service.py fill each field by its key; the mapped columns document the
    source. A released (Published / Active) version missing a field gets the next version in Draft."""
    emp = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
        ("employer_ein", "Employer Identification Number (EIN)", "text", "EMPLOYER_PROFILE", "employer_id", None),
    ])
    cur = lambda key, label, col="gross_pay": (key, label, "currency", "PAYSLIP_ITEM", col, "SUM_RUN")  # noqa: E731
    num = lambda key, label: (key, label, "number", "PAYSLIP_ITEM", "gross_pay", None)  # noqa: E731
    txt = lambda key, label: (key, label, "text", "EMPLOYER_PROFILE", "name", None)  # noqa: E731

    print("Seeding US W-2 (Wage and Tax Statement, per employee, calendar year)...")
    _seed_template(
        db, template_key="US-W2", name="W-2 - Wage and Tax Statement", report_type="W2",
        country="US", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[
            ("employer_info", "Employer Information (Box b/c)", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_ein", "Employer Identification Number (EIN)", "text", "EMPLOYER_PROFILE", "employer_id", None),
                ("employer_address", "Employer Address", "text", "EMPLOYER_PROFILE", "address", None),
            ]),
            ("employee_info", "Employee Information (Box a/e/f)", [
                ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
                ("employee_address", "Employee Address (Box f)", "text", "PAYROLL_EMPLOYEE", "address_line1", None),
            ]),
            ("wages", "Wages & Federal Tax (Box 1-2)", [
                ("box1_wages", "Box 1 - Wages, Tips, Other Compensation", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                ("box2_federal_tax", "Box 2 - Federal Income Tax Withheld", "currency", "PAYSLIP_ITEM", "federal_income_tax", "SUM_YTD"),
            ]),
            ("ss_medicare", "Social Security & Medicare (Box 3-6)", [
                ("box3_ss_wages", "Box 3 - Social Security Wages (wage-base capped)", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                ("box4_ss_tax", "Box 4 - Social Security Tax Withheld", "currency", "PAYSLIP_ITEM", "social_security", "SUM_YTD"),
                ("box5_medicare_wages", "Box 5 - Medicare Wages and Tips", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                ("box6_medicare_tax", "Box 6 - Medicare Tax Withheld (incl. Additional Medicare)", "currency", "PAYSLIP_ITEM", "medicare", "SUM_YTD"),
            ]),
            ("state_local", "State & Local (Box 14-20)", [
                ("box14_sdi", "Box 14 - State Disability Insurance", "currency", "PAYSLIP_ITEM", "state_disability_insurance", "SUM_YTD"),
                ("box14_state_program", "Box 14 - State Payroll Programs (e.g. Paid Leave/TDI)", "currency", "PAYSLIP_ITEM", "state_program_deductions", "SUM_YTD"),
                ("box16_state_wages", "Box 16 - State Wages, Tips, etc.", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                ("box17_state_tax", "Box 17 - State Income Tax", "currency", "PAYSLIP_ITEM", "state_income_tax", "SUM_YTD"),
                ("box18_local_wages", "Box 18 - Local Wages, Tips, etc.", "currency", "PAYSLIP_ITEM", "gross_pay", "SUM_YTD"),
                ("box19_local_tax", "Box 19 - Local Income Tax", "currency", "PAYSLIP_ITEM", "local_tax", "SUM_YTD"),
            ]),
        ],
    )

    print("Seeding US Form 941 and Schedule B (per calendar quarter)...")
    _seed_template(
        db, template_key="US-941", name="Form 941 - Employer's Quarterly Federal Tax Return", report_type="941",
        country="US", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            ("employer_info", "Employer Information (Line 1 area)", [
                ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
                ("employer_ein", "Employer Identification Number (EIN)", "text", "EMPLOYER_PROFILE", "employer_id", None),
                num("line1_employee_count", "Line 1 - Number of Employees (pay period including the 12th)"),
            ]),
            ("wages_tax", "Wages & Federal Tax (Line 2-3)", [
                cur("line2_wages", "Line 2 - Wages, Tips, Other Compensation"),
                cur("line3_federal_tax_withheld", "Line 3 - Federal Income Tax Withheld", "federal_income_tax"),
            ]),
            ("ss_medicare", "Social Security & Medicare (Line 5a-5e)", [
                cur("line5a_ss_wages", "Line 5a - Taxable Social Security Wages (col. 1)"),
                cur("line5a_ss_tax", "Line 5a - Social Security Tax (col. 2, both shares)", "social_security"),
                cur("line5c_medicare_wages", "Line 5c - Taxable Medicare Wages (col. 1)"),
                cur("line5c_medicare_tax", "Line 5c - Medicare Tax (col. 2, both shares)", "medicare"),
                cur("line5d_addl_medicare_wages", "Line 5d - Wages Subject to Additional Medicare Tax"),
                cur("line5d_addl_medicare_tax", "Line 5d - Additional Medicare Tax", "medicare"),
            ]),
            ("totals", "Totals (Line 6-15)", [
                cur("line6_total_taxes_before_adjustments", "Line 6 - Total Taxes Before Adjustments", "tds"),
                cur("line7_fractions_of_cents", "Line 7 - Adjustment for Fractions of Cents", "tds"),
                cur("line10_total_taxes_after_adjustments", "Line 10 - Total Taxes After Adjustments", "tds"),
                cur("line12_total_taxes_after_adjustments_and_credits", "Line 12 - Total Taxes After Adjustments and Credits", "tds"),
                cur("line13_total_deposits", "Line 13 - Total Deposits for the Quarter", "tds"),
                cur("line14_balance_due", "Line 14 - Balance Due", "tds"),
                cur("line15_overpayment", "Line 15 - Overpayment", "tds"),
            ]),
        ],
    )
    _seed_template(
        db, template_key="US-941-SCHEDULE-B", name="Schedule B (Form 941) - Report of Tax Liability for Semiweekly "
        "Schedule Depositors", report_type="US_941_SCHEDULE_B", country="US", reporting_year="2026",
        document_scope="AGGREGATE",
        components=[emp, ("liabilities", "Tax Liability by Payday", [
            cur("total_liability", "Total Liability for the Quarter", "tds"),
            cur("total_deposits", "Deposits Recorded", "tds"),
        ])],
    )
    _seed_template(
        db, template_key="US-944-943-CHECK", name="Forms 944 / 943 - Annual Return Applicability",
        report_type="US_944_943_CHECK", country="US", reporting_year="2026", document_scope="AGGREGATE",
        components=[emp, ("applicability", "Applicability", [
            txt("form_944_applies", "Form 944 Applies (IRS notice)"),
            txt("form_943_applies", "Form 943 Applies (agricultural employer)"),
        ])],
    )

    print("Seeding US Form 940 (FUTA, per calendar year)...")
    _seed_template(
        db, template_key="US-940", name="Form 940 - Employer's Annual Federal Unemployment (FUTA) Tax Return",
        report_type="940", country="US", reporting_year="2026", document_scope="AGGREGATE",
        components=[
            emp,
            ("futa", "FUTA Wages & Tax", [
                cur("total_payments", "Line 3 - Total Payments to All Employees"),
                cur("payments_over_wage_base", "Line 5 - Payments Over the $7,000 Wage Base"),
                cur("futa_taxable_wages", "Line 7 - Total Taxable FUTA Wages", "employer_futa"),
                cur("futa_tax_before_adjustments", "Line 8 - FUTA Tax Before Adjustments", "employer_futa"),
                cur("line9_all_wages_excluded", "Line 9 - All Wages Excluded from State Unemployment Tax", "employer_futa"),
                cur("line10_some_wages_excluded", "Line 10 - Some Wages Excluded from State Unemployment Tax", "employer_futa"),
                cur("credit_reduction", "Line 11 - Credit Reduction (Schedule A)", "employer_futa"),
                cur("futa_tax_due", "Line 12 - Total FUTA Tax After Adjustments", "employer_futa"),
                cur("futa_deposits", "Line 13 - FUTA Tax Deposited", "employer_futa"),
                cur("balance_due", "Line 14 - Balance Due", "employer_futa"),
                num("employee_count", "Number of Employees Paid"),
            ]),
        ],
    )

    print("Seeding US state withholding return and annual reconciliation...")
    _state = ("states", "State Withholding", [
        txt("states", "States"),
        cur("state_wages", "State Wages"),
        cur("state_tax_withheld", "State Income Tax Withheld", "state_income_tax"),
        cur("state_deposits", "State Deposits Recorded", "state_income_tax"),
    ])
    _seed_template(
        db, template_key="US-STATE-WH-RETURN", name="State Income Tax Withholding Return (quarterly)",
        report_type="US_STATE_WH_RETURN", country="US", reporting_year="2026", document_scope="AGGREGATE",
        components=[emp, _state],
    )
    _seed_template(
        db, template_key="US-STATE-WH-ANNUAL", name="Annual State Withholding Reconciliation (PA REV-1667)",
        report_type="US_STATE_WH_ANNUAL", country="US", reporting_year="2026", document_scope="AGGREGATE",
        components=[emp, _state],
    )

    print("Seeding US Pennsylvania Act 32 local earned income tax return and reconciliation...")
    _local = ("psd", "Local Tax by PSD Code", [
        txt("employer_psd", "Employer PSD Code"),
        cur("total_withheld", "Local Tax Withheld (EIT + LST)", "local_tax"),
        cur("payments", "Payments to the Tax Collector", "local_tax"),
    ])
    _seed_template(
        db, template_key="US-PA-LOCAL-EIT-RETURN", name="PA Act 32 Local Earned Income Tax / LST Return (quarterly)",
        report_type="US_LOCAL_EIT_RETURN", country="US", state="PA", reporting_year="2026",
        document_scope="AGGREGATE", components=[emp, _local],
    )
    _seed_template(
        db, template_key="US-PA-LOCAL-EIT-ANNUAL", name="PA Act 32 Annual Local Earned Income Tax Reconciliation",
        report_type="US_LOCAL_EIT_ANNUAL", country="US", state="PA", reporting_year="2026",
        document_scope="AGGREGATE", components=[emp, _local],
    )

    print("Seeding US W-3, W-2c, W-3c and the W-4 record...")
    _seed_template(
        db, template_key="US-W3", name="W-3 - Transmittal of Wage and Tax Statements", report_type="W3",
        country="US", reporting_year="2026", document_scope="AGGREGATE",
        components=[emp, ("totals", "Totals of the W-2s", [
            num("w2_count", "Box c - Number of Forms W-2"),
            cur("box1_wages", "Box 1 - Wages, Tips, Other Compensation"),
            cur("box2_federal_tax", "Box 2 - Federal Income Tax Withheld", "federal_income_tax"),
            cur("box3_ss_wages", "Box 3 - Social Security Wages"),
            cur("box4_ss_tax", "Box 4 - Social Security Tax Withheld", "social_security"),
            cur("box5_medicare_wages", "Box 5 - Medicare Wages and Tips"),
            cur("box6_medicare_tax", "Box 6 - Medicare Tax Withheld", "medicare"),
        ])],
    )
    _seed_template(
        db, template_key="US-W2C", name="W-2c - Corrected Wage and Tax Statement", report_type="W2C",
        country="US", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[emp, ("corrections", "Corrections", [num("corrections", "Boxes Corrected")])],
    )
    _seed_template(
        db, template_key="US-W3C", name="W-3c - Transmittal of Corrected Wage and Tax Statements", report_type="W3C",
        country="US", reporting_year="2026", document_scope="AGGREGATE",
        components=[emp, ("totals", "Totals of the W-2c Corrections", [num("w2c_count", "Number of Forms W-2c")])],
    )
    _seed_template(
        db, template_key="US-W4-RECORD", name="W-4 - Employee's Withholding Certificate (record)", report_type="W4",
        country="US", reporting_year="2026", document_scope="PER_EMPLOYEE",
        components=[("employee_info", "Employee Information", [
            ("employee_name", "Employee Name", "text", "PAYROLL_EMPLOYEE", "name", None),
            # Filled from the employee's W-4 filing status by the generator (the template picker has no W-4 field).
            ("filing_status", "Step 1(c) - Filing Status", "text", "PAYROLL_EMPLOYEE", "name", None),
        ]), ("w4", "Form W-4", [cur("federal_tax_withheld", "Federal Income Tax Withheld This Year", "federal_income_tax")])],
    )

    seed_us_calendar(db)


# One country at a time (scripts/seed_statutory_report_templates.py --country IN), used by the GitHub
# "Seed report templates" workflow. Only countries with their own seed function are listed; the rest
# (the Caribbean, Germany, Singapore, Ireland, Sweden, ...) seed with ALL.
COUNTRY_SEEDERS = {
    "IN": seed_india, "UK": seed_uk, "CA": seed_canada, "HK": seed_hong_kong, "MX": seed_mexico, "NL": seed_netherlands,
    "ZA": seed_south_africa, "BE": seed_belgium, "FR": seed_france, "IT": seed_italy, "JP": seed_japan,
    "MY": seed_malaysia, "NZ": seed_new_zealand, "PL": seed_poland, "SA": seed_saudi_arabia,
    "AE": seed_united_arab_emirates, "ES": seed_spain, "CH": seed_switzerland, "AU": seed_australia,
    "US": seed_united_states, "BB": seed_barbados, "KY": seed_cayman_islands, "DO": seed_dominican_republic,
    "BS": seed_bahamas, "PR": seed_puerto_rico, "TT": seed_trinidad_and_tobago, "JM": seed_jamaica, "GY": seed_guyana,
    "IE": seed_ireland,
}


def run_country(country):
    """Seed one country (all Draft), or every country with ALL. Unknown codes raise ValueError."""
    code = str(country or "ALL").strip().upper()
    if code == "ALL":
        return run()
    seeder = COUNTRY_SEEDERS.get(code)
    if seeder is None:
        raise ValueError(f"No seed for country {code!r}. Choose ALL or one of: {', '.join(sorted(COUNTRY_SEEDERS))}")
    db = SessionLocal()
    try:
        print(f"Seeding {code} only...")
        return seeder(db)
    finally:
        db.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Seed statutory report templates and filing dates (all Draft).")
    parser.add_argument("--country", default="ALL",
                        help="ALL (default) or one of: " + ", ".join(sorted(COUNTRY_SEEDERS)))
    try:
        run_country(parser.parse_args().country)
    except ValueError as exc:
        parser.error(str(exc))
