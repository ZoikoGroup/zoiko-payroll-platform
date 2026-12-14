"""ZA readiness parity: whatever the ZA engine blocks on a fact, payroll readiness must name (so "Nothing is missing" can never coexist with an
engine-blocked employee). The blocks are produced by the engine's own functions, not re-implemented here."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.test_south_africa_service import _employee, _profile, _registration
from app.modules.payroll import readiness, south_africa_service as svc
from app.modules.payroll.engine.countries import south_africa as eng

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))


class _Pack:
    organization_id = 1
    standard = False          # the strict engine (pack / fact verification); the default engine uses stated defaults

    def __init__(self, standard=False):
        self.standard = standard
        self.fallbacks = []
        self.pay_date = PERIOD[1]

    def note(self, text):
        self.fallbacks.append(text)

    def block(self, key, reason):
        raise eng.ZACalculationBlockedError(key, reason, 1)

    def require_text(self, key):
        return "MONTHLY"


def _blocked_key(fn):
    try:
        fn()
    except eng.ZACalculationBlockedError as exc:
        return exc.key
    return None


def _ctx(db, org, emp):
    inputs = svc.resolve_za_calc_inputs(db, org.id, emp, PERIOD[1])
    ctx = SimpleNamespace(pay_date=PERIOD[1], pay_frequency="MONTHLY", date_of_birth=emp.date_of_birth, **inputs)
    return ctx, inputs["za_statutory_profile"]


def _findings(db, org, emp_id=None):
    out = readiness.payroll_readiness(db, org.id, "ZA", PERIOD, pay_date=PERIOD[1])
    emp = {f["key"] for f in out["employees"] if emp_id is None or f["employeeId"] == emp_id}
    return emp, {f["key"] for f in out["org"]}


def _ready_employee(db, org, code="ZA-R1"):
    emp = _employee(db, org, code=code)
    emp.date_of_birth = date(1990, 1, 1)
    emp.compliance_fields = {"national_id": "8001015009087", "tax_number": "1234567890"}
    db.flush()
    return emp


def _register(db, org):
    row = _registration(db, org)
    svc.approve_za_employer_registration(db, row.id, approver_id=2, organization_id=org.id)
    return row


def test_a_fully_set_up_employee_is_clean_and_the_engine_agrees(db, organization):
    emp = _ready_employee(db, organization)
    _profile(db, organization, emp)
    _register(db, organization)
    ctx, profile = _ctx(db, organization, emp)
    assert _blocked_key(lambda: eng.resolve_applicability(ctx, profile, _Pack())) is None
    emp_keys, org_keys = _findings(db, organization, emp.id)
    assert not {k for k in emp_keys if k.startswith("za.")} and "za.org.employer_registration" not in org_keys


@pytest.mark.parametrize("setup,engine_key,readiness_key", [
    ("no_profile", "za_statutory_profile", "za.employee.statutory_profile"),
    ("no_dob", "date_of_birth", "za.employee.date_of_birth"),
    ("no_tax_number", "za_tax_number", "za.employee.tax_number"),
    ("non_resident", "za_scope", "za.employee.profile_scope"),
    ("non_standard", "za_scope", "za.employee.profile_scope"),
    ("sez", "za_scope", "za.employee.profile_scope"),
    ("no_registration", "za_employer_registration", "za.org.employer_registration"),
])
def test_every_applicability_block_has_a_readiness_row(db, organization, setup, engine_key, readiness_key):
    emp = _ready_employee(db, organization)
    profile_overrides = {"non_resident": {"za_tax_residency": "NON_RESIDENT"}, "non_standard": {"za_employment_type": "NON_STANDARD"},
                         "sez": {"za_sez_employee": True}}.get(setup, {})
    if setup != "no_profile":
        _profile(db, organization, emp, **profile_overrides)
    if setup == "no_dob":
        emp.date_of_birth = None
    if setup == "no_tax_number":
        emp.compliance_fields = {"national_id": "8001015009087"}
    if setup != "no_registration":
        _register(db, organization)
    db.flush()
    ctx, profile = _ctx(db, organization, emp)
    assert _blocked_key(lambda: eng.resolve_applicability(ctx, profile, _Pack())) == engine_key
    out = readiness.payroll_readiness(db, organization.id, "ZA", PERIOD, pay_date=PERIOD[1])
    rows = [f for f in (*out["org"], *out["employees"]) if f["key"] == readiness_key]
    assert rows, (setup, out)
    # Skip-and-continue (2026-12-14): MISSING data is calculated on a stated default, so its row is a warning; scope
    # (non-resident / non-standard / SEZ) is wrong data and still blocks, in the default engine too.
    missing = setup in ("no_profile", "no_dob", "no_tax_number", "no_registration")
    assert all(f.get("severity") == ("warning" if missing else "blocking") for f in rows), (setup, rows)
    pack = _Pack(standard=True)
    assert _blocked_key(lambda: eng.resolve_applicability(ctx, profile, pack)) == (None if missing else engine_key)
    if missing:
        assert pack.fallbacks


def test_a_draft_only_registration_says_awaiting_approval(db, organization):
    _registration(db, organization)                                     # DRAFT, never approved
    out = readiness.payroll_readiness(db, organization.id, "ZA", PERIOD, pay_date=PERIOD[1])
    row = next(f for f in out["org"] if f["key"] == "za.org.employer_registration")
    assert "awaiting approval" in row["reason"]


def test_uif_and_medical_blocks_have_readiness_rows(db, organization):
    director = _ready_employee(db, organization, "ZA-D")
    _profile(db, organization, director, za_is_director=True, za_uif_excluded=None)
    member = _ready_employee(db, organization, "ZA-M")
    _profile(db, organization, member, za_medical_scheme_member=True, za_medical_dependants=None)
    _register(db, organization)
    _ctx_d, prof_d = _ctx(db, organization, director)
    assert _blocked_key(lambda: eng.compute_uif(_ctx_d, prof_d, _Pack(), Decimal("1000"), lambda v: v)) == "za_uif_excluded"
    # Skip-and-continue (2026-12-14): the default engine treats the director as contributing and the member as having no
    # dependants, so readiness no longer reports either as missing.
    pack = eng._Pack({}, 1, standard=True, pay_date=PERIOD[1])          # the real reader: published UIF values fill the empty map
    uif = eng.compute_uif(_ctx_d, prof_d, pack, Decimal("1000"), lambda v: v)
    assert uif["employee"] == Decimal("10") and any("ZA_DIRECTOR_UIF_DEFAULTED" in f for f in pack.fallbacks)
    assert "za.employee.uif_status" not in _findings(db, organization, director.id)[0]
    assert "za.employee.medical_dependants" not in _findings(db, organization, member.id)[0]


def test_a_germany_employee_without_a_statutory_profile_is_named_by_readiness(db, organization):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=organization.id, employee_code="DE-1", name="De One", country_code="DE", status="Active",
                        date_of_joining=date(2020, 1, 1), compliance_fields={})
    db.add(e)
    db.commit()
    out = readiness.payroll_readiness(db, organization.id, "DE", PERIOD, pay_date=PERIOD[1])
    assert any(f["key"] == "de.employee.statutory_profile" and f["employeeId"] == e.id for f in out["employees"])
