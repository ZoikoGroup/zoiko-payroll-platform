from pathlib import Path
"""
tests/test_report_catalog.py
----------------------------
GET /api/payroll/report-templates/catalog — the Org Admin Reports page's
per-country statutory form list. It comes from Super Admin's own
payroll_report_templates rows (not a hardcoded frontend map), so India shows
all three of its forms and a form Super Admin disables disappears.
"""

from datetime import date

import pytest

from app.modules.payroll import service
from app.modules.payroll.models import ReportTemplate, StatutoryFilingCalendar


@pytest.fixture()
def four_countries(monkeypatch):
    # The "Nikhil" org: India primary, plus Australia, Singapore, Switzerland.
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("IN", ["IN", "AU", "SG", "CH"]))


def _template(db, key, country, report_type, *, year="2026-27", status="Published", scope="AGGREGATE", state=None,
              name=None, version="1.0"):
    t = ReportTemplate(template_key=key, name=name or key, report_type=report_type, jurisdiction_country=country,
                       jurisdiction_state=state, reporting_year=year, version=version, status=status,
                       document_scope=scope)
    db.add(t)
    db.commit()
    return t


def _forms(catalog, country):
    return {f["reportType"]: f for c in catalog["countries"] if c["country"] == country for f in c["forms"]}


def test_india_shows_all_three_super_admin_forms_with_due_dates(db, organization, four_countries):
    _template(db, "IN-FORM-130", "IN", "FORM_130", scope="PER_EMPLOYEE", name="Salary TDS Certificate (Form 130)")
    _template(db, "IN-FORM-123", "IN", "FORM_123", scope="PER_EMPLOYEE", status="Active")
    _template(db, "IN-FORM-138", "IN", "FORM_138", name="Quarterly Salary TDS Statement (Form 138)")
    db.add(StatutoryFilingCalendar(jurisdiction_country="IN", report_type="FORM_138", reporting_year="2026-27",
                                   period_key="Q3", period_label="October-December", due_date=date(2027, 1, 31),
                                   status="Active"))
    db.commit()

    catalog = service.list_report_catalog_for_org(db, organization.id)
    assert catalog["defaultCountry"] == "IN"
    assert [c["country"] for c in catalog["countries"]] == ["IN", "AU", "SG", "CH"]

    india = _forms(catalog, "IN")
    assert set(india) == {"FORM_130", "FORM_123", "FORM_138"}
    assert india["FORM_138"]["generator"] == "in_form_138"
    assert india["FORM_130"]["generator"] == "in_form_130"
    assert india["FORM_130"]["documentScope"] == "PER_EMPLOYEE"
    assert india["FORM_138"]["filingCalendar"] == [{
        "reportingYear": "2026-27", "periodKey": "Q3", "periodLabel": "October-December",
        "dueDate": "2027-01-31", "paymentDueDate": None,
    }]
    # Countries without published forms are still listed (empty state in the UI).
    assert _forms(catalog, "SG") == {}


def test_india_forms_122_and_124_list_as_per_employee_forms_without_due_dates(db, organization, four_countries):
    _template(db, "IN-FORM-122", "IN", "FORM_122", scope="PER_EMPLOYEE", status="Active")
    _template(db, "IN-FORM-124", "IN", "FORM_124", scope="PER_EMPLOYEE", status="Active")

    india = _forms(service.list_report_catalog_for_org(db, organization.id), "IN")
    assert india["FORM_122"]["generator"] == "in_form_122"
    assert india["FORM_124"]["generator"] == "in_form_124"
    # Event-driven forms: no filing calendar.
    assert india["FORM_122"]["filingCalendar"] == []
    assert india["FORM_124"]["filingCalendar"] == []


def test_canada_employee_declaration_forms_use_the_employee_form_generator(db, organization, monkeypatch):
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("CA", ["CA"]))
    for report_type in service.CA_EMPLOYEE_FORM_REPORT_TYPES:
        _template(db, f"CA-{report_type}", "CA", report_type, year="2026", scope="PER_EMPLOYEE", status="Active")

    canada = _forms(service.list_report_catalog_for_org(db, organization.id), "CA")
    assert set(canada) == set(service.CA_EMPLOYEE_FORM_REPORT_TYPES)
    for form in canada.values():
        assert form["generator"] == "ca_employee_form"
        assert form["filingCalendar"] == []


