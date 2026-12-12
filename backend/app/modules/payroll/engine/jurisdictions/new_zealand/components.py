"""Pay components and per-obligation bases (spec "Critical refinements").

There is no universal "taxable gross": every obligation takes its own base
from the components the signed NZ_EARNING_CLASS rows include. A REVIEW
treatment blocks when its component is non-zero; LUMP_SUM_PATH blocks until
the lump-sum method exists (Phase 6). HOLIDAY_GROSS (Holidays Act gross
earnings, Phase 5) never changes pay, so it never blocks the payslip: an
unreviewed component is recorded as not counted and Phase 6 leave pay refuses
to use it (NZ-017).

Standard treatments (owner decision 2026-12-12): for PAYE, ACC, KiwiSaver and
student loan a component whose pack treatment is REVIEW or missing takes the
code standard below (other earnings, allowances and holiday pay are salary or
wages; reimbursements are not; for the minimum-wage test other earnings and
allowances count, holiday pay and reimbursements do not), listed on the payslip. A treatment signed in
the pack always wins; ctx.nz_standard_values=False keeps the strict behaviour.
Only amounts that used to block are affected, so earlier payslips are unchanged.
"""
from __future__ import annotations

from decimal import Decimal

from app.modules.payroll.engine.countries import new_zealand_content as content
from . import errors as E
from .pack import ZERO, NzPack, dec, field, upper

BASES = ("PAYE", "ACC", "KIWISAVER", "STUDENT_LOAN", "MIN_WAGE", "HOLIDAY_GROSS")
RECORD_ONLY = ("HOLIDAY_GROSS",)
INCLUDED, EXCLUDED, LUMP_SUM_PATH, REVIEW = content.TREATMENTS
_DIRECT = ("SALARY", "OVERTIME", "OTHER_EARNINGS")
STANDARD_VALUE = "NZ_STANDARD_VALUE"
_SALARY_OR_WAGES = {"OTHER_EARNINGS": INCLUDED, "ALLOWANCE": INCLUDED, "HOLIDAY_PAY": INCLUDED,
                    "REIMBURSEMENT": EXCLUDED}
STANDARD_TREATMENTS = {(obligation, component): treatment
                       for obligation in ("PAYE", "ACC", "KIWISAVER", "STUDENT_LOAN")
                       for component, treatment in _SALARY_OR_WAGES.items()}
# Minimum-wage test: pay for the hours worked counts (salary paid as other earnings, allowances); holiday pay
# and reimbursements are not pay for hours worked.
STANDARD_TREATMENTS.update({("MIN_WAGE", "OTHER_EARNINGS"): INCLUDED, ("MIN_WAGE", "ALLOWANCE"): INCLUDED,
                            ("MIN_WAGE", "HOLIDAY_PAY"): EXCLUDED, ("MIN_WAGE", "REIMBURSEMENT"): EXCLUDED})


def _treatment(obligation: str, component: str, classes: dict, pack: NzPack):
    """The pack treatment, or the code standard when the pack leaves it REVIEW / missing (recorded once)."""
    treatment = classes.get((obligation, component))
    if treatment in (None, REVIEW) and getattr(pack, "standard", True) \
            and (obligation, component) in STANDARD_TREATMENTS:
        standard = STANDARD_TREATMENTS[(obligation, component)]
        note = (f"{STANDARD_VALUE}: {component.replace('_', ' ').lower()} treated as "
                f"{'salary or wages' if standard == INCLUDED else 'not salary or wages'} for "
                f"{obligation.replace('_', ' ')} (standard treatment; the pack has none signed).")
        if note not in pack.warnings:
            pack.warnings.append(note)
        return standard
    return treatment


