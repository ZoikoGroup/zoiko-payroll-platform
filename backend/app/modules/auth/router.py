"""
modules/auth/router.py
----------------------
Authentication + user management endpoints.

Public:    /auth/register, /auth/login, /auth/refresh, /auth/forgot-password,
           /auth/reset-password (GET form + POST), /auth/accept-invite
           (GET form + POST)
Any user:  /auth/me, /auth/logout, /auth/change-password
Org admin: /auth/admin/users (list/create/update/deactivate/reset)
"""

import json
import logging
import secrets
from hmac import compare_digest
from typing import Annotated, Optional
from urllib.parse import urlencode, urlsplit

from pydantic import BaseModel
from fastapi import APIRouter, BackgroundTasks, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.core.google_oauth import AUTHORIZATION_ENDPOINT
from app.core.dependencies import get_current_org_admin, get_current_user, oauth2_scheme, require_recent_mfa
from app.core.exceptions import BadRequestException, NotFoundException, UnauthorizedException
from app.core.rate_limiter import limiter
from app.database import get_db
from app.modules.auth import service
from app.modules.auth.models import SecurityActionPurpose, User, UserRole
from app.modules.auth.schemas import (
    ChangePasswordRequest,
    CreatedOrganizationResponse,
    CreateOrganizationRequest,
    ForgotPasswordRequest,
    GeneratedPasswordResponse,
    LoginRequest,
    LoginResponse,
    MfaChallengeRequest,
    MfaCodeRequest,
    MfaEnrollConfirmRequest,
    MfaTokenRequest,
    LogoutRequest,
    MyOrganizationsResponse,
    OrganizationChoicesResponse,
    OrganizationSelectRequest,
    RefreshRequest,
    RegisterRequest,
    SelectionTokenRequest,
    SuccessResponse,
    SwitchOrganizationRequest,
    TokenPasswordRequest,
    TrialRegisterRequest,
    TrialStatusResponse,
    UserCreateRequest,
    UserListResponse,
    UserResponse,
    UserUpdateRequest,
)

logger = logging.getLogger("zoiko_payroll.auth")

router = APIRouter(prefix="/auth", tags=["Authentication"])
user_router = APIRouter(prefix="/auth/admin", tags=["User Management"])


def _invalid_token_page() -> HTMLResponse:
    return HTMLResponse(
        status_code=400,
        content=(
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            "<body style=\"font-family:Arial,sans-serif;background:#f4f4f4;margin:0;padding:40px;\">"
            "<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;"
            "padding:32px;text-align:center;\">"
            "<h1 style=\"color:#FF7A00;\">Zoiko Payroll</h1>"
            "<p style=\"color:#374151;line-height:1.6;\">This link is no longer valid. Please request a new one.</p>"
            "</div></body></html>"
        ),
    )


def _action_form_page(title: str, token: str, action_path: str) -> HTMLResponse:
    return HTMLResponse(
        content=(
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            "<body style=\"font-family:Arial,sans-serif;background:#f4f4f4;margin:0;padding:40px;\">"
            "<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px;\">"
            f"<h1 style=\"color:#FF7A00;\">{title}</h1>"
            "<p style=\"color:#6B7280;font-size:13px;\">Choose a strong password you have not used for this account before.</p>"
            "<input id=\"password\" type=\"password\" placeholder=\"New password (min 8 characters)\" "
            "style=\"width:100%;padding:12px;margin:12px 0;border:1px solid #D1D5DB;border-radius:8px;box-sizing:border-box;\"/>"
            "<p id=\"error\" style=\"color:#DC2626;font-size:13px;display:none;\"></p>"
            "<button onclick=\"submitForm()\" "
            "style=\"width:100%;background:#FF7A00;color:#ffffff;padding:12px;border:none;border-radius:24px;"
            "font-size:15px;font-weight:bold;cursor:pointer;\">Continue</button>"
            "<script>"
            f"var TOKEN={json.dumps(token)};"
            f"var PATH={json.dumps(action_path)};"
            "var busy=false;"
            "function submitForm(){"
            "if(busy)return;"
            "var p=document.getElementById('password').value;"
            "var e=document.getElementById('error');"
            "if(!p||p.length<8){e.textContent='Password must be at least 8 characters.';e.style.display='block';return;}"
            "busy=true;"
            "document.querySelector('button').disabled=true;"
            "document.querySelector('button').textContent='Submitting…';"
            "fetch(PATH,{method:'POST',headers:{'Content-Type':'application/json'},"
            "body:JSON.stringify({token:TOKEN,password:p})})"
            ".then(function(r){return r.json().then(function(j){return {ok:r.ok,json:j};});})"
            ".then(function(res){"
            "if(res.ok){document.body.innerHTML="
            "'<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px;text-align:center;\">"
            "<h1 style=\"color:#059669;\">All set</h1><p style=\"color:#374151;\">Your password has been set. "
            "<a href=\"" + settings.FRONTEND_URL + "/login\">Sign in to Zoiko Payroll</a>.</p></div>';}"
            "else{busy=false;document.querySelector('button').disabled=false;document.querySelector('button').textContent='Continue';e.textContent=res.json.detail||'Something went wrong.';e.style.display='block';}"
            "})"
            ".catch(function(){busy=false;document.querySelector('button').disabled=false;document.querySelector('button').textContent='Continue';e.textContent='Network error. Please try again.';e.style.display='block';});}"
            "</script>"
            "</div></body></html>"
        ),
    )


