"""
modules/payroll/engine/tax_resolver
------------------------------------
Resolves the Super-Admin-owned CANONICAL tax/contribution configuration
(organization_id IS NULL rows on ContributionRate/TaxSlab, linked to a
JurisdictionPack with pack_type="tax") for a given jurisdiction and date.

This is the single tax resolver for the platform — it does not calculate
anything itself (that stays in engine/standard.py's per-country strategies)
and it does not replace calculate_payroll()'s entry contract. It only
answers: "as of this date, what are the government-mandated rates/slabs
for this country (+ optional state/regime)?" — returning the exact same
ORM row shapes get_contribution_rates()/get_tax_slabs() already return, so
nothing downstream of it needs to change.

Historical payroll safety (effective dating): callers MUST pass the actual
payroll/pay date, not "today" — resolving whichever pack version was
ACTIVE on that date, not whichever is Active right now. A pack version
that has since been superseded is still resolvable for dates within its
own effective_from/effective_to window, so re-running an old period's
payroll (or comparing old vs new) reproduces the number that was correct
at the time.
"""

from __future__ import annotations

import logging
from datetime import date as date_cls
from typing import List, Optional, Tuple

from sqlalchemy import case, or_
from sqlalchemy.orm import Session

from app.modules.payroll.models import ContributionRate, JurisdictionPack, TaxSlab

_logger = logging.getLogger("zoiko")

# Rule types that represent a genuine income-tax bracket (something
# _calculate_annual_tax can actually compute a progressive tax from).
# PT_FLAT/SURCHARGE/CONTRIBUTION rows are real TaxSlab data, but for a
# different purpose (India's state-level Professional Tax, a surcharge
# overlay) — a pack whose ONLY slabs are that shape was never meant to
# stand in for a country's real income-tax bands.
_INCOME_TAX_RULE_TYPES = {"MARGINAL_RATE", "FORMULA", "TABLE_LOOKUP", "FIXED_PLUS_MARGINAL"}


def _normalize_regime_label(value: Optional[str]) -> Optional[str]:
    """Collapses regime-label variants a Tax Ops data-entry pass might use
    for the same regime ("New", "New Tax Regime", "Default / New Regime")
    down to the engine's own canonical "New"/"Old" tokens, so a row's
    exact wording never silently fails to match an employee's tax_regime
    (which is always the short canonical form this module and service.py
    compute as `effective_regime`). A live example this caught: canonical
    India `pf`/`esi`/`esi_wage_ceiling` rows tagged "New Tax Regime" would
    otherwise never equal the resolver's own "New" and be silently
    excluded — PF/ESI apply to BOTH regimes identically, so these should
    really be untagged (None), but this normalizes the mislabeling instead
    of requiring a live-row edit (which the standing edit-immutability
    rules would block for an Active pack anyway). Returns the value
    unchanged for anything that doesn't recognize as either regime —
    never guesses, so a genuinely different label still fails closed
    exactly as before this existed (i.e. still won't match "New"/"Old")."""
    if not value:
        return None
    lowered = value.strip().lower()
    if "old" in lowered:
        return "Old"
    if "new" in lowered or "default" in lowered:
        return "New"
    return value


# Owner decision 2026-12-10: India's tax regime (Old / New) is an INCOME-TAX choice. Social security and the other
# statutory deductions - PF / EPS / EDLI, ESI, Professional Tax, Labour Welfare Fund, gratuity - apply identically
# under both regimes, so a regime tag on one of those rows is never used to drop it. Production pack
# IN-PAYROLL-FY2026-27 tags pf / esi / esi_wage_ceiling "New Tax Regime", which made every Old-regime employee's PF
# and ESI silently 0.
_IN_REGIME_INDEPENDENT_PREFIXES = ("pf", "eps_", "edli_", "esi", "pt_", "lwf_", "gratuity_")