def test_guyana_form_2_uses_the_annual_generator(db, organization, monkeypatch):
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("GY", ["GY"]))
    _template(db, "GY-FORM-2", "GY", "GY_FORM_2", year="2026", status="Active")
    db.add(StatutoryFilingCalendar(jurisdiction_country="GY", report_type="GY_FORM_2", reporting_year="2026",
                                   period_key="ANNUAL", period_label="Calendar year 2026", due_date=date(2027, 2, 28),
                                   status="Active"))
    db.commit()

    guyana = _forms(service.list_report_catalog_for_org(db, organization.id), "GY")
    assert guyana["GY_FORM_2"]["generator"] == "gy_form_2"
    assert [c["dueDate"] for c in guyana["GY_FORM_2"]["filingCalendar"]] == ["2027-02-28"]


def test_draft_or_superseded_forms_are_hidden_and_active_wins(db, organization, four_countries):
    _template(db, "IN-FORM-130", "IN", "FORM_130", status="Draft")
    _template(db, "IN-FORM-123", "IN", "FORM_123", status="Superseded")
    published = _template(db, "IN-FORM-138", "IN", "FORM_138", status="Published")
    active = _template(db, "IN-FORM-138", "IN", "FORM_138", status="Active", version="1.1")

    india = _forms(service.list_report_catalog_for_org(db, organization.id), "IN")
    assert set(india) == {"FORM_138"}
    (year,) = india["FORM_138"]["years"]
    assert year["templateId"] == active.id != published.id


def test_generators_and_other_states_and_countries(db, organization, four_countries):
    _template(db, "AU-STP", "AU", "STP")
    _template(db, "AU-SUPERSTREAM", "AU", "SUPERSTREAM")
    _template(db, "AU-PAYROLL-TAX-NSW", "AU", "AU_PAYROLL_TAX_RETURN", state="NSW")  # not this org's state
    _template(db, "DE-LSTB", "DE", "LSTB", year="2026")                              # not this org's country

    catalog = service.list_report_catalog_for_org(db, organization.id)
    au = _forms(catalog, "AU")
    assert set(au) == {"STP", "SUPERSTREAM"}
    assert au["STP"]["generator"] == "au_stp"  # Australia reports P1: its own generator (year-to-date figures)
    assert au["SUPERSTREAM"]["generator"] == "au_superstream"
    assert all(f["reportType"] != "LSTB" for c in catalog["countries"] for f in c["forms"])


def test_generated_reports_filter_by_country(db, organization):
    from app.modules.payroll.models import GeneratedReport

    t = _template(db, "IN-FORM-138", "IN", "FORM_138")
    for country in ("IN", "CH"):
        db.add(GeneratedReport(organization_id=organization.id, report_template_id=t.id, template_version="1.0",
                               report_type="FORM_138", jurisdiction_country=country, reporting_year="2026-27",
                               status="Generated", rendered_data={}))
    db.commit()
    rows = service.get_generated_reports(db, organization.id, country="CH")
    assert [r.jurisdiction_country for r in rows] == ["CH"]


def test_bahamas_monthly_forms_use_the_month_generator_and_c10_shows_due_dates(db, organization, monkeypatch):
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("BS", ["BS"]))
    for key, report_type in (("BS-C10", "BS_C10"), ("BS-NIB-PAYMENT-EVIDENCE", "BS_NIB_PAYMENT_EVIDENCE"),
                             ("BS-PAYSLIP", "BS_PAYSLIP"), ("BS-WAGE-REGISTER", "BS_WAGE_REGISTER"),
                             ("BS-BANK-PAYMENT", "BS_BANK_PAYMENT"), ("BS-PAYROLL-JOURNAL", "BS_PAYROLL_JOURNAL")):
        _template(db, key, "BS", report_type, year="2026", status="Active")
    db.add(StatutoryFilingCalendar(jurisdiction_country="BS", report_type="BS_C10", reporting_year="2026",
                                   period_key="2026-08", period_label="August 2026", due_date=date(2026, 9, 15),
                                   status="Active"))
    db.commit()

    bahamas = _forms(service.list_report_catalog_for_org(db, organization.id), "BS")
    assert bahamas["BS_C10"]["generator"] == "bs_month"
    assert bahamas["BS_NIB_PAYMENT_EVIDENCE"]["generator"] == "bs_month"
    assert bahamas["BS_WAGE_REGISTER"]["generator"] == "bs_month"     # wage register and final pay, monthly (2026-12-30)
    for report_type in ("BS_PAYSLIP", "BS_BANK_PAYMENT", "BS_PAYROLL_JOURNAL"):
        assert bahamas[report_type]["generator"] == "generic_run"
    assert [c["dueDate"] for c in bahamas["BS_C10"]["filingCalendar"]] == ["2026-09-15"]


