"""
modules/payroll/payslip_access.py
---------------------------------
Payslips › Distribution & Employee Services, phase 5: employee secure links,
access events, acknowledgements and requests.

Employees have no logins on this platform. Each payslip email carries a
personal, time-limited link; an administrator can also send a fresh link or
revoke one. Through a link an employee can see ONLY their own PUBLISHED
payslips (run Paid / Closed, fully calculated): view or download the PDF,
acknowledge receipt, and raise a request (historical / duplicate /
correction / missing payslip, annual salary statement).

Security:
  * only the SHA-256 of a token is stored — the raw token exists once, in
    the email; tokens are 256-bit (secrets.token_urlsafe(32));
  * a link resolves to exactly one organisation + employee, and every query
    after that runs inside tenant_session(org, {employee}) so the ORM guard
    and PostgreSQL RLS apply exactly as for a logged-in, scoped user;
  * expired or revoked links are refused (410), unknown ones are 404, the
    public routes are rate-limited, and client IP / user agent are stored only
    as keyed hashes;
  * viewed / acknowledged is a record of access — never proof of payment.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status as http_status
from sqlalchemy import func as sa_func
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.search import employee_search_columns, search_filter
from app.modules.payroll.models import (
    PayrollEmployee, PayrollRun, PayslipAccessEvent, PayslipAccessLink, PayslipItem, PayslipRequest, PayslipRevision,
)

logger = logging.getLogger("zoiko_payroll.payslip_access")

PAYSLIP_LINK_DAYS = 30            # default link lifetime; per organisation in payslip settings (phase 8)
TOKEN_MAX_LEN = 128
REQUEST_MESSAGE_MAX = 1000
MAX_OPEN_REQUESTS_PER_EMPLOYEE = 10
PAGE_MAX = 200

REQUEST_TYPES = {
    "historical": "Historical payslip",
    "duplicate": "Duplicate copy of a payslip",
    "correction": "Correction of a payslip",
    "missing": "Missing payslip",
    "annual_statement": "Annual salary statement",
}
REQUEST_RESOLUTIONS = ("approved", "rejected", "resolved")
_PUBLISHED_RUN = ("Paid", "Closed")
_UNFINISHED_ITEM = ("Failed", "Partial")


# ── helpers ──────────────────────────────────────────────────────────────────

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return _aware(dt).isoformat() if dt else None


def token_hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _client_hash(value: Optional[str]) -> Optional[str]:
    """Keyed hash of a client detail (IP, user agent): lets an administrator
    see that two accesses came from the same client without storing it."""
    if not value:
        return None
    from app.config import settings

    key = hmac.new(settings.PAYROLL_SECRET_KEY.encode(), b"zoiko-payslip-access-client", hashlib.sha256).digest()
    return hmac.new(key, value.encode("utf-8", "ignore"), hashlib.sha256).hexdigest()


def access_url(raw_token: str) -> str:
    from app.services.email_service import frontend_base_url

    return f"{frontend_base_url()}/payslips/view/{raw_token}"


def link_status(link: PayslipAccessLink, now: Optional[datetime] = None) -> str:
    if link.revoked_at is not None:
        return "revoked"
    if _aware(link.expires_at) <= (now or _now()):
        return "expired"
    return "active"


def _status_value(value) -> str:
    return str(getattr(value, "value", value) or "")


def issue_link(db: Session, organization_id: int, employee_id: int, source: str,
               actor_id: Optional[int] = None) -> tuple:
    """Create a link; returns (row, raw_token). The caller puts the raw token
    in an email and never stores or logs it."""
    from app.modules.payroll.payslip_settings import effective

    days = effective(db, organization_id)["link_expiry_days"]
    raw = secrets.token_urlsafe(32)
    link = PayslipAccessLink(organization_id=organization_id, employee_id=employee_id, token_hash=token_hash(raw),
                             source=source, created_by=actor_id, expires_at=_now() + timedelta(days=days))
    db.add(link)
    db.flush()
    return link, raw


def _published_payslips(db: Session, organization_id: int, employee_id: int):
    # Cancelled / superseded payslips (phase 6) are withdrawn from the link.
    return (db.query(PayslipItem, PayrollRun)
            .join(PayrollRun, PayrollRun.id == PayslipItem.payroll_run_id)
            .outerjoin(PayslipRevision, PayslipRevision.payslip_id == PayslipItem.id)
            .filter(PayslipItem.organization_id == organization_id, PayslipItem.employee_id == employee_id,
                    PayrollRun.status.in_(_PUBLISHED_RUN), ~PayslipItem.status.in_(_UNFINISHED_ITEM),
                    PayslipRevision.id.is_(None))
            .order_by(PayrollRun.pay_date.desc(), PayslipItem.id.desc()))


# ── public side (token = the only credential) ────────────────────────────────

class _LinkScope:
    """Resolve a token, then run everything else as that one employee."""

    def __init__(self, db: Session, raw_token: str):
        if not raw_token or len(raw_token) > TOKEN_MAX_LEN:
            raise NotFoundException("This link is invalid.")
        # System mode (no tenant yet): the hash lookup is the only query that
        # runs before the link's own tenant scope is bound.
        link = db.query(PayslipAccessLink).filter(PayslipAccessLink.token_hash == token_hash(raw_token)).first()
        if link is None:
            raise NotFoundException("This link is invalid.")
        state = link_status(link)
        if state != "active":
            raise HTTPException(http_status.HTTP_410_GONE,
                                detail="This link has been revoked. Ask your employer for a new one." if state == "revoked"
                                else "This link has expired. Ask your employer for a new one.")
        # Imported here, not at module level: tenant_context registers its
        # session guard on import, and this module is loaded by app.main.
        from app.core.authz.tenant_context import tenant_session

        self.db = db
        self.link = link
        self._scope = tenant_session(db, link.organization_id, frozenset({link.employee_id}))

    def __enter__(self):
        self._scope.__enter__()
        return self

    def __exit__(self, *exc):
        return self._scope.__exit__(*exc)

    def payslip(self, payslip_id: int):
        row = (_published_payslips(self.db, self.link.organization_id, self.link.employee_id)
               .filter(PayslipItem.id == payslip_id).first())
        if row is None:  # someone else's, unpublished or unknown: indistinguishable on purpose
            raise NotFoundException("Payslip", payslip_id)
        return row

    def record(self, action: str, payslip_id: Optional[int] = None, client: Optional[dict] = None) -> PayslipAccessEvent:
        client = client or {}
        event = PayslipAccessEvent(organization_id=self.link.organization_id, link_id=self.link.id,
                                   employee_id=self.link.employee_id, payslip_id=payslip_id, action=action,
                                   ip_hash=_client_hash(client.get("ip")), ua_hash=_client_hash(client.get("ua")))
        self.db.add(event)
        self.link.last_used_at = _now()
        return event


def public_overview(db: Session, raw_token: str, client: Optional[dict] = None) -> dict:
    from app.core.authz.scopes import organization_scoped
    from app.modules.organizations.models import Organization
    from app.modules.payroll.service import _country_currency_code, _resolve_org_country

    with _LinkScope(db, raw_token) as scope:
        link = scope.link
        employee = organization_scoped(db, PayrollEmployee, link.organization_id).filter(
            PayrollEmployee.id == link.employee_id).first()
        if employee is None:
            raise NotFoundException("This link is invalid.")
        org = db.query(Organization).filter(Organization.id == link.organization_id).first()
        org_country = _resolve_org_country(db, link.organization_id)
        rows = _published_payslips(db, link.organization_id, link.employee_id).all()
        ids = [item.id for item, _run in rows]
        acks = dict(db.query(PayslipAccessEvent.payslip_id, sa_func.min(PayslipAccessEvent.created_at))
                    .filter(PayslipAccessEvent.organization_id == link.organization_id,
                            PayslipAccessEvent.employee_id == link.employee_id,
                            PayslipAccessEvent.action == "acknowledged",
                            PayslipAccessEvent.payslip_id.in_(ids or [-1]))
                    .group_by(PayslipAccessEvent.payslip_id).all())
        currencies = {}
        payslips = []
        for item, run in rows:
            country = (item.country_code or org_country or "").upper()
            if country not in currencies:
                currencies[country] = _country_currency_code(db, link.organization_id, country, org_country)
            payslips.append({
                "id": item.id, "payslipNumber": item.payslip_number, "period": run.period_label,
                "payDate": run.pay_date.isoformat() if run.pay_date else None, "currency": currencies[country],
                "grossPay": float(item.gross_pay or 0), "netPay": float(item.net_pay or 0),
                "acknowledgedAt": _iso(acks.get(item.id)),
            })
        requests = (db.query(PayslipRequest)
                    .filter(PayslipRequest.organization_id == link.organization_id,
                            PayslipRequest.employee_id == link.employee_id)
                    .order_by(PayslipRequest.created_at.desc(), PayslipRequest.id.desc()).limit(50).all())
        from app.modules.payroll.payslip_settings import effective

        settings = effective(db, link.organization_id)
        scope.record("opened", client=client)
        db.commit()
        return {
            "employee": employee.name, "organization": getattr(org, "organization_name", None),
            "expiresAt": _iso(link.expires_at), "payslips": payslips,
            "requests": [_public_request(r) for r in requests],
            "requestTypes": [{"value": k, "label": v} for k, v in REQUEST_TYPES.items()],
            "acknowledgementEnabled": settings["acknowledgement_enabled"],
            "requestsEnabled": settings["requests_enabled"],
        }


def public_payslip_pdf(db: Session, raw_token: str, payslip_id: int, action: str,
                       client: Optional[dict] = None) -> tuple:
    """(pdf_bytes, filename) of one of the employee's published payslips;
    records a viewed / downloaded event."""
    from app.modules.payroll.service import PayslipTotalsMismatch, generate_payslip_pdf_bytes

    if action not in ("viewed", "downloaded"):
        raise BadRequestException("action must be viewed or downloaded.")
    with _LinkScope(db, raw_token) as scope:
        item, run = scope.payslip(payslip_id)
        try:
            pdf = generate_payslip_pdf_bytes(db, item.id, scope.link.organization_id)
        except PayslipTotalsMismatch:
            # the employee gets a plain message (no figures, no admin steps); the payroll team sees the details
            period = getattr(run, "period_label", None) or getattr(item, "period", None)
            raise BadRequestException(f"Your payslip{f' for {period}' if period else ''} isn't available to download "
                                      "yet. Please contact your payroll team.")
        scope.record(action, item.id, client)
        db.commit()
        return pdf, f"{item.payslip_number or f'payslip-{item.id}'}.pdf"


def public_acknowledge(db: Session, raw_token: str, payslip_id: int, client: Optional[dict] = None) -> dict:
    """Acknowledge receipt (idempotent: the first acknowledgement stands)."""
    from app.modules.payroll.payslip_settings import effective

    with _LinkScope(db, raw_token) as scope:
        if not effective(db, scope.link.organization_id)["acknowledgement_enabled"]:
            raise HTTPException(http_status.HTTP_403_FORBIDDEN, detail="Acknowledgements are turned off by your employer.")
        item, _run = scope.payslip(payslip_id)
        existing = (db.query(PayslipAccessEvent)
                    .filter(PayslipAccessEvent.organization_id == scope.link.organization_id,
                            PayslipAccessEvent.employee_id == scope.link.employee_id,
                            PayslipAccessEvent.payslip_id == item.id, PayslipAccessEvent.action == "acknowledged")
                    .order_by(PayslipAccessEvent.id).first())
        if existing is None:
            existing = scope.record("acknowledged", item.id, client)
            db.commit()
            db.refresh(existing)
        return {"payslipId": item.id, "acknowledgedAt": _iso(existing.created_at)}


def public_raise_request(db: Session, raw_token: str, request_type: str, payslip_id: Optional[int],
                         message: Optional[str]) -> dict:
    if request_type not in REQUEST_TYPES:
        raise BadRequestException(f"Choose one of: {', '.join(REQUEST_TYPES)}.")
    message = (message or "").strip()
    if len(message) > REQUEST_MESSAGE_MAX:
        raise BadRequestException(f"Keep the message under {REQUEST_MESSAGE_MAX} characters.")
    from app.modules.payroll.payslip_settings import effective

    with _LinkScope(db, raw_token) as scope:
        link = scope.link
        settings = effective(db, link.organization_id)
        if not settings["requests_enabled"]:
            raise HTTPException(http_status.HTTP_403_FORBIDDEN, detail="Requests are turned off by your employer.")
        if request_type in ("duplicate", "correction") and not payslip_id:
            raise BadRequestException("Choose the payslip this request is about.")
        if payslip_id:
            scope.payslip(payslip_id)                       # must be one of the employee's own published payslips
        open_count = (db.query(sa_func.count(PayslipRequest.id))
                      .filter(PayslipRequest.organization_id == link.organization_id,
                              PayslipRequest.employee_id == link.employee_id, PayslipRequest.status == "open").scalar())
        if open_count >= settings["max_open_requests"]:
            raise HTTPException(http_status.HTTP_429_TOO_MANY_REQUESTS,
                                detail="You already have several open requests. Please wait for them to be answered.")
        row = PayslipRequest(organization_id=link.organization_id, employee_id=link.employee_id,
                             payslip_id=payslip_id or None, link_id=link.id, request_type=request_type,
                             message=message or None, status="open")
        db.add(row)
        link.last_used_at = _now()
        db.flush()
        from app.core.authz.scopes import organization_scoped

        employee = organization_scoped(db, PayrollEmployee, link.organization_id).filter(
            PayrollEmployee.id == link.employee_id).first()
        employee_name = getattr(employee, "name", None) or "An employee"
        period = _request_period(db, row)
        db.commit()
        db.refresh(row)
        organization_id, request_id, employee_id = row.organization_id, row.id, row.employee_id

    # Outside the employee-only tenant scope: the bell reads the organisation's
    # admins and the activity log is organisation-wide. All best effort — the
    # request is already saved.
    label = REQUEST_TYPES.get(request_type, request_type)
    from app.modules.payroll.service import ActivityStatus, log_activity
    try:
        _notify_admins_of_request(db, row, employee_name, period)
        db.commit()
        log_activity(db, organization_id, f"Payslip request #{request_id} raised by {employee_name} "
                                          f"({label}{', ' + period if period else ''}).", ActivityStatus.INFO)
    except Exception:  # noqa: BLE001
        logger.warning("[payslip-request] bell / activity log failed for request %s", request_id)
        db.rollback()
    mail = email_employee_update(
        db, organization_id, employee_id, "payslip_request_received", f"payslip-request:{request_id}:received",
        "send_payslip_request_received_email", (label,),
        {"pay_period": period or "", "message": message or ""},
        # The employee is on the page through their link right now: no new link.
        with_link=False)
    row = db.query(PayslipRequest).filter(PayslipRequest.id == request_id).first()
    return {**_public_request(row), "emailed": mail["emailed"]}


def _request_period(db: Session, req: PayslipRequest) -> Optional[str]:
    """The pay period of the payslip a request is about, if any."""
    if not req.payslip_id:
        return None
    run = (db.query(PayrollRun).join(PayslipItem, PayslipItem.payroll_run_id == PayrollRun.id)
           .filter(PayslipItem.id == req.payslip_id).first())
    return run.period_label if run is not None else None


def _notify_admins_of_request(db: Session, req: PayslipRequest, employee_name: str, period: Optional[str]) -> None:
    """Bell notification to every active Org Admin (once per request). Never
    raises and does not commit: a failed bell must not lose the request."""
    from app.modules.billing.inapp import notify_org_admins

    label = REQUEST_TYPES.get(req.request_type, req.request_type)
    body = f"{period}. " if period else ""
    if req.message:
        body += req.message[:120] + ("..." if len(req.message) > 120 else "")
    notify_org_admins(db, req.organization_id, kind="payslip_request",
                      title=f"{employee_name} asked for: {label}", body=body.strip(),
                      link="/payroll/payslips?tab=distribution&sub=requests",
                      dedupe_key=f"payslip-request:{req.id}")


def email_employee_update(db: Session, organization_id: int, employee_id: int, event: str, related: str,
                          send_fn_name: str, send_args: tuple = (), send_kwargs: Optional[dict] = None, *,
                          with_link: bool = True, actor_id: Optional[int] = None) -> dict:
    """Best-effort email to the employee's own address (the one their payslip
    email uses) about a request or a payslip withdrawal. Sent at most once per
    `related` key, recorded in the email history. Never raises: the action it
    reports is already saved.

    Returns {"emailed": bool, "emailNote": None | "email_off" | "turned_off" |
    "no_email" | "failed", "recipient": email or None}."""
    from app.modules.payroll.payslip_settings import effective
    from app.modules.payroll.policy.service import email_channel_enabled

    try:
        if not email_channel_enabled(db, organization_id):
            return {"emailed": False, "emailNote": "email_off", "recipient": None}
        if not effective(db, organization_id)["email_request_updates"]:
            return {"emailed": False, "emailNote": "turned_off", "recipient": None}
        from app.core.authz.scopes import organization_scoped

        employee = organization_scoped(db, PayrollEmployee, organization_id).filter(
            PayrollEmployee.id == employee_id).first()
        email = (getattr(employee, "email", None) or "").strip()
        if not email:
            return {"emailed": False, "emailNote": "no_email", "recipient": None}
        from app.modules.communications.service import idempotency_key, queue_email
        from app.services import email_service

        access = {}
        if with_link:
            from app.modules.payroll.service import _issue_email_access_link

            access = _issue_email_access_link(db, organization_id, employee_id, actor_id)
            db.commit()
        event_type = f"payroll.{event}"
        queue_email(
            "payroll", event_type, None, email, idempotency_key(organization_id, event_type, email, None, related),
            getattr(email_service, send_fn_name), email, employee.name or "", *send_args,
            send_kwargs={"organization_id": organization_id, **(send_kwargs or {}), **access},
            organization_id=organization_id, actor_user_id=actor_id, db=db,
        )
        return {"emailed": True, "emailNote": None, "recipient": email}
    except Exception as exc:  # noqa: BLE001
        logger.warning("[payslip-mail] %s email not sent for employee %s: %s", event, employee_id, type(exc).__name__)
        return {"emailed": False, "emailNote": "failed", "recipient": None}


def _public_request(r: PayslipRequest) -> dict:
    return {"id": r.id, "type": r.request_type, "typeLabel": REQUEST_TYPES.get(r.request_type, r.request_type),
            "payslipId": r.payslip_id, "status": r.status, "message": r.message,
            "resolutionNote": r.resolution_note, "createdAt": _iso(r.created_at), "resolvedAt": _iso(r.resolved_at)}


# ── administrator side ───────────────────────────────────────────────────────

def _page(page, page_size):
    page = max(1, int(page or 1))
    return page, max(1, min(PAGE_MAX, int(page_size or 25)))


def list_links(db: Session, organization_id: int, *, page: int = 1, page_size: int = 25,
               status: Optional[str] = None, search: Optional[str] = None) -> dict:
    page, page_size = _page(page, page_size)
    now = _now()
    query = (db.query(PayslipAccessLink, PayrollEmployee)
             .join(PayrollEmployee, PayrollEmployee.id == PayslipAccessLink.employee_id)
             .filter(PayslipAccessLink.organization_id == organization_id))
    if search:
        query = query.filter(search_filter(search, *employee_search_columns(PayrollEmployee)))
    if status:
        wanted = {"active": (PayslipAccessLink.revoked_at.is_(None)) & (PayslipAccessLink.expires_at > now),
                  "expired": (PayslipAccessLink.revoked_at.is_(None)) & (PayslipAccessLink.expires_at <= now),
                  "revoked": PayslipAccessLink.revoked_at.isnot(None)}
        if status not in wanted:
            raise BadRequestException("status must be active, expired or revoked.")
        query = query.filter(wanted[status])
    total = query.order_by(None).count()
    rows = (query.order_by(PayslipAccessLink.created_at.desc(), PayslipAccessLink.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"items": [{
        "id": link.id, "employeeId": emp.id, "employee": emp.name, "employeeCode": emp.employee_code,
        "source": link.source, "status": link_status(link, now), "createdAt": _iso(link.created_at),
        "expiresAt": _iso(link.expires_at), "lastUsedAt": _iso(link.last_used_at), "revokedAt": _iso(link.revoked_at),
    } for link, emp in rows], "total": total, "page": page, "pageSize": page_size}


def send_new_link(db: Session, organization_id: int, employee_id: int, actor_id: Optional[int]) -> dict:
    """Email the employee a fresh link (their earlier links keep working until
    they expire or are revoked). The raw link is never returned to the admin."""
    from app.core.authz.scopes import organization_scoped
    from app.modules.communications.service import idempotency_key, queue_email
    from app.modules.payroll.policy.service import require_email_channel
    from app.services.email_service import send_payslip_access_link_email

    require_email_channel(db, organization_id)
    employee = organization_scoped(db, PayrollEmployee, organization_id).filter(
        PayrollEmployee.id == employee_id).first()
    if employee is None:
        raise NotFoundException("Employee", employee_id)
    email = (employee.email or "").strip()
    if not email:
        raise HTTPException(http_status.HTTP_409_CONFLICT, detail="The employee has no email address on file.")
    if not _published_payslips(db, organization_id, employee_id).first():
        raise HTTPException(http_status.HTTP_409_CONFLICT, detail="The employee has no published payslip yet.")
    link, raw = issue_link(db, organization_id, employee_id, "manual", actor_id)
    db.commit()
    queue_email(
        "payroll", "payroll.payslip_access_link", None, email,
        idempotency_key(organization_id, "payroll.payslip_access_link", email, None, f"payslip-link:{link.id}"),
        send_payslip_access_link_email, email, employee.name, access_url(raw),
        link.expires_at.strftime("%d %b %Y") if link.expires_at else "",
        send_kwargs={"organization_id": organization_id},
        organization_id=organization_id, actor_user_id=actor_id, db=db,
    )
    return {"linkId": link.id, "employeeId": employee_id, "recipient": email, "expiresAt": _iso(link.expires_at)}


def revoke_link(db: Session, organization_id: int, link_id: int, actor_id: Optional[int]) -> dict:
    link = db.query(PayslipAccessLink).filter(PayslipAccessLink.id == link_id,
                                              PayslipAccessLink.organization_id == organization_id).first()
    if link is None:
        raise NotFoundException("Payslip link", link_id)
    if link.revoked_at is None:
        link.revoked_at = _now()
        link.revoked_by = actor_id
        db.commit()
    return {"id": link.id, "status": "revoked", "revokedAt": _iso(link.revoked_at)}


def revoke_employee_links(db: Session, organization_id: int, employee_id: int, actor_id: Optional[int]) -> dict:
    """Revoke every active link of one employee (e.g. a leaver or a forwarded email)."""
    now = _now()
    links = (db.query(PayslipAccessLink)
             .filter(PayslipAccessLink.organization_id == organization_id, PayslipAccessLink.employee_id == employee_id,
                     PayslipAccessLink.revoked_at.is_(None)).all())
    for link in links:
        link.revoked_at = now
        link.revoked_by = actor_id
    db.commit()
    return {"employeeId": employee_id, "revoked": len(links)}


def list_requests(db: Session, organization_id: int, *, page: int = 1, page_size: int = 25,
                  status: Optional[str] = None, request_type: Optional[str] = None,
                  search: Optional[str] = None) -> dict:
    page, page_size = _page(page, page_size)
    query = (db.query(PayslipRequest, PayrollEmployee, PayslipItem, PayrollRun)
             .join(PayrollEmployee, PayrollEmployee.id == PayslipRequest.employee_id)
             .outerjoin(PayslipItem, PayslipItem.id == PayslipRequest.payslip_id)
             .outerjoin(PayrollRun, PayrollRun.id == PayslipItem.payroll_run_id)
             .filter(PayslipRequest.organization_id == organization_id))
    if status:
        if status not in ("open",) + REQUEST_RESOLUTIONS:
            raise BadRequestException("status must be open, approved, rejected or resolved.")
        query = query.filter(PayslipRequest.status == status)
    if request_type:
        if request_type not in REQUEST_TYPES:
            raise BadRequestException(f"type must be one of {sorted(REQUEST_TYPES)}.")
        query = query.filter(PayslipRequest.request_type == request_type)
    if search:
        query = query.filter(search_filter(search, *employee_search_columns(PayrollEmployee)))
    total = query.order_by(None).count()
    rows = (query.order_by(PayslipRequest.created_at.desc(), PayslipRequest.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    items = []
    for req, emp, item, run in rows:
        out = _public_request(req)
        out.update({"employeeId": emp.id, "employee": emp.name, "employeeCode": emp.employee_code,
                    "payslipNumber": item.payslip_number if item is not None else None,
                    "period": run.period_label if run is not None else None, "resolvedBy": req.resolved_by})
        items.append(out)
    open_total = (db.query(sa_func.count(PayslipRequest.id))
                  .filter(PayslipRequest.organization_id == organization_id, PayslipRequest.status == "open").scalar())
    return {"items": items, "total": total, "open": open_total, "page": page, "pageSize": page_size}


def resolve_request(db: Session, organization_id: int, request_id: int, new_status: str, note: Optional[str],
                    actor_id: Optional[int]) -> dict:
    """approved / rejected / resolved, with a note the employee sees on their
    link (required when rejecting). Nothing is generated or changed in
    payroll here — fulfilling a request uses the normal payroll screens."""
    if new_status not in REQUEST_RESOLUTIONS:
        raise BadRequestException("status must be approved, rejected or resolved.")
    note = (note or "").strip()
    if new_status == "rejected" and len(note) < 5:
        raise BadRequestException("Give the employee a reason when rejecting a request.")
    if len(note) > REQUEST_MESSAGE_MAX:
        raise BadRequestException(f"Keep the note under {REQUEST_MESSAGE_MAX} characters.")
    req = db.query(PayslipRequest).filter(PayslipRequest.id == request_id,
                                          PayslipRequest.organization_id == organization_id).first()
    if req is None:
        raise NotFoundException("Payslip request", request_id)
    if req.status in ("rejected", "resolved"):
        raise HTTPException(http_status.HTTP_409_CONFLICT, detail=f"This request is already {req.status}.")
    if req.status == "approved" and new_status == "approved":
        raise HTTPException(http_status.HTTP_409_CONFLICT, detail="This request is already approved.")
    req.status = new_status
    req.resolution_note = note or req.resolution_note
    req.resolved_by = actor_id
    req.resolved_at = _now()
    db.commit()
    db.refresh(req)
    mail = email_employee_update(
        db, organization_id, req.employee_id, "payslip_request_update", f"payslip-request:{req.id}:{new_status}",
        "send_payslip_request_update_email", (REQUEST_TYPES.get(req.request_type, req.request_type), new_status),
        {"note": note, "pay_period": _request_period(db, req) or ""}, actor_id=actor_id)
    db.refresh(req)
    return {**_public_request(req), **mail}


def send_requested_copy(db: Session, organization_id: int, request_id: int, actor_id: Optional[int]) -> dict:
    """"Approve & send copy" for a duplicate-copy request: email the payslip
    (PDF + link) through the normal payslip email, then resolve the request.
    The payslip email itself tells the employee, so no separate update email."""
    from app.modules.payroll.service import send_payslip_email

    req = db.query(PayslipRequest).filter(PayslipRequest.id == request_id,
                                          PayslipRequest.organization_id == organization_id).first()
    if req is None:
        raise NotFoundException("Payslip request", request_id)
    if req.request_type != "duplicate":
        raise BadRequestException("Only a duplicate-copy request can be answered by sending a copy.")
    if req.status in ("rejected", "resolved"):
        raise HTTPException(http_status.HTTP_409_CONFLICT, detail=f"This request is already {req.status}.")
    if not req.payslip_id:
        raise BadRequestException("This request does not name a payslip.")
    sent = send_payslip_email(db, organization_id, req.payslip_id, actor_id, trigger="manual")
    req.status = "resolved"
    req.resolution_note = f"A copy was emailed to you on {_now().strftime('%d %b %Y')}."
    req.resolved_by = actor_id
    req.resolved_at = _now()
    db.commit()
    db.refresh(req)
    return {**_public_request(req), "emailed": True, "emailNote": None, "recipient": sent["recipient"]}


def list_acknowledgements(db: Session, organization_id: int, *, page: int = 1, page_size: int = 25,
                          state: Optional[str] = None, search: Optional[str] = None,
                          period: Optional[str] = None) -> dict:
    """Per published payslip: first viewed, last access, downloaded,
    acknowledged (from the access events)."""
    page, page_size = _page(page, page_size)
    ev = PayslipAccessEvent
    viewed =(db.query(ev.payslip_id.label("pid"), sa_func.min(ev.created_at).label("first_viewed"),
                       sa_func.max(ev.created_at).label("last_access"))
              .filter(ev.organization_id == organization_id, ev.payslip_id.isnot(None),
                      ev.action.in_(("viewed", "downloaded")))
              .group_by(ev.payslip_id).subquery())
    downloaded = (db.query(ev.payslip_id.label("pid"), sa_func.max(ev.created_at).label("last_download"))
                  .filter(ev.organization_id == organization_id, ev.action == "downloaded")
                  .group_by(ev.payslip_id).subquery())
    acked = (db.query(ev.payslip_id.label("pid"), sa_func.min(ev.created_at).label("acknowledged_at"))
             .filter(ev.organization_id == organization_id, ev.action == "acknowledged")
             .group_by(ev.payslip_id).subquery())
    query = (db.query(PayslipItem, PayrollRun, viewed.c.first_viewed, viewed.c.last_access,
                      downloaded.c.last_download, acked.c.acknowledged_at)
             .join(PayrollRun, PayrollRun.id == PayslipItem.payroll_run_id)
             .outerjoin(viewed, viewed.c.pid == PayslipItem.id)
             .outerjoin(downloaded, downloaded.c.pid == PayslipItem.id)
             .outerjoin(acked, acked.c.pid == PayslipItem.id)
             .outerjoin(PayslipRevision, PayslipRevision.payslip_id == PayslipItem.id)
             .filter(PayslipItem.organization_id == organization_id, PayrollRun.status.in_(_PUBLISHED_RUN),
                     ~PayslipItem.status.in_(_UNFINISHED_ITEM), PayslipRevision.id.is_(None)))
    if period:
        query = query.filter(PayrollRun.period_label == period)
    if search:
        query = query.filter(search_filter(search, PayslipItem.employee_name, PayslipItem.payslip_number))
    if state:
        wanted = {"acknowledged": acked.c.acknowledged_at.isnot(None),
                  "viewed": (viewed.c.first_viewed.isnot(None)) & (acked.c.acknowledged_at.is_(None)),
                  "not_viewed": (viewed.c.first_viewed.is_(None)) & (acked.c.acknowledged_at.is_(None))}
        if state not in wanted:
            raise BadRequestException("state must be acknowledged, viewed or not_viewed.")
        query = query.filter(wanted[state])
    total = query.order_by(None).count()
    rows = (query.order_by(PayrollRun.pay_date.desc(), PayslipItem.employee_name)
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"items": [{
        "payslipId": item.id, "payslipNumber": item.payslip_number, "employeeId": item.employee_id,
        "employee": item.employee_name, "period": run.period_label,
        "firstViewedAt": _iso(first), "lastAccessAt": _iso(last), "lastDownloadAt": _iso(dl),
        "acknowledgedAt": _iso(ack),
        "state": "acknowledged" if ack else ("viewed" if first else "not_viewed"),
    } for item, run, first, last, dl, ack in rows], "total": total, "page": page, "pageSize": page_size}


def access_counts(db: Session, organization_id: int, payslip_ids_query) -> dict:
    """Dashboard: payslips viewed (or downloaded) and acknowledged by the employee."""
    ev = PayslipAccessEvent
    base = db.query(sa_func.count(sa_func.distinct(ev.payslip_id))).filter(
        ev.organization_id == organization_id, ev.payslip_id.in_(payslip_ids_query))
    return {
        "viewed": base.filter(ev.action.in_(("viewed", "downloaded", "acknowledged"))).scalar() or 0,
        "acknowledged": base.filter(ev.action == "acknowledged").scalar() or 0,
    }