def is_regime_independent_key(component_key: Optional[str], country: Optional[str] = "IN") -> bool:
    """True for an India rate the tax regime never filters out (social security / PT / LWF / gratuity)."""
    if (country or "").upper() != "IN" or not component_key:
        return False
    key = component_key.strip().lower()
    return key == "pt" or key.startswith(_IN_REGIME_INDEPENDENT_PREFIXES)


def rate_applies_to_regime(row, regime: Optional[str], country: Optional[str] = None) -> bool:
    """Whether a ContributionRate row applies to an employee on `regime`: an untagged row, a row tagged for that
    regime, or (India) a social-security row whatever its tag."""
    label = _normalize_regime_label(getattr(row, "tax_regime", None))
    if label is None or label == regime:
        return True
    row_country = country or getattr(row, "jurisdiction_country", None)
    return is_regime_independent_key(getattr(row, "component_key", None), row_country)


def _pack_has_income_tax_slabs(db: Session, pack_id: int) -> bool:
    return (
        db.query(TaxSlab.id)
        .filter(
            TaxSlab.organization_id.is_(None),
            TaxSlab.jurisdiction_pack_id == pack_id,
            TaxSlab.rule_type.in_(_INCOME_TAX_RULE_TYPES),
        )
        .first()
        is not None
    )


# Countries whose province/territory pack ADDS to the federal pack instead of replacing it (2026-12-11). Canada: an
# employee's provincial tax comes from the province's rows via get_state_scoped_config (service.py), while CPP, EI and
# federal tax live only in the federal pack. Letting an Active Ontario pack (CA-ON-2026-V1, which holds Ontario tax bands)
# win here replaced the federal pack, so Ontario payslips came out with CPP 0, EI 0 and the wrong federal tax.
ADDITIVE_PROVINCE_PACK_COUNTRIES = frozenset({"CA"})