def pay_components(ctx, pack: NzPack, named_components: dict = None) -> list:
    """[(component, amount)] for every component above zero, in content order.
    `named_components` (the orchestrator's per-payment-kind view) replaces
    ctx.nz_components when given."""
    named = {}
    source = named_components if named_components is not None else (getattr(ctx, "nz_components", None) or {})
    for key, value in source.items():
        name = upper(key)
        if name not in content.NZ_COMPONENTS:
            pack.block(E.COMPONENTS_INVALID, f"unknown pay component {name!r}")
        named[name] = dec(value)
    amounts = {"SALARY": named["SALARY"] if "SALARY" in named else dec(ctx.basic),
               "OVERTIME": named["OVERTIME"] if "OVERTIME" in named else dec(ctx.overtime)}
    for name in content.NZ_COMPONENTS:
        if name not in _DIRECT:
            amounts[name] = named.get(name, ZERO)
    if "OTHER_EARNINGS" in named:
        amounts["OTHER_EARNINGS"] = named["OTHER_EARNINGS"]
    else:
        amounts["OTHER_EARNINGS"] = dec(ctx.gross) - sum(amounts.values(), ZERO)
    for name, amount in amounts.items():
        if amount < ZERO:
            pack.block(E.COMPONENTS_INVALID,
                       f"pay component {name} is negative" if name != "OTHER_EARNINGS"
                       else "the named pay components exceed gross pay")
    return [(name, amounts[name]) for name in content.NZ_COMPONENTS if amounts[name] > ZERO]


def earning_classes(pack: NzPack) -> dict:
    rows = pack.table(content.NZ_EARNING_CLASS_RULE, "earning_classes")
    return {(upper(field(r, "tax_regime")), upper(field(r, "filing_status"))): upper(field(r, "assessment_basis"))
            for r in rows}


def obligation_base(obligation: str, components: list, classes: dict, pack: NzPack,
                    block_on_review: bool = None) -> dict:
    if block_on_review is None:
        block_on_review = obligation not in RECORD_ONLY
    base, lines = ZERO, []
    for component, amount in components:
        treatment = _treatment(obligation, component, classes, pack)
        if treatment is None:
            pack.block(E.keyed(E.EARNING_CLASS_MISSING, obligation, component),
                       f"{component} has no {obligation} classification")
        if not block_on_review and treatment in (REVIEW, LUMP_SUM_PATH):
            lines.append({"component": component, "amount": amount, "treatment": treatment, "counted": ZERO})
            continue
        if treatment == REVIEW:
            pack.block(E.keyed(E.EARNING_CLASS_REVIEW, obligation, component),
                       f"{component} ({amount}) is REVIEW for {obligation}: it needs a signed treatment")
        if treatment == LUMP_SUM_PATH:
            pack.block(E.LUMP_SUM_UNSUPPORTED,
                       f"{component} is paid on the lump-sum path, which is not available yet")
        if treatment not in (INCLUDED, EXCLUDED):
            pack.block(E.keyed(E.EARNING_CLASS_MISSING, obligation, component),
                       f"unknown treatment {treatment!r}")
        counted = amount if treatment == INCLUDED else ZERO
        base += counted
        lines.append({"component": component, "amount": amount, "treatment": treatment, "counted": counted})
    return {"base": base, "lines": lines}


def extra_base(obligation: str, extra: list, classes: dict, pack: NzPack) -> dict:
    """Base of an extra payment (Phase 6) for one obligation: a component is
    counted when its treatment is INCLUDED or LUMP_SUM_PATH (it is paid on
    the extra-pay path); REVIEW blocks; EXCLUDED is not counted."""
    base, lines = ZERO, []
    for component, amount in extra:
        treatment = _treatment(obligation, component, classes, pack)
        if treatment is None:
            pack.block(E.keyed(E.EARNING_CLASS_MISSING, obligation, component),
                       f"{component} has no {obligation} classification")
        if treatment == REVIEW:
            pack.block(E.keyed(E.EARNING_CLASS_REVIEW, obligation, component),
                       f"{component} ({amount}) is REVIEW for {obligation}: it needs a signed treatment")
        counted = amount if treatment in (INCLUDED, LUMP_SUM_PATH) else ZERO
        base += counted
        lines.append({"component": component, "amount": amount, "treatment": treatment, "counted": counted})
    return {"base": base, "lines": lines}
