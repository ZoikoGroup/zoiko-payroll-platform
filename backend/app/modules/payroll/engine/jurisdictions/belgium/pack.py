"""The only reader of Belgium pack rows inside the engine (pure).

Same semantics as the Poland PlPack, plus explicit multi-row access:

  * Every statutory value is read from ``rate_map`` (component_key -> one row OR
    a list of dated rows) and ``slabs`` (rows of the resolved pack: ORM objects
    or plain dicts). A row is selected by the PAY DATE using its OWN
    effective_from / effective_to, so a mid-year change (e.g. a row ending
    30 Jun and its successor starting 1 Jul) is two rows of one key.
  * A row whose value is empty (or the legacy placeholder "PENDING_G1"), a
    missing row, a slab rule type with no rows and a REVIEW earning class
    fall back to the standard values configured in code (standard_values.py,
    owner decision 2026-12-11); each use is recorded in fallbacks()
    (BE_STANDARD_VALUE). With no standard value — or with standard=False (the
    pack only; snapshots from before 2026-12-11 replay that way) — it raises
    BECalculationBlockedError(BE_CONTENT_PENDING:<key>) as before.
    The legacy "[PENDING G1]" label marker (still present on rows seeded
    before the 2026-11-25 gate removal) is display text only and no longer
    blocks: a row with a value resolves.
  * A row recorded NOT_SUPPORTED raises BE_FEATURE_BLOCKED:<key>: the decision is
    recorded and the feature stays blocked.
  * rounder() reads ONLY be_rounding_* rows; rounding is never a bare quantize
    elsewhere in the engine (D8).
  * used() lists every row consumed, for the calculation hash (BE-010 replay).

No ORM query and no clock: the caller (belgium_service.calc_inputs, Phase 5)
passes the rows and the pay date.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Callable, Optional

from app.modules.payroll.engine.countries import belgium_content as content
from app.modules.payroll.engine.jurisdictions.belgium import errors as E

ZERO = Decimal("0")
ONE = Decimal("1")
# Structural currency units (EUR cent / EUR), not statutory content: the
# be_rounding_* rule chooses which unit and mode apply.
_CENT = Decimal("0.01")
_EURO = ONE
_PERCENT = Decimal("100")    # a rate_pct is a percentage (structural unit)
PENDING_MARK = content.PENDING_MARK   # legacy label text; never read as a block
PENDING = "PENDING_G1"                # legacy empty-value placeholder: still "no value"

# Rounding vocabulary: rule text -> (unit, mode). A parser, not content.
ROUNDING_RULES = {
    "CENT_HALF_UP": (_CENT, ROUND_HALF_UP),
    "CENT_DOWN": (_CENT, ROUND_DOWN),
    "EURO_HALF_UP": (_EURO, ROUND_HALF_UP),
    "EURO_DOWN": (_EURO, ROUND_DOWN),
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


class BePack:
    """Read-only, pay-date-scoped view of the resolved Belgium pack."""

    def __init__(self, rate_map, slabs, organization_id, as_of: date, standard: bool = True, fallbacks=None):
        self.rate_map = rate_map or {}
        self.slabs = list(slabs or [])
        self.organization_id = organization_id
        self.as_of = as_of
        self.rounding_events: list = []
        self._used: dict = {}
        # Standard values configured in code (standard_values.py): used when the
        # pack has no value; every use is recorded (BE_STANDARD_VALUE).
        self.standard = standard
        self._fallbacks = {} if fallbacks is None else fallbacks

    # ── code standard values ──────────────────────────────────────────────
    def _fallback(self, key: str, detail: str) -> None:
        from app.modules.payroll.engine.jurisdictions.belgium import standard_values as S

        self._fallbacks.setdefault(key, {"code": S.STANDARD_VALUE, "key": key, "detail": detail})

    def fallbacks(self) -> list:
        return [self._fallbacks[k] for k in sorted(self._fallbacks)]

    def _standard_row(self, key: str):
        if not self.standard:
            return None
        from app.modules.payroll.engine.jurisdictions.belgium import standard_values as S

        rows = [r for r in S.scalar_rows(key)
                if in_window(field(r, "effective_from"), field(r, "effective_to"), self.as_of)]
        return rows[0] if len(rows) == 1 else None

    def _standard_slabs(self, rule_type: str) -> list:
        if not self.standard:
            return []
        from app.modules.payroll.engine.jurisdictions.belgium import standard_values as S

        return S.slab_rows(rule_type)

    @staticmethod
    def _has_value(row) -> bool:
        for name in ("employee_rate_pct", "employer_rate_pct", "flat_amount"):
            if field(row, name) not in (None, ""):
                return True
        text = upper(field(row, "text_value"))
        return bool(text) and text != PENDING

    def _standard_field(self, key: str, name: str):
        """The code standard's `name` of `key` (recorded as a fallback), or None."""
        std = self._standard_row(key)
        value = field(std, name)
        if value in (None, "") or (name == "text_value" and upper(value) == PENDING):
            return None
        self._fallback(key, "the pack has no value: the code standard value is used")
        self._note("rate", key, std)
        return value

    # ── blocking ──────────────────────────────────────────────────────────
    def block(self, code: str, key: str, reason: str):
        raise E.BECalculationBlockedError(E.keyed(code, key), reason, self.organization_id)

    def _pending(self, key: str, reason: str = "value not yet provided"):
        self.block(E.CONTENT_PENDING, key, reason)

    def _note(self, kind: str, ident: str, row) -> None:
        start, end = as_date(field(row, "effective_from")), as_date(field(row, "effective_to"))
        names = (("employee_rate_pct", "employer_rate_pct", "flat_amount", "text_value") if kind == "rate"
                 else ("min_amount", "max_amount", "rate_pct", "flat_amount", "assessment_basis", "tax_formula",
                       "formula_expression"))
        self._used[(kind, ident)] = {"kind": kind, "id": ident,
                                     "effectiveFrom": start.isoformat() if start else None,
                                     "effectiveTo": end.isoformat() if end else None,
                                     "value": {n: None if field(row, n) is None else str(field(row, n))
                                               for n in names}}

    # ── scalar rows ───────────────────────────────────────────────────────
    def _candidates(self, key: str) -> list:
        rows = self.rate_map.get(key)
        if rows is None:
            return []
        return list(rows) if isinstance(rows, (list, tuple)) else [rows]

    def row(self, key: str):
        """The ONE row of `key` in force on the pay date."""
        rows = [r for r in self._candidates(key)
                if in_window(field(r, "effective_from"), field(r, "effective_to"), self.as_of)]
        if len(rows) > 1:
            self._pending(key, "more than one row of this key is in force on the pay date (overlapping windows)")
        row = rows[0] if rows else None
        if row is None or not self._has_value(row):
            std = self._standard_row(key)
            if std is not None:
                row = std
                self._fallback(key, "the pack has no value: the code standard value is used")
        if row is None:
            self.block(E.ROW_MISSING, key, "no row of this key is in force on the pay date")
        if upper(field(row, "text_value")) == content.NOT_SUPPORTED:
            self.block(E.FEATURE_BLOCKED, key, "recorded NOT_SUPPORTED: this feature stays blocked")
        self._note("rate", key, row)
        return row

    def amount(self, key: str) -> Decimal:
        value = field(self.row(key), "flat_amount")
        if value is None or value == "":
            value = self._standard_field(key, "flat_amount")
        if value is None or value == "":
            self._pending(key, "row has no amount")
        return dec(value)

    def pct(self, key: str, side: str) -> Decimal:
        name = "employee_rate_pct" if side == "employee" else "employer_rate_pct"
        value = field(self.row(key), name)
        if value is None or value == "":
            value = self._standard_field(key, name)
        if value is None or value == "":
            self._pending(key, f"row has no {side} rate")
        return dec(value)

    def text(self, key: str, allowed=None) -> str:
        value = upper(field(self.row(key), "text_value"))
        if not value or value == PENDING:
            value = upper(self._standard_field(key, "text_value"))
        if not value or value == PENDING:
            self._pending(key, "policy value not yet provided")
        if allowed is not None and value not in tuple(upper(a) for a in allowed):
            self._pending(key, f"{value!r} is not one of {', '.join(allowed)}")
        return value

    def text_list(self, key: str) -> list:
        return [part.strip().upper() for part in self.text(key).split(",") if part.strip()]

    def rounder(self, key: str) -> Callable[[Decimal], Decimal]:
        if not key.startswith("be_rounding_"):
            self.block(E.ROUNDING_KEY_INVALID, key, "rounding is read only from be_rounding_* rows (D8)")
        rule = self.text(key, allowed=tuple(ROUNDING_RULES))
        unit, mode = ROUNDING_RULES[rule]

        def _round(value: Decimal) -> Decimal:
            after = (dec(value) / unit).quantize(ONE, rounding=mode) * unit
            self.rounding_events.append({"key": key, "rule": rule, "before": str(value), "after": str(after)})
            return after

        return _round

    # ── slab content (band / formula / table keys) ────────────────────────
    def table(self, key: str) -> list:
        """The slab rows of a band / formula / table key in force on the pay
        date. The key's own marker row must be SLAB_ROWS (or it blocks as
        NOT_SUPPORTED / pending)."""
        kind = content.KEYS[key][1] if key in content.KEYS else None
        if kind not in content.SLAB_KINDS:
            self.block(E.ROW_MISSING, key, "not a band / formula / table key")
        marker = self.row(key)
        if upper(field(marker, "text_value")) != content.SLAB_ROWS:
            self._pending(key, "the key's rows are not yet provided (marker is not SLAB_ROWS)")
        rule_type = content.RULE_TYPES[key]

        def in_force(source):
            return [r for r in source if upper(field(r, "rule_type")) == rule_type
                    and in_window(field(r, "effective_from"), field(r, "effective_to"), self.as_of)]

        rows = in_force(self.slabs)
        if not rows:
            rows = in_force(self._standard_slabs(rule_type))
            if rows:
                self._fallback(key, "the pack has no rows: the code standard rows are used")
        if not rows:
            self.block(E.TABLE_EMPTY, key, f"{rule_type} has no rows in force on the pay date")
        for index, r in enumerate(rows):
            ident = f"{rule_type}:{field(r, 'filing_status') or ''}:{field(r, 'min_amount')}:{index}"
            self._note("slab", ident, r)
        return sorted(rows, key=lambda r: (dec(field(r, "min_amount")), field(r, "sort_order") or 0))

    def band(self, key: str, **dimensions) -> list:
        """The band rows of `key` in force on the pay date whose
        dimension (TaxSlab.filing_status, BE_* rule types only) equals exactly
        `dimensions` (e.g. EC=..., WC=...). A key that declares dimensions must
        be asked with all of them; no match raises BE_ROW_MISSING — there is
        never a fallback to a dimensionless row (fail closed)."""
        spec = content.SLAB_SPECS.get(key)
        if spec is None or spec["kind"] != content.KIND_BAND:
            self.block(E.ROW_MISSING, key, "not a band key")
        wanted = {name.upper(): str(value).strip().upper() for name, value in dimensions.items()}
        if set(wanted) != set(spec["dimensions"]):
            self.block(E.ROW_MISSING, key, f"band lookup needs exactly the dimensions {spec['dimensions'] or '()'}")
        rows = []
        for r in self.table(key):
            try:
                have = content.parse_dimension(field(r, "filing_status"))
            except ValueError:
                self._pending(key, "a band row has a malformed dimension")
            if have == wanted:
                rows.append(r)
        if not rows:
            self.block(E.ROW_MISSING, key, f"no band row for {content.format_dimension(**wanted) or 'this key'}")
        return rows

    def public_holidays(self, year: int) -> list:
        """[(date, name)] of the BE_PUBLIC_HOLIDAY rows of `year`. The key must
        be SLAB_ROWS (NOT_SUPPORTED -> BE_FEATURE_BLOCKED); no row raises
        BE_TABLE_EMPTY. Employer substitute days are D15 (Phase 6), not here."""
        key = "be_public_holidays"
        marker = self.row(key)
        if upper(field(marker, "text_value")) != content.SLAB_ROWS:
            self._pending(key, "the key's rows are not yet provided (marker is not SLAB_ROWS)")
        def of_year(source):
            out = []
            for r in source:
                day = as_date(field(r, "effective_from"))
                if upper(field(r, "rule_type")) == content.PUBLIC_HOLIDAY_RULE and day is not None \
                        and day.year == year:
                    out.append((day, r))
            return out

        found = of_year(self.slabs)
        if not found:
            found = of_year(self._standard_slabs(content.PUBLIC_HOLIDAY_RULE))
            if found:
                self._fallback(key, f"the pack has no public holidays for {year}: the code standard dates are used")
        rows = []
        for day, r in found:
            self._note("slab", f"{content.PUBLIC_HOLIDAY_RULE}:{day.isoformat()}", r)
            rows.append((day, str(field(r, "tax_formula") or field(r, "rate_label") or "").strip()))
        if not rows:
            self.block(E.TABLE_EMPTY, key, f"no public holiday row for {year}")
        return sorted(rows)

    def earning_classes(self) -> dict:
        """{(obligation, component): treatment} from BE_EARNING_CLASS rows."""
        rows = [r for r in self.slabs
                if upper(field(r, "rule_type")) == content.EARNING_CLASS_RULE
                and in_window(field(r, "effective_from"), field(r, "effective_to"), self.as_of)]
        standard = {}
        if self.standard:
            from app.modules.payroll.engine.jurisdictions.belgium import standard_values as S

            standard = S.EARNING_CLASSES
        if not rows and not standard:
            self.block(E.TABLE_EMPTY, content.EARNING_CLASS_RULE, "no earning classification in force")
        out = {}
        for r in rows:
            key = (upper(field(r, "tax_regime")), upper(field(r, "filing_status")))
            ident = f"{content.EARNING_CLASS_RULE}:{key[0]}:{key[1]}"
            treatment = upper(field(r, "assessment_basis"))
            if treatment not in content.TREATMENTS:
                self._pending(ident, f"unknown treatment {treatment!r}")
            self._note("slab", ident, r)
            out[key] = treatment
        # A pack REVIEW (or missing) treatment falls back to the code standard;
        # the fallback is recorded per component when bases.build uses it.
        self.standard_classes = set()
        for key, treatment in standard.items():
            if out.get(key, "REVIEW") == "REVIEW":
                out[key] = treatment
                self.standard_classes.add(key)
        return out

    def note_standard_class(self, obligation: str, component: str) -> None:
        if (obligation, component) in getattr(self, "standard_classes", ()):
            self._fallback(f"{content.EARNING_CLASS_RULE}:{component}",
                           "the pack classification is REVIEW / missing: the code standard treatment is used")

    # ── Block A3: formulas and band values (restricted grammar only) ────────
    def be_evaluate(self, ident: str, text, variables: dict) -> Decimal:
        """Evaluate formula text with the restricted grammar (never eval)."""
        from app.modules.payroll.engine.jurisdictions.belgium import formula as F

        try:
            return F.evaluate_be_formula(text, variables)
        except F.FormulaError as error:
            self.block(E.FORMULA_INVALID, ident, f"the formula cannot be evaluated: {error}")

    def formula(self, key: str, name: Optional[str] = None, **variables) -> Decimal:
        """The value of the formula row of a KIND_FORMULA key (one row in
        force, or the row named `name`)."""
        if content.KEYS.get(key, (None, None))[1] != content.KIND_FORMULA:
            self.block(E.ROW_MISSING, key, "not a formula key")
        rows = self.table(key)
        if name is not None:
            rows = [r for r in rows if upper(field(r, "tax_formula")) == upper(name)]
        if len(rows) != 1:
            self.block(E.ROW_MISSING, key, "exactly one formula row must be in force"
                       + (f" for {name}" if name else ""))
        text = field(rows[0], "formula_expression")
        if not text:
            self._pending(key, "the formula row has no formula text")
        return self.be_evaluate(key, text, variables)

    def band_for(self, key: str, rows: list, amount: Decimal):
        """The band row whose [min_amount, max_amount) contains `amount`
        (max_amount empty = open-ended). None found -> BE_BAND_NOT_FOUND."""
        found = [r for r in rows if dec(field(r, "min_amount")) <= amount
                 and (field(r, "max_amount") in (None, "") or amount < dec(field(r, "max_amount")))]
        if len(found) != 1:
            self.block(E.BAND_NOT_FOUND, key, "no single band row covers the amount"
                       if not found else "several band rows overlap at the amount")
        return found[0]

    def band_value(self, key: str, row, amount: Decimal, **variables) -> Decimal:
        """A band row's value at `amount`: its formula (variables x, low,
        high, rate, flat plus the caller's), otherwise flat + rate% of the part
        of `amount` above the band floor."""
        low, rate, flat = dec(field(row, "min_amount")), dec(field(row, "rate_pct")), dec(field(row, "flat_amount"))
        text = field(row, "formula_expression")
        if text:
            high = field(row, "max_amount")
            return self.be_evaluate(key, text, {"x": amount, "low": low, "rate": rate, "flat": flat,
                                             "high": dec(high) if high not in (None, "") else amount, **variables})
        return flat + (amount - low) * rate / _PERCENT

    def used(self) -> list:
        return [self._used[k] for k in sorted(self._used, key=lambda k: (k[0], str(k[1])))]