# ── Public auth ─────────────────────────────────────────────────────────────

@router.post("/login", response_model=LoginResponse, summary="Login and get access token")
@limiter.limit("10/minute")
def login(request: Request, data: LoginRequest, db: Session = Depends(get_db)):
    return service.login_user(db, data.email, data.password, request=request)


# ── Google Sign-In (server-side OAuth 2.0 code flow) ──────────────────

GOOGLE_STATE_COOKIE = "zoiko_google_oauth_state"
GOOGLE_STATE_TTL_SECONDS = 600


def _google_auth_url(mode: str, state: str) -> str:
    """Build Google's consent URL with a per-flow CSRF state value."""
    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
        raise BadRequestException("Google Sign-In is not configured on this server.")
    if settings.GOOGLE_AUTH_URL != AUTHORIZATION_ENDPOINT:
        raise BadRequestException("Google Sign-In has an invalid authorization endpoint.")

    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return AUTHORIZATION_ENDPOINT + "?" + urlencode(params)


def _google_start_response(mode: str) -> RedirectResponse:
    state = secrets.token_urlsafe(32)
    response = RedirectResponse(_google_auth_url(mode, state), status_code=302)
    response.set_cookie(
        GOOGLE_STATE_COOKIE,
        f"{mode}:{state}",
        max_age=GOOGLE_STATE_TTL_SECONDS,
        httponly=True,
        secure=urlsplit(settings.GOOGLE_REDIRECT_URI).scheme.lower() == "https",
        samesite="lax",
        path="/",
    )
    return response


def _google_state_error_response() -> RedirectResponse:
    error_url = settings.FRONTEND_URL.rstrip("/") + "/login?" + urlencode(
        {"error": "google_state_invalid"}
    )
    response = RedirectResponse(error_url, status_code=302)
    response.delete_cookie(GOOGLE_STATE_COOKIE, path="/")
    return response


def _google_failure_reason(message: str) -> str:
    """Map a google_sign_in refusal to the login page's reason codes."""
    text = (message or "").lower()
    for needle, reason in (("not verified", "email_unverified"), ("deactivated", "account_deactivated"),
                           ("suspended", "organization_suspended"), ("temporary", "access_ended")):
        if needle in text:
            return reason
    return "failed"


def _clear_google_state(response: RedirectResponse) -> RedirectResponse:
    response.delete_cookie(GOOGLE_STATE_COOKIE, path="/")
    return response


@router.get("/google/login", summary="Start Google Sign-In (existing account → session)")
def google_login(request: Request):
    """Redirects the user to Google's OAuth consent screen in login mode."""
    return _google_start_response("login")


@router.get("/google/register", summary="Start Google Sign-In (no account yet → registration page)")
def google_register(request: Request):
    """Redirects the user to Google's OAuth consent screen in register mode.
    After consent, if no Zoiko account exists for the Google identity, the
    callback sends the user to /register?pending=<token> to finish signup."""
    return _google_start_response("register")