def test_puerto_rico_forms_use_their_own_generators(db, organization, monkeypatch):
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("PR", ["PR"]))
    expected = {
        "PR_499R1B": "pr_quarter", "PR_941": "pr_quarter", "PR_DTRH_QUARTERLY": "pr_quarter",
        "PR_940": "pr_year", "PR_499R3": "pr_year", "PR_W3PR": "pr_year",
        "PR_W2PR": "pr_employee_year", "PR_W2PR_SSA": "pr_employee_year",
        "PR_499R4": "pr_certificate", "PR_499R4_1": "pr_certificate",
        "PR_WITHHOLDING_STATEMENT": "generic_run",
    }
    for report_type in expected:
        _template(db, report_type, "PR", report_type, year="2026", status="Active")
    db.add(StatutoryFilingCalendar(jurisdiction_country="PR", report_type="PR_499R3", reporting_year="2026",
                                   period_key="ANNUAL", period_label="Calendar year 2026", due_date=date(2027, 3, 1),
                                   status="Active"))
    db.commit()

    puerto_rico = _forms(service.list_report_catalog_for_org(db, organization.id), "PR")
    assert {rt: f["generator"] for rt, f in puerto_rico.items()} == expected
    assert [c["dueDate"] for c in puerto_rico["PR_499R3"]["filingCalendar"]] == ["2027-03-01"]


def test_dominican_republic_monthly_forms_use_the_month_generator(db, organization, monkeypatch):
    """Bugs 15 / 16 (2026-12-16): DO IR-3 / TSS-SUIR went to the run panel although they are monthly; the new monthly
    forms use the same month panel and the per-run records the run panel."""
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("DO", ["DO"]))
    monthly = ("DO_IR3", "DO_IR4", "DO_TSS_SUIR", "DO_TSS_PAYMENT", "DO_TSS_NOVELTIES", "DO_INFOTEP")
    per_run = ("DO_PAYSLIP", "DO_BANK_PAYMENT", "DO_PAYROLL_JOURNAL")
    for report_type in monthly + per_run:
        _template(db, report_type.replace("_", "-"), "DO", report_type, year="2026", status="Active")
    db.add(StatutoryFilingCalendar(jurisdiction_country="DO", report_type="DO_IR3", reporting_year="2026",
                                   period_key="2026-08", period_label="August 2026", due_date=date(2026, 9, 10),
                                   status="Active"))
    db.commit()
    dominican = _forms(service.list_report_catalog_for_org(db, organization.id), "DO")
    assert all(dominican[t]["generator"] == "do_month" for t in monthly)
    assert all(dominican[t]["generator"] == "generic_run" for t in per_run)
    assert [c["dueDate"] for c in dominican["DO_IR3"]["filingCalendar"]] == ["2026-09-10"]


def test_trinidad_and_tobago_forms_use_the_month_and_year_generators(db, organization, monkeypatch):
    """Bugs 17 / 18 (2026-12-16): TT's monthly forms went to the run panel; the annual return is per year."""
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("TT", ["TT"]))
    monthly = ("TT_MONTHLY_RETURN", "TT_NIBTT_DATA", "TT_NIS_REMITTANCE")
    per_run = ("TT_PAYSLIP", "TT_BANK_PAYMENT", "TT_PAYROLL_JOURNAL", "TT_PAYE_HS_NIS")
    for report_type in monthly + per_run + ("TT_PAYE_ANNUAL_RETURN",):
        _template(db, report_type.replace("_", "-"), "TT", report_type, year="2026", status="Active")
    db.commit()
    trinidad = _forms(service.list_report_catalog_for_org(db, organization.id), "TT")
    assert all(trinidad[t]["generator"] == "tt_month" for t in monthly)
    assert trinidad["TT_PAYE_ANNUAL_RETURN"]["generator"] == "tt_year"
    assert all(trinidad[t]["generator"] == "generic_run" for t in per_run)