def _find_active_tax_pack(
    db: Session, country: str, state: Optional[str], tax_regime: Optional[str], as_of: date_cls,
    include_test_pack: bool = False,
) -> Optional[JurisdictionPack]:
    """Find the tax pack Active on `as_of`, preferring an exact state match
    and falling back to the country-level (state IS NULL) pack — the same
    "state falls back to country-level" convention used elsewhere in this
    module (list_all_jurisdiction_packs, GlobalStatutoryRate).

    A state match only WINS if that pack actually holds real income-tax
    slabs (see _pack_has_income_tax_slabs). Some state-scoped packs exist
    solely to hold India's Professional Tax brackets (rule_type="PT_FLAT",
    resolved separately and additively via get_state_scoped_config in
    service.py) — letting one of those win here would silently replace the
    country's real income-tax bands with a set of 0%-rate PT rows, zeroing
    everyone's income tax regardless of salary. A state pack that DOES hold
    real bands (UK's Scotland, a US state) is unaffected — this check is
    always true for those, so behavior for them is unchanged."""

    def _query(state_filter, test_pack=False):
        # Japan TEST mode: a pack flagged is_test_pack is invisible here unless the caller is a test organization
        # (include_test_pack), which is tried first and only ever for the country-level pack.
        q = (
            db.query(JurisdictionPack)
            .filter(
                JurisdictionPack.pack_type == "tax",
                JurisdictionPack.status == "Active",
                JurisdictionPack.jurisdiction_country == country,
                JurisdictionPack.is_test_pack.is_(test_pack),
            )
        )
        q = state_filter(q)
        if tax_regime:
            # A pack with no regime tag of its own (every existing pack —
            # today no country splits its canonical tax pack per regime)
            # matches ANY requested regime, same "NULL is agnostic"
            # convention row-level tax_regime tags already use everywhere
            # else in this module. Without this, an employee whose
            # tax_regime happens to be set explicitly (rather than left
            # None) would find no pack at all here and silently fall
            # through to the legacy get_contribution_rates/get_tax_slabs
            # path instead — same final number today (that path already
            # handles regime correctly), but via an unintended, invisible
            # bypass of the org's actual canonical/pack-tracked data.
            q = q.filter(or_(JurisdictionPack.tax_regime.is_(None), JurisdictionPack.tax_regime == tax_regime))
        q = q.filter(
            (JurisdictionPack.effective_from.is_(None)) | (JurisdictionPack.effective_from <= as_of),
        ).filter(
            (JurisdictionPack.effective_to.is_(None)) | (JurisdictionPack.effective_to >= as_of),
        )
        # Phase 8BY: order by EFFECTIVE DATE, not edit time. Both filters
        # above already restrict to packs whose validity window contains
        # `as_of`; when more than one such pack exists the applicable one
        # is the one that most recently CAME INTO EFFECT, never merely the
        # one most recently edited (the previous `updated_at.desc()` meant
        # re-saving an old pack could silently take over a payroll period,
        # and a retro payroll could bind to a pack published later). This
        # is the same "select the row applicable to the payroll period,
        # never just the latest row" rule every Germany statutory registry
        # resolver in service.py already follows.
        #
        # A NULL effective_from means "no start bound" (open-ended/generic)
        # and must rank BELOW any explicitly dated pack, so it is only used
        # when nothing more specific applies. Expressed as a CASE rather
        # than NULLS LAST so it behaves identically on SQLite and Postgres.
        # `updated_at` is retained only as the final deterministic
        # tiebreaker between packs sharing an identical effective_from.
        return q.order_by(
            case((JurisdictionPack.effective_from.is_(None), 1), else_=0).asc(),
            JurisdictionPack.effective_from.desc(),
            JurisdictionPack.updated_at.desc(),
        ).first()

    if country in LATEST_ACTIVE_PACK_COUNTRIES and not include_test_pack:
        # Owner decision (2026-12-11): the effective dates of a UAE pack version never decide whether it is used. The latest Active version always applies.
        pack = _find_latest_active_pack(db, country, tax_regime)
        if pack is not None:
            return pack
    if include_test_pack:
        test_pack = _query(lambda q: q.filter(JurisdictionPack.jurisdiction_state.is_(None)), test_pack=True)
        if test_pack is not None:
            return test_pack
    if state and country not in ADDITIVE_PROVINCE_PACK_COUNTRIES:
        pack = _query(lambda q: q.filter(JurisdictionPack.jurisdiction_state == state))
        if pack and _pack_has_income_tax_slabs(db, pack.id):
            return pack
    pack = _query(lambda q: q.filter(JurisdictionPack.jurisdiction_state.is_(None)))
    # A past period first uses the Superseded version that was in force then (ZA); only a date no version covers
    # (a new tax year whose pack is not loaded yet) carries the latest ended Active pack forward.
    if pack is None and country in SUPERSEDED_HISTORY_COUNTRIES:
        pack = _find_superseded_pack_in_force(db, country, as_of, tax_regime)
    if pack is None and country in CARRY_FORWARD_COUNTRIES:
        pack = find_latest_ended_pack(db, country, None, as_of, tax_regime=tax_regime)
    return pack


# A new pack version that starts later than a past pay period supersedes the version before it, which used to leave that earlier period with NO pack
# ("no statutory configuration found for 'active statutory pack'"). For these countries a Superseded version whose own window covers the pay date is
# still the version that was in force then, and is used only when no Active pack covers the date. Never a Draft / Approved / Retired pack, never one
# that starts after the date.
SUPERSEDED_HISTORY_COUNTRIES = frozenset({"ZA"})

# Countries whose payroll always uses the LATEST Active pack version, ignoring its Effective From / Effective To (owner decision, 2026-12-11).
LATEST_ACTIVE_PACK_COUNTRIES = frozenset({"AE"})


