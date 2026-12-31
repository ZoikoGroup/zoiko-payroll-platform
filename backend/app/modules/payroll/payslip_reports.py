"""
modules/payroll/payslip_reports.py
----------------------------------
Payslips phase 7: server-built payslip reports and a ZIP of selected
payslips.

Every financial report covers LIVE PUBLISHED payslips only — run Paid or
Closed, fully calculated, not cancelled / superseded (phase 6) — so a
corrected payslip is never counted twice. Figures are the stored ones, never
recalculated. Money is grouped by country (each country is one currency)
and never added across countries. Reports are returned as JSON
({columns, rows, totals}); the screen exports them to CSV / Excel / PDF with
the shared export helper.
"""
from __future__ import annotations

import io
import zipfile
from collections import OrderedDict
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException

REPORT_MAX_ROWS = 5000
ZIP_MAX_PAYSLIPS = 200
Z = Decimal("0")

REPORTS = OrderedDict([
    ("register", "Monthly payslip register"),
    ("employee", "Employee-wise summary"),
    ("department", "Department-wise summary"),
    ("jurisdiction", "Jurisdiction-wise summary"),
    ("gross_to_net", "Gross-to-net"),
    ("annual_statement", "Annual salary statement"),
    ("distribution", "Distribution status"),
    ("failed_distribution", "Failed email deliveries"),
    ("revisions", "Revisions (cancelled / superseded)"),
])

_MONEY = "money"


def _col(key, label, kind="text"):
    return {"key": key, "label": label, "type": kind}


def _f(value) -> float:
    return float(value or 0)


def _published_rows(db: Session, organization_id: int, filters: dict, limit: int = REPORT_MAX_ROWS + 1):
    """(item, run, employee_code, currency) for live published payslips."""
    from app.modules.payroll.service import (
        LIFECYCLE_PUBLISHED, PayrollRun, PayslipItem, _country_currency_code, _filtered_payslip_query,
        _resolve_org_country,
    )

    rows = (_filtered_payslip_query(db, organization_id, statuses=[LIFECYCLE_PUBLISHED], **filters)
            .order_by(PayrollRun.pay_date, PayslipItem.employee_name, PayslipItem.id).limit(limit).all())
    org_country = _resolve_org_country(db, organization_id)
    currencies: Dict[str, str] = {}
    out = []
    for item, run, code in rows:
        country = (item.country_code or org_country or "").upper()
        if country not in currencies:
            currencies[country] = _country_currency_code(db, organization_id, country, org_country)
        out.append((item, run, code, country, currencies[country]))
    return out


def _cap(rows):
    return rows[:REPORT_MAX_ROWS], len(rows) > REPORT_MAX_ROWS


def _totals_by_currency(rows: List[dict], keys=("gross", "deductions", "net")) -> List[dict]:
    out: Dict[str, dict] = OrderedDict()
    for r in rows:
        t = out.setdefault(r["currency"], {"currency": r["currency"], **{k: 0.0 for k in keys}})
        for k in keys:
            t[k] = round(t[k] + (r.get(k) or 0), 2)
    return list(out.values())


def _group(rows, key_fn, label_cols):
    groups: Dict[tuple, dict] = OrderedDict()
    for item, run, code, country, currency in rows:
        key = key_fn(item, run, code, country, currency)
        g = groups.setdefault(key, {**dict(zip(label_cols, key)), "currency": currency, "payslips": 0,
                                    "_employees": set(), "gross": Z, "deductions": Z, "net": Z})
        g["payslips"] += 1
        g["_employees"].add(item.employee_id)
        g["gross"] += item.gross_pay or Z
        g["deductions"] += item.total_deductions or Z
        g["net"] += item.net_pay or Z
    out = []
    for g in groups.values():
        g["employees"] = len(g.pop("_employees"))
        for k in ("gross", "deductions", "net"):
            g[k] = _f(g[k])
        out.append(g)
    return out


# ── report builders ─────────────────────────────────────────────────────────