def test_uk_p11d_and_canada_due_dates_are_seeded_as_draft_with_their_source(db):
    """UK / Canada reports Phase 5 (2026-12-18): P11D / Class 1A, PD7A per month,
    T4 / T4 Summary / RL-1 - Draft, each linked to its source; unread pages
    marked pending verification; reseeding adds nothing."""
    from app.modules.payroll.models import SourceArtifact
    from scripts.seed_statutory_report_templates import seed_uk_ca_calendars, uk_ca_extra_calendar_rows

    rows = {(r["country"], r["reportType"], r["periodKey"]): r for r in uk_ca_extra_calendar_rows()}
    assert len(rows) == 1 + 12 + 3 + 3 + 12        # + RL-1 Summary / T4A / T4A Summary and 12 Revenu Québec months
    assert rows[("CA", "CA_RQ_RETURN", "2026-02")]["dueDate"] == date(2026, 3, 16)  # Sun 15 Mar -> Mon 16
    assert rows[("CA", "CA_T4A", "ANNUAL")]["dueDate"] == date(2027, 3, 1)
    p11d = rows[("UK", "UK_P11D", "ANNUAL")]
    assert (p11d["dueDate"], p11d["paymentDueDate"]) == (date(2027, 7, 6), date(2027, 7, 22))
    assert rows[("CA", "PD7A", "2026-01")]["dueDate"] == date(2026, 2, 16)          # Sun 15 Feb -> Mon 16
    assert rows[("CA", "PD7A", "2026-04")]["dueDate"] == date(2026, 5, 15)
    assert rows[("CA", "PD7A", "2026-12")]["dueDate"] == date(2027, 1, 15)
    assert rows[("CA", "T4", "ANNUAL")]["dueDate"] == rows[("CA", "CA_T4_SUMMARY", "ANNUAL")]["dueDate"] \
        == rows[("CA", "RL1", "ANNUAL")]["dueDate"] == date(2027, 3, 1)               # 28 Feb 2027 is a Sunday
    assert "Pending verification" in rows[("CA", "RL1", "ANNUAL")]["variation"]
    assert "Pending" not in rows[("CA", "PD7A", "2026-01")]["variation"]

    # Each report has a (Draft) template, so its dates wait as Draft until that template
    # is Active (2026-12-23: dates go live with their template, not one by one).
    from app.modules.payroll import service as payroll_service
    from app.modules.payroll.schemas import ReportTemplateUpsert
    for country, report_type, year in {(c, t, r["reportingYear"]) for (c, t, _k), r in rows.items()}:
        payroll_service.upsert_report_template(db, ReportTemplateUpsert(
            templateKey=f"{country}-{report_type}-CAL", name=report_type, reportType=report_type,
            jurisdictionCountry=country, reportingYear=year))
    seed_uk_ca_calendars(db)
    seed_uk_ca_calendars(db)
    seeded = db.query(StatutoryFilingCalendar).filter(StatutoryFilingCalendar.jurisdiction_country.in_(("UK", "CA"))).all()
    assert len(seeded) == 31 and {r.status for r in seeded} == {"Draft"}
    # Without a template at all a date is live at once, and reseeding still adds nothing.
    db.query(StatutoryFilingCalendar).delete()
    from app.modules.payroll.models import ReportTemplate
    db.query(ReportTemplate).delete()
    db.commit()
    seed_uk_ca_calendars(db)
    seed_uk_ca_calendars(db)
    live = db.query(StatutoryFilingCalendar).filter(StatutoryFilingCalendar.jurisdiction_country.in_(("UK", "CA"))).all()
    assert len(live) == 31 and {r.status for r in live} == {"Active"}
    assert all(r.source_document_id for r in seeded)
    urls = {db.get(SourceArtifact, r.source_document_id).source_url for r in seeded}
    assert "https://www.gov.uk/employer-reporting-expenses-benefits/deadlines" in urls