def _find_latest_active_pack(db: Session, country: str, tax_regime: Optional[str]) -> Optional[JurisdictionPack]:
    q = db.query(JurisdictionPack).filter(
        JurisdictionPack.pack_type == "tax", JurisdictionPack.status == "Active", JurisdictionPack.is_test_pack.is_(False),
        JurisdictionPack.jurisdiction_country == country, JurisdictionPack.jurisdiction_state.is_(None),
    )
    if tax_regime:
        q = q.filter(or_(JurisdictionPack.tax_regime.is_(None), JurisdictionPack.tax_regime == tax_regime))
    return q.order_by(case((JurisdictionPack.effective_from.is_(None), 1), else_=0).asc(), JurisdictionPack.effective_from.desc(),
                      JurisdictionPack.updated_at.desc(), JurisdictionPack.id.desc()).first()


def _find_superseded_pack_in_force(db: Session, country: str, as_of: date_cls, tax_regime: Optional[str]) -> Optional[JurisdictionPack]:
    q = db.query(JurisdictionPack).filter(
        JurisdictionPack.pack_type == "tax",
        JurisdictionPack.status == "Superseded",
        JurisdictionPack.is_test_pack.is_(False),
        JurisdictionPack.jurisdiction_country == country,
        JurisdictionPack.jurisdiction_state.is_(None),
        (JurisdictionPack.effective_from.is_(None)) | (JurisdictionPack.effective_from <= as_of),
        (JurisdictionPack.effective_to.is_(None)) | (JurisdictionPack.effective_to >= as_of),
    )
    if tax_regime:
        q = q.filter(or_(JurisdictionPack.tax_regime.is_(None), JurisdictionPack.tax_regime == tax_regime))
    pack = q.order_by(case((JurisdictionPack.effective_from.is_(None), 1), else_=0).asc(),
                      JurisdictionPack.effective_from.desc(), JurisdictionPack.id.desc()).first()
    if pack is not None:
        _logger.warning("[pack-superseded-history] country=%s date=%s: no Active pack covers it; using the version in force then, %s v%s (Superseded)",
                        country, as_of, pack.pack_id, pack.version)
    return pack


# Group A (2026-12-04): when no Active pack covers the date (a new year's pack not
# loaded yet), these countries keep calculating with the most recent Active pack
# that has already ended, the way Group C countries keep using their last copied
# rates, instead of refusing every employee. Each use is logged as
# [pack-carry-forward] and pinned on the payslip's tax snapshot as that pack.
# The Netherlands joined on 2026-12-09, Saudi Arabia, Poland and Malaysia on 2026-12-10 (owner decisions: no payroll
# blocked at the year change; the 2026 pack applies until a 2027 pack is Active). Belgium joined on 2026-12-11
# (its engine also falls back to the standard values in code for anything the carried pack does not cover).
# Japan joined on 2026-12-13 (skip-and-continue: the engine also uses the official NTA / Kyokai tables in code),
# Singapore the same day (skip-and-continue; its 2027 pack is already Active, this covers the next year change).
# South Africa and Hong Kong joined on 2026-12-14 (skip-and-continue): their tax years end on 28 Feb / 31 Mar 2027.
CARRY_FORWARD_COUNTRIES = frozenset({"IE", "SE", "IT", "CH", "NZ", "NL", "SA", "PL", "MY", "BE", "JP", "SG", "FR",
                                     "ZA", "HK"})


