"""Pack windows / year-end report (READ ONLY): for every country, is an Active statutory pack covering the date, when does it end, and is
the next one ready? One function, used by the Super Admin "Pack completeness" panel, the pack-completeness endpoint and the CLI
(scripts/report_pack_windows.py), so all three always agree.

Scope: national tax packs only (pack_type "tax", no state / locality). State and province packs are not evaluated here.

Statuses, most urgent first (the list is sorted by urgency, then by days until payroll blocks):
  BLOCKED_NOW            no Active pack covers the date (missing, still Draft / Approved / Review, or expired) and payroll really stops.
  CARRIED_FORWARD        IE / SE / IT / CH / NZ only (tax_resolver.CARRY_FORWARD_COUNTRIES): no Active pack covers the date, but the most
                         recent ended Active pack is carried forward, so payroll is RUNNING on an expired pack. Not a block: a successor is needed.
  NO_PACK                the country has employees (or organizations) but no tax pack at all.
  OVERLAP                two or more Active packs cover the date and the ENGINE refuses an overlap for this country
                         (readiness uses the engine's own list, service._AMBIGUOUS_ACTIVE_PACK_REFUSED_COUNTRIES).
  SUCCESSOR_NEEDED       the current pack ends within the horizon and no pack starts the next day.
  GAP                    the next pack starts later than the day after the current one ends: payroll blocks in between.
  ACTIVATE_SUCCESSOR     a pack starts the day after the current one ends but is not Active yet (Approved / Draft / Review).
  CHECK_SUCCESSOR_DATES  a following pack starts before the current one ends, or more than 12 months after it: probably a typo.
  NO_END_DATE            the current pack never ends: it never blocks, but may silently apply old values next year.
  OK                     covered now and, if it ends within the horizon, the successor is Active and starts the next day.

Nothing here writes. It reads pack rows and, when the caller passes them, the set of countries that have employees.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

DEFAULT_HORIZON_DAYS = 150          # covers a pack ending in early April from early December (UK 5 April), not one ending in June

BLOCKED_NOW, NO_PACK, OVERLAP = "BLOCKED_NOW", "NO_PACK", "OVERLAP"
CARRIED_FORWARD = "CARRIED_FORWARD"
SUCCESSOR_NEEDED, GAP, ACTIVATE_SUCCESSOR = "SUCCESSOR_NEEDED", "GAP", "ACTIVATE_SUCCESSOR"
CHECK_SUCCESSOR_DATES, NO_END_DATE, OK = "CHECK_SUCCESSOR_DATES", "NO_END_DATE", "OK"

LABELS = {
    BLOCKED_NOW: "BLOCKED NOW", CARRIED_FORWARD: "RUNNING ON EXPIRED PACK", NO_PACK: "NO PACK", OVERLAP: "OVERLAP", SUCCESSOR_NEEDED: "SUCCESSOR NEEDED", GAP: "GAP",
    ACTIVATE_SUCCESSOR: "ACTIVATE SUCCESSOR", CHECK_SUCCESSOR_DATES: "CHECK SUCCESSOR DATES", NO_END_DATE: "NO END DATE", OK: "OK",
}
_RANK = {BLOCKED_NOW: 0, NO_PACK: 1, OVERLAP: 2, CARRIED_FORWARD: 2.5, SUCCESSOR_NEEDED: 3, GAP: 3, ACTIVATE_SUCCESSOR: 3, CHECK_SUCCESSOR_DATES: 3,
         NO_END_DATE: 4, OK: 5}
_DEAD_STATUSES = {"retired", "archived", "superseded", "rejected", "expired", "cancelled", "withdrawn"}


def _covers(pack, on: date) -> bool:
    return (pack.effective_from is None or pack.effective_from <= on) and (pack.effective_to is None or pack.effective_to >= on)


def _name(country: str) -> str:
    from app.core.jurisdiction import ALL_CODE_TO_COUNTRY_NAME

    return ALL_CODE_TO_COUNTRY_NAME.get(country) or country


def _slug(country: str) -> str:
    return _name(country).lower().replace(" ", "-")


def _ref(p) -> str:
    return f"{p.pack_id} v{p.version}" if p is not None else ""


def _iso(d: Optional[date]) -> str:
    return d.isoformat() if d else ""


def _evaluate(country: str, packs: list, on: date, horizon_days: int, ambiguous: Iterable[str], gated: Iterable[str],
              has_people: bool, carried=None, carry_country: bool = False) -> Optional[Dict]:
    base = {"country": country, "countryName": _name(country), "path": f"/super-admin/compliance/{_slug(country)}",
            "engineGated": country in set(gated), "currentPack": "", "currentFrom": "", "currentTo": "", "successorPack": "",
            "successorStatus": "", "successorFrom": "", "daysUntilBlock": None, "neededBy": ""}

    def out(status: str, message: str, **kw) -> Dict:
        rec = {**base, **kw, "status": status, "label": LABELS[status], "message": message, "rank": _RANK[status]}
        return rec

    if not packs:
        if not has_people:
            return None
        return out(NO_PACK, f"NO PACK: {_name(country)} has employees or organizations but no national tax pack at all; Zoiko must create "
                            "and activate one from the official source.", daysUntilBlock=0, neededBy=_iso(on))
    active = [p for p in packs if p.status == "Active" and _covers(p, on)]
    if not active and carried is not None:
        # The engine (tax_resolver, CARRY_FORWARD_COUNTRIES) keeps calculating on the last ended Active pack: say so, never "blocked".
        return out(CARRIED_FORWARD, f"RUNNING ON EXPIRED PACK (carried forward): no Active {_name(country)} pack covers {on.isoformat()}; payroll is "
                                    f"calculating on {_ref(carried)}, which ended {_iso(carried.effective_to)}. SUCCESSOR NEEDED: activate the pack that "
                                    f"covers {on.isoformat()} so the current values apply.",
                   currentPack=_ref(carried), currentFrom=_iso(carried.effective_from), currentTo=_iso(carried.effective_to),
                   daysUntilBlock=None, neededBy=_iso(on))
    if not active:
        statuses = ", ".join(sorted({f"{p.pack_id} ({p.status})" for p in packs})[:6])
        return out(BLOCKED_NOW, f"BLOCKED NOW: no Active {_name(country)} pack covers {on.isoformat()}. Present: {statuses}.",
                   daysUntilBlock=0, neededBy=_iso(on))
    if len(active) > 1 and country in set(ambiguous):
        ids = ", ".join(f"{_ref(p)} (id {p.id})" for p in sorted(active, key=lambda p: p.id))
        return out(OVERLAP, f"OVERLAP: {len(active)} Active {_name(country)} packs cover {on.isoformat()}: {ids}. The engine refuses an "
                            "overlap, so every run blocks; Super Admin must end-date one.", daysUntilBlock=0, neededBy=_iso(on))
    cur = sorted(active, key=lambda p: (p.effective_to is None, p.effective_to or date.max, p.id))[-1]
    cur_info = {"currentPack": _ref(cur), "currentFrom": _iso(cur.effective_from), "currentTo": _iso(cur.effective_to)}
    if cur.effective_to is None:
        return out(NO_END_DATE, f"NO END DATE: {_ref(cur)} never ends, so it never blocks, but confirm its values are still current for "
                                f"{on.year + 1}.", **cur_info)
    end = cur.effective_to
    next_day = end + timedelta(days=1)
    to_block = (next_day - on).days
    if (end - on).days > horizon_days:
        return out(OK, f"OK: {_ref(cur)} runs until {end.isoformat()}.", **cur_info, daysUntilBlock=to_block)
    cands = [p for p in packs if p.id != cur.id and p.effective_from is not None and p.status.lower() not in _DEAD_STATUSES
             and (cur.effective_from is None or p.effective_from > cur.effective_from)]
    exact = sorted([p for p in cands if p.effective_from == next_day], key=lambda p: (p.status != "Active", p.id))
    succ = exact[0] if exact else (sorted(cands, key=lambda p: (p.effective_from, p.id))[0] if cands else None)
    if succ is None:
        return out(SUCCESSOR_NEEDED, f"SUCCESSOR NEEDED by {end.isoformat()}: {_ref(cur)} ends {end.isoformat()} and no later pack exists; "
                                     + (f"payroll for {next_day.isoformat()} onward will keep running on this expired pack (carried forward) until a successor is Active."
                                        if carry_country else f"payroll for {next_day.isoformat()} onward blocks."), **cur_info, daysUntilBlock=to_block, neededBy=_iso(end))
    succ_info = {"successorPack": _ref(succ), "successorStatus": succ.status, "successorFrom": _iso(succ.effective_from)}
    if succ.effective_from <= end or succ.effective_from > end + timedelta(days=366):
        return out(CHECK_SUCCESSOR_DATES, f"CHECK SUCCESSOR DATES: {_ref(succ)} ({succ.status}) starts {succ.effective_from.isoformat()} but "
                                          f"{_ref(cur)} ends {end.isoformat()}: that is before it ends or more than 12 months later, so it "
                                          "looks like a data-entry error.", **cur_info, **succ_info, daysUntilBlock=to_block, neededBy=_iso(end))
    if succ.effective_from > next_day:
        last = succ.effective_from - timedelta(days=1)
        return out(GAP, f"GAP {next_day.isoformat()} to {last.isoformat()}: {_ref(cur)} ends {end.isoformat()} but {_ref(succ)} ({succ.status}) "
                        f"only starts {succ.effective_from.isoformat()}; "
                        + (f"payroll in between keeps running on {_ref(cur)} (carried forward)." if carry_country else "payroll in between blocks."), **cur_info, **succ_info,
                   daysUntilBlock=to_block, neededBy=_iso(end))
    if succ.status != "Active":
        return out(ACTIVATE_SUCCESSOR, f"ACTIVATE SUCCESSOR by {end.isoformat()}: {_ref(succ)} is {succ.status} and starts "
                                       f"{succ.effective_from.isoformat()}; it must be approved and activated before {_ref(cur)} ends.",
                   **cur_info, **succ_info, daysUntilBlock=to_block, neededBy=_iso(end))
    return out(OK, f"OK: {_ref(cur)} ends {end.isoformat()} and {_ref(succ)} (Active) starts the next day.", **cur_info, **succ_info,
               daysUntilBlock=to_block)


def pack_windows(db: Session, as_of: Optional[date] = None, horizon_days: int = DEFAULT_HORIZON_DAYS,
                 people_countries: Optional[Iterable[str]] = None, countries: Optional[Iterable[str]] = None) -> List[Dict]:
    """One record per country, sorted by urgency (blocked now, no pack, overlap, then by days until payroll blocks, no end date, ok).
    `people_countries`: codes of countries that have employees (the CLI passes them; the endpoint passes the organizations' countries,
    which are not worker data)."""
    from app.modules.payroll import service
    from app.modules.payroll.models import JurisdictionPack
    from app.modules.payroll.readiness import _gated_countries
    from app.modules.payroll.engine.tax_resolver import CARRY_FORWARD_COUNTRIES, find_latest_ended_pack

    on = as_of or date.today()
    rows = (db.query(JurisdictionPack).filter(JurisdictionPack.pack_type == "tax", JurisdictionPack.jurisdiction_state.is_(None),
                                              JurisdictionPack.jurisdiction_locality.is_(None)).all())
    by_country: Dict[str, list] = {}
    for p in rows:
        by_country.setdefault((p.jurisdiction_country or "").upper(), []).append(p)
    people = {c.upper() for c in (people_countries or [])}
    wanted = {c.upper() for c in countries} if countries else None
    gated, ambiguous = _gated_countries(), service._AMBIGUOUS_ACTIVE_PACK_REFUSED_COUNTRIES
    out = []
    for country in sorted(set(by_country) | people):
        if wanted is not None and country not in wanted:
            continue
        carry_country = country in CARRY_FORWARD_COUNTRIES
        carried = find_latest_ended_pack(db, country, None, on, log=False) if carry_country else None   # what the engine would carry; no "use" logged
        rec = _evaluate(country, by_country.get(country, []), on, horizon_days, ambiguous, gated, country in people, carried, carry_country)
        if rec is not None:
            out.append(rec)
    out.sort(key=lambda r: (r["rank"], r["daysUntilBlock"] if r["daysUntilBlock"] is not None else 10 ** 6, r["country"]))
    return out