def _register(db, org, filters):
    rows, truncated = _cap(_published_rows(db, org, filters))
    data = [{
        "payslipNumber": item.payslip_number, "employee": item.employee_name, "employeeCode": code,
        "department": item.department, "country": country, "currency": currency, "period": run.period_label,
        "payDate": run.pay_date.isoformat() if run.pay_date else None,
        "gross": _f(item.gross_pay), "deductions": _f(item.total_deductions), "net": _f(item.net_pay),
    } for item, run, code, country, currency in rows]
    cols = [_col("payslipNumber", "Payslip ID"), _col("employee", "Employee"), _col("employeeCode", "Employee ID"),
            _col("department", "Department"), _col("country", "Country"), _col("currency", "Currency"),
            _col("period", "Pay period"), _col("payDate", "Pay date", "date"), _col("gross", "Gross", _MONEY),
            _col("deductions", "Deductions", _MONEY), _col("net", "Net pay", _MONEY)]
    return cols, data, _totals_by_currency(data), truncated


def _employee(db, org, filters):
    rows, truncated = _cap(_published_rows(db, org, filters))
    data = _group(rows, lambda i, r, c, country, cur: (i.employee_name, c, country), ("employee", "employeeCode", "country"))
    cols = [_col("employee", "Employee"), _col("employeeCode", "Employee ID"), _col("country", "Country"),
            _col("currency", "Currency"), _col("payslips", "Payslips", "number"), _col("gross", "Gross", _MONEY),
            _col("deductions", "Deductions", _MONEY), _col("net", "Net pay", _MONEY)]
    for d in data:
        d.pop("employees", None)
    return cols, data, _totals_by_currency(data), truncated


def _department(db, org, filters):
    rows, truncated = _cap(_published_rows(db, org, filters))
    data = _group(rows, lambda i, r, c, country, cur: (i.department or "—", country), ("department", "country"))
    cols = [_col("department", "Department"), _col("country", "Country"), _col("currency", "Currency"),
            _col("employees", "Employees", "number"), _col("payslips", "Payslips", "number"),
            _col("gross", "Gross", _MONEY), _col("deductions", "Deductions", _MONEY), _col("net", "Net pay", _MONEY)]
    return cols, data, _totals_by_currency(data), truncated


def _jurisdiction(db, org, filters):
    rows, truncated = _cap(_published_rows(db, org, filters))
    data = _group(rows, lambda i, r, c, country, cur: (country or "—",), ("country",))
    cols = [_col("country", "Country"), _col("currency", "Currency"), _col("employees", "Employees", "number"),
            _col("payslips", "Payslips", "number"), _col("gross", "Gross", _MONEY),
            _col("deductions", "Deductions", _MONEY), _col("net", "Net pay", _MONEY)]
    return cols, data, _totals_by_currency(data), truncated


def _line_totals(db, org, rows):
    """{(country, currency, kind, code, label): amount} from stored figures."""
    from app.modules.payroll.service import _normalize_country, _serialize_payslip, payslip_line_items_coded

    totals: Dict[tuple, Decimal] = OrderedDict()
    for item, run, _code, country, currency in rows:
        data = _serialize_payslip(item, run, country=country)
        earnings, deductions = payslip_line_items_coded(dict(data), _normalize_country(country))
        for kind, lines in (("Earning", earnings), ("Deduction", deductions)):
            for code, label, amount in lines:
                key = (country, currency, kind, code, label)
                totals[key] = totals.get(key, Z) + Decimal(str(amount or 0))
    return totals


def _gross_to_net(db, org, filters):
    rows, truncated = _cap(_published_rows(db, org, filters))
    data = []
    for (country, currency, kind, code, label), amount in _line_totals(db, org, rows).items():
        data.append({"country": country, "currency": currency, "kind": kind, "code": code, "label": label,
                     "amount": _f(amount)})
    for country, currency, gross, ded, net in _per_country(rows):
        data += [{"country": country, "currency": currency, "kind": "Total", "code": "GROSS", "label": "Gross pay", "amount": gross},
                 {"country": country, "currency": currency, "kind": "Total", "code": "DEDUCTIONS", "label": "Total deductions", "amount": ded},
                 {"country": country, "currency": currency, "kind": "Total", "code": "NET", "label": "Net pay", "amount": net}]
    data.sort(key=lambda d: (d["country"], {"Earning": 0, "Deduction": 1, "Total": 2}[d["kind"]]))
    cols = [_col("country", "Country"), _col("currency", "Currency"), _col("kind", "Type"), _col("code", "Code"),
            _col("label", "Line"), _col("amount", "Amount", _MONEY)]
    return cols, data, [], truncated


