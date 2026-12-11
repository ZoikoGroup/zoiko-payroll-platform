"""The only reader of Malaysia pack rows inside the engine (pure).

Every statutory value the engine uses is read here from ``ctx.rate_map`` /
``ctx.slabs`` (rows of the resolved pack: ORM objects or plain dicts),
selected by the PAY DATE. An empty value blocks, and a policy row still at
"PENDING_G1" (value not yet provided) or set to NOT_SUPPORTED blocks: nothing
is ever defaulted (spec page 1). Gate removal (owner decision 2026-11-25,
Spain model): a "[PENDING G1]" label marker no longer blocks — a row with a
value calculates whatever its label says.

Owner decision 2026-12-11 (nobody blocked): a missing / blank / PENDING row uses the value the pack is seeded
with (malaysia_content), recorded on the payslip as MY_STANDARD_VALUE:<key>; only a row with no seeded value (or
one set to NOT_SUPPORTED) still blocks. A schedule with no band for the wage is worked out from the rate
(computed.py, MY_SCHEDULE_COMPUTED:<table>).

Territorial labour rows are read with ``row(key, territory)`` (MY-024); a
contribution is read from its schedule TABLE with ``schedule()`` (MY-005 /
MY-011), which also records the exact row used.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal
from typing import Callable, Optional

from app.modules.payroll.engine.countries import malaysia_content as content
from app.modules.payroll.engine.jurisdictions.malaysia import errors as E

ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")
SEN = Decimal("0.01")
FIVE_SEN = Decimal("0.05")
PENDING_MARK = "[PENDING G1]"
PENDING = "PENDING_G1"
NOT_SUPPORTED = "NOT_SUPPORTED"

# Rounding vocabulary: rule text (from the pack) -> (unit, mode). A parser, not
# statutory content; malaysia_content.ROUNDING_RULES lists the same names.
ROUNDING_RULES = {
    "SEN_HALF_UP": (SEN, ROUND_HALF_UP),
    "SEN_DOWN": (SEN, ROUND_DOWN),
    "SEN_UP": (SEN, ROUND_UP),
    "FIVE_SEN_UP": (FIVE_SEN, ROUND_UP),
    "RINGGIT_HALF_UP": (ONE, ROUND_HALF_UP),
    "RINGGIT_DOWN": (ONE, ROUND_DOWN),
    "RINGGIT_UP": (ONE, ROUND_UP),
}


def dec(value) -> Decimal:
    if value is None or value == "":
        return ZERO
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def field(row, name):
    if row is None:
        return None
    if isinstance(row, dict):
        if name in row:
            return row.get(name)
        camel = "".join(part if i == 0 else part.capitalize() for i, part in enumerate(name.split("_")))
        return row.get(camel)
    return getattr(row, name, None)


def upper(value) -> str:
    return "" if value is None else str(value).strip().upper()


def as_date(value) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def in_window(start, end, on: date) -> bool:
    start, end = as_date(start), as_date(end)
    if start is not None and on < start:
        return False
    if end is not None and on > end:
        return False
    return True


_STANDARD_SLOTS = {"employee_rate_pct": 2, "employer_rate_pct": 3, "flat_amount": 4, "text_value": 5}
_standard_rows: dict = {}


def standard_value(key: str, name: str):
    """The value the pack is seeded with for `key` (malaysia_content), or None (none / PENDING)."""
    if not _standard_rows:
        _standard_rows.update({row[0]: row for row in content.MALAYSIA_SCALAR_CONTENT})
    row = _standard_rows.get(key)
    value = None if row is None else row[_STANDARD_SLOTS[name]]
    return None if value in (None, "", PENDING) else value


def round_by(rule: str, value) -> Decimal:
    unit, mode = ROUNDING_RULES[rule]
    return (dec(value) / unit).quantize(ONE, rounding=mode) * unit


def money(value) -> str:
    """2-dp string for my_result only (presentation, never statutory rounding)."""
    return format(dec(value).quantize(SEN, rounding=ROUND_HALF_UP), "f")


class MyPack:
    """Read-only, date-scoped view of the resolved Malaysia pack."""

    def __init__(self, rate_map, slabs, organization_id, as_of: date):
        self.rate_map = rate_map or {}
        self.slabs = list(slabs or [])
        self.organization_id = organization_id
        self.as_of = as_of
        self.rounding_events: list = []
        self._used: dict = {}
        # Standard values used instead of a missing record / row (owner decision 2026-12-10, skip and continue).
        self.fallbacks: list = []

    def fallback(self, code: str, detail: str) -> None:
        """Record a standard value used (once per code) - published on the payslip, never silent."""
        if all(f["code"] != code for f in self.fallbacks):
            self.fallbacks.append({"code": code, "detail": detail})

    def _carried(self, row) -> bool:
        """A row that ended before the pay date is carried forward (a new year's pack not loaded yet)."""
        end = as_date(field(row, "effective_to"))
        if end is not None and end < self.as_of:
            self.fallback("MY_PACK_CARRIED_FORWARD", "a value that ended before the pay date is carried forward "
                                                     "until the new year's pack is active")
            return True
        return False

    # ── blocking ─────────────────────────────────────────────────────────
    def block(self, key: str, reason: str):
        raise E.MYCalculationBlockedError(key, reason, self.organization_id)

    def _note(self, kind: str, ident: str, row, value: dict) -> None:
        start, end = as_date(field(row, "effective_from")), as_date(field(row, "effective_to"))
        self._used[(kind, ident)] = {"kind": kind, "id": ident, "rowId": field(row, "id"),
                                     "effectiveFrom": start.isoformat() if start else None,
                                     "effectiveTo": end.isoformat() if end else None, "value": value}

    # ── scalar rows ──────────────────────────────────────────────────────
    def key(self, base: str, territory: Optional[str] = None) -> str:
        return base if territory is None else content.territory_key(base, territory)

    def in_force(self, base: str, territory: Optional[str] = None, on: Optional[date] = None) -> bool:
        row = self.rate_map.get(self.key(base, territory))
        return row is not None and in_window(field(row, "effective_from"), field(row, "effective_to"),
                                             on or self.as_of)

    def _standard(self, key: str, name: str, why: str):
        value = standard_value(key, name)
        if value is not None:
            self.fallback(f"MY_STANDARD_VALUE:{key}", f"{why}: the standard value {value} is used")
        return value

    def row(self, base: str, territory: Optional[str] = None):
        key = self.key(base, territory)
        row = self.rate_map.get(key)
        if row is None or not (in_window(field(row, "effective_from"), field(row, "effective_to"), self.as_of)
                               or self._carried(row)):
            standard = {n: standard_value(key, n) for n in _STANDARD_SLOTS}
            if all(v is None for v in standard.values()):
                self.block(E.keyed(E.ROW_MISSING, key), "no parameter row is in force on the pay date")
            self.fallback(f"MY_STANDARD_VALUE:{key}", "no row in force on the pay date: the standard value is used")
            row = {"id": None, **standard}
        names = ("employee_rate_pct", "employer_rate_pct", "flat_amount", "text_value")
        self._note("rate", key, row, {n: None if field(row, n) is None else str(field(row, n)) for n in names})
        return row

    def amount(self, base: str, territory: Optional[str] = None) -> Decimal:
        value = field(self.row(base, territory), "flat_amount")
        if value is None or value == "":
            value = self._standard(self.key(base, territory), "flat_amount", "the row has no amount")
        if value is None or value == "":
            self.block(E.keyed(E.ROW_MISSING, self.key(base, territory)), "row has no amount configured")
        return dec(value)

    def pct(self, base: str, side: str, territory: Optional[str] = None) -> Decimal:
        name = "employee_rate_pct" if side == "employee" else "employer_rate_pct"
        value = field(self.row(base, territory), name)
        if value is None or value == "":
            value = self._standard(self.key(base, territory), name, f"the row has no {side} rate")
        if value is None or value == "":
            self.block(E.keyed(E.ROW_MISSING, self.key(base, territory)), f"row has no {side} rate configured")
        return dec(value)

    def text(self, base: str, allowed=None, territory: Optional[str] = None) -> str:
        key = self.key(base, territory)
        value = upper(field(self.row(base, territory), "text_value"))
        if not value or value == PENDING or (allowed is not None and value != NOT_SUPPORTED
                                             and value not in tuple(upper(a) for a in allowed)):
            value = upper(self._standard(key, "text_value", "the policy value is not provided") or value)
        if not value or value == PENDING:
            self.block(E.keyed(E.POLICY_PENDING, key), "policy value not yet provided (PENDING_G1)")
        if value == NOT_SUPPORTED:
            self.block(E.keyed(E.POLICY_NOT_SUPPORTED, key), "the policy is set to NOT_SUPPORTED")
        if allowed is not None and value not in tuple(upper(a) for a in allowed):
            self.block(E.keyed(E.POLICY_PENDING, key), f"{value!r} is not one of {', '.join(allowed)}")
        return value

    def text_list(self, base: str) -> list:
        return [part.strip().upper() for part in self.text(base).split(",") if part.strip()]

    def rounder(self, base: str) -> Callable[[Decimal], Decimal]:
        rule = self.text(base, allowed=tuple(ROUNDING_RULES))
        unit, mode = ROUNDING_RULES[rule]

        def _round(value: Decimal) -> Decimal:
            after = (dec(value) / unit).quantize(ONE, rounding=mode) * unit
            self.rounding_events.append({"key": base, "rule": rule, "before": str(value), "after": str(after)})
            return after

        return _round

    # ── tables ───────────────────────────────────────────────────────────
    def table(self, rule_type: str) -> list:
        typed = [r for r in self.slabs if upper(field(r, "rule_type")) == rule_type]
        rows = [r for r in typed if in_window(field(r, "effective_from"), field(r, "effective_to"), self.as_of)]
        if not rows:
            ended = [as_date(field(r, "effective_to")) for r in typed
                     if as_date(field(r, "effective_to")) is not None and as_date(field(r, "effective_to")) < self.as_of]
            if ended:
                last = max(ended)
                rows = [r for r in typed if in_window(field(r, "effective_from"), field(r, "effective_to"), last)]
                self._carried({"effective_to": last})
        if not rows:
            self.block(E.keyed(E.TABLE_EMPTY, rule_type), f"{rule_type} has no rows in force on the pay date")
        return sorted(rows, key=lambda r: (dec(field(r, "min_amount")), field(r, "sort_order") or 0))

    def schedule(self, rule_type: str, member_class: str, wage: Decimal) -> dict:
        """The signed schedule band for `wage` (lower bound exclusive, upper
        inclusive; the first band includes 0): employee and employer amounts
        and the exact rows used. No band -> blocks; never a percentage."""
        rows = [r for r in self.table(rule_type) if upper(field(r, "filing_status")) == member_class]
        if not rows:
            self.block(E.keyed(E.SCHEDULE_ROW_MISSING, f"{rule_type}:{member_class}"),
                       "the schedule has no rows for this member class")
        wage = dec(wage)
        picked = {}
        for r in rows:
            lo = dec(field(r, "min_amount"))
            hi = None if field(r, "max_amount") in (None, "") else dec(field(r, "max_amount"))
            inside = (wage > lo or (lo == ZERO and wage >= ZERO)) and (hi is None or wage <= hi)
            if inside:
                side = upper(field(r, "tax_regime"))
                if side in picked:
                    self.block(E.keyed(E.SCHEDULE_ROW_MISSING, f"{rule_type}:{member_class}"),
                               "two schedule bands cover the same wage")
                picked[side] = r
        if set(picked) != {"EMPLOYEE", "EMPLOYER"}:
            self.block(E.keyed(E.SCHEDULE_ROW_MISSING, f"{rule_type}:{member_class}:{money(wage)}"),
                       "no schedule band covers this wage")
        out = {}
        for side, r in picked.items():
            ident = f"{rule_type}:{member_class}:{side}:{field(r, 'min_amount')}"
            self._note("slab", ident, r, {"min": str(field(r, "min_amount")), "max": str(field(r, "max_amount")),
                                          "amount": str(field(r, "flat_amount"))})
            out[side] = {"amount": dec(field(r, "flat_amount")), "rowId": field(r, "id"),
                         "band": [money(field(r, "min_amount")),
                                  None if field(r, "max_amount") in (None, "") else money(field(r, "max_amount"))]}
        return {"employee": out["EMPLOYEE"]["amount"], "employer": out["EMPLOYER"]["amount"],
                "rule": rule_type, "memberClass": member_class, "wage": money(wage),
                "rows": {"employee": out["EMPLOYEE"]["rowId"], "employer": out["EMPLOYER"]["rowId"]},
                "band": out["EMPLOYEE"]["band"]}

    def schedule_or_computed(self, rule_type: str, member_class: str, wage: Decimal, compute) -> dict:
        """The official schedule band; when the table is not loaded (or has no band / class for the wage), the
        contribution worked out from the rate by the schedule's own band rule - recorded, never silent."""
        try:
            return self.schedule(rule_type, member_class, wage)
        except E.MYCalculationBlockedError as exc:
            self.fallback(f"MY_SCHEDULE_COMPUTED:{rule_type}",
                          f"{exc.key}: the official schedule is not loaded for this wage; the contribution is "
                          "worked out from the statutory rate with the schedule's band rule (upload the schedule "
                          "to replace it)")
            return compute()

    def earning_classes(self) -> dict:
        """{(obligation, component): treatment} from MY_EARNING_CLASS rows."""
        out = {}
        try:
            rows = self.table(content.MY_EARNING_CLASS_RULE)
        except E.MYCalculationBlockedError:
            # Nobody blocked (2026-12-11): every component then takes its standard treatment (bases.base).
            self.fallback("MY_EARNING_CLASSES_STANDARD", "no earning classification in the pack: every pay "
                                                         "component takes its standard treatment")
            rows = []
        for r in rows:
            key = (upper(field(r, "tax_regime")), upper(field(r, "filing_status")))
            treatment = upper(field(r, "assessment_basis"))
            if treatment not in content.TREATMENTS:
                continue                 # an unknown treatment is unclassified: the standard treatment applies
            out[key] = treatment
        return out

    def used(self) -> list:
        return [self._used[k] for k in sorted(self._used, key=lambda k: (k[0], str(k[1])))]
