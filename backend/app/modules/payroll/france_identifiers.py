"""French establishment identifier checks (format only; no statutory values).

SIRET = 14 digits (SIREN 9 + NIC 5) whose digits pass the Luhn check; La Poste's establishments (SIREN 356 000 000) are the documented exception:
their SIRET is valid when the digit sum is a multiple of 5. Used by the tenant establishment routes (the form's API) so a mistyped SIRET is
refused with a clear reason; the frontend form applies the same rule before the request is sent.
"""
from __future__ import annotations

import re


def luhn_valid(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def siret_problem(siret: str):
    """None when the SIRET is acceptable, else the reason."""
    s = re.sub(r"\s", "", str(siret or ""))
    if not re.fullmatch(r"\d{14}", s):
        return "SIRET must be exactly 14 digits (SIREN 9 + NIC 5)."
    if s.startswith("356000000"):                                  # La Poste: the digit sum is a multiple of 5
        return None if sum(int(c) for c in s) % 5 == 0 else "SIRET failed the La Poste check (digit sum must be a multiple of 5)."
    if not luhn_valid(s):
        return "SIRET is not valid: its check digit fails the Luhn test. Check each digit against the INSEE / Kbis notice."
    return None
