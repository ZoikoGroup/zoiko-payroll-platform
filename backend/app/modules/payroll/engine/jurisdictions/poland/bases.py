"""Poland base builder (ZP-PL-ENG-001 §11 "Base builder", PL-008 / PL-014 / PL-015).

Builds one independent base per obligation (PIT, EMERYTALNE, RENTOWE,
CHOROBOWE, WYPADKOWE, ZDROWOTNE, FP_FS, FGSP, FEP, PPK, MIN_WAGE) from the pay
components and the signed PL_EARNING_CLASS rows — never a universal "taxable
gross". Every line keeps its inclusion reason. A component that is unknown,
unclassified, or classified REVIEW with a non-zero amount BLOCKS.
"""
from __future__ import annotations

from decimal import Decimal

from app.modules.payroll.engine.countries import poland_content as content
from app.modules.payroll.engine.jurisdictions.poland import errors as E
from app.modules.payroll.engine.jurisdictions.poland.pack import ZERO, PlPack, dec, money, upper


def components(ctx, pack: PlPack) -> dict:
    """{component: amount}. Explicit ``pl_components`` must reconcile to gross;
    without them only a pure base-salary gross is mapped (SALARY = basic)."""
    raw = getattr(ctx, "pl_components", None)
    gross = dec(ctx.gross)
    if raw is None:
        # Owner decision 2026-12-10: the platform's pay maps to Polish components - salary (basic, plus any
        # HRA / special split) is SALARY, overtime is OVERTIME_50, anything else in gross is ALLOWANCE.
        salary = dec(ctx.basic) + dec(getattr(ctx, "hra", ZERO)) + dec(getattr(ctx, "special_allowance", ZERO))
        overtime = dec(getattr(ctx, "overtime", ZERO))
        other = gross - salary - overtime
        if other < ZERO:
            salary, other = max(salary + other, ZERO), ZERO
        if salary + overtime > gross:
            salary, overtime = gross, ZERO
        out = {"SALARY": salary}
        if overtime > ZERO:
            out["OVERTIME_50"] = overtime
        if other > ZERO:
            out["ALLOWANCE"] = other
        if len(out) > 1:
            pack.fallback("PL_COMPONENTS_MAPPED", "pay beyond the salary is mapped as "
                                                  + " / ".join(sorted(k for k in out if k != "SALARY")))
        return out
    out = {}
    for name, amount in raw.items():
        component = upper(name)
        if component not in content.POLAND_COMPONENTS:
            pack.block(E.keyed(E.COMPONENT_UNKNOWN, component or "NONE"), "unknown Polish pay component")
        value = dec(amount)
        if value < ZERO:
            pack.block(E.keyed(E.COMPONENTS_MISMATCH, component), "a pay component cannot be negative")
        out[component] = out.get(component, ZERO) + value
    if sum(out.values(), ZERO) != gross:
        pack.block(E.COMPONENTS_MISMATCH, "pay components do not add up to gross pay")
    return out


def build(pay: dict, classes: dict, pack: PlPack) -> dict:
    """{obligation: {"base": Decimal, "lines": [{component, amount, treatment}]}}."""
    out = {}
    for obligation in content.OBLIGATIONS:
        base, lines = ZERO, []
        for component, amount in sorted(pay.items()):
            treatment = classes.get((obligation, component))
            if (treatment is None or treatment == "REVIEW") and amount != ZERO:
                # Owner decision 2026-12-10: unreviewed pay is treated as ordinary remuneration (PIT, ZUS, health,
                # funds); sick pay as PIT + health only (poland_content.review_fallback).
                treatment = content.review_fallback(obligation, component)
                pack.fallback(f"PL_EARNING_CLASS_STANDARD:{component}",
                              f"{component} has no reviewed treatment: treated as ordinary remuneration")
            elif treatment is None:
                treatment = "EXCLUDED"
            if treatment == "INCLUDED":
                base += amount
            lines.append({"component": component, "amount": money(amount), "treatment": treatment})
        out[obligation] = {"base": base, "lines": lines}
    return out


def trace(bases: dict) -> dict:
    return {name: {"base": money(b["base"]), "lines": b["lines"]} for name, b in bases.items()}


def as_decimal(bases: dict, obligation: str) -> Decimal:
    return bases[obligation]["base"]
