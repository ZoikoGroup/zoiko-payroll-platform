"""
modules/payroll/payslip_access_router.py
----------------------------------------
PUBLIC, unauthenticated endpoints behind an employee's personal payslip link
(Payslips phase 5). The token in the path is the only credential: it
resolves to one organisation + one employee, and the service then works
inside that employee's tenant scope only (see payslip_access.py).

Rate-limited per client IP with the same limiter as the public employee
forms; every response is marked no-store so a shared computer's cache never
keeps a payslip.
"""
from typing import Optional

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import JSONResponse, Response

from app.core.rate_limiter import limiter
from app.database import get_db
from app.modules.payroll import payslip_access

public_payslips_router = APIRouter(prefix="/public/payslips", tags=["Payroll — Employee payslip link (public)"])

_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache", "Referrer-Policy": "no-referrer",
             "X-Robots-Tag": "noindex, nofollow"}


def _client(request: Request) -> dict:
    return {"ip": request.client.host if request.client else None, "ua": request.headers.get("user-agent")}


def _json(payload, status_code: int = 200) -> JSONResponse:
    return JSONResponse(content=payload, status_code=status_code, headers=_NO_STORE)


@public_payslips_router.get("/{token}", summary="The employee's published payslips and requests")
@limiter.limit("30/minute")
def public_payslip_overview(request: Request, token: str, db=Depends(get_db)):
    return _json(payslip_access.public_overview(db, token, _client(request)))


@public_payslips_router.get("/{token}/payslips/{payslip_id}/pdf", summary="View or download one payslip PDF")
@limiter.limit("20/minute")
def public_payslip_pdf(request: Request, token: str, payslip_id: int, download: bool = Query(False),
                       db=Depends(get_db)):
    pdf, filename = payslip_access.public_payslip_pdf(
        db, token, payslip_id, "downloaded" if download else "viewed", _client(request))
    disposition = "attachment" if download else "inline"
    return Response(content=pdf, media_type="application/pdf",
                    headers={**_NO_STORE, "Content-Disposition": f'{disposition}; filename="{filename}"'})


@public_payslips_router.post("/{token}/payslips/{payslip_id}/acknowledge", summary="Acknowledge receipt of a payslip")
@limiter.limit("10/minute")
def public_payslip_acknowledge(request: Request, token: str, payslip_id: int, db=Depends(get_db)):
    return _json(payslip_access.public_acknowledge(db, token, payslip_id, _client(request)))


@public_payslips_router.post("/{token}/requests", summary="Raise a payslip request", status_code=201)
@limiter.limit("5/minute")
def public_payslip_request(request: Request, token: str, payload: dict = Body(...), db=Depends(get_db)):
    payload = payload or {}
    payslip_id: Optional[int] = payload.get("payslipId")
    if payslip_id is not None and (not isinstance(payslip_id, int) or isinstance(payslip_id, bool)):
        from app.core.exceptions import BadRequestException

        raise BadRequestException("payslipId must be a payslip id.")
    out = payslip_access.public_raise_request(db, token, str(payload.get("type") or ""), payslip_id,
                                              payload.get("message"))
    return _json(out, status_code=201)
