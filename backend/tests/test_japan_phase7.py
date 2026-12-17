"""Japan Phase 7: the read routes the screens need (bonus reports, employee
summary) and the payslip snapshot the run detail renders. Synthetic values."""
from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import NotFoundException
from app.modules.payroll import japan_service as jp
from app.modules.payroll.models import (
    PayrollEmployee, PayrollJpAttendanceApproval, PayrollJpSocialInsuranceEvent,
    PayrollJpWorkerTaxProfile, PayrollRun, PayslipItem,
)


@pytest.fixture()
def employee(db, organization):
    row = PayrollEmployee(organization_id=organization.id, employee_code="JP-P7-1",
                          name="Synthetic Employee", country_code="JP")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _bonus_event(db, organization, employee, paid_on, due_on, status="CREATED"):
    row = PayrollJpSocialInsuranceEvent(
        organization_id=organization.id, employee_id=employee.id, event_type="BONUS",
        effective_from=paid_on, bonus_paid_on=paid_on, sba_amount=Decimal("500000"),
        report_due_on=due_on, submission_status=status, created_by_id=1)
    db.add(row)
    db.commit()
    return row


def test_bonus_reports_are_listed_oldest_due_first_with_an_overdue_flag(db, organization, employee):
    _bonus_event(db, organization, employee, date(2026, 7, 10), date(2026, 7, 15))
    _bonus_event(db, organization, employee, date(2026, 6, 10), date(2026, 6, 15), status="ACCEPTED")
    _bonus_event(db, organization, employee, date(2026, 12, 10), date(2026, 12, 15))

    rows = jp.list_bonus_reports(db, organization.id, today=date(2026, 8, 1))
    assert [r["reportDueOn"] for r in rows] == ["2026-06-15", "2026-07-15", "2026-12-15"]
    assert [r["overdue"] for r in rows] == [False, True, False]     # an accepted report is never overdue
    assert rows[1]["sbaAmount"] == "500000"

    open_rows = jp.list_bonus_reports(db, organization.id, status="OPEN", today=date(2026, 8, 1))
    assert [r["reportDueOn"] for r in open_rows] == ["2026-07-15", "2026-12-15"]


def test_bonus_reports_are_scoped_to_the_organisation(db, organization, employee):
    _bonus_event(db, organization, employee, date(2026, 7, 10), date(2026, 7, 15))
    assert jp.list_bonus_reports(db, organization.id + 1) == []


def test_employee_summary_reports_missing_active_and_ambiguous_versions(db, organization, employee):
    got = jp.employee_summary(db, organization.id, employee.id, as_of=date(2026, 6, 15))
    assert got["taxProfile"] == {"state": "MISSING", "row": None}
    assert got["countryCode"] == "JP" and got["myNumbers"] == []

    for start in (date(2026, 1, 1), date(2026, 4, 1)):
        db.add(PayrollJpWorkerTaxProfile(
            organization_id=organization.id, employee_id=employee.id, effective_from=start,
            residency_status="RESIDENT", declaration_class="PRIMARY", dependants_count=0,
            status="ACTIVE"))
    db.add(PayrollJpAttendanceApproval(
        organization_id=organization.id, employee_id=employee.id, period_start=date(2026, 6, 1),
        period_end=date(2026, 6, 30), fingerprint="0" * 64, row_count=20, status="REQUESTED",
        created_by_id=1))
    db.commit()
    got = jp.employee_summary(db, organization.id, employee.id, as_of=date(2026, 6, 15))
    # Two ACTIVE versions in force are reported as ambiguous, never resolved.
    assert got["taxProfile"]["state"] == "AMBIGUOUS" and got["taxProfile"]["count"] == 2
    assert got["attendanceApprovals"][0]["status"] == "REQUESTED"
    assert got["attendanceApprovals"][0]["rowCount"] == 20


def test_employee_summary_refuses_another_organisations_employee(db, organization, employee):
    with pytest.raises(NotFoundException):
        jp.employee_summary(db, organization.id + 1, employee.id)


def test_new_routes_sit_behind_the_japan_router_guard():
    from app.modules.payroll.japan_org_router import router

    paths = {route.path for route in router.routes}
    assert {"/japan/bonus-reports", "/japan/employees/{employee_id}/summary"} <= paths
    assert any(getattr(dep.dependency, "__name__", "") == "require_japan_tenant"
               for dep in router.dependencies)


def _payslip(db, organization, employee, country, snapshot):
    run = PayrollRun(organization_id=organization.id, period_label="2026-06",
                     period_start=date(2026, 6, 1), period_end=date(2026, 6, 30),
                     pay_date=date(2026, 6, 25), status="Draft")
    db.add(run)
    db.flush()
    item = PayslipItem(payroll_run_id=run.id, employee_id=employee.id, organization_id=organization.id,
                       employee_name=employee.name, country_code=country,
                       jp_calculation_snapshot=snapshot)
    db.add(item)
    db.commit()
    return item, run


def test_payslip_carries_the_jp_result_without_the_frozen_inputs(db, organization, employee):
    from app.modules.payroll.service import _serialize_payslip

    snapshot = {"jp_wht": "5000", "jp_bonus": None, "trace": {"jurisdiction": "JP"},
                "frozenContext": {"rateMap": {"jp_epi_total": {"flat_amount": "18.3"}}}}
    item, run = _payslip(db, organization, employee, "JP", snapshot)
    got = _serialize_payslip(item, run, "JP")["jpCalculationSnapshot"]
    assert got["jp_wht"] == "5000" and got["trace"] == {"jurisdiction": "JP"}
    assert "frozenContext" not in got


