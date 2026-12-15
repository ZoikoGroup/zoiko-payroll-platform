"""The one free-text search rule for every list endpoint (frontend twin: frontend/src/utils/search.js).

A query is split into words; EVERY word must appear somewhere in at least one of the searched columns, in any order and in any
part of the value. Case, repeated / leading / trailing spaces and Unicode width (full-width vs ASCII, composed vs decomposed
accents: NFKC) do not matter. % and _ are matched literally. Values are always bound parameters.
"""
from __future__ import annotations

import unicodedata
from typing import List, Optional

from sqlalchemy import String, and_, or_, true
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

MAX_SEARCH_TERMS = 10


def normalize_search_text(value: Optional[str]) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).lower().split())


def search_terms(query: Optional[str]) -> List[str]:
    return normalize_search_text(query).split()[:MAX_SEARCH_TERMS]


class _folded(FunctionElement):
    """lower(NFKC(column)). SQLite (tests) has no normalize(), so it only lowercases there."""
    type = String()
    name = "search_folded"
    inherit_cache = True


@compiles(_folded)
def _folded_default(element, compiler, **kw):
    return f"lower({compiler.process(element.clauses, **kw)})"


@compiles(_folded, "postgresql")
def _folded_postgresql(element, compiler, **kw):
    return f"lower(normalize({compiler.process(element.clauses, **kw)}, NFKC))"


_ESCAPE = "!"  # not a backslash: how a backslash is read inside an SQL string depends on the server's settings


def _escape_like(term: str) -> str:
    return term.replace(_ESCAPE, _ESCAPE * 2).replace("%", _ESCAPE + "%").replace("_", _ESCAPE + "_")


def employee_search_columns(model):
    """What every employee search covers (PayrollEmployee has one name column holding the full name)."""
    return (model.name, model.employee_code, model.email, model.department, model.designation)


def search_filter(query: Optional[str], *columns):
    """WHERE clause for `query` over `columns`; matches everything when the query is blank."""
    terms = search_terms(query)
    if not terms:
        return true()
    return and_(*(
        or_(*(_folded(column).like(f"%{_escape_like(term)}%", escape=_ESCAPE) for column in columns))
        for term in terms
    ))