@router.get("/google/callback", summary="Google OAuth callback (session or pending registration)")
def google_callback(request: Request, code: Annotated[Optional[str], Query()] = None,
                    state: Annotated[Optional[str], Query()] = None,
                    db: Session = Depends(get_db),
                    error: Annotated[Optional[str], Query()] = None):
    """Exchange Google's authorization code, then:

      * an existing Zoiko account → signed straight in (or sent to its MFA
        step, exactly like password sign-in);
      * no account → a pending registration and /register?pending=<token>.

    GOOGLE_REDIRECT_URI is the frontend route /auth/google/callback; that
    page forwards Google's ?code=&state= here (the state cookie lives on this
    API host). Session tokens go back in the URL fragment, never the query
    string, so they are not sent to any server or written to access logs."""
    frontend = settings.FRONTEND_URL.rstrip("/")
    if error or not code:
        # The user cancelled on Google's consent screen (error=access_denied).
        return _clear_google_state(RedirectResponse(
            frontend + "/login?" + urlencode({"error": "google_cancelled"}), status_code=302))
    state_cookie = request.cookies.get(GOOGLE_STATE_COOKIE, "")
    cookie_mode, separator, expected_state = state_cookie.partition(":")
    if (
        not separator
        or cookie_mode not in {"login", "register"}
        or not compare_digest(state or "", expected_state)
    ):
        return _google_state_error_response()
    mode = cookie_mode
    try:
        result = service.google_sign_in(db, code, request=request, mode=mode)
    except UnauthorizedException as exc:
        # Back to the login page with a fixed reason code — never free text
        # in the URL (a crafted link could otherwise put any wording on the
        # sign-in page). The login page owns the wording.
        error_url = frontend + "/login?" + urlencode(
            {"error": "google_sign_in_failed", "reason": _google_failure_reason(str(exc.detail))})
        return _clear_google_state(RedirectResponse(error_url, status_code=302))

    if result["action"] == "session":
        session = result["session"]
        callback_url = (
            frontend
            + "/auth/google/callback#"
            + urlencode({"access_token": session["access_token"], "refresh_token": session["refresh_token"]})
        )
        return _clear_google_state(RedirectResponse(callback_url, status_code=302))

    if result["action"] == "mfa":
        # Same second factor as password sign-in: the login page finishes it.
        mfa_url = frontend + "/login#" + urlencode({"mfa_token": result["mfa_token"], "mfa_mode": result["mfa_mode"]})
        return _clear_google_state(RedirectResponse(mfa_url, status_code=302))

    if result["action"] == "select":
        # More than one organization: the login page asks which one to open.
        # The single-use selection token travels in the fragment only.
        select_url = frontend + "/login#" + urlencode({"selection_token": result["selection_token"]})
        return _clear_google_state(RedirectResponse(select_url, status_code=302))

    # New Google identity: send to registration page pre-filled via the
    # pending token (never auto-create an account during Google sign-in).
    register_url = (
        settings.FRONTEND_URL.rstrip("/")
        + "/register?"
        + urlencode({"pending": result["token"], "email": result["email"]})
    )
    return _clear_google_state(RedirectResponse(register_url, status_code=302))


@router.get("/google/pending/{token}", summary="Get a pending Google profile (pre-fill registration)")
def google_pending(token: str, db: Session = Depends(get_db)):
    """Returns the Google profile held under a pending token without consuming
    it. The token is consumed only when registration succeeds. 404 when
    missing/expired/consumed. Used by /register to pre-fill name + email."""
    profile = service.get_google_pending(db, token)
    if profile is None:
        raise NotFoundException("Google pending registration", "token")
    return profile


# ── Microsoft / Apple sign-in and Company SSO discovery ──────────────────
#
# Same shape as Google above, with the provider's own state cookie. The
# callbacks are API routes (MICROSOFT_REDIRECT_URI / APPLE_REDIRECT_URI point
# here directly). Outcomes go back to the frontend exactly like Google's:
# session tokens in a URL fragment on /auth/social/callback, a second factor
# on /login#mfa_token=, a new identity on /register?pending=&provider=, and
# failures as fixed codes (?error=&provider=&reason=), never free text.

SOCIAL_STATE_TTL_SECONDS = 600


def _social_state_cookie(provider: str) -> str:
    return f"zoiko_{provider}_oauth_state"


def _social_start_response(provider: str, mode: str) -> RedirectResponse:
    from app.modules.auth import social

    state = secrets.token_urlsafe(32)
    response = RedirectResponse(social.authorization_url(provider, state), status_code=302)
    # Apple returns with a cross-site form POST, which only carries a
    # SameSite=None (hence Secure) cookie. Microsoft returns with a top-level
    # GET, for which Lax is enough.
    is_apple = provider == "apple"
    redirect_uri = settings.APPLE_REDIRECT_URI if is_apple else settings.MICROSOFT_REDIRECT_URI
    response.set_cookie(
        _social_state_cookie(provider),
        f"{mode}:{state}",
        max_age=SOCIAL_STATE_TTL_SECONDS,
        httponly=True,
        secure=is_apple or urlsplit(redirect_uri).scheme.lower() == "https",
        samesite="none" if is_apple else "lax",
        path="/",
    )
    return response


def _social_redirect(provider: str, url: str, status_code: int) -> RedirectResponse:
    response = RedirectResponse(url, status_code=status_code)
    response.delete_cookie(_social_state_cookie(provider), path="/")
    return response


