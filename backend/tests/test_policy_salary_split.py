"""
tests/test_policy_salary_split.py
---------------------------------
Default salary split Basic 50% / HRA 20% / Special Allowance 30% (was
40 / 20 / 40), and scripts/policy_salary_split_backfill.py, which moves
existing policies still on 40/20 (dry run first, reversible).
"""

import json
from decimal import Decimal

from app.modules.organizations.models import Organization
from app.modules.payroll import service
from app.modules.payroll.policy.models import PayrollPolicy, PolicyAllowanceComponent
from app.modules.payroll.policy.service import get_active_policy
from scripts import policy_salary_split_backfill as backfill


def _org(db, code):
    org = Organization(organization_name=f"Org {code}", organization_code=code, country="IN")
    db.add(org)
    db.commit()
    return org


def _policy(db, code, basic, hra):
    org = _org(db, code)
    policy = get_active_policy(db, org.id)
    policy.basic_pct, policy.hra_pct = Decimal(basic), Decimal(hra)
    db.commit()
    return org, policy


def test_new_policy_defaults_to_50_20(db):
    org = _org(db, "SPLIT_NEW")
    policy = get_active_policy(db, org.id)
    assert (Decimal(policy.basic_pct), Decimal(policy.hra_pct)) == (Decimal("50"), Decimal("20"))
    assert service._resolve_salary_split_pct(db, org.id) == (Decimal("50"), Decimal("20"))


def test_fallback_without_an_organization_matches_the_default():
    assert service._resolve_salary_split_pct(None, None) == (Decimal("50"), Decimal("20"))


def test_backfill_changes_only_policies_still_on_40_20(db, tmp_path):
    _org_a, old = _policy(db, "SPLIT_OLD", "40", "20")
    _org_b, custom = _policy(db, "SPLIT_CUSTOM", "45", "25")
    _org_c, crowded = _policy(db, "SPLIT_FULL", "40", "20")
    db.add(PolicyAllowanceComponent(policy_id=crowded.id, key="transport", label="Transport", pct=Decimal("35")))
    db.commit()

    plan = backfill.build_plan(db)
    assert [c["policy_id"] for c in plan["changes"]] == [old.id]
    assert [s["policy_id"] for s in plan["skipped"]] == [crowded.id]          # 50 + 20 + 35 > 100
    assert custom.id not in {c["policy_id"] for c in plan["changes"]}
    # Dry run: nothing changed.
    db.refresh(old)
    assert Decimal(old.basic_pct) == Decimal("40")

    run_path = tmp_path / "run.json"
    result = backfill.apply_plan(db, plan, run_path, database="sqlite")
    assert result["applied"] == 1
    db.refresh(old)
    assert (Decimal(old.basic_pct), Decimal(old.hra_pct)) == (Decimal("50"), Decimal("20"))
    run = json.loads(run_path.read_text(encoding="utf-8"))
    assert run["status"] == "applied"

    reverted = backfill.revert_run(db, run)
    assert reverted["reverted"] == 1
    db.refresh(old)
    assert Decimal(old.basic_pct) == Decimal("40")


def test_backfill_skips_a_policy_whose_basic_is_locked(db, monkeypatch):
    _org, policy = _policy(db, "SPLIT_LOCKED", "40", "20")
    monkeypatch.setattr("app.modules.payroll.policy.service._resolve_policy_lock",
                        lambda db, organization_id: {"basic_pct": {"value": 40, "allowOverride": False}})
    plan = backfill.build_plan(db)
    assert plan["changes"] == []
    assert plan["skipped"][0]["policy_id"] == policy.id and "locked" in plan["skipped"][0]["reason"]


def test_revert_leaves_a_policy_edited_since_the_run(db, tmp_path):
    _org, policy = _policy(db, "SPLIT_EDITED", "40", "20")
    run_path = tmp_path / "run.json"
    backfill.apply_plan(db, backfill.build_plan(db), run_path, database="sqlite")
    policy.basic_pct = Decimal("55")                      # the organization changed it afterwards
    db.commit()
    result = backfill.revert_run(db, json.loads(run_path.read_text(encoding="utf-8")))
    assert result["reverted"] == 0 and len(result["skipped"]) == 1
    db.refresh(policy)
    assert Decimal(policy.basic_pct) == Decimal("55")