def test_every_seeded_value_fits_its_postgres_column(db, monkeypatch):
    """Production "Seed report templates" run (2026-12-22): PostgreSQL refused the UK P11D date because its note
    (65 characters) did not fit filing_calendar.variation VARCHAR(50); SQLite ignores VARCHAR lengths, so no test
    saw it. Runs the WHOLE seed (every country) and checks each written text against its column's length."""
    from sqlalchemy import String
    from sqlalchemy.orm import sessionmaker
    from app.modules.payroll.models import (
        ReportTemplateComponent, ReportTemplateComponentField, SourceArtifact,
    )
    from scripts import seed_statutory_report_templates as seed

    monkeypatch.setattr(seed, "SessionLocal", sessionmaker(bind=db.get_bind()))   # never the configured database
    seed.run()
    db.expire_all()
    too_long = []
    for model in (ReportTemplate, ReportTemplateComponent, ReportTemplateComponentField, StatutoryFilingCalendar,
                  SourceArtifact):
        limits = {c.key: c.type.length for c in model.__table__.columns
                  if isinstance(c.type, String) and c.type.length}
        for row in db.query(model).all():
            for column, limit in limits.items():
                value = getattr(row, column, None)
                if isinstance(value, str) and len(value) > limit:
                    too_long.append(f"{model.__tablename__}.{column} ({len(value)} > {limit}): {value[:60]!r}")
    assert db.query(StatutoryFilingCalendar).filter_by(jurisdiction_country="UK", report_type="UK_P11D").count() == 1
    assert not too_long, "seeded values longer than their column:" + "".join(f"\n  {t}" for t in too_long)


def test_united_kingdom_forms_use_their_own_generators(db, organization, monkeypatch):
    """Bugs 19 / 20 (2026-12-16): UK P45 / P60 / EPS fell through to the run panel."""
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("UK", ["UK"]))
    for report_type in ("P45", "P60", "EPS", "UK_PAYE_PAYMENT", "UK_STATUTORY_PAY_RECORDS", "FPS", "UK_PENSION_AE",
                        "UK_P32", "UK_P11D"):
        _template(db, f"UK-{report_type}", "UK", report_type, year="2026-27", status="Active")
    db.commit()
    uk = _forms(service.list_report_catalog_for_org(db, organization.id), "UK")
    assert uk["P45"]["generator"] == uk["P60"]["generator"] == "uk_employee"
    assert uk["EPS"]["generator"] == "uk_eps"
    assert uk["UK_PAYE_PAYMENT"]["generator"] == "uk_tax_month"
    assert uk["UK_STATUTORY_PAY_RECORDS"]["generator"] == "uk_tax_year"
    assert uk["UK_P32"]["generator"] == uk["UK_P11D"]["generator"] == "uk_tax_year"      # Phase 4 (2026-12-18)
    assert service._catalog_generator("CA", "CA_T4_SUMMARY") == "ca_year"
    assert uk["FPS"]["generator"] == uk["UK_PENSION_AE"]["generator"] == "generic_run"


def test_france_pas_statement_and_certificat_use_their_own_generators(db, organization, monkeypatch):
    """Bugs 24 / 25 (2026-12-16)."""
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("FR", ["FR"]))
    for report_type in ("FR_PAS_MONTHLY", "FR_CERTIFICAT_TRAVAIL", "FR_PAYSLIP", "FR_DSN_SUMMARY"):
        _template(db, f"FR-{report_type}", "FR", report_type, year="2026", status="Active")
    db.commit()
    france = _forms(service.list_report_catalog_for_org(db, organization.id), "FR")
    assert france["FR_PAS_MONTHLY"]["generator"] == "fr_month"
    assert france["FR_CERTIFICAT_TRAVAIL"]["generator"] == "fr_employee"
    assert france["FR_PAYSLIP"]["generator"] == france["FR_DSN_SUMMARY"]["generator"] == "generic_run"