def _social_failure_reason(message: str) -> str:
    if "email address" in (message or "").lower():
        return "email_missing"
    return _google_failure_reason(message)


def _social_callback(request: Request, provider: str, db: Session, *, code, state, error,
                     apple_user: Optional[dict] = None, status_code: int = 302) -> RedirectResponse:
    from app.modules.auth import social

    frontend = settings.FRONTEND_URL.rstrip("/")
    state_cookie = request.cookies.get(_social_state_cookie(provider), "")
    cookie_mode, separator, expected_state = state_cookie.partition(":")
    # Failures go back to where the flow started (sign-in or registration).
    origin = "/register" if cookie_mode == "register" else "/login"

    if error or not code:
        return _social_redirect(provider, frontend + origin + "?" + urlencode(
            {"error": "oauth_cancelled", "provider": provider}), status_code)
    if (not separator or cookie_mode not in {"login", "register"}
            or not compare_digest(state or "", expected_state)):
        return _social_redirect(provider, frontend + "/login?" + urlencode(
            {"error": "oauth_state_invalid", "provider": provider}), status_code)
    try:
        result = social.sign_in(db, provider, code, request=request, mode=cookie_mode, apple_user=apple_user)
    except (UnauthorizedException, BadRequestException) as exc:
        return _social_redirect(provider, frontend + origin + "?" + urlencode(
            {"error": "oauth_failed", "provider": provider,
             "reason": _social_failure_reason(str(exc.detail))}), status_code)

    if result["action"] == "session":
        session = result["session"]
        return _social_redirect(provider, frontend + "/auth/social/callback#" + urlencode(
            {"access_token": session["access_token"], "refresh_token": session["refresh_token"]}), status_code)
    if result["action"] == "mfa":
        return _social_redirect(provider, frontend + "/login#" + urlencode(
            {"mfa_token": result["mfa_token"], "mfa_mode": result["mfa_mode"]}), status_code)
    if result["action"] == "select":
        return _social_redirect(provider, frontend + "/login#" + urlencode(
            {"selection_token": result["selection_token"]}), status_code)
    return _social_redirect(provider, frontend + "/register?" + urlencode(
        {"pending": result["token"], "provider": provider, "email": result["email"]}), status_code)


@router.get("/providers", summary="Which sign-in providers are configured on this server")
def sign_in_providers():
    from app.modules.auth import social

    return social.provider_status()


@router.get("/paused-countries", summary="Registration countries paused on this server (hidden from sign-up)")
def paused_registration_countries():
    """Public: sign-up hides these countries. Italy while IT_TENANT_ONBOARDING_ENABLED is off (italy_dormancy);
    the backend refuses them anyway, this only keeps them out of the dropdown."""
    from app.modules.payroll import brazil_dormancy, italy_dormancy, mexico_dormancy

    # Mexico and Brazil paused 2026-12-10 while MX_ / BR_JURISDICTION_ENABLED are off.
    return {"countries": [name for name, is_paused in (("Italy", italy_dormancy.paused()),
                                                        ("Mexico", mexico_dormancy.jurisdiction_paused()),
                                                        ("Brazil", brazil_dormancy.jurisdiction_paused()))
                          if is_paused]}


@router.get("/microsoft/login", summary="Start Microsoft sign-in (existing account → session)")
def microsoft_login(request: Request):
    return _social_start_response("microsoft", "login")


@router.get("/microsoft/register", summary="Start Microsoft sign-in (no account yet → registration page)")
def microsoft_register(request: Request):
    return _social_start_response("microsoft", "register")


@router.get("/microsoft/callback", summary="Microsoft OAuth callback (session or pending registration)")
def microsoft_callback(request: Request, code: Annotated[Optional[str], Query()] = None,
                       state: Annotated[Optional[str], Query()] = None,
                       error: Annotated[Optional[str], Query()] = None,
                       db: Session = Depends(get_db)):
    return _social_callback(request, "microsoft", db, code=code, state=state, error=error)


@router.get("/apple/login", summary="Start Sign in with Apple (existing account → session)")
def apple_login(request: Request):
    return _social_start_response("apple", "login")


@router.get("/apple/register", summary="Start Sign in with Apple (no account yet → registration page)")
def apple_register(request: Request):
    return _social_start_response("apple", "register")