def _per_country(rows):
    out: Dict[tuple, list] = OrderedDict()
    for item, _run, _code, country, currency in rows:
        t = out.setdefault((country, currency), [Z, Z, Z])
        t[0] += item.gross_pay or Z
        t[1] += item.total_deductions or Z
        t[2] += item.net_pay or Z
    return [(c, cur, _f(g), _f(d), _f(n)) for (c, cur), (g, d, n) in out.items()]


def _annual_statement(db, org, filters):
    if not filters.get("employee_id") or not filters.get("financial_year"):
        raise BadRequestException("The annual salary statement needs an employee and a financial year.")
    rows, truncated = _cap(_published_rows(db, org, filters))
    data = [{"period": run.period_label, "payDate": run.pay_date.isoformat() if run.pay_date else None,
             "payslipNumber": item.payslip_number, "country": country, "currency": currency,
             "gross": _f(item.gross_pay), "deductions": _f(item.total_deductions), "net": _f(item.net_pay)}
            for item, run, _c, country, currency in rows]
    lines = [{"country": c, "currency": cur, "kind": kind, "code": code, "label": label, "amount": _f(amount)}
             for (c, cur, kind, code, label), amount in _line_totals(db, org, rows).items()]
    cols = [_col("period", "Pay period"), _col("payDate", "Pay date", "date"), _col("payslipNumber", "Payslip ID"),
            _col("currency", "Currency"), _col("gross", "Gross", _MONEY), _col("deductions", "Deductions", _MONEY),
            _col("net", "Net pay", _MONEY)]
    return cols, data, _totals_by_currency(data), truncated, {"lineTotals": lines,
                                                             "employee": rows[0][0].employee_name if rows else None}


def _distribution(db, org, filters):
    from sqlalchemy import func as sa_func

    from app.modules.communications.models import CommunicationEvent as CE
    from app.modules.payroll.models import PayslipAccessEvent, PayslipDistribution

    rows, truncated = _cap(_published_rows(db, org, filters))
    ids = [r[0].id for r in rows] or [-1]
    attempts: Dict[int, list] = {}
    for pid, outcome, created in (db.query(PayslipDistribution.payslip_id, CE.outcome, PayslipDistribution.created_at)
                                  .outerjoin(CE, CE.idempotency_key == PayslipDistribution.idempotency_key)
                                  .filter(PayslipDistribution.organization_id == org,
                                          PayslipDistribution.payslip_id.in_(ids))
                                  .order_by(PayslipDistribution.id)):
        attempts.setdefault(pid, []).append((outcome, created))
    access = {(pid, action): when for pid, action, when in (
        db.query(PayslipAccessEvent.payslip_id, PayslipAccessEvent.action, sa_func.min(PayslipAccessEvent.created_at))
        .filter(PayslipAccessEvent.organization_id == org, PayslipAccessEvent.payslip_id.in_(ids))
        .group_by(PayslipAccessEvent.payslip_id, PayslipAccessEvent.action))}
    labels = {None: "Queued", "pending": "Sending", "sent": "Sent", "failed": "Failed", "skipped_duplicate": "Skipped"}
    data = []
    for item, run, code, _country, _cur in rows:
        a = attempts.get(item.id, [])
        sent = [c for o, c in a if o == "sent"]
        viewed = [access.get((item.id, k)) for k in ("viewed", "downloaded")]
        viewed = min([v for v in viewed if v], default=None)
        data.append({"employee": item.employee_name, "employeeCode": code, "payslipNumber": item.payslip_number,
                     "period": run.period_label, "emails": len(a), "lastStatus": labels.get(a[-1][0], a[-1][0]) if a else "Not emailed",
                     "firstSent": sent[0].isoformat() if sent else None,
                     "viewed": viewed.isoformat() if viewed else None,
                     "acknowledged": access[(item.id, "acknowledged")].isoformat() if access.get((item.id, "acknowledged")) else None})
    cols = [_col("employee", "Employee"), _col("employeeCode", "Employee ID"), _col("payslipNumber", "Payslip ID"),
            _col("period", "Pay period"), _col("emails", "Emails", "number"), _col("lastStatus", "Last email"),
            _col("firstSent", "First sent", "datetime"), _col("viewed", "First viewed", "datetime"),
            _col("acknowledged", "Acknowledged", "datetime")]
    return cols, data, [], truncated


