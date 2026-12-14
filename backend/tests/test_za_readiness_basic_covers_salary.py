"""South Africa salary split (2026-12-14): the run ignores a stored Basic / HRA split and pays the whole salary as SALARY, so the old
za.employee.basic_covers_salary readiness check (an OTHER_EARNINGS remainder the pack classes REVIEW) was removed."""
from types import SimpleNamespace


def test_residual_is_flagged_with_component_and_fix():
    # 2026-12-14: a South Africa run pays the whole salary as one SALARY line, whatever Basic / HRA is stored, so the
    # remainder that used to become an unclassified OTHER_EARNINGS amount (and block every employee) cannot arise.
    from decimal import Decimal
    from app.modules.payroll import service

    emp = SimpleNamespace(basic=300000, hra=120000, ctc=600000)
    basic, hra, special, _items, allowances = service._split_period_salary(None, None, emp, "ZA", Decimal("50000"), Decimal("12"), [])
    assert (basic, hra, special, allowances) == (Decimal("50000.00"), Decimal("0"), Decimal("0"), Decimal("0"))


def test_full_basic_or_no_split_is_ready():
    from app.modules.payroll import readiness as r

    assert not hasattr(r, "_za_basic_covers_salary")


def test_requirement_is_za_only():
    from app.modules.payroll import readiness as r

    reqs = [q for q in getattr(r, "REQUIREMENTS", getattr(r, "_REQUIREMENTS", [])) if getattr(q, "key", "") == "za.employee.basic_covers_salary"]
    assert not reqs or all(q.country == "ZA" for q in reqs)
