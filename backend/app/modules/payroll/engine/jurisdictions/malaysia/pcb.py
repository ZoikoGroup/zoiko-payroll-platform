"""PCB / MTD (ZP-MY-ENG-001 §5; MY-009) — LHDN computerised calculation.

Implements LHDN's "Specification for Monthly Tax Deduction (MTD) Calculations using Computerized Calculation"
for the tax year (2026 edition, updated 01 January 2026; Table 1 and the deductions live in
malaysia_content.PCB_TABLES / PCB_RELIEFS with the document's checksum). Reconciled to the worked examples of
the specification's Exhibit 5 (tests/test_malaysia_pcb_2026.py).

Resident employee, normal remuneration (section D.b.1):
    MTD = [(P - M) x R + B - (Z + X)] / (n + 1)
    P   = (Y - K) + (Y1 - K1) + (Y2 - K2) x n + (Yt - Kt) - (D + S + DU + SU + QC + LP + LP1)
Additional remuneration (D.b.2): the year's tax with the additional pay, less the year's MTD on normal pay
(X + MTD x (n + 1)) and zakat paid. Non-resident (D.a): the flat rate on the remuneration.
Terms (part E): figures truncated to two decimals; the deduction rounded UP to the next five sen; a deduction
under the minimum is not made; zakat for the month reduces the normal-pay deduction.

Out of scope here (they block with a named reason, never an estimate): the Returning Expert Programme,
knowledge workers in a specified region and the C-suite formula (sections D.b.3-5).
"""
from __future__ import annotations

from datetime import date
from decimal import ROUND_DOWN, ROUND_UP, Decimal

from app.modules.payroll.engine.countries import malaysia_content as content
from app.modules.payroll.engine.jurisdictions.malaysia.pack import HUNDRED, ZERO, MyPack, as_date, dec, field, \
    in_window, money, upper

_CENT = Decimal("0.01")
_FIVE_SEN = Decimal("0.05")
_SPECIAL_SCHEMES = ("REP", "KNOWLEDGE_WORKER", "C_SUITE")


def _t2(value) -> Decimal:
    """Part E rule 1: two decimals, the following figures omitted."""
    return dec(value).quantize(_CENT, rounding=ROUND_DOWN)


def _five_sen_up(value) -> Decimal:
    """Part E rule 2: rounded UP to the next five sen."""
    return (dec(value) / _FIVE_SEN).quantize(Decimal("1"), rounding=ROUND_UP) * _FIVE_SEN


def _year_content(pack: MyPack, year: int) -> tuple:
    if year in content.PCB_TABLES:
        return content.PCB_TABLES[year], content.PCB_RELIEFS[year]
    earlier = [y for y in content.PCB_TABLES if y <= year]
    latest = max(earlier) if earlier else min(content.PCB_TABLES)     # before the first loaded year: its table
    pack.fallback("MY_PCB_TABLE_CARRIED_FORWARD", f"the {latest} LHDN MTD table is used until the {year} table "
                                                  "is loaded")
    return content.PCB_TABLES[latest], content.PCB_RELIEFS[latest]


def annual_tax(table, chargeable, category: int) -> Decimal:
    """(P - M) x R + B from Table 1; P up to the first band bears no tax; never below zero."""
    p = dec(chargeable)
    band = None
    for row in table:
        if p > dec(row[0]):
            band = row
    if band is None:
        return ZERO
    b = dec(band[4] if category == 2 else band[3])
    return max((p - dec(band[1])) * dec(band[2]) / HUNDRED + b, ZERO)


def _declared(declarations, kind: str, on: date) -> list:
    return [d for d in declarations or [] if upper(field(d, "declaration_type")) == kind
            and upper(field(d, "status")) == "APPROVED"
            and in_window(field(d, "effective_from"), field(d, "effective_to"), on)]


def _value(declaration) -> dict:
    return field(declaration, "value") or {}


def _claims(declaration) -> Decimal:
    return sum((dec(v) for v in (_value(declaration).get("claims") or {}).values()), ZERO)