def _failed_distribution(db, org, filters):
    from app.modules.payroll.service import list_payslip_distributions

    page = list_payslip_distributions(db, org, page=1, page_size=200, status="failed", search=filters.get("search"))
    data = [{"employee": d["employee"], "payslipNumber": d["payslipNumber"], "period": d["period"],
             "recipient": d["recipient"], "trigger": d["trigger"], "requestedAt": d["requestedAt"],
             "attempts": d["attempts"], "failureReason": d["failureReason"], "retryable": "Yes" if d["canRetry"] else "No"}
            for d in page["items"]]
    cols = [_col("employee", "Employee"), _col("payslipNumber", "Payslip ID"), _col("period", "Pay period"),
            _col("recipient", "Recipient"), _col("trigger", "Trigger"), _col("requestedAt", "Requested", "datetime"),
            _col("attempts", "Attempts", "number"), _col("failureReason", "Failure reason"), _col("retryable", "Can retry")]
    return cols, data, [], page["total"] > len(data)


def _revisions(db, org, filters):
    from app.modules.payroll import payslip_revisions

    page = payslip_revisions.list_revisions(db, org, page=1, page_size=200, search=filters.get("search"),
                                            employee_id=filters.get("employee_id"))
    data = [{"employee": r["employee"], "payslipNumber": r["payslipNumber"], "period": r["period"],
             "action": r["action"], "revisionNo": r["revisionNo"], "replacement": r["replacementPayslipNumber"],
             "previousGross": r["previousGross"], "revisedGross": r["revisedGross"],
             "previousNet": r["previousNet"], "revisedNet": r["revisedNet"], "reason": r["reason"],
             "createdAt": r["createdAt"]} for r in page["items"]]
    cols = [_col("employee", "Employee"), _col("payslipNumber", "Payslip ID"), _col("period", "Pay period"),
            _col("action", "Action"), _col("revisionNo", "Revision", "number"), _col("replacement", "Replaced by"),
            _col("previousGross", "Previous gross", _MONEY), _col("revisedGross", "Revised gross", _MONEY),
            _col("previousNet", "Previous net", _MONEY), _col("revisedNet", "Revised net", _MONEY),
            _col("reason", "Reason"), _col("createdAt", "When", "datetime")]
    return cols, data, [], page["total"] > len(data)


_BUILDERS = {"register": _register, "employee": _employee, "department": _department, "jurisdiction": _jurisdiction,
             "gross_to_net": _gross_to_net, "annual_statement": _annual_statement, "distribution": _distribution,
             "failed_distribution": _failed_distribution, "revisions": _revisions}


def build_report(db: Session, organization_id: int, kind: str, **filters) -> dict:
    if kind not in _BUILDERS:
        raise BadRequestException(f"report must be one of {list(REPORTS)}.")
    filters = {k: v for k, v in filters.items() if v not in (None, "")}
    out = _BUILDERS[kind](db, organization_id, filters)
    cols, rows, totals, truncated = out[:4]
    extra = out[4] if len(out) > 4 else {}
    notes = []
    if kind not in ("failed_distribution", "revisions"):
        notes.append("Live published payslips only (run Paid or Closed; cancelled / superseded excluded). Stored figures.")
    if any(c["type"] == _MONEY for c in cols):
        notes.append("Amounts are per currency and never added across countries.")
    if truncated:
        notes.append(f"Only the first {REPORT_MAX_ROWS if kind not in ('failed_distribution', 'revisions') else 200} "
                     "rows are shown — narrow the filters.")
    return {"report": kind, "title": REPORTS[kind], "columns": cols, "rows": rows, "totals": totals,
            "truncated": truncated, "notes": notes, **extra}


