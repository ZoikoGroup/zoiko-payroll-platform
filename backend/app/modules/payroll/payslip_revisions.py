"""
modules/payroll/payslip_revisions.py
------------------------------------
Payslips phase 6: cancel / supersede published payslips, and revision history.

A PUBLISHED payslip (run Paid / Closed, fully calculated) is never edited or
deleted. Instead a PayslipRevision records that the document is:

  * cancelled  — withdrawn with a reason (e.g. issued to the wrong person or
    in error). The payroll run, payments, YTD postings and filings are NOT
    reversed by this: that needs a correction run in the normal workflow;
  * superseded — replaced by a later published payslip of the same employee
    (produced by a correction / off-cycle run through the normal payroll
    approval workflow), with the figure differences recorded.

Revised payslips can no longer be emailed or opened through employee links.
Country-specific correction records (Hong Kong, Mexico, New Zealand) are
listed read-only alongside, as they already follow their own statutory flow.
"""
from __future__ import annotations

from decimal import Decimal
from typing import List, Optional

from fastapi import HTTPException, status as http_status
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.search import search_filter
from app.modules.payroll.models import PayrollRun, PayslipItem, PayslipRevision

REASON_MIN = 10
REASON_MAX = 1000
PAGE_MAX = 200
_PUBLISHED_RUN = ("Paid", "Closed")


def _status_value(value) -> str:
    return str(getattr(value, "value", value) or "")


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _reason(reason: Optional[str]) -> str:
    reason = (reason or "").strip()
    if len(reason) < REASON_MIN:
        raise BadRequestException(f"Give a reason of at least {REASON_MIN} characters.")
    if len(reason) > REASON_MAX:
        raise BadRequestException(f"Keep the reason under {REASON_MAX} characters.")
    return reason


def _published(db: Session, organization_id: int, payslip_id: int, what: str = "Payslip"):
    row = (db.query(PayslipItem, PayrollRun)
           .join(PayrollRun, PayrollRun.id == PayslipItem.payroll_run_id)
           .filter(PayslipItem.id == payslip_id, PayslipItem.organization_id == organization_id).first())
    if row is None:
        raise NotFoundException(what, payslip_id)
    item, run = row
    if _status_value(run.status) not in _PUBLISHED_RUN:
        raise HTTPException(http_status.HTTP_409_CONFLICT,
                            detail=f"{what} {payslip_id} is not published (its payroll run is {_status_value(run.status)}). "
                                   "Only published payslips can be cancelled or superseded; an unpublished one is "
                                   "corrected by recalculating or returning its run to Draft.")
    if _status_value(item.status) in ("Failed", "Partial"):
        raise HTTPException(http_status.HTTP_409_CONFLICT, detail=f"{what} {payslip_id} was not fully calculated.")
    return item, run


def _existing(db: Session, payslip_id: int) -> Optional[PayslipRevision]:
    return db.query(PayslipRevision).filter(PayslipRevision.payslip_id == payslip_id).first()


def _revision_no(db: Session, organization_id: int, payslip_id: int) -> int:
    """1 for an original payslip; one more than the revision it replaced
    when this payslip is itself a replacement (a correction chain)."""
    parent = (db.query(PayslipRevision.revision_no)
              .filter(PayslipRevision.organization_id == organization_id,
                      PayslipRevision.replacement_payslip_id == payslip_id).scalar())
    return (parent or 0) + 1


def _figures(db: Session, organization_id: int, item: PayslipItem, run: PayrollRun) -> dict:
    from app.modules.payroll.service import (
        _normalize_country, _resolve_org_country, _serialize_payslip, payslip_line_items_coded,
    )

    country = item.country_code or _resolve_org_country(db, organization_id)
    data = _serialize_payslip(item, run, country=country)
    earnings, deductions = payslip_line_items_coded(dict(data), _normalize_country(country))
    return {
        "gross": Decimal(str(data.get("salary") or 0)), "net": Decimal(str(data.get("netPay") or 0)),
        "lines": {f"{kind}:{code}": {"kind": kind, "code": code, "label": label, "amount": float(amount or 0)}
                  for kind, rows in (("earning", earnings), ("deduction", deductions)) for code, label, amount in rows},
    }