def compute(pack: MyPack, *, normal, additional, epf_normal, epf_total, declarations, residence, ytd,
            period_start: date, period_end: date, tax_facts=None, tp1_earlier=ZERO) -> dict:
    tax_facts = tax_facts or {}
    year, month = period_end.year, period_end.month
    table, reliefs = _year_content(pack, year)
    y1, yt = _t2(normal), _t2(additional)
    if upper(tax_facts.get("scheme")) in _SPECIAL_SCHEMES:
        # Owner decision 2026-12-11 (nobody blocked): the ordinary schedule is used, recorded for review.
        pack.fallback(f"MY_PCB_SCHEME_STANDARD:{upper(tax_facts['scheme'])}",
                      "this special PCB scheme is not calculated: the ordinary resident schedule is used - review")
    minimum = dec(reliefs["minimum_deduction"])
    cp38 = sum((dec(_value(d).get("amount")) for d in _declared(declarations, "CP38", period_end)), ZERO)
    if residence == "NON_RESIDENT":
        rate = dec(reliefs["non_resident_rate_pct"])
        mtd = _five_sen_up(_t2((y1 + yt) * rate / HUNDRED))
        return {"pcb": mtd + cp38, "normal": mtd, "additional": ZERO, "cp38": cp38, "zakat": ZERO,
                "accumulate": {"PCB_GROSS_NORMAL": y1, "PCB_GROSS_ADDITIONAL": yt, "PCB_PAID": mtd,
                               "CP38_PAID": cp38},
                "trace": {"method": "NON_RESIDENT_FLAT", "ratePct": str(rate), "remuneration": money(y1 + yt),
                          "mtd": money(mtd), "source": content.PCB_SPEC_SOURCE}}

    try:
        category = int(tax_facts.get("category") or content.DEFAULT_TAX_CATEGORY)
    except (TypeError, ValueError):
        category = None
    if category not in content.TAX_CATEGORIES:
        category, tax_facts = content.DEFAULT_TAX_CATEGORY, {**tax_facts, "category": None}
    if not tax_facts.get("category"):
        pack.fallback("MY_TAX_CATEGORY_STANDARD", "no tax category recorded: category 1 (single, no children) "
                                                  "is used")
    children = dec(tax_facts.get("child_units") or 0) if category != 1 else ZERO
    d = dec(reliefs["individual"])
    s = dec(reliefs["spouse"]) if category == 2 else ZERO
    du = dec(reliefs["disabled"]) if tax_facts.get("disabled") else ZERO
    su = dec(reliefs["disabled_spouse"]) if (tax_facts.get("spouse_disabled") and category == 2) else ZERO
    qc = dec(reliefs["child"]) * children
    # LP1: TP1 claims made for this month; LP: TP1 claims of earlier months in the tax year (from the service).
    lp1 = sum((_claims(t) for t in _declared(declarations, "TP1", period_end)
               if (as_date(field(t, "effective_from")) or period_start) >= period_start), ZERO)
    lp = dec(tp1_earlier)
    cap = dec(reliefs["epf_relief_cap"])

    y = dec(ytd.get("PCB_GROSS_NORMAL")) + dec(ytd.get("PCB_GROSS_ADDITIONAL"))
    k = min(dec(ytd.get("PCB_EPF_RELIEF_USED")), cap)
    x = dec(ytd.get("PCB_PAID"))
    z = dec(ytd.get("ZAKAT_PAID"))
    zakat = sum((dec(_value(zk).get("amount")) for zk in _declared(declarations, "ZAKAT", period_end)), ZERO)
    n = content.PCB_MONTHS_IN_YEAR - month
    k1 = min(_t2(epf_normal), max(cap - k, ZERO))
    kt = min(_t2(dec(epf_total) - dec(epf_normal)), max(cap - k - k1, ZERO)) if yt > ZERO else ZERO
    kt = max(kt, ZERO)
    deductions = d + s + du + su + qc + lp + lp1

    def chargeable(with_additional: bool) -> tuple:
        k_t = kt if with_additional else ZERO
        k2 = max(min(_t2((cap - (k + k1 + k_t)) / n), k1), ZERO) if n else ZERO
        p = (y - k) + (y1 - k1) + (y1 - k2) * n - deductions
        if with_additional:
            p += yt - k_t
        return _t2(p), k2

    p_normal, k2 = chargeable(False)
    tax_normal = annual_tax(table, p_normal, category)
    raw = _t2((tax_normal - (z + x)) / (n + 1))
    mtd_normal = _five_sen_up(raw) if raw > ZERO else ZERO
    if mtd_normal < minimum:
        mtd_normal = ZERO                                           # part E rule 3
    net_normal = max(mtd_normal - zakat, ZERO)                      # rule 4: after zakat, deducted as calculated
    trace = {"method": "RESIDENT_COMPUTERISED", "category": category, "n": n, "Y": money(y), "K": money(k),
             "Y1": money(y1), "K1": money(k1), "K2": money(k2), "Yt": money(yt), "Kt": money(kt),
             "D": money(d), "S": money(s), "DU": money(du), "SU": money(su), "QC": money(qc), "LP": money(lp),
             "LP1": money(lp1), "X": money(x), "Z": money(z), "P": money(p_normal),
             "annualTax": money(tax_normal), "mtdNormal": money(mtd_normal), "zakat": money(zakat),
             "source": content.PCB_SPEC_SOURCE}
    mtd_additional = ZERO
    if yt > ZERO:
        year_mtd = x + mtd_normal * (n + 1)                         # Step 1 [E]
        p_total, k2_total = chargeable(True)
        tax_total = annual_tax(table, p_total, category)            # Step 3
        raw_add = _t2(tax_total - (year_mtd + z))                   # Step 4
        mtd_additional = _five_sen_up(raw_add) if raw_add > ZERO else ZERO
        if mtd_additional < minimum:
            mtd_additional = ZERO
        trace.update({"PWithAdditional": money(p_total), "K2WithAdditional": money(k2_total),
                      "annualTaxWithAdditional": money(tax_total), "yearMtd": money(year_mtd),
                      "mtdAdditional": money(mtd_additional)})
    pcb = net_normal + mtd_additional                               # Step 5
    trace["pcb"] = money(pcb)
    return {"pcb": pcb + cp38, "normal": net_normal, "additional": mtd_additional, "cp38": cp38, "zakat": zakat,
            "accumulate": {"PCB_GROSS_NORMAL": y1, "PCB_GROSS_ADDITIONAL": yt, "PCB_PAID": pcb,
                           "PCB_EPF_RELIEF_USED": k1 + kt, "ZAKAT_PAID": zakat, "CP38_PAID": cp38},
            "trace": trace}