def find_latest_ended_pack(
    db: Session, country: str, state: Optional[str], as_of: date_cls, *,
    tax_regime: Optional[str] = None, locality_must_be_null: bool = False, log: bool = True,
) -> Optional[JurisdictionPack]:
    """The most recent Active tax pack for (country, state) that ENDED before
    `as_of`. Never a pack that starts after `as_of`, never a Draft/Approved pack."""
    q = db.query(JurisdictionPack).filter(
        JurisdictionPack.pack_type == "tax",
        JurisdictionPack.status == "Active",
        JurisdictionPack.is_test_pack.is_(False),
        JurisdictionPack.jurisdiction_country == country,
        JurisdictionPack.jurisdiction_state.is_(None) if state is None else JurisdictionPack.jurisdiction_state == state,
        JurisdictionPack.effective_to.isnot(None),
        JurisdictionPack.effective_to < as_of,
        (JurisdictionPack.effective_from.is_(None)) | (JurisdictionPack.effective_from <= as_of),
    )
    if locality_must_be_null:
        q = q.filter(JurisdictionPack.jurisdiction_locality.is_(None))
    if tax_regime:
        q = q.filter(or_(JurisdictionPack.tax_regime.is_(None), JurisdictionPack.tax_regime == tax_regime))
    pack = q.order_by(JurisdictionPack.effective_to.desc(), JurisdictionPack.id.desc()).first()
    if pack is not None and log:                      # log=False: a read-only report asking "what would be carried?" must not log a use
        _logger.warning(
            "[pack-carry-forward] country=%s state=%s date=%s: no Active pack in force; "
            "using %s (ended %s)", country, state, as_of, pack.pack_id, pack.effective_to,
        )
    return pack


def resolve_tax_configuration(
    db: Session,
    country: str,
    state: Optional[str] = None,
    tax_regime: Optional[str] = None,
    payroll_date: Optional[date_cls] = None,
    include_test_pack: bool = False,
) -> Tuple[List[ContributionRate], List[TaxSlab], Optional[JurisdictionPack]]:
    """Return (contribution_rates, tax_slabs, pack) for the canonical tax
    configuration applicable to this jurisdiction on `payroll_date`.

    Empty lists (with pack=None) mean no canonical tax pack has been
    configured for this jurisdiction yet — callers should fall back to
    whatever they did before this resolver existed (org's own rows /
    the hardcoded per-country defaults), never raise, so a jurisdiction
    with no canonical data yet keeps working exactly as today.

    Row-level effective dating (ZP-TAX-UK-2026-27-001 §3.2 gap-closure
    Part 1A, 2026-09-09): a ContributionRate/TaxSlab row's own
    effective_from/effective_to (both NULL on every existing row) lets
    ONE rule family inside an already-Active pack carry a different
    effective window than the pack's own — e.g. a rate that changes
    1 June while the pack itself is effective from 6 April. A row with
    both fields NULL is unaffected by this filter and is governed
    entirely by the pack's own window (already checked above) —
    completely additive to every rate/slab that exists today.

    Results are served from Redis when configured (see engine/tax_cache).
    The cache is a pure performance layer: it stores what this function
    would have returned for the same (country, state, regime, date) and is
    invalidated on every canonical write. With no REDIS_URL set — the
    default, and the case in every test — it is a no-op and this function
    always reads live rows, so cache bugs cannot silently become wrong
    payroll numbers in an environment that has not opted in.
    """
    from app.modules.payroll.engine.tax_cache import (
        current_tax_cache_version, load_cached_tax_config, store_cached_tax_config,
    )

    as_of = payroll_date or date_cls.today()
    if include_test_pack:
        # A test organization: never read from or written to the shared cache (it only ever holds real packs).
        return _resolve_uncached(db, country, state=state, tax_regime=tax_regime, as_of=as_of, include_test_pack=True)
    # Captured before the DB read and reused for the store: see
    # current_tax_cache_version for the stale-write race this closes.
    version = current_tax_cache_version()
    cached = load_cached_tax_config(
        country, state, tax_regime, as_of, ContributionRate, TaxSlab, JurisdictionPack,
        version=version,
    )
    if cached is not None:
        return cached

    rates, slabs, pack = _resolve_uncached(
        db, country, state=state, tax_regime=tax_regime, as_of=as_of,
    )
    store_cached_tax_config(
        country, state, tax_regime, as_of, rates, slabs, pack, ContributionRate, TaxSlab, JurisdictionPack,
        version=version,
    )
    return rates, slabs, pack