def test_barbados_forms_use_the_month_year_and_employee_generators(db, organization, monkeypatch):
    """Bugs 28 / 29 (2026-12-16): the TAMIS return and NIS schedule went to the run panel."""
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("BB", ["BB"]))
    for report_type in ("BB_TAMIS_MONTHLY_PAYE", "BB_NIS_EARNINGS_SCHEDULE", "BB_NIS_PAYMENT_RECORD", "BB_ANNUAL_PAYE_RETURN",
                        "BB_NIS_TERMINATION_CERTIFICATE", "BB_PAYE_NIS"):
        _template(db, report_type.replace("_", "-"), "BB", report_type, year="2026", status="Active")
    db.commit()
    bb = _forms(service.list_report_catalog_for_org(db, organization.id), "BB")
    assert all(bb[t]["generator"] == "bb_month" for t in ("BB_TAMIS_MONTHLY_PAYE", "BB_NIS_EARNINGS_SCHEDULE", "BB_NIS_PAYMENT_RECORD"))
    assert bb["BB_ANNUAL_PAYE_RETURN"]["generator"] == "bb_year"
    assert bb["BB_NIS_TERMINATION_CERTIFICATE"]["generator"] == "bb_employee"
    assert bb["BB_PAYE_NIS"]["generator"] == "generic_run"


def test_ireland_revenue_forms_use_the_month_and_employee_generators(db, organization, monkeypatch):
    """Bugs 30 / 31 (2026-12-16)."""
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("IE", ["IE"]))
    for report_type in ("IE_REVENUE_STATEMENT_MONTHLY", "IE_MONTHLY_RETURN", "IE_LIABILITY_PAYMENT_RECORD", "IE_RPN_RECORD",
                        "IE_PAYROLL_SUBMISSION"):
        _template(db, report_type.replace("_", "-"), "IE", report_type, year="2026", status="Active")
    db.commit()
    ie = _forms(service.list_report_catalog_for_org(db, organization.id), "IE")
    assert all(ie[t]["generator"] == "ie_month" for t in ("IE_REVENUE_STATEMENT_MONTHLY", "IE_MONTHLY_RETURN",
                                                          "IE_LIABILITY_PAYMENT_RECORD"))
    assert ie["IE_RPN_RECORD"]["generator"] == "ie_employee"
    # NZ / IE / HK / AE forms P2 (2027-01-01): the PSR is now a month's payroll submissions, one table per pay date.
    assert ie["IE_PAYROLL_SUBMISSION"]["generator"] == "ie_month"


def test_sweden_forms_use_the_month_and_year_generators(db, organization, monkeypatch):
    """Bug 34 (2026-12-16)."""
    monkeypatch.setattr(service, "_org_report_countries", lambda db, org_id: ("SE", ["SE"]))
    for report_type in ("SE_AGI_MAIN", "SE_PENSION_PREMIUM", "SE_SLP_ANNUAL", "AGI"):
        _template(db, f"SE-{report_type}", "SE", report_type, year="2026", status="Active")
    db.commit()
    se = _forms(service.list_report_catalog_for_org(db, organization.id), "SE")
    assert se["SE_AGI_MAIN"]["generator"] == se["SE_PENSION_PREMIUM"]["generator"] == "se_month"
    assert se["SE_SLP_ANNUAL"]["generator"] == "se_year"



def test_india_filing_calendar_seed_rows_2026_27():
    """India Standard Prompt (2026-12-17): monthly TDS deposits under rule 218, the
    four Form 138 quarters and Form 130 — statutory dates, never moved for weekends."""
    from scripts.seed_statutory_report_templates import _in_catalogue_templates, in_filing_calendar_2026

    rows = {(r[0], r[1]): r[3] for r in in_filing_calendar_2026()}
    assert len(rows) == 17
    assert sum(1 for k in rows if k[0] == "IN_TDS_DEPOSIT") == 12
    assert rows[("IN_TDS_DEPOSIT", "2026-04")] == date(2026, 5, 7)
    assert rows[("IN_TDS_DEPOSIT", "2026-05")] == date(2026, 6, 7)          # Sunday, unchanged
    assert rows[("IN_TDS_DEPOSIT", "2027-03")] == date(2027, 4, 30)
    assert rows[("FORM_138", "Q3")] == date(2027, 1, 31)
    assert rows[("FORM_130", "ANNUAL")] == date(2027, 6, 15)
    assert {t["report_type"] for t in _in_catalogue_templates()} == {"FORM_122", "FORM_123", "FORM_124", "FORM_130",
                                                                      "FORM_138"}