@router.post("/apple/callback", summary="Sign in with Apple callback (form_post)")
def apple_callback(request: Request, code: Annotated[Optional[str], Form()] = None,
                   state: Annotated[Optional[str], Form()] = None,
                   error: Annotated[Optional[str], Form()] = None,
                   user: Annotated[Optional[str], Form()] = None,
                   db: Session = Depends(get_db)):
    """Apple posts the code here. `user` (first authorization only) carries the
    name as JSON; it is the only time Apple shares it. 303 turns the browser's
    POST into a GET on the frontend."""
    apple_user = None
    if user:
        try:
            parsed = json.loads(user)
            apple_user = parsed if isinstance(parsed, dict) else None
        except ValueError:
            apple_user = None
    return _social_callback(request, "apple", db, code=code, state=state, error=error,
                            apple_user=apple_user, status_code=303)


@router.get("/oauth/pending/{token}", summary="Get a pending Microsoft / Apple profile (pre-fill registration)")
def oauth_pending(token: str, db: Session = Depends(get_db)):
    from app.modules.auth import social

    profile = social.public_pending(db, token)
    if profile is None:
        raise NotFoundException("Pending registration", "token")
    return profile


class SsoDiscoverRequest(BaseModel):
    email: str


@router.post("/sso/discover", summary="Find the Company SSO sign-in for a work email's domain")
@limiter.limit("10/minute")
def sso_discover(request: Request, data: SsoDiscoverRequest, db: Session = Depends(get_db)):
    from app.modules.auth import social

    return social.discover_sso(db, data.email)