def _resolve_uncached(
    db: Session,
    country: str,
    state: Optional[str],
    tax_regime: Optional[str],
    as_of: date_cls,
    include_test_pack: bool = False,
) -> Tuple[List[ContributionRate], List[TaxSlab], Optional[JurisdictionPack]]:
    """The authoritative resolution, always reading live rows.

    Split out from resolve_tax_configuration so the cache wrapper above
    has exactly one place to fall back to, and so the bypass is callable
    for tests that need to prove cached and uncached resolution agree.
    """
    pack = _find_active_tax_pack(db, country, state, tax_regime, as_of, include_test_pack=include_test_pack)
    if not pack:
        return [], [], None
    if country in LATEST_ACTIVE_PACK_COUNTRIES:
        # Rows keep their own windows, so read them as of a day inside the pack's own window (never drop them because the pay date is earlier / later).
        if pack.effective_from is not None and as_of < pack.effective_from:
            as_of = pack.effective_from
        elif pack.effective_to is not None and as_of > pack.effective_to:
            as_of = pack.effective_to
    if pack.effective_to is not None and pack.effective_to < as_of:
        # A carried-forward pack (CARRY_FORWARD_COUNTRIES): use the rows that were
        # in force on its last day, so rows with their own date window carry too.
        as_of = pack.effective_to

    rates = (
        db.query(ContributionRate)
        .filter(
            ContributionRate.organization_id.is_(None), ContributionRate.jurisdiction_pack_id == pack.id,
            or_(ContributionRate.effective_from.is_(None), ContributionRate.effective_from <= as_of),
            or_(ContributionRate.effective_to.is_(None), ContributionRate.effective_to >= as_of),
        )
        .order_by(ContributionRate.sort_order)
        .all()
    )
    slabs = (
        db.query(TaxSlab)
        .filter(
            TaxSlab.organization_id.is_(None), TaxSlab.jurisdiction_pack_id == pack.id,
            or_(TaxSlab.effective_from.is_(None), TaxSlab.effective_from <= as_of),
            or_(TaxSlab.effective_to.is_(None), TaxSlab.effective_to >= as_of),
        )
        .order_by(TaxSlab.sort_order, TaxSlab.min_amount)
        .all()
    )
    # A single pack can hold MARGINAL_RATE rows for more than one regime
    # (e.g. India's one pack carries both the New and Old regime bracket
    # tables, since the pack itself isn't split per regime the way a
    # dedicated per-regime pack would be) — same "two complete, mutually
    # exclusive tables" hazard get_tax_slabs (service.py) already guards
    # against, and it applies here identically: without this, an org on
    # the canonical-pack path would get every regime's brackets summed
    # together regardless of which regime the employee is actually on.
    # Row-level regime filtering only; pack SELECTION above already used
    # the raw (possibly-None) tax_regime and must keep doing so — this
    # only decides which of the pack's OWN rows apply once it's found.
    effective_regime = tax_regime or ("New" if country == "IN" else None)
    if effective_regime:
        regime_matches = [
            s for s in slabs
            if s.rule_type != "MARGINAL_RATE" or _normalize_regime_label(s.tax_regime) is None
            or _normalize_regime_label(s.tax_regime) == effective_regime
        ]
        has_regime_specific_brackets = any(
            s.rule_type == "MARGINAL_RATE" and _normalize_regime_label(s.tax_regime) == effective_regime
            for s in regime_matches
        )
        if has_regime_specific_brackets:
            slabs = [
                s for s in regime_matches
                if not (s.rule_type == "MARGINAL_RATE" and _normalize_regime_label(s.tax_regime) is None)
            ]
        else:
            slabs = regime_matches
        # ContributionRate rows (standard_deduction, rebate_87a_limit/max,
        # etc.) previously had NO regime filtering at all here — every row
        # on the pack was returned unconditionally and the caller's plain
        # {component_key: row} dict comprehension let whichever row
        # happened to sort last silently win, for EVERY employee regardless
        # of their actual regime. Same OR-filter as slabs above (untagged
        # rows always apply, a regime-tagged row applies only for a
        # matching employee, a row tagged for the OTHER regime is
        # excluded) — no MARGINAL_RATE-style "replaces the whole table"
        # case exists for ContributionRate, so this is the complete fix.
        # India social-security rows (PF / ESI / PT / LWF / gratuity) apply under both regimes whatever their tag
        # (owner decision 2026-12-10, rate_applies_to_regime).
        rates = [r for r in rates if rate_applies_to_regime(r, effective_regime, country)]
    return rates, slabs, pack


