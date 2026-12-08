"""The Japan TEST pack (JP-TEST-SYNTHETIC): plan builder and loader, shared by scripts/load_jp_test_pack.py and the Super Admin action
(Super Admin > Compliance > Japan > "Load TEST pack"), so a deployed backend can load it without database access from a laptop.

Every synthetic value is labelled "TEST - not statutory". The pack is invisible to every organization that is not flagged is_test_org.
apply_jp_test_pack_plan only ever creates / refreshes a pack whose is_test_pack is true; a non-test pack with the same id is REFUSED (TestPackRefused).
"""

from decimal import Decimal
from typing import List, Tuple


class TestPackRefused(Exception):
    """The load would touch a pack that is not a test pack."""
    __test__ = False


TEST = "TEST - not statutory"
SPEC = "ZP-JP-ENG-001 v1.0"

# Where in ZP-JP-ENG-001 each source reference lives (S-codes are the evidence register entries in japan_content.py).
SECTION = {"S1": "§1-§3", "S2": "§1", "S3": "§8", "S4": "§2", "S5": "§8", "S6": "§5", "S7": "§5", "S8": "§5", "S9": "§5",
           "S10": "§5", "S11": "§5", "S12": "§5", "S13": "§6", "S14": "§6", "S15": "§6", "S16": "§4"}

# Values the document does not give. Every one is a placeholder chosen for testing only.
SYNTHETIC_SCALARS = {
    "jp_withholding_method": ("TABLES_ONLY", "tables only: the synthetic monthly table below, no computer method"),
    "jp_wht_rounding": ("DOWN_1", "round down to the yen"),
    "jp_wht_bonus_special_multiple": ("10", "special bonus calculation above 10x the prior month"),
    "jp_smr_min_payment_base_days": ("17", "synthetic minimum payment base days"),
    "jp_smr_adhoc_grade_gap": ("2", "synthetic minimum grade gap"),
    "jp_holiday_substitute_rule": (TEST, "policy placeholder"),
    "jp_wht_due_non_business_day_rule": (TEST, "policy placeholder"),
}
# Test mode does not support these, so they are left out entirely (the engine blocks the case that needs them).
SKIPPED_SCALARS = {"jp_yea_income_limit", "jp_yea_earthquake_cap", "jp_ei_agriculture_sake", "jp_ei_construction"}

WHT_STEP = 50000          # synthetic band width (JPY)
WHT_TOP = 1000000         # synthetic: the last band is open-ended above this
SMR_STEP = 10000
SMR_TOP = 1500000


def _d(value) -> Decimal:
    return Decimal(str(value))