def _log(db: Session, organization_id: int, message: str, actor_id: Optional[int]) -> None:
    from app.modules.payroll.models import ActivityStatus
    from app.modules.payroll.service import log_activity

    log_activity(db, organization_id, message[:500], ActivityStatus.INFO, actor_id=actor_id)


def cancel_payslip(db: Session, organization_id: int, payslip_id: int, reason: Optional[str],
                   actor_id: Optional[int]) -> dict:
    reason = _reason(reason)
    item, run = _published(db, organization_id, payslip_id)
    if _existing(db, item.id) is not None:
        raise HTTPException(http_status.HTTP_409_CONFLICT, detail="This payslip was already cancelled or superseded.")
    figs = _figures(db, organization_id, item, run)
    row = PayslipRevision(organization_id=organization_id, payslip_id=item.id, action="cancelled",
                          revision_no=_revision_no(db, organization_id, item.id), reason=reason,
                          previous_gross=figs["gross"], previous_net=figs["net"], created_by=actor_id)
    db.add(row)
    db.flush()
    _log(db, organization_id, f"Payslip {item.payslip_number or item.id} ({item.employee_name}, {run.period_label}) "
                              f"cancelled: {reason}", actor_id)
    db.commit()
    db.refresh(row)
    from app.modules.payroll.payslip_access import email_employee_update

    # No link in this email: a cancelled payslip is no longer on the employee's page.
    mail = email_employee_update(
        db, organization_id, item.employee_id, "payslip_cancelled", f"payslip:{item.id}:cancelled",
        "send_payslip_cancelled_email", (item.payslip_number or str(item.id), run.period_label, reason),
        with_link=False, actor_id=actor_id)
    db.refresh(row)
    return {**serialize_revision(db, row), **mail}


def replacement_candidates(db: Session, organization_id: int, payslip_id: int) -> List[dict]:
    """Published, live payslips of the same employee that could replace this
    one: paid on or after it, not the payslip itself, not already a
    replacement of another payslip."""
    item, run = _published(db, organization_id, payslip_id)
    used = db.query(PayslipRevision.replacement_payslip_id).filter(
        PayslipRevision.organization_id == organization_id, PayslipRevision.replacement_payslip_id.isnot(None))
    revised = db.query(PayslipRevision.payslip_id).filter(PayslipRevision.organization_id == organization_id)
    rows = (db.query(PayslipItem, PayrollRun)
            .join(PayrollRun, PayrollRun.id == PayslipItem.payroll_run_id)
            .filter(PayslipItem.organization_id == organization_id, PayslipItem.employee_id == item.employee_id,
                    PayslipItem.id != item.id, PayrollRun.status.in_(_PUBLISHED_RUN),
                    PayslipItem.status.notin_(["Failed", "Partial"]), PayrollRun.pay_date >= run.pay_date,
                    PayslipItem.id.notin_(used), PayslipItem.id.notin_(revised))
            .order_by(PayrollRun.pay_date.desc(), PayslipItem.id.desc()).limit(50).all())
    return [{"id": i.id, "payslipNumber": i.payslip_number, "period": r.period_label, "runCode": r.run_code,
             "payDate": r.pay_date.isoformat() if r.pay_date else None, "grossPay": float(i.gross_pay or 0),
             "netPay": float(i.net_pay or 0)} for i, r in rows]