def find_active_tax_pack(
    db: Session,
    country: str,
    state: Optional[str] = None,
    tax_regime: Optional[str] = None,
    as_of: Optional[date_cls] = None,
) -> Optional[JurisdictionPack]:
    """Public wrapper over _find_active_tax_pack — same resolution rules
    (state match only wins if it holds real income-tax slabs, respects
    effective_from/effective_to, excludes Draft), exposed under a public
    name for callers outside this module that need the pack itself rather
    than resolve_tax_configuration's (rates, slabs, pack) tuple."""
    return _find_active_tax_pack(db, country, state, tax_regime, as_of or date_cls.today())


# ZA, JP, NZ, PL, MY and BE were removed by the gate removal (owner decision
# 2026-11-25): like Spain, a missing registry row falls through to the
# Active-pack check. A PLANNED / NOT_AVAILABLE row still blocks every country.
_REGISTRY_ROW_REQUIRED_COUNTRIES = ("SG", "HK", "SA", "NL")


def get_jurisdiction_change_block_reason(db: Session, old_country: Optional[str], new_country: Optional[str],
                                         organization_id: Optional[int] = None) -> Optional[str]:
    """Phase 6.10: moving an EXISTING organization into a registry-gated
    country (_REGISTRY_ROW_REQUIRED_COUNTRIES) is onboarding into it, so it
    passes the same gate as registration. Before this, PUT /organizations/me
    (and the Super Admin organization update) set `country` directly — any
    organization could move itself into a PLANNED Singapore. Changes that do
    not enter such a country are untouched (None)."""
    from app.core.jurisdiction import get_jurisdiction_code
    from app.modules.payroll.mexico_dormancy import entering_mexico_refusal

    # Mexico (ZP-MX-ENG-001 Phase 4a): entering Mexico is refused while
    # onboarding is disabled. Only a change INTO Mexico reaches this branch.
    mx_refusal = entering_mexico_refusal(old_country, new_country, db, organization_id)
    if mx_refusal:
        return mx_refusal
    # Brazil (ZP-BR-ENG-001 Phase 3): same dormancy rule as Mexico.
    from app.modules.payroll.brazil_dormancy import entering_brazil_refusal

    br_refusal = entering_brazil_refusal(old_country, new_country)
    if br_refusal:
        return br_refusal
    # Italy (paused 2026-12-08, italy_dormancy).
    from app.modules.payroll.italy_dormancy import entering_italy_refusal

    it_refusal = entering_italy_refusal(old_country, new_country)
    if it_refusal:
        return it_refusal
    # Every country a Super Admin has paused (jurisdiction_pause, owner decision 2026-12-29).
    from app.modules.payroll.jurisdiction_pause import entering_refusal as entering_paused_refusal

    paused_refusal = entering_paused_refusal(old_country, new_country)
    if paused_refusal:
        return paused_refusal
    # ZA, JP, NZ, PL, MY and BE have no dormancy switch (owner decision 2026-11-25,
    # gate removal): like Spain, they open on the registry / Active-pack check below.

    new_code = get_jurisdiction_code(new_country)
    if new_code not in _REGISTRY_ROW_REQUIRED_COUNTRIES or new_code == get_jurisdiction_code(old_country):
        return None
    return get_jurisdiction_onboarding_block_reason(db, new_country)


