"""Readiness "Fill in" for an employee-level card must land on THAT employee's record (Employees page, ?employee=<id>), never on a
generic listing / overview page (the Hong Kong "MPF exemption code" card used to open the Compliance overview). Lazy app.* imports."""
import dataclasses
from urllib.parse import parse_qs, urlparse

import pytest


def _finding(req, emp_id, name="Worker"):
    return {"key": req.key, "level": "employee", "category": req.category, "label": req.label, "severity": "blocking",
            "reason": "x is required", "country": req.country, "employeeId": emp_id, "employeeName": name, "employeeCode": f"E{emp_id}",
            "fix": dataclasses.asdict(req.fix) if req.fix else None}


def _build(findings):
    from app.modules.payroll import readiness_tasks

    tasks, _progress = readiness_tasks.build({"payDate": "2026-06-30", "pack": [], "org": [], "warnings": [], "employees": findings}, "Hong Kong")
    return tasks


def _employee_requirements():
    from app.modules.payroll.readiness import REQUIREMENTS

    return [r for r in REQUIREMENTS if r.level == "employee" and r.fix]


def test_hong_kong_mpf_exemption_code_card_goes_to_the_blocked_employee():
    from app.modules.payroll.readiness import REQUIREMENTS

    req = next(r for r in REQUIREMENTS if r.key == "hk.employee.mpf_exemption_code")
    (task,) = _build([_finding(req, 4242)])
    (action,) = task["actions"]
    assert action["kind"] == "link" and action["label"] == "Fill in"
    url = urlparse(action["path"])
    assert url.path == "/payroll/employees"                                   # not /payroll/compliances
    assert parse_qs(url.query) == {"employee": ["4242"], "focus": ["hkgMpfExemptionCode"]}


def test_several_blocked_employees_each_get_their_own_link():
    from app.modules.payroll.readiness import REQUIREMENTS

    req = next(r for r in REQUIREMENTS if r.key == "hk.employee.mpf_exemption_code")
    (task,) = _build([_finding(req, 11, "A"), _finding(req, 12, "B")])
    paths = {e["employeeId"]: e["fillInPath"] for e in task["employees"]}
    assert parse_qs(urlparse(paths[11]).query)["employee"] == ["11"]
    assert parse_qs(urlparse(paths[12]).query)["employee"] == ["12"]


@pytest.mark.parametrize("req", _employee_requirements(), ids=lambda r: r.key)
def test_every_employee_level_requirement_links_to_the_employees_own_record(req):
    from app.modules.payroll.readiness_tasks import _BULK_IMPORT_CARDS   # these keep the organisation-wide importer on the card

    (task,) = _build([_finding(req, 777)])
    (emp,) = task["employees"]
    url = urlparse(emp["fillInPath"])
    assert url.path == "/payroll/employees" and parse_qs(url.query)["employee"] == ["777"], (req.key, emp["fillInPath"])
    for action in task["actions"]:
        if action["kind"] == "link" and task["fix"]["kind"] != "employee_form" and req.key not in _BULK_IMPORT_CARDS:
            assert parse_qs(urlparse(action["path"]).query).get("employee") == ["777"]


def test_japan_profile_card_rows_link_to_each_employee_with_the_japan_records_focus():
    from app.modules.payroll.readiness import REQUIREMENTS

    req = next(r for r in REQUIREMENTS if r.key == "jp.employee.worker_tax_profile")
    (task,) = _build([_finding(req, 31, "A"), _finding(req, 32, "B")])
    for emp in task["employees"]:
        url = urlparse(emp["fillInPath"])
        assert url.path == "/payroll/employees"
        assert parse_qs(url.query) == {"employee": [str(emp["employeeId"])], "focus": ["jp_worker_tax_profile"]}
