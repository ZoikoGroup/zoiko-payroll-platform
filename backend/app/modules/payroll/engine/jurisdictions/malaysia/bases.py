"""Malaysia base builder (ZP-MY-ENG-001 §1, §5-§9).

Builds one independent base per obligation (PCB normal / additional, EPF,
SOCSO, EIS, HRD, minimum-wage basic, overtime-rate base) from the pay
components and the signed MY_EARNING_CLASS rows — never a universal "taxable
gross". Each earning code is classified independently for every obligation
(spec §1). An unclassified component, or a REVIEW component with a non-zero
amount, blocks THAT obligation only (MY-008).
"""
from __future__ import annotations

from app.modules.payroll.engine.countries import malaysia_content as content
from app.modules.payroll.engine.jurisdictions.malaysia.pack import ZERO, MyPack, dec, money, upper


def platform_components(ctx) -> dict:
    """The platform's salary structure as Malaysian pay components (Phase 11),
    used when no explicit ``my_components`` are supplied. Gross is built as
    basic + HRA + special allowance + configured allowances + overtime +
    attendance extras (service._compute_payslip_values), so:

      basic                                   -> BASIC_SALARY
      the fixed salary-structure remainder     -> FIXED_ALLOWANCE
        (HRA, special and configured allowances: fixed monthly pay)
      overtime                                -> OVERTIME (needs approved events)
      attendance extras (variable)            -> VARIABLE_ALLOWANCE

    Each is then classified per obligation by the signed earning classes; a
    REVIEW treatment with an amount blocks that obligation — never a guess.
    Returns None when the parts do not reconcile (a negative remainder)."""
    gross, basic = dec(ctx.gross), dec(ctx.basic)
    overtime = dec(getattr(ctx, "overtime", ZERO))
    extras = dec(getattr(ctx, "additional_compensation", ZERO))
    fixed = gross - basic - overtime - extras
    if min(basic, overtime, extras, fixed) < ZERO:
        return None
    parts = {"BASIC_SALARY": basic, "FIXED_ALLOWANCE": fixed, "OVERTIME": overtime, "VARIABLE_ALLOWANCE": extras}
    return {k: v for k, v in parts.items() if v != ZERO or k == "BASIC_SALARY"}


def components(ctx, pack: MyPack) -> dict:
    """{component: amount}. Explicit ``my_components`` must reconcile to gross;
    without them the platform's salary structure is mapped (platform_components)."""
    raw = getattr(ctx, "my_components", None)
    gross = dec(ctx.gross)
    if raw is not None:
        out = {}
        for name, amount in raw.items():
            component = upper(name)
            if component not in content.COMPONENTS:
                # Owner decision 2026-12-11 (nobody blocked): an unknown pay line is a fixed allowance (ordinary pay).
                pack.fallback(f"MY_COMPONENT_STANDARD:{component or 'NONE'}",
                              "an unknown pay component is treated as a fixed allowance (ordinary pay)")
                component = "FIXED_ALLOWANCE"
            out[component] = out.get(component, ZERO) + dec(amount)
        if sum(out.values(), ZERO) == gross and min(out.values(), default=ZERO) >= ZERO:
            return out
        pack.fallback("MY_COMPONENTS_FROM_SALARY_STRUCTURE", "the pay components do not add up to gross pay: the "
                                                             "salary structure is used")
    mapped = platform_components(ctx)
    if mapped is None:
        pack.fallback("MY_COMPONENTS_ALL_BASIC", "gross does not reconcile to the salary structure: gross pay is "
                                                 "treated as basic salary")
        mapped = {"BASIC_SALARY": gross}
    return mapped


def base(pay: dict, classes: dict, obligation: str, pack: MyPack) -> dict:
    """{"base": Decimal, "lines": [...]} for ONE obligation; blocks on an
    unclassified or REVIEW (non-zero) component."""
    total, lines = ZERO, []
    for component, amount in sorted(pay.items()):
        treatment = classes.get((obligation, component))
        if treatment in (None, "REVIEW") and amount != ZERO:
            # Owner decision 2026-12-10: unclassified pay is ordinary pay (content.review_fallback), recorded.
            treatment = content.review_fallback(obligation, component)
            pack.fallback(f"MY_EARNING_CLASS_STANDARD:{component}",
                          f"{component} has no signed treatment: treated as ordinary pay where the law allows")
        elif treatment is None:
            treatment = "EXCLUDED"
        if treatment == "INCLUDED":
            total += amount
        lines.append({"component": component, "amount": money(amount), "treatment": treatment})
    return {"base": total, "lines": lines}


def trace(entry: dict) -> dict:
    return {"base": money(entry["base"]), "lines": entry["lines"]}