def report_catalog() -> List[dict]:
    return [{"id": k, "title": v} for k, v in REPORTS.items()]


# ── ZIP of selected payslips ─────────────────────────────────────────────────

NOT_INCLUDED_NAME = "NOT_INCLUDED.txt"


def zip_payslip_pdfs(zf, db: Session, organization_id: int, items, name_for) -> tuple:
    """Write one PDF per payslip into `zf`. A payslip whose lines do not add up to its totals is left out (never the
    whole ZIP) and listed, with what is wrong and how to fix it, in NOT_INCLUDED.txt. Returns (included_items,
    left_out [(item, message)]); every payslip left out raises the clear error instead of an empty ZIP."""
    from app.modules.payroll.service import PayslipTotalsMismatch, generate_payslip_pdf_bytes

    included, left_out = [], []
    for item in items:
        try:
            pdf = generate_payslip_pdf_bytes(db, item.id, organization_id)
        except PayslipTotalsMismatch as exc:
            left_out.append((item, exc))
            continue
        zf.writestr(name_for(item), pdf)
        included.append(item)
    if left_out and not included:
        if len(left_out) == 1:
            raise BadRequestException(str(left_out[0][1]))
        raise BadRequestException(
            f"None of these {len(left_out)} payslips can be downloaded: Basic, HRA and Special Allowance are not set, or "
            "their lines do not add up to their totals. Download one of them to see what is wrong and how to fix it.")
    if left_out:
        lines = ["These payslips were not included because their lines do not add up to their totals.",
                 "Fix each one as described, then download it again.", ""]
        for item, exc in left_out:
            lines.append(f"{item.payslip_number or f'Payslip {item.id}'}  {item.employee_name or ''}".rstrip())
            lines.append(f"  Problem: {exc.short}")
            lines.append(f"  How to fix: {_fix_text(str(exc))}")
            lines.append("")
        zf.writestr(NOT_INCLUDED_NAME, "\r\n".join(lines))
    return included, left_out


def _fix_text(message: str) -> str:
    """The "how to fix" part of a refusal message (from "Open Employees" / "Recalculate" onwards)."""
    for marker in ("Open Employees", "Recalculate the payroll run"):
        at = message.find(marker)
        if at >= 0:
            return message[at:]
    return message


def payslips_zip(db: Session, organization_id: int, payslip_ids: List[int]) -> tuple:
    """(zip_bytes, included_ids) — one PDF per payslip of THIS organisation;
    unknown ids are skipped; at most ZIP_MAX_PAYSLIPS. A payslip whose lines do
    not add up to its totals is left out and listed in NOT_INCLUDED.txt."""
    from app.modules.payroll.models import PayslipItem

    ids = list(dict.fromkeys(int(i) for i in payslip_ids))
    if not ids:
        raise BadRequestException("Choose at least one payslip.")
    if len(ids) > ZIP_MAX_PAYSLIPS:
        raise BadRequestException(f"Download at most {ZIP_MAX_PAYSLIPS} payslips at a time.")
    items = (db.query(PayslipItem).filter(PayslipItem.organization_id == organization_id, PayslipItem.id.in_(ids))
             .order_by(PayslipItem.employee_name, PayslipItem.id).all())
    if not items:
        raise BadRequestException("None of these payslips exist in your organisation.")
    used = set()

    def name_for(item) -> str:
        base = (item.payslip_number or f"payslip_{item.id}").replace("/", "-")
        name = f"{base}_{(item.employee_name or f'employee_{item.employee_id}').replace(' ', '_')}.pdf"
        if name in used:
            name = f"{item.id}_{name}"
        used.add(name)
        return name

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        included, _left_out = zip_payslip_pdfs(zf, db, organization_id, items, name_for)
    return buf.getvalue(), [i.id for i in included]