def supersede_payslip(db: Session, organization_id: int, payslip_id: int, replacement_payslip_id: int,
                      reason: Optional[str], actor_id: Optional[int]) -> dict:
    reason = _reason(reason)
    if not isinstance(replacement_payslip_id, int) or isinstance(replacement_payslip_id, bool):
        raise BadRequestException("Choose the payslip that replaces this one.")
    if replacement_payslip_id == payslip_id:
        raise BadRequestException("A payslip cannot replace itself.")
    item, run = _published(db, organization_id, payslip_id)
    new_item, new_run = _published(db, organization_id, replacement_payslip_id, "Replacement payslip")
    if new_item.employee_id != item.employee_id:
        raise BadRequestException("The replacement must be a payslip of the same employee.")
    if run.pay_date and new_run.pay_date and new_run.pay_date < run.pay_date:
        raise BadRequestException("The replacement must be paid on or after the payslip it replaces.")
    if _existing(db, item.id) is not None:
        raise HTTPException(http_status.HTTP_409_CONFLICT, detail="This payslip was already cancelled or superseded.")
    if _existing(db, new_item.id) is not None:
        raise HTTPException(http_status.HTTP_409_CONFLICT, detail="The replacement payslip was itself cancelled or superseded.")
    if db.query(PayslipRevision.id).filter(PayslipRevision.replacement_payslip_id == new_item.id).first():
        raise HTTPException(http_status.HTTP_409_CONFLICT, detail="The replacement already replaces another payslip.")

    old, new = _figures(db, organization_id, item, run), _figures(db, organization_id, new_item, new_run)
    lines = []
    for key in list(new["lines"]) + [k for k in old["lines"] if k not in new["lines"]]:
        n, o = new["lines"].get(key), old["lines"].get(key)
        ref = n or o
        before, after = (o["amount"] if o else 0.0), (n["amount"] if n else 0.0)
        if round(after - before, 2):
            lines.append({"kind": ref["kind"], "code": ref["code"], "label": ref["label"],
                          "previous": before, "revised": after, "difference": round(after - before, 2)})
    row = PayslipRevision(organization_id=organization_id, payslip_id=item.id, action="superseded",
                          replacement_payslip_id=new_item.id, revision_no=_revision_no(db, organization_id, item.id),
                          reason=reason, previous_gross=old["gross"], previous_net=old["net"],
                          revised_gross=new["gross"], revised_net=new["net"],
                          diff={"lines": lines, "gross": float(new["gross"] - old["gross"]),
                                "net": float(new["net"] - old["net"])},
                          created_by=actor_id)
    db.add(row)
    db.flush()
    _log(db, organization_id, f"Payslip {item.payslip_number or item.id} ({item.employee_name}, {run.period_label}) "
                              f"superseded by {new_item.payslip_number or new_item.id}: {reason}", actor_id)
    db.commit()
    db.refresh(row)
    return serialize_revision(db, row)


def serialize_revision(db: Session, r: PayslipRevision, items: Optional[dict] = None) -> dict:
    items = items if items is not None else {
        i.id: (i, run) for i, run in db.query(PayslipItem, PayrollRun)
        .join(PayrollRun, PayrollRun.id == PayslipItem.payroll_run_id)
        .filter(PayslipItem.id.in_([x for x in (r.payslip_id, r.replacement_payslip_id) if x])).all()}
    orig = items.get(r.payslip_id)
    repl = items.get(r.replacement_payslip_id) if r.replacement_payslip_id else None
    f = lambda v: float(v) if v is not None else None  # noqa: E731
    return {
        "id": r.id, "action": r.action, "revisionNo": r.revision_no, "reason": r.reason,
        "payslipId": r.payslip_id, "payslipNumber": orig[0].payslip_number if orig else None,
        "employeeId": orig[0].employee_id if orig else None, "employee": orig[0].employee_name if orig else None,
        "period": orig[1].period_label if orig else None,
        "replacementPayslipId": r.replacement_payslip_id,
        "replacementPayslipNumber": repl[0].payslip_number if repl else None,
        "replacementPeriod": repl[1].period_label if repl else None,
        "previousGross": f(r.previous_gross), "previousNet": f(r.previous_net),
        "revisedGross": f(r.revised_gross), "revisedNet": f(r.revised_net),
        "diff": r.diff, "createdBy": r.created_by, "createdAt": _iso(r.created_at),
    }


