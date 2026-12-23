"""One way to write money per country, shared by every payslip PDF (standard layout, organisation templates, Belgium, France).

The on-screen payslip and the payroll run use the same rules in frontend/src/utils/currency.js (COUNTRY_MONEY_STYLE and
formatMoneyForCountry); tests/test_payslip_country_profile.py keeps the two tables identical and checks sample amounts on both
sides. 2026-12-23: the run, the payslip screen and the PDF used to format the same amount three different ways.

Rules:
  * a country listed in COUNTRY_MONEY_STYLE writes money its own way: separators, symbol before or after, a space or not,
    optionally its own symbol (Japan "¥", Sweden "kr", Poland "zł", Cayman "KYD") and Indian lakh grouping (1,23,456.78);
  * every other country: symbol + "123,456.78", with a space only after a symbol that ends in a letter ("RM 1,250.00",
    "A$1,250.00");
  * decimals follow the currency (yen has none);
  * a minus sign goes in front of everything ("-€ 12,50", "-1.250,00 €");
  * the grouping space is an ordinary space, never a narrow / no-break one, so the PDF and the screen read the same.
"""
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

COUNTRY_MONEY_STYLE = {
    "NL": {"group": ".", "decimal": ",", "symbolFirst": True, "space": True},
    "BE": {"group": ".", "decimal": ",", "symbolFirst": True, "space": True},
    "AT": {"group": ".", "decimal": ",", "symbolFirst": True, "space": True},
    "DE": {"group": ".", "decimal": ",", "symbolFirst": False, "space": True},
    "IT": {"group": ".", "decimal": ",", "symbolFirst": False, "space": True},
    "ES": {"group": ".", "decimal": ",", "symbolFirst": False, "space": True},
    "PT": {"group": ".", "decimal": ",", "symbolFirst": False, "space": True},
    "FR": {"group": " ", "decimal": ",", "symbolFirst": False, "space": True},
    "IE": {"group": ",", "decimal": ".", "symbolFirst": True, "space": False},
    # South Africa (Bug 20, 2026-12-16): "R 32 500,00".
    "ZA": {"group": " ", "decimal": ",", "symbolFirst": True, "space": True},
    # 2026-12-23: India writes lakh / crore groups, Switzerland the apostrophe, Sweden and Poland the symbol after the number,
    # Brazil "R$ 1.250,00", Japan "¥ 1,250" (Bug 13), Cayman the ISO code as the run review shows it.
    "IN": {"group": ",", "decimal": ".", "symbolFirst": True, "space": False, "indian": True},
    "CH": {"group": "\u2019", "decimal": ".", "symbolFirst": True, "space": True},
    "SE": {"group": " ", "decimal": ",", "symbolFirst": False, "space": True, "symbol": "kr"},
    "PL": {"group": " ", "decimal": ",", "symbolFirst": False, "space": True, "symbol": "z\u0142"},
    "BR": {"group": ".", "decimal": ",", "symbolFirst": True, "space": True},
    "JP": {"group": ",", "decimal": ".", "symbolFirst": True, "space": True, "symbol": "\u00a5"},
    "KY": {"group": ",", "decimal": ".", "symbolFirst": True, "space": True, "symbol": "KYD"},
}

# Currencies with no minor unit: written in whole units.
WHOLE_UNIT_CURRENCIES = frozenset({"JPY", "KRW", "RWF", "UGX"})


def _country(country: Optional[str]) -> str:
    c = (country or "").strip().upper()
    return "UK" if c == "GB" else c


def _group_digits(whole: str, sep: str, indian: bool) -> str:
    if indian and len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        return sep.join(parts + [tail])
    out = []
    while len(whole) > 3:
        out.insert(0, whole[-3:])
        whole = whole[:-3]
    out.insert(0, whole)
    return sep.join(out)


def styled_number(value, style: Optional[dict], places: int = 2) -> str:
    """The number alone, unsigned, in the style's separators (no style: 1,234.56)."""
    style = style or {"group": ",", "decimal": "."}
    q = Decimal(1) if places == 0 else Decimal(1).scaleb(-places)
    amount = abs(Decimal(str(value or 0))).quantize(q, rounding=ROUND_HALF_UP)
    whole, _, cents = f"{amount:f}".partition(".")
    text = _group_digits(whole, style["group"], bool(style.get("indian")))
    return f"{text}{style['decimal']}{cents}" if places else text


def money_symbol(country: Optional[str], fallback: Optional[str] = None) -> str:
    """The symbol amounts are written with: the style's own symbol, else `fallback`, else the PDF's currency symbol."""
    style = COUNTRY_MONEY_STYLE.get(_country(country)) or {}
    if style.get("symbol"):
        return style["symbol"]
    if fallback:
        return fallback
    from app.modules.payroll.service import _get_currency_symbol
    return _get_currency_symbol(_country(country))


def currency_places(country: Optional[str]) -> int:
    from app.modules.payroll.service import _get_currency_code
    return 0 if _get_currency_code(_country(country)) in WHOLE_UNIT_CURRENCIES else 2


def format_money(value, country: Optional[str], symbol: Optional[str] = None, places: Optional[int] = None) -> str:
    """An amount the way `country` writes it; `symbol` is the currency symbol to use when the country has no symbol of its own."""
    c = _country(country)
    style = COUNTRY_MONEY_STYLE.get(c)
    sym = money_symbol(c, symbol)
    places = currency_places(c) if places is None else places
    number = styled_number(value, style, places)
    negative = Decimal(str(value or 0)).quantize(Decimal(1) if places == 0 else Decimal(1).scaleb(-places),
                                                 rounding=ROUND_HALF_UP) < 0
    sign = "-" if negative else ""
    if not sym:
        return f"{sign}{number}"
    if style:
        gap = " " if style["space"] else ""
        return f"{sign}{sym}{gap}{number}" if style["symbolFirst"] else f"{sign}{number}{gap}{sym}"
    gap = " " if sym[-1].isalpha() else ""
    return f"{sign}{sym}{gap}{number}"


class MoneySymbol(str):
    """A currency symbol that also knows its country, so code that only passes a symbol around (payslip templates) can still
    write amounts the country's way: format_money(value, symbol.country, symbol)."""

    def __new__(cls, country: Optional[str], symbol: Optional[str] = None):
        obj = super().__new__(cls, money_symbol(country, symbol))
        obj.country = _country(country)
        return obj

    def __reduce__(self):            # copy / deepcopy / pickle keep the country and the exact symbol
        return (_money_symbol_of, (self.country, str(self)))


def _money_symbol_of(country: Optional[str], text: str) -> "MoneySymbol":
    obj = str.__new__(MoneySymbol, text)
    obj.country = country
    return obj