def test_united_states_seeds_alone_with_its_reports_and_due_dates(db):
    """US reports P6 (2026-12-24): US has its own seed (GitHub "Seed report templates" button): the 13 Category A
    report types as Draft templates (the two Pennsylvania local ones scoped to PA) and the 2026 due dates, each with
    its source; reseeding adds nothing."""
    from app.modules.payroll.models import ReportTemplate
    from scripts.seed_statutory_report_templates import COUNTRY_SEEDERS, us_calendar_rows

    rows = {(r["reportType"], r["periodKey"]): r for r in us_calendar_rows()}
    assert rows[("941", "2026-Q3")]["dueDate"] == date(2026, 11, 2)           # 31 Oct 2026 is a Saturday
    assert rows[("941", "2026-Q4")]["dueDate"] == date(2027, 2, 1)
    assert rows[("W2", "ANNUAL")]["dueDate"] == date(2027, 2, 1)              # 31 Jan 2027 is a Sunday
    assert rows[("US_LOCAL_EIT_ANNUAL", "ANNUAL")]["dueDate"] == date(2027, 3, 1)
    assert all("Pending verification" in r["variation"] for r in rows.values())

    COUNTRY_SEEDERS["US"](db)
    COUNTRY_SEEDERS["US"](db)
    templates = db.query(ReportTemplate).filter(ReportTemplate.jurisdiction_country == "US").all()
    assert {t.report_type for t in templates} == {
        "W2", "941", "US_941_SCHEDULE_B", "US_944_943_CHECK", "940", "US_STATE_WH_RETURN", "US_STATE_WH_ANNUAL",
        "US_LOCAL_EIT_RETURN", "US_LOCAL_EIT_ANNUAL", "W3", "W2C", "W3C", "W4"}
    assert len(templates) == 13 and {t.status for t in templates} == {"Draft"}
    assert {t.report_type for t in templates if t.jurisdiction_state == "PA"} == {"US_LOCAL_EIT_RETURN",
                                                                                  "US_LOCAL_EIT_ANNUAL"}
    seeded = db.query(StatutoryFilingCalendar).filter(StatutoryFilingCalendar.jurisdiction_country == "US").all()
    assert len(seeded) == len(rows) and all(r.source_document_id for r in seeded)
    workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "seed-report-templates.yml").read_text()
    assert " US," in workflow


def test_australia_seeds_alone_with_its_reports_and_due_dates(db):
    """Australia reports P6 (2026-12-24): AU has its own seed (GitHub "Seed report templates" button): the 10
    Category A / B report types plus the 8 state payroll-tax returns as Draft templates, and the 2026-27 due dates
    (quarterly BAS, STP Finalisation 14 July 2027, NSW payroll tax) each with its source; reseeding adds nothing."""
    from app.modules.payroll.models import ReportTemplate
    from scripts.seed_statutory_report_templates import COUNTRY_SEEDERS, au_calendar_rows

    rows = {(r["reportType"], r["periodKey"]): r for r in au_calendar_rows()}
    assert rows[("AU_BAS", "2026-27-Q2")]["dueDate"] == date(2027, 3, 1)      # 28 Feb 2027 is a Sunday
    assert rows[("AU_STP_FINALISATION", "ANNUAL")]["dueDate"] == date(2027, 7, 14)
    assert rows[("AU_PAYROLL_TAX_RETURN", "2026-07")]["dueDate"] == date(2026, 8, 7)
    assert all("Pending verification" in r["variation"] for r in rows.values())

    COUNTRY_SEEDERS["AU"](db)
    COUNTRY_SEEDERS["AU"](db)
    templates = db.query(ReportTemplate).filter(ReportTemplate.jurisdiction_country == "AU").all()
    assert {t.report_type for t in templates} == {
        "STP", "AU_BAS", "SUPERSTREAM", "AU_PAYROLL_TAX_RETURN", "AU_PAYDAY_SUPER", "AU_SG_EXCEPTIONS",
        "AU_STP_UPDATE", "AU_STP_FINALISATION", "AU_INCOME_STATEMENT", "AU_TFN_DECLARATION"}
    assert len(templates) == 9 + 8 and {t.status for t in templates} == {"Draft"}
    seeded = db.query(StatutoryFilingCalendar).filter(StatutoryFilingCalendar.jurisdiction_country == "AU").all()
    assert len(seeded) == len(rows) and all(r.source_document_id for r in seeded)