def test_payslip_snapshot_is_gated_to_japan(db, organization, employee):
    from app.modules.payroll.service import _serialize_payslip

    item, run = _payslip(db, organization, employee, "ZA", {"jp_wht": "1"})
    assert _serialize_payslip(item, run, "ZA")["jpCalculationSnapshot"] is None


# ── Bug 39 (2026-12-17): employee tax declaration records ─────────────────────────────────────────────────────────────

def _jp_template(db, report_type):
    from app.modules.payroll.models import ReportTemplate

    t = ReportTemplate(template_key=report_type.replace("_", "-"), name=report_type, report_type=report_type,
                       jurisdiction_country="JP", reporting_year="2026", version="1.0", status="Active",
                       document_scope="PER_EMPLOYEE")
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def test_dependents_declaration_lists_profile_versions_and_marks_the_one_in_force(db, organization, employee):
    from app.modules.payroll import service

    old = PayrollJpWorkerTaxProfile(organization_id=organization.id, employee_id=employee.id, effective_from=date(2025, 1, 1),
                                    effective_to=date(2026, 3, 31), residency_status="RESIDENT", declaration_class="PRIMARY",
                                    dependants_count=1, status="SUPERSEDED")
    new = PayrollJpWorkerTaxProfile(organization_id=organization.id, employee_id=employee.id, effective_from=date(2026, 4, 1),
                                    residency_status="RESIDENT", declaration_class="PRIMARY", dependants_count=2,
                                    declaration_received_on=date(2026, 3, 20), status="ACTIVE")
    db.add_all([old, new])
    db.commit()
    report = service.generate_jp_declaration_record(db, organization.id, _jp_template(db, "JP_DEPENDENTS_DECLARATION").id,
                                                    employee.id, 2026, actor_id=None)
    versions = report.rendered_data["versions"]
    assert [(v["values"]["dependantsCount"], v["current"]) for v in versions] == [(1, False), (2, True)]
    assert report.rendered_data["current"]["values"]["declarationReceivedOn"] == "2026-03-20"
    assert "my_number" not in str(report.rendered_data).lower()


def test_yea_declarations_show_every_version_for_the_tax_year(db, organization, employee):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollJpYeaDeclaration

    first = PayrollJpYeaDeclaration(organization_id=organization.id, employee_id=employee.id, tax_year=2026,
                                    declaration_type="INSURANCE_PREMIUMS", payload={"life": "40000"}, status="SUPERSEDED")
    second = PayrollJpYeaDeclaration(organization_id=organization.id, employee_id=employee.id, tax_year=2026,
                                     declaration_type="INSURANCE_PREMIUMS", payload={"life": "50000", "earthquake": "10000"},
                                     evidence_ref="receipt-2026", status="APPROVED")
    other_year = PayrollJpYeaDeclaration(organization_id=organization.id, employee_id=employee.id, tax_year=2025,
                                         declaration_type="INSURANCE_PREMIUMS", payload={"life": "30000"}, status="APPROVED")
    spouse = PayrollJpYeaDeclaration(organization_id=organization.id, employee_id=employee.id, tax_year=2026,
                                     declaration_type="SPOUSE", payload={"spouse_income": "900000"}, status="DRAFT")
    db.add_all([first, second, other_year, spouse])
    db.commit()
    report = service.generate_jp_declaration_record(db, organization.id, _jp_template(db, "JP_INSURANCE_DECLARATION").id,
                                                    employee.id, 2026, actor_id=None)
    assert [v["values"]["life"] for v in report.rendered_data["versions"]] == ["40000", "50000"]
    assert report.rendered_data["current"]["evidenceRef"] == "receipt-2026"
    spouse_report = service.generate_jp_declaration_record(
        db, organization.id, _jp_template(db, "JP_SPOUSE_DECLARATION").id, employee.id, 2026, actor_id=None)
    assert spouse_report.rendered_data["current"] is None                      # a DRAFT is never the one in use
    assert spouse_report.rendered_data["versions"][0]["status"] == "DRAFT"


def test_declaration_records_refuse_non_japan_employees_and_map_to_the_employee_panel(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    other = PayrollEmployee(organization_id=organization.id, employee_code="SG-X", name="Not Japan", country_code="SG")
    db.add(other)
    db.commit()
    with pytest.raises(BadRequestException):
        service.generate_jp_declaration_record(db, organization.id, _jp_template(db, "JP_HOUSING_LOAN_DECLARATION").id,
                                               other.id, 2026, actor_id=None)
    assert service._catalog_generator("JP", "JP_HOUSING_LOAN_DECLARATION") == "jp_employee"


def test_jp_filing_calendar_2026():
    from scripts.seed_statutory_report_templates import jp_filing_calendar_2026

    rows = {(r[0], r[1]): r[3] for r in jp_filing_calendar_2026()}
    assert len(rows) == 13
    assert rows[("JP_WHT_SI_SUMMARY", "2026-01")] == date(2026, 2, 10)
    assert rows[("JP_WHT_SI_SUMMARY", "2026-09")] == date(2026, 10, 12)             # Sat 10 Oct -> Mon 12 Oct
    assert rows[("JP_GENSEN_PREVIEW", "ANNUAL")] == date(2027, 2, 1)                 # Sun 31 Jan 2027 -> Mon 1 Feb
