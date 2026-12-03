"""QA BUG-004: every registration country resolves its OWN currency code and symbol for the payslip.

Before, _get_currency_code / _get_currency_symbol listed a handful of countries and everything else (SE, HK, IT, SG,
AE, ES, JP, NZ, PL, MY, BE ...) fell through to USD / "$". The code now comes from the jurisdiction config
(core/jurisdiction.py JURISDICTION_TAX_SCHEMAS), the same source registration uses."""


def test_every_registration_country_resolves_its_own_currency_code_and_symbol():
    from app.core.jurisdiction import JURISDICTION_TAX_SCHEMAS, REGISTRATION_COUNTRIES, get_jurisdiction_code
    from app.modules.payroll import service

    for name in REGISTRATION_COUNTRIES:
        code = get_jurisdiction_code(name)
        expected = (JURISDICTION_TAX_SCHEMAS.get(code) or {}).get("currency") or {"CA": "CAD"}[code]
        assert service._get_currency_code(code) == expected, f"{code}: currency code"
        symbol = service._get_currency_symbol(code)
        assert symbol and (symbol != "$" or expected in ("USD",)), f"{code}: symbol {symbol!r} is not {expected}'s"