def list_revisions(db: Session, organization_id: int, *, page: int = 1, page_size: int = 25,
                   action: Optional[str] = None, search: Optional[str] = None,
                   employee_id: Optional[int] = None) -> dict:
    page = max(1, int(page or 1))
    page_size = max(1, min(PAGE_MAX, int(page_size or 25)))
    query = (db.query(PayslipRevision)
             .join(PayslipItem, PayslipItem.id == PayslipRevision.payslip_id)
             .filter(PayslipRevision.organization_id == organization_id))
    if action:
        if action not in ("cancelled", "superseded"):
            raise BadRequestException("action must be cancelled or superseded.")
        query = query.filter(PayslipRevision.action == action)
    if employee_id:
        query = query.filter(PayslipItem.employee_id == employee_id)
    if search:
        query = query.filter(search_filter(search, PayslipItem.employee_name, PayslipItem.payslip_number, PayslipRevision.reason))
    total = query.order_by(None).count()
    rows = (query.order_by(PayslipRevision.created_at.desc(), PayslipRevision.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    ids = {x for r in rows for x in (r.payslip_id, r.replacement_payslip_id) if x}
    items = {i.id: (i, run) for i, run in db.query(PayslipItem, PayrollRun)
             .join(PayrollRun, PayrollRun.id == PayslipItem.payroll_run_id)
             .filter(PayslipItem.organization_id == organization_id, PayslipItem.id.in_(ids or [-1])).all()}
    return {"items": [serialize_revision(db, r, items) for r in rows], "total": total, "page": page,
            "pageSize": page_size}


# Country correction records, shown read-only: (country, model path, original
# payslip column, new payslip column, reason column).
_COUNTRY_CORRECTIONS = (
    ("HK", "HongKongPayslipCorrection", "original_payslip_id", "delta_payslip_id", "reason"),
    ("MX", "PayrollMxRunCorrection", "original_item_id", "corrected_item_id", "reason"),
    ("NZ", "PayrollNzCorrection", "original_payslip_item_id", "correction_payslip_item_id", "reason"),
)


def country_corrections(db: Session, organization_id: int, limit: int = 200) -> List[dict]:
    """Hong Kong / Mexico / New Zealand correction records of this
    organisation, newest first — read-only; they are managed in each
    country's own screens."""
    from app.modules.payroll import models

    out = []
    for country, name, orig_col, new_col, reason_col in _COUNTRY_CORRECTIONS:
        model = getattr(models, name, None)
        if model is None:
            continue
        rows = (db.query(model).filter(model.organization_id == organization_id)
                .order_by(model.created_at.desc()).limit(limit).all())
        for r in rows:
            out.append({"country": country, "id": r.id, "status": getattr(r, "status", None),
                        "reason": getattr(r, reason_col, None), "originalPayslipId": getattr(r, orig_col, None),
                        "correctionPayslipId": getattr(r, new_col, None), "createdAt": _iso(getattr(r, "created_at", None))})
    ids = {x for c in out for x in (c["originalPayslipId"], c["correctionPayslipId"]) if x}
    names = {i.id: (i.employee_name, i.payslip_number) for i in db.query(PayslipItem)
             .filter(PayslipItem.organization_id == organization_id, PayslipItem.id.in_(ids or [-1])).all()}
    for c in out:
        c["employee"], c["originalPayslipNumber"] = names.get(c["originalPayslipId"], (None, None))
        c["correctionPayslipNumber"] = names.get(c["correctionPayslipId"], (None, None))[1]
    out.sort(key=lambda c: c["createdAt"] or "", reverse=True)
    return out[:limit]