def get_jurisdiction_onboarding_block_reason(
    db: Session,
    country: Optional[str],
    state: Optional[str] = None,
    as_of: Optional[date_cls] = None,
) -> Optional[str]:
    """Whether an organization should be allowed to onboard into `country`
    right now — never raises, returns None when onboarding should proceed,
    else a clean, business-friendly reason string safe to show a user
    directly (no stack traces, no internal names).

    Deliberately uses the EXACT SAME acceptance test
    _resolve_effective_rate_inputs (service.py) already uses to decide
    whether canonical configuration is usable for payroll
    (`pack is not None and (rates or slabs)`) — so registration accepts
    precisely what payroll would accept for this jurisdiction, one source
    of truth, not a parallel "is configured" notion.

    Country is normalized via app.core.jurisdiction.get_jurisdiction_code,
    NOT payroll.service._normalize_country — that function silently
    defaults unrecognized/empty input to "IN", which would be actively
    dangerous at a rejection gate (an unrecognized country would silently
    pass as if it were India).

    Phase 8BK (main<->Germany merge): Germany ("DE") is fully implemented
    via its own dedicated, registry/PAP-driven calculator
    (engine/countries/germany.py) rather than the canonical-JurisdictionPack
    mechanism this gate otherwise checks — building a parallel
    JurisdictionPack for Germany purely to satisfy this gate would create
    a second, redundant configuration system for the same jurisdiction
    (exactly what this project's own architecture rules elsewhere forbid).
    resolve_tax_configuration's own docstring already establishes that an
    absent canonical pack must "never raise... keep working exactly as
    today" for any such jurisdiction — DE is one, so it is exempted here
    rather than blocked."""
    from app.core.jurisdiction import get_jurisdiction_code

    code = get_jurisdiction_code(country)
    if not code:
        return (
            f"'{country}' is not a supported payroll jurisdiction yet — "
            "please contact your administrator or select a supported country."
        )

    # Commercial Billing & Subscription Operating Standard §5 — a
    # NOT_AVAILABLE/PLANNED jurisdiction is blocked here, in the one place
    # every onboarding call site (register_enterprise, POST /billing/checkout)
    # already goes through, rather than duplicating this check per caller.
    # A jurisdiction with NO registry row falls through to the existing
    # canonical-pack check below unchanged — this is a layered ADDITIONAL
    # gate, not a replacement, so an unseeded jurisdiction is never silently
    # un-gated by this check's mere absence.
    from app.modules.billing.models import JurisdictionServiceRegistry

    registry_row = db.query(JurisdictionServiceRegistry).filter(JurisdictionServiceRegistry.country == code).first()
    if registry_row is not None and registry_row.availability in ("NOT_AVAILABLE", "PLANNED"):
        return (
            f"'{country}' is not yet available for onboarding — "
            "please contact your administrator or select a supported jurisdiction."
        )
    # Singapore closure (fail-closed, per-country opt-in): for these countries
    # the registry row is REQUIRED. Without one, the gate below would open
    # onboarding as soon as a canonical pack went Active — activating the
    # statutory pack must never be what makes a jurisdiction commercially
    # available (the owner's PLANNED -> AVAILABLE step is). Other countries keep
    # the existing fall-through unchanged.
    if registry_row is None and code in _REGISTRY_ROW_REQUIRED_COUNTRIES:
        return (
            f"'{country}' is not yet available for onboarding — "
            "please contact your administrator or select a supported jurisdiction."
        )

    if code == "DE":
        return None
    rates, slabs, pack = resolve_tax_configuration(db, code, state=state, tax_regime=None, payroll_date=as_of)
    if pack is None or not (rates or slabs):
        return (
            "This jurisdiction is not yet configured for organization registration — "
            "please contact your administrator or select a supported jurisdiction."
        )
    return None
