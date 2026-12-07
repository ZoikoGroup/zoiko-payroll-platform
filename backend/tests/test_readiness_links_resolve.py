"""Every readiness task link, for every country, resolves to a real frontend route (a button that lands on "Page not found" is a defect).

Routes are read from the frontend source itself: App.jsx <Route path="..."> entries, the payroll page map in modules/payroll/index.jsx and
the Employer Statutory tab keys. Lazy imports only (tests/conftest.py documents why)."""
import re
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"

pytestmark = pytest.mark.skipif(not FRONTEND.exists(), reason="frontend sources not in this checkout")


def _routes():
    app = (FRONTEND / "App.jsx").read_text(encoding="utf-8")
    routes = set(re.findall(r'path="(/[^"*]*)"', app))
    index = (FRONTEND / "modules" / "payroll" / "index.jsx").read_text(encoding="utf-8")
    routes |= set(re.findall(r'^\s*"(/payroll[^"]*)":', index, flags=re.M))
    return routes


def _statutory_tabs():
    page = (FRONTEND / "modules" / "payroll" / "EmployerStatutory" / "EmployerStatutoryPage.jsx").read_text(encoding="utf-8")
    block = page.split("const TABS = [", 1)[1].split("];", 1)[0]
    return set(re.findall(r'key:\s*"([a-z]+)"', block))


def _compliance_tabs():
    page = (FRONTEND / "modules" / "payroll" / "Compliances" / "CompliancePage.jsx").read_text(encoding="utf-8")
    block = page.split("const COMPLIANCE_TAB_KEYS = {", 1)[1].split("};", 1)[0]
    return set(re.findall(r'^\s*([a-z]+):', block, flags=re.M))


def _matches(pathname, routes):
    for route in routes:
        pattern = "^" + re.sub(r":[A-Za-z_]+", "[^/]+", re.escape(route).replace(r":", ":")) + "$"
        if re.match(pattern, pathname):
            return True
    return False


def _all_links():
    from app.modules.payroll import readiness, readiness_tasks

    links = []
    for r in readiness.REQUIREMENTS:
        if r.fix and r.fix.path:
            links.append((r.key, r.fix.path))
    for key, path in readiness_tasks._ACTION_PATHS.items():
        links.append((key, path))
    src = Path(readiness_tasks.__file__).read_text(encoding="utf-8")
    for path in re.findall(r'"path":\s*"(/[^"]+)"', src):
        links.append(("readiness_tasks literal", path))
    return links


def test_there_are_links_to_check():
    assert len(_all_links()) > 20


def test_every_readiness_link_resolves_to_an_existing_frontend_route():
    routes, tabs = _routes(), _statutory_tabs()
    broken = []
    for key, link in _all_links():
        pathname, _, query = link.partition("?")
        if not _matches(pathname, routes):
            broken.append((key, link, "no such route"))
            continue
        params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
        if pathname == "/payroll/employer-statutory" and "tab" in params and params["tab"] not in tabs:
            broken.append((key, link, f"no Employer Statutory tab '{params['tab']}'"))
        if pathname == "/payroll/compliances" and "tab" in params and params["tab"] not in _compliance_tabs():
            broken.append((key, link, f"no Compliances tab '{params['tab']}'"))
    assert not broken, "broken readiness links:\n" + "\n".join(map(str, broken))