@router.post("/register", response_model=LoginResponse, summary="Register a new organization")
@limiter.limit("5/minute")
def register(request: Request, data: RegisterRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    return service.register_enterprise(db, data, background_tasks)


@router.post("/register-trial", response_model=LoginResponse, summary="Register a 30-day Professional Evaluation workspace")
@limiter.limit("5/minute")
def register_trial(request: Request, data: TrialRegisterRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    return service.register_trial(db, data, background_tasks)


@router.post("/refresh", response_model=LoginResponse, summary="Refresh access token")
def refresh_token(request: Request, data: RefreshRequest, db: Session = Depends(get_db)):
    return service.refresh_user_token(db, data.refresh_token, request=request)


# ── Multi-factor authentication (ZP-PRIV B08) ───────────────────────────────
# The /mfa/challenge and /mfa/enroll/* routes are reached with the
# short-lived single-use mfa_token that /login returns instead of a session.

@router.post("/mfa/challenge", response_model=LoginResponse, summary="Complete sign-in with a TOTP or recovery code")
@limiter.limit("10/minute")
def mfa_challenge(request: Request, data: MfaChallengeRequest, db: Session = Depends(get_db)):
    return service.complete_mfa_challenge(db, data.mfa_token, data.code, data.recovery_code, request=request)


@router.post("/mfa/enroll/begin", summary="Start the mandatory TOTP setup during sign-in")
@limiter.limit("10/minute")
def mfa_enroll_begin(request: Request, data: MfaTokenRequest, db: Session = Depends(get_db)):
    return service.begin_mfa_enrollment_at_login(db, data.mfa_token)


@router.post("/mfa/enroll/confirm", response_model=LoginResponse,
             summary="Confirm TOTP setup during sign-in (recovery codes are returned once)")
@limiter.limit("10/minute")
def mfa_enroll_confirm(request: Request, data: MfaEnrollConfirmRequest, db: Session = Depends(get_db)):
    if not data.mfa_token:
        raise BadRequestException("mfaToken is required.")
    return service.confirm_mfa_enrollment_at_login(db, data.mfa_token, data.code, request=request)


class FederationExchangeRequest(BaseModel):
    token: str


@router.post("/federation/exchange", response_model=LoginResponse,
             summary="Exchange a Zoiko One token for a tenant-scoped payroll session (integration pending)")
@limiter.limit("10/minute")
def federation_exchange(request: Request, data: FederationExchangeRequest, db: Session = Depends(get_db)):
    from app.modules.security.federation import exchange

    return exchange(db, data.token, request=request)


@router.get("/mfa/status", summary="Your multi-factor authentication status")
def mfa_status(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    from app.modules.auth import mfa

    return mfa.status(db, current_user)


@router.post("/mfa/setup/begin", summary="Set up TOTP from Security Settings")
def mfa_setup_begin(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    from app.modules.auth import mfa

    return mfa.begin_enrollment(db, current_user)


@router.post("/mfa/setup/confirm", summary="Confirm TOTP setup (recovery codes are returned once)")
def mfa_setup_confirm(request: Request, data: MfaEnrollConfirmRequest,
                      current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    import time as _time

    from app.modules.auth import mfa

    codes = mfa.confirm_enrollment(db, current_user, data.code, request=request)
    return {"recoveryCodes": codes,
            "accessToken": service.issue_access_token(current_user, mfa_at=int(_time.time()))}


@router.post("/mfa/step-up", summary="Re-verify with a fresh code before a sensitive action")
@limiter.limit("10/minute")
def mfa_step_up(request: Request, data: MfaCodeRequest,
                current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Returns a new access token whose mfa_at is now. Sensitive actions
    (approving support access, break-glass, exports, credential resets,
    field reveals) require mfa_at within MFA_STEP_UP_MAX_AGE_SECONDS."""
    import time as _time

    from app.core.exceptions import UnauthorizedException
    from app.modules.auth import audit as auth_audit
    from app.modules.auth import mfa

    if not mfa.verify_second_factor(db, current_user, code=data.code, recovery_code=data.recovery_code,
                                    request=request, failure_event=auth_audit.MFA_STEP_UP_FAILED):
        raise UnauthorizedException("That code is not valid. Please try again.")
    auth_audit.record(db, auth_audit.MFA_STEP_UP, user=current_user, request=request)
    mfa_at = int(_time.time())
    return {"accessToken": service.issue_access_token(current_user, mfa_at=mfa_at), "mfaAt": mfa_at}


@router.post("/mfa/recovery-codes", summary="Replace your recovery codes (step-up required)")
def mfa_regenerate_recovery_codes(request: Request, current_user=Depends(require_recent_mfa),
                                  db: Session = Depends(get_db)):
    from app.modules.auth import mfa

    return {"recoveryCodes": mfa.regenerate_recovery_codes(db, current_user, request=request)}


@router.post("/mfa/disable", response_model=SuccessResponse,
             summary="Turn off MFA (only where it is optional; step-up required)")
def mfa_disable(request: Request, current_user=Depends(require_recent_mfa), db: Session = Depends(get_db)):
    from app.modules.auth import mfa

    mfa.disable(db, current_user, request=request)
    return {"message": "Multi-factor authentication is turned off."}


@router.get("/me", response_model=UserResponse, summary="Get current logged-in user")
def get_me(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    out = UserResponse.model_validate(current_user)
    if getattr(current_user, "is_temporary", False) and getattr(current_user, "support_grant_id", None):
        from app.modules.support_access import service as support

        out.support_session = support.temp_session_summary(db, current_user)
    return out


@router.get(
    "/me/trial-status",
    response_model=TrialStatusResponse,
    summary="Trial banner status for the current user's organization",
)
def get_me_trial_status(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_my_trial_status(db, current_user.organization_id)


# ── Multi-organization sign-in (MULTI_ORG_ENABLED) ──────────────────────────
# Every route below ends in a session for ONE user row in ONE organization; the
# person proves who they are first (password / provider / current session).

@router.post("/organization-choices", response_model=OrganizationChoicesResponse,
             summary="Organizations a sign-in selection token may open (does not use the token)")
@limiter.limit("20/minute")
def organization_choices(request: Request, data: SelectionTokenRequest, db: Session = Depends(get_db)):
    from app.modules.auth import memberships

    return memberships.selection_choices(db, data.selection_token)


@router.post("/select-organization", response_model=LoginResponse,
             summary="Finish sign-in by choosing one of your organizations")
@limiter.limit("10/minute")
def select_organization(request: Request, data: OrganizationSelectRequest, db: Session = Depends(get_db)):
    from app.modules.auth import memberships

    user = memberships.redeem_selection(db, data.selection_token, data.organization_id, request)
    return service.finish_sign_in(db, user, request)


@router.get("/organizations", response_model=MyOrganizationsResponse,
            summary="The organizations your login can open")
def my_organizations(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    from app.modules.auth import memberships

    if not isinstance(current_user, User):
        return {"multi_org_enabled": memberships.enabled(), "can_create_organization": False, "organizations": []}
    return memberships.my_organizations(db, current_user)


@router.post("/switch-organization", response_model=LoginResponse,
             summary="Switch this browser to another of your organizations")
@limiter.limit("20/minute")
def switch_organization(
    request: Request,
    data: SwitchOrganizationRequest,
    token: str = Depends(oauth2_scheme),
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.core.security import decode_access_token
    from app.modules.auth import audit as auth_audit
    from app.modules.auth import memberships

    target = memberships.switch_target(db, current_user, data.organization_id, request)
    payload = decode_access_token(token) or {}
    memberships.end_current_session(db, current_user, payload, data.refresh_token)
    memberships._audit(db, memberships.ORG_SWITCHED, user=current_user, request=request,
                       reason=f"TO_ORG:{target.organization_id}")
    memberships._audit(db, memberships.ORG_SWITCHED, user=target, request=request,
                       reason=f"FROM_ORG:{current_user.organization_id}")
    mfa_at = payload.get("mfa_at")
    if mfa_at:
        # The person's second factor (shared by all their organizations) was
        # verified in this session: it carries over, unchanged in time.
        auth_audit.record(db, auth_audit.LOGIN_SUCCESS, user=target, request=request, required=True)
        return service.issue_session(db, target, request, mfa_at=int(mfa_at))
    return service.finish_sign_in(db, target, request)


@router.post("/organizations", response_model=CreatedOrganizationResponse,
             summary="Create another organization with your login (you become its admin)")
@limiter.limit("5/minute")
def create_another_organization(
    request: Request,
    data: CreateOrganizationRequest,
    background_tasks: BackgroundTasks,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.core.exceptions import ForbiddenException

    if not isinstance(current_user, User):
        raise ForbiddenException("You can't create an organization with this sign-in.")
    registration = RegisterRequest.model_validate({
        **data.model_dump(),
        "name": current_user.full_name or current_user.email,
        "email": current_user.email,
        "password": None,
        "auth_provider": "email",
    })
    return service.register_enterprise(db, registration, background_tasks, member_of=current_user)


@router.post("/logout", response_model=SuccessResponse, summary="Logout")
def logout(
    request: Request,
    data: LogoutRequest = None,
    token: str = Depends(oauth2_scheme),
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    service.logout_user(db, token, data.refresh_token if data else None, user=current_user, request=request)
    logger.info("User %s logged out", current_user.email)
    return {"message": "Logged out successfully."}


@router.post("/change-password", response_model=SuccessResponse, summary="Change current user password")
def change_password(
    data: ChangePasswordRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.change_password(db, current_user.id, data.current_password, data.new_password)


@router.post("/generate-password", response_model=GeneratedPasswordResponse, summary="Generate a new random password for the current user")
def generate_password(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.generate_random_password(db, current_user.id)


def _trusted_request_origin(request: Request):
    """The SPA origin that submitted the form, used so emailed reset links point
    at the site the user is actually on. Only honoured when it is in the CORS
    allowlist (blocks Origin-header link poisoning)."""
    origin = (request.headers.get("origin") or "").rstrip("/")
    allowed = {o.strip().rstrip("/") for o in settings.PAYROLL_CORS_ORIGINS.split(",") if o.strip()}
    allowed.add(settings.FRONTEND_URL.rstrip("/"))
    return origin if origin and origin in allowed else None


@router.post("/forgot-password", response_model=SuccessResponse, summary="Request password reset link")
@limiter.limit("5/minute")
def forgot_password(request: Request, data: ForgotPasswordRequest, db: Session = Depends(get_db)):
    return service.request_password_reset(db, data.email, base_url=_trusted_request_origin(request))


def _invite_claimed_page(temp_password: str) -> HTMLResponse:
    import html as _html

    pw = _html.escape(temp_password)
    login_url = settings.FRONTEND_URL.rstrip("/") + "/login"
    return HTMLResponse(
        content=(
            "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            "<body style=\"font-family:Arial,sans-serif;background:#f4f4f4;margin:0;padding:40px;\">"
            "<div style=\"max-width:480px;margin:0 auto;background:#ffffff;border-radius:12px;"
            "padding:32px;text-align:center;\">"
            "<h1 style=\"color:#059669;\">Invite accepted</h1>"
            "<p style=\"color:#374151;line-height:1.6;\">Your account is ready. "
            "Use this temporary password to sign in:</p>"
            "<p style=\"margin:20px 0;\">"
            f"<code style=\"background:#f3f4f6;padding:12px 24px;border-radius:8px;font-size:18px;"
            f"font-family:'Courier New',monospace;letter-spacing:2px;border:1px dashed #d1d5db;\">{pw}</code></p>"
            "<p style=\"color:#6B7280;font-size:13px;line-height:1.6;\">"
            "This password is shown only once. For security, change it after signing in.</p>"
            "<a href=\"" + login_url + "\" style=\"display:inline-block;margin-top:16px;"
            "background:#FF7A00;color:#ffffff;padding:12px 32px;border-radius:24px;"
            "text-decoration:none;font-weight:bold;\">Go to sign in</a>"
            "</div></body></html>"
        ),
    )


@router.get("/accept-invite", response_class=HTMLResponse, summary="Accept invitation from invite link", include_in_schema=False)
def accept_invite_form(token: str = Query(...), db: Session = Depends(get_db)):
    # One-click claim: token consumed atomically, temporary password generated
    # and shown once. Invalid/expired/used links get the generic page.
    result = service.claim_invitation(db, token)
    if result is None:
        return _invalid_token_page()
    _user, temp_password = result
    return _invite_claimed_page(temp_password)


@router.get("/reset-password", response_class=HTMLResponse, summary="Password-reset form from reset link", include_in_schema=False)
def reset_password_form(token: str = Query(...), db: Session = Depends(get_db)):
    ctx = service.validate_action_token(db, token, SecurityActionPurpose.RESET)
    if ctx is None:
        return _invalid_token_page()
    return _action_form_page("Reset your password", ctx["token"], "/api/auth/reset-password")


@router.post("/reset-password", summary="Set a new password from a reset link")
@limiter.limit("10/minute")
def reset_password(request: Request, data: TokenPasswordRequest, db: Session = Depends(get_db)):
    return service.complete_action_token(db, data.token, SecurityActionPurpose.RESET, data.password)


# ── Org admin user management ───────────────────────────────────────────────

@user_router.get("/users", response_model=UserListResponse, summary="List users in your organization")
def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: str = Query(""),
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id

    org_id = get_organization_id(current_user)
    # Temporary JIT support logins are shown on Platform Support Access,
    # not in the Team list (ZP-PRIV D.3).
    query = db.query(User).filter(User.organization_id == org_id, User.is_temporary.is_(False))
    if search:
        like = f"%{search}%"
        query = query.filter(
            (User.email.ilike(like)) | (User.first_name.ilike(like)) | (User.last_name.ilike(like))
        )
    total = query.count()
    users = query.order_by(User.created_at.desc()).offset(skip).limit(limit).all()
    return UserListResponse(users=users, total=total)


@user_router.post("/users", response_model=UserResponse, summary="Invite a user into your organization")
def create_user(
    data: UserCreateRequest,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    return service.invite_user(db, current_user, data)


@user_router.put("/users/{user_id}", response_model=UserResponse, summary="Update a user in your organization")
def update_user(
    user_id: int,
    data: UserUpdateRequest,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id, can_create_role

    org_id = get_organization_id(current_user)
    user = db.query(User).filter(User.id == user_id, User.organization_id == org_id).first()
    if user is None:
        from app.core.exceptions import NotFoundException
        raise NotFoundException("User", "id")

    old_role = user.role
    if data.role is not None and data.role != old_role:
        if not can_create_role(current_user.role.value, data.role.value):
            from app.core.exceptions import ForbiddenException
            raise ForbiddenException(f"Cannot assign role {data.role.value}.")

    for field, value in data.model_dump(exclude_unset=True).items():
        if field == "role" and value is not None:
            user.role = value
        elif value is not None or field in {"phone", "is_active"}:
            setattr(user, field, value)
    db.commit()
    db.refresh(user)
    if data.role is not None and data.role != old_role:
        # Role-changed notice (catalog ID pending): notify AFTER the commit that applied the change, only when
        # the role actually changed (report uses the pre-update role).
        service.notify_role_changed(
            db, user=user, actor=current_user, old_role=old_role, new_role=user.role,
        )
    return user


@user_router.delete("/users/{user_id}", response_model=SuccessResponse, summary="Deactivate a user")
def deactivate_user(
    user_id: int,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id
    from app.core.exceptions import NotFoundException, BadRequestException

    org_id = get_organization_id(current_user)
    user = db.query(User).filter(User.id == user_id, User.organization_id == org_id).first()
    if user is None:
        raise NotFoundException("User", "id")
    if user.id == current_user.id:
        raise BadRequestException("You cannot deactivate your own account.")
    user.is_active = False
    db.commit()
    # Account-deactivated notice (catalog ID pending): notify AFTER the commit. The deactivated user's email is still
    # a valid delivery target; the notice names the same-org admin who acted.
    service.notify_user_deactivated(db, user=user, actor=current_user)
    return {"message": "User deactivated successfully."}


@user_router.post("/users/{user_id}/resend-invite", response_model=SuccessResponse, summary="Resend invite email")
def resend_invite(
    user_id: int,
    current_user=Depends(get_current_org_admin),
    db: Session = Depends(get_db),
):
    from app.core.dependencies import get_organization_id
    from app.core.exceptions import NotFoundException

    org_id = get_organization_id(current_user)
    user = db.query(User).filter(User.id == user_id, User.organization_id == org_id).first()
    if user is None:
        raise NotFoundException("User", "id")
    from app.modules.auth import memberships

    # Multi-organization: a person already set up in ANY organization never
    # gets an invite link (it could only replace their own password).
    if user.is_verified or memberships.person_has_claimed_account(db, user):
        raise BadRequestException("This user has already set up their account.")

    # Same §04 supersession / idempotency / audit path as the original invite.
    service.resend_user_invite(db, current_user, user)
    return {"message": "Invite email resent."}