def build_jp_test_pack_plan() -> dict:
    """The whole test pack as plain data. No database access: the dry run prints this."""
    from app.modules.payroll.engine.countries import japan_content as c

    scalars: List[dict] = []
    order = 0
    for (key, label, ee, er, flat, text, src, _pending, eff_from, eff_to) in c.JP_SCALAR_CONTENT:
        if key in SKIPPED_SCALARS:
            continue
        synthetic = key in SYNTHETIC_SCALARS
        if synthetic:
            value, why = SYNTHETIC_SCALARS[key]
            kind = c.JP_PARAMETER_KEYS[key]
            text_value = value if kind == "text" else None
            flat_value = _d(value) if kind != "text" else None
            ee = er = None
            shown = f"{TEST}: {why}"
            text = text_value
            flat = flat_value
            if key in ("jp_holiday_substitute_rule", "jp_wht_due_non_business_day_rule"):
                text = TEST
            label_out = f"{TEST} - {label}"[:100]
        else:
            shown = f"{SPEC} {SECTION.get(src, '')} {src}".strip()
            label_out = f"{label} [{SPEC} {SECTION.get(src, '')}]"[:100]
        order += 1
        scalars.append(dict(key=key, label=label_out, ee=ee, er=er, flat=flat, text=text, src=src, eff_from=eff_from,
                            eff_to=eff_to, synthetic=synthetic, note=shown, order=order))
    # The employment-insurance rate is dated April-March in the document; the test window runs to the end of 2027, so the
    # same placeholder is repeated for April-December 2027 and labelled TEST (the document gives no FY2027 rate).
    from datetime import date

    for row in [r for r in scalars if r["key"] in ("jp_ei_general",)]:
        order += 1
        scalars.append({**row, "label": f"{TEST} - employment insurance 2027-04..2027-12 (placeholder, FY2027 not in the document)"[:100],
                        "eff_from": date(2027, 4, 1), "eff_to": date(2027, 12, 31), "synthetic": True, "order": order,
                        "note": f"{TEST}: FY2027 rate not in the document"})
    order += 1
    scalars.append(dict(key=c.TEST_PACK_MARKER_KEY, label=f"{TEST} - marks this pack as synthetic test data", ee=None, er=None, flat=None,
                        text=c.TEST_BANNER, src=None, eff_from=None, eff_to=None, synthetic=True, note=TEST, order=order))

    slabs: List[dict] = []

    def add(rule, **kw):
        slabs.append(dict(rule=rule, **kw))

    # Withholding monthly: tax = 5% of the band's lower bound less 1,000 per dependant (never below 0): TEST only.
    edges = list(range(0, WHT_TOP, WHT_STEP))
    for column in ("PRIMARY", "SECONDARY"):
        for dep in range(0, 8):
            for i, low in enumerate(edges):
                high = None if i == len(edges) - 1 else low + WHT_STEP
                tax = max(Decimal("0"), (_d(low) * Decimal("0.05")).quantize(Decimal("1")) - Decimal(1000 * dep))
                add(c.JP_WHT_MONTHLY_RULE, tax_column=column, tax_table_number=str(dep), min_amount=_d(low),
                    max_amount=None if high is None else _d(high), flat_amount=tax, label=f"{TEST}: monthly withholding band")
    # Bonus rate table by prior-month pay: 2% / 4% / 6%. PRIMARY by dependants; SECONDARY carries no dependants.
    bonus_bands = [(0, 300000, "2"), (300000, 600000, "4"), (600000, None, "6")]
    for column, deps in (("PRIMARY", range(0, 8)), ("SECONDARY", [None])):
        for dep in deps:
            for low, high, rate in bonus_bands:
                add(c.JP_WHT_BONUS_RULE, tax_column=column, tax_table_number=None if dep is None else str(dep), min_amount=_d(low),
                    max_amount=None if high is None else _d(high), rate_pct=_d(rate), label=f"{TEST}: bonus rate band")
    # SMR grades: HEALTH and PENSION, 10,000-wide bands; the SMR is the band's midpoint.
    grade_edges = list(range(0, SMR_TOP, SMR_STEP))
    for scheme in ("HEALTH", "PENSION"):
        for n, low in enumerate(grade_edges, start=1):
            last = n == len(grade_edges)
            add(c.JP_SMR_GRADE_RULE, filing_status=scheme, tax_table_number=str(n), min_amount=_d(low),
                max_amount=None if last else _d(low + SMR_STEP), flat_amount=_d(low + SMR_STEP // 2),
                label=f"{TEST}: SMR grade")
    # Health rate 10.00% for every prefecture; the minimum wage is the document's average (1,177 JPY) everywhere.
    for jis in c.JP_PREFECTURES:
        code = jis[0] if isinstance(jis, (tuple, list)) else jis
        add(c.JP_HEALTH_RATE_RULE, tax_regime="KYOKAI_KENPO", jurisdiction_state=str(code), rate_pct=_d("10.00"),
            effective_from=date(2026, 1, 1), label=f"{TEST}: health rate")
        add(c.JP_MIN_WAGE_RULE, jurisdiction_state=str(code), flat_amount=_d("1177"), effective_from=date(2026, 1, 1),
            label=f"{TEST}: minimum wage (the document's national average)")
    # Earning classes: the document's decisions are kept; every REVIEW row gets a TEST default.
    for (obligation, treatment, component, label, src) in c.JP_EARNING_CLASSES:
        if treatment == "REVIEW":
            if obligation == "WHT" and component == "COMMUTING_ALLOWANCE":
                treatment_out = "EXCLUDED"
            elif component == "OVERTIME" and obligation in ("OT_BASE", "MIN_WAGE"):
                treatment_out = "EXCLUDED"          # the engine refuses overtime inside its own premium base / the minimum-wage comparison
            elif component == "BONUS":
                treatment_out = "BONUS_PATH" if obligation in ("WHT", "SI") else "INCLUDED"
            else:
                treatment_out = "INCLUDED"
            tag = f"{TEST}: default"
        else:
            treatment_out, tag = treatment, f"{SPEC} {SECTION.get(src, '')}"
        add(c.JP_EARNING_CLASS_RULE, obligation=obligation, component=component, treatment=treatment_out, synthetic=treatment == "REVIEW",
            label=f"{tag} - {label}"[:150], src=src)
    return {"scalars": scalars, "slabs": slabs}


def summarise_jp_test_pack_plan(plan: dict) -> List[str]:
    from collections import Counter

    lines = []
    sc = plan["scalars"]
    lines.append(f"scalar rows: {len(sc)}  (from the document: {sum(1 for r in sc if not r['synthetic'])}, synthetic TEST: {sum(1 for r in sc if r['synthetic'])})")
    for r in sc:
        value = r["text"] if r["text"] is not None else (r["flat"] if r["flat"] is not None else f"{r['ee']}/{r['er']}")
        lines.append(f"    {'TEST ' if r['synthetic'] else 'DOC  '} {r['key']:<38} {str(value):<28} {r['eff_from'] or ''}..{r['eff_to'] or ''}")
    by = Counter(s["rule"] for s in plan["slabs"])
    lines.append(f"table rows: {len(plan['slabs'])}")
    for rule, n in sorted(by.items()):
        lines.append(f"    {rule:<20} {n}")
    classes = [s for s in plan["slabs"] if s["rule"] == "JP_EARNING_CLASS"]
    for s in classes:
        lines.append(f"    class {s['obligation']:<8} {s['component']:<20} {s['treatment']:<11} {'TEST default' if s['synthetic'] else 'document'}")
    lines.append("    JP_YEA_*             0   (year-end adjustment is not supported in test mode: a year-end case stays blocked)")
    lines.append("    JP_HOLIDAY           0   (holidays empty by design)")
    return lines


def apply_jp_test_pack_plan(db, plan: dict) -> dict:
    """Create or refresh the test pack. Only a pack with is_test_pack = true is ever rewritten."""
    from datetime import date
    from app.modules.payroll.engine.countries import japan_content as c
    from app.modules.payroll.models import ContributionRate, JurisdictionPack, SourceArtifact, TaxSlab

    pack_id, window_from, window_to = c.JP_TEST_PACK
    pack = db.query(JurisdictionPack).filter(JurisdictionPack.pack_id == pack_id, JurisdictionPack.version == "1.0").first()
    if pack is not None and not pack.is_test_pack:
        raise TestPackRefused(f"{pack_id} v1.0 exists but is not a test pack; nothing was written.")
    artifact = db.query(SourceArtifact).filter(SourceArtifact.form_number == "ZP-JP-ENG-001 TEST").first()
    if artifact is None:
        artifact = SourceArtifact(agency="Zoiko (synthetic)", title=f"{TEST}: Japan test pack values", form_number="ZP-JP-ENG-001 TEST")
        db.add(artifact)
        db.flush()
    created = pack is None
    if pack is None:
        pack = JurisdictionPack(pack_id=pack_id, version="1.0", jurisdiction_country="JP", pack_type="tax",
                                effective_from=window_from, effective_to=window_to)
        db.add(pack)
        db.flush()
    pack.is_test_pack = True
    pack.status = "Active"
    pack.effective_from, pack.effective_to = window_from, window_to
    pack.tax_year = c.TAX_YEAR
    pack.currency = c.CURRENCY
    pack.regulatory_authority = f"{TEST}"
    pack.source_document_id = artifact.id
    db.query(ContributionRate).filter(ContributionRate.jurisdiction_pack_id == pack.id).delete()
    db.query(TaxSlab).filter(TaxSlab.jurisdiction_pack_id == pack.id).delete()
    for r in plan["scalars"]:
        ee = f"{r['ee']}%" if r["ee"] is not None else "-"
        er = f"{r['er']}%" if r["er"] is not None else "-"
        total = r["text"] if r["text"] is not None else (str(r["flat"]) if r["flat"] is not None else f"{ee} / {er}")
        db.add(ContributionRate(jurisdiction_pack_id=pack.id, organization_id=None, jurisdiction_country="JP", component_key=r["key"],
                                label=r["label"], employee_share=ee[:50], employer_share=er[:50], total=str(total)[:50],
                                employee_rate_pct=_d(r["ee"]) if r["ee"] is not None else None,
                                employer_rate_pct=_d(r["er"]) if r["er"] is not None else None,
                                flat_amount=r["flat"], text_value=r["text"], effective_from=r["eff_from"], effective_to=r["eff_to"],
                                source_document_id=artifact.id, sort_order=r["order"]))
    for n, s in enumerate(plan["slabs"], start=1):
        kw = dict(jurisdiction_pack_id=pack.id, organization_id=None, jurisdiction_country="JP", rule_type=s["rule"],
                  min_amount=s.get("min_amount", Decimal("0")), max_amount=s.get("max_amount"),
                  rate_pct=s.get("rate_pct", Decimal("0")), rate_label=s["label"][:150], tax_formula=f"{TEST}"[:150],
                  source_document_id=artifact.id, sort_order=n)
        if s["rule"] == c.JP_EARNING_CLASS_RULE:
            kw.update(filing_status=s["component"], tax_regime=s["obligation"], assessment_basis=s["treatment"],
                      tax_formula=f"{s['obligation']}: {s['component']} {s['treatment']}"[:150])
        else:
            for f in ("tax_column", "tax_table_number", "filing_status", "tax_regime", "jurisdiction_state", "flat_amount", "effective_from"):
                if s.get(f) is not None:
                    kw[f] = s[f]
        db.add(TaxSlab(**kw))
    db.flush()
    return {"packId": pack.id, "created": created, "scalars": len(plan["scalars"]), "slabs": len(plan["slabs"])}


def describe_jp_test_pack(db) -> dict:
    """Read only: what is there now and what a load would write (the dry run)."""
    from app.modules.payroll.models import JurisdictionPack

    plan = build_jp_test_pack_plan()
    existing = db.query(JurisdictionPack).filter(JurisdictionPack.pack_id == "JP-TEST-SYNTHETIC", JurisdictionPack.version == "1.0").first()
    if existing is None:
        state, would = "ABSENT", "create"
    elif existing.is_test_pack:
        state, would = "PRESENT", "refresh"
    else:
        state, would = "BLOCKED", "refuse"
    return {"packId": "JP-TEST-SYNTHETIC", "state": state, "wouldDo": would, "existingPackRowId": getattr(existing, "id", None),
            "scalarRows": len(plan["scalars"]), "tableRows": len(plan["slabs"]), "lines": summarise_jp_test_pack_plan(plan),
            "refusal": ("A pack with this id exists and is NOT a test pack: nothing will be written." if state == "BLOCKED" else None)}


def load_jp_test_pack_with_audit(db, actor_id, reason: str) -> dict:
    """Load / refresh the test pack and write the audit entry. Idempotent (a refresh replaces the test pack's own rows only)."""
    from app.modules.payroll.service import record_tax_audit

    before = describe_jp_test_pack(db)
    result = apply_jp_test_pack_plan(db, build_jp_test_pack_plan())
    db.commit()
    record_tax_audit(db, actor_id=actor_id, action="create" if result["created"] else "update", entity_type="jp_test_pack",
                     entity_id=result["packId"], legal_reference="TEST DATA - not statutory",
                     old_value={"state": before["state"]}, new_value={"state": "PRESENT", "scalarRows": result["scalars"],
                                                                      "tableRows": result["slabs"]}, reason=reason)
    return {**result, "state": "PRESENT"}