def test_caribbean_countries_seed_alone_and_reseed_adds_nothing(db):
    """Caribbean reports P1 (2026-12-27): DO, BB, BS and KY each have their own seed (GitHub "Seed report templates"
    button), the same templates run() seeds for ALL; seeding twice adds no template and no due date."""
    from app.modules.payroll.models import ReportTemplate
    from scripts.seed_statutory_report_templates import COUNTRY_SEEDERS

    workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "seed-report-templates.yml").read_text()
    # Caribbean reports 2 P1 (2026-12-28): Puerto Rico, Trinidad and Tobago, Jamaica and Guyana too.
    # NZ / IE / HK / AE forms P1 (2027-01-01): Ireland has its own seed and button too.
    for code in ("DO", "BB", "BS", "KY", "PR", "TT", "JM", "GY", "IE"):
        COUNTRY_SEEDERS[code](db)
        templates = db.query(ReportTemplate).filter(ReportTemplate.jurisdiction_country == code).count()
        dates = db.query(StatutoryFilingCalendar).filter(StatutoryFilingCalendar.jurisdiction_country == code).count()
        assert templates > 0 and {t.status for t in db.query(ReportTemplate)
                                  .filter(ReportTemplate.jurisdiction_country == code)} == {"Draft"}
        COUNTRY_SEEDERS[code](db)
        assert db.query(ReportTemplate).filter(ReportTemplate.jurisdiction_country == code).count() == templates
        assert db.query(StatutoryFilingCalendar).filter(
            StatutoryFilingCalendar.jurisdiction_country == code).count() == dates
        assert f" {code}," in workflow


def test_nz_ie_ae_seed_the_specimen_forms_and_their_due_dates_not_the_retired_ones(db):
    """NZ / IE / HK / AE forms P6 (2027-01-01): the seeds create the Category A + B forms and their due dates (Draft;
    they go live with the template), and no longer create the superseded templates. Re-seeding adds nothing."""
    from app.modules.payroll.models import ReportTemplate, StatutoryFilingCalendar as Cal
    from scripts import seed_statutory_report_templates as seed

    for fn in (seed.seed_new_zealand, seed.seed_ireland, seed.seed_united_arab_emirates):
        fn(db)
    types = {c: {t.report_type for t in db.query(ReportTemplate).filter(ReportTemplate.jurisdiction_country == c)}
             for c in ("NZ", "IE", "AE")}
    assert types["NZ"] == {"NZ_EMPLOYMENT_INFORMATION", "NZ_IR348", "NZ_IR349", "NZ_IR346K", "NZ_KIWISAVER_RECON",
                           "NZ_ACC_EARNINGS"}
    assert types["AE"] == {"AE_GPSSA_PENSION", "AE_HEALTH_REGISTER"}
    assert {"IE_PAYROLL_SUBMISSION", "IE_REVENUE_STATEMENT_MONTHLY", "IE_PRSI_SCHEDULE", "IE_MFF_SCHEDULE",
            "IE_EDS"} <= types["IE"]
    assert not set(seed.IE_RETIRED_REPORT_TYPES) & types["IE"]

    due = {(r.jurisdiction_country, r.report_type, r.period_key): r.due_date for r in db.query(Cal).all()}
    assert due[("NZ", "NZ_IR348", "2026-11")] == date(2026, 12, 21)      # the 20th is a Sunday
    assert due[("NZ", "NZ_IR348", "2026-12")] == date(2027, 1, 15)
    assert due[("AE", "AE_GPSSA_PENSION", "2026-11")] == date(2026, 12, 15)
    assert due[("IE", "IE_EDS", "2026")] == date(2027, 1, 15)
    assert not any(k[0] == "IE" and k[1] in seed.IE_RETIRED_REPORT_TYPES for k in due)
    assert {r.status for r in db.query(Cal).filter(Cal.jurisdiction_country.in_(("NZ", "AE")))} == {"Draft"}

    count = db.query(Cal).count()
    seed.seed_new_zealand(db)
    seed.seed_united_arab_emirates(db)
    assert db.query(Cal).count() == count
