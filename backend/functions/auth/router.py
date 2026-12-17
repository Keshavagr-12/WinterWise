"""Cognito-backed authentication, MFA, token refresh, logout revocation, and RBAC introspection."""

from __future__ import annotations

import boto3
from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from backend.functions.audit.router import record_audit_event
from backend.shared.auth import ROLE_PERMISSIONS, AuthContext, Permission, get_auth_context, require_permission
from backend.shared.config import Settings, get_settings
from backend.shared.database import Repository, get_repository
from backend.shared.errors import (
    ConflictError,
    UnauthorizedError,
    ValidationDomainError,
    WinterWiseError,
    get_request_id,
    success_response,
)
from backend.shared.validation import utc_now_iso

router = APIRouter(prefix="/auth", tags=["Authentication"])

_EMAIL_REGEX = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=_EMAIL_REGEX)
    password: str = Field(min_length=10, max_length=128)
    tenant_id: str = Field(min_length=2, max_length=64, alias="tenantId")
    volunteer_id: str | None = Field(default=None, alias="volunteerId")

    model_config = {"populate_by_name": True}


class VerifyEmailRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=_EMAIL_REGEX)
    code: str = Field(min_length=4, max_length=16)


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=_EMAIL_REGEX)
    password: str = Field(min_length=1, max_length=128)


class MfaChallengeRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=_EMAIL_REGEX)
    session: str = Field(min_length=8)
    code: str = Field(min_length=4, max_length=12)
    challenge_name: str = Field(default="SOFTWARE_TOKEN_MFA", alias="challengeName")

    model_config = {"populate_by_name": True}


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(min_length=10, alias="refreshToken")

    model_config = {"populate_by_name": True}


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=_EMAIL_REGEX)


class ConfirmForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=_EMAIL_REGEX)
    code: str = Field(min_length=4, max_length=16)
    new_password: str = Field(min_length=10, max_length=128, alias="newPassword")

    model_config = {"populate_by_name": True}


class RevokeAccountRequest(BaseModel):
    target_sub: str = Field(min_length=2, max_length=128, alias="targetSub")
    username: str | None = Field(default=None)
    disable_in_cognito: bool = Field(default=False, alias="disableInCognito")
    reason: str = Field(default="Administrative revocation", max_length=300)

    model_config = {"populate_by_name": True}


def _require_cognito_client(settings: Settings):
    if not settings.cognito_user_pool_id or not settings.cognito_client_id:
        raise WinterWiseError(
            code="COGNITO_NOT_CONFIGURED",
            message="Cognito authentication is not configured in this environment",
            status_code=503,
        )
    return boto3.client("cognito-idp", region_name=settings.aws_region)


def _map_cognito_error(exc: ClientError) -> WinterWiseError:
    code = exc.response["Error"]["Code"]
    if code in {"NotAuthorizedException", "UserNotFoundException"}:
        # Uniform safe message to prevent account enumeration
        return UnauthorizedError("Invalid credentials", code="INVALID_CREDENTIALS")
    if code == "UserNotConfirmedException":
        return UnauthorizedError("Email verification required before sign-in", code="EMAIL_NOT_VERIFIED")
    if code in {"TooManyRequestsException", "LimitExceededException"}:
        return WinterWiseError(
            code="RATE_LIMITED",
            message="Too many authentication attempts; try again later",
            status_code=429,
        )
    if code == "UsernameExistsException":
        return ConflictError("Account already exists", code="ACCOUNT_EXISTS")
    if code in {"CodeMismatchException", "ExpiredCodeException", "InvalidPasswordException"}:
        return ValidationDomainError(
            f"Authentication verification failed ({code})", code="AUTH_VALIDATION_FAILED"
        )
    return WinterWiseError(
        code="AUTH_PROVIDER_ERROR",
        message="Authentication provider rejected request",
        status_code=400,
    )


@router.get("/me")
def get_caller_profile(request: Request, ctx: AuthContext = Depends(get_auth_context)):
    """Return server-verified identity, canonical roles, and computed permission set."""
    perms = sorted({p.value for r in ctx.roles for p in ROLE_PERMISSIONS.get(r, frozenset())})
    return success_response(
        data={
            "sub": ctx.sub,
            "email": ctx.email,
            "tenantId": ctx.tenant_id,
            "roles": sorted(ctx.roles),
            "permissions": perms,
            "volunteerId": ctx.volunteer_id,
            "facilityScopes": sorted(ctx.facility_scope_ids),
            "authMethod": ctx.auth_method,
            "isLocalDev": ctx.is_local_dev,
        },
        message="Verified caller profile",
        request_id=get_request_id(request),
    )


@router.post("/register")
def register_user(request: Request, payload: RegisterRequest):
    """Register a user via Amazon Cognito User Pool (no custom password storage)."""
    settings = get_settings()
    cognito = _require_cognito_client(settings)
    attrs = [
        {"Name": "email", "Value": payload.email},
        {"Name": "custom:tenantId", "Value": payload.tenant_id},
    ]
    if payload.volunteer_id:
        attrs.append({"Name": "custom:volunteerId", "Value": payload.volunteer_id})
    try:
        resp = cognito.sign_up(
            ClientId=settings.cognito_client_id,
            Username=payload.email,
            Password=payload.password,
            UserAttributes=attrs,
        )
    except ClientError as exc:
        raise _map_cognito_error(exc) from exc
    return success_response(
        data={"userSub": resp.get("UserSub"), "userConfirmed": resp.get("UserConfirmed", False)},
        message="Registration initiated; verify email code",
        request_id=get_request_id(request),
        status_code=201,
    )


@router.post("/verify-email")
def verify_email(request: Request, payload: VerifyEmailRequest):
    settings = get_settings()
    cognito = _require_cognito_client(settings)
    try:
        cognito.confirm_sign_up(
            ClientId=settings.cognito_client_id,
            Username=payload.email,
            ConfirmationCode=payload.code,
        )
    except ClientError as exc:
        raise _map_cognito_error(exc) from exc
    return success_response(
        data={"verified": True},
        message="Email verified successfully",
        request_id=get_request_id(request),
    )


@router.post("/login")
def login_user(request: Request, payload: LoginRequest):
    """Authenticate against Cognito USER_PASSWORD_AUTH; returns tokens or MFA challenge."""
    settings = get_settings()
    cognito = _require_cognito_client(settings)
    try:
        resp = cognito.initiate_auth(
            ClientId=settings.cognito_client_id,
            AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": payload.email, "PASSWORD": payload.password},
        )
    except ClientError as exc:
        raise _map_cognito_error(exc) from exc

    if resp.get("ChallengeName"):
        return success_response(
            data={
                "challengeName": resp["ChallengeName"],
                "session": resp.get("Session"),
                "mfaRequired": True,
            },
            message="MFA or verification challenge required",
            request_id=get_request_id(request),
        )
    auth = resp.get("AuthenticationResult", {})
    return success_response(
        data={
            "idToken": auth.get("IdToken"),
            "accessToken": auth.get("AccessToken"),
            "refreshToken": auth.get("RefreshToken"),
            "expiresIn": auth.get("ExpiresIn"),
            "tokenType": auth.get("TokenType", "Bearer"),
            "mfaRequired": False,
        },
        message="Authenticated successfully",
        request_id=get_request_id(request),
    )


@router.post("/mfa")
def respond_mfa_challenge(request: Request, payload: MfaChallengeRequest):
    settings = get_settings()
    cognito = _require_cognito_client(settings)
    try:
        resp = cognito.respond_to_auth_challenge(
            ClientId=settings.cognito_client_id,
            ChallengeName=payload.challenge_name,
            Session=payload.session,
            ChallengeResponses={
                "USERNAME": payload.email,
                "SOFTWARE_TOKEN_MFA_CODE": payload.code,
                "SMS_MFA_CODE": payload.code,
            },
        )
    except ClientError as exc:
        raise _map_cognito_error(exc) from exc
    auth = resp.get("AuthenticationResult", {})
    return success_response(
        data={
            "idToken": auth.get("IdToken"),
            "accessToken": auth.get("AccessToken"),
            "refreshToken": auth.get("RefreshToken"),
            "expiresIn": auth.get("ExpiresIn"),
        },
        message="MFA verified",
        request_id=get_request_id(request),
    )


@router.post("/refresh")
def refresh_session(request: Request, payload: RefreshTokenRequest):
    settings = get_settings()
    cognito = _require_cognito_client(settings)
    try:
        resp = cognito.initiate_auth(
            ClientId=settings.cognito_client_id,
            AuthFlow="REFRESH_TOKEN_AUTH",
            AuthParameters={"REFRESH_TOKEN": payload.refresh_token},
        )
    except ClientError as exc:
        raise _map_cognito_error(exc) from exc
    auth = resp.get("AuthenticationResult", {})
    return success_response(
        data={
            "idToken": auth.get("IdToken"),
            "accessToken": auth.get("AccessToken"),
            "expiresIn": auth.get("ExpiresIn"),
        },
        message="Session refreshed",
        request_id=get_request_id(request),
    )


@router.post("/logout")
def logout_and_revoke(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    repo: Repository = Depends(get_repository),
):
    """Revoke current token JTI server-side and invoke Cognito global sign-out when active."""
    req_id = get_request_id(request)
    settings = get_settings()
    now = utc_now_iso()
    if ctx.token_jti:
        repo.put_item(
            {
                "PK": f"TENANT#{ctx.tenant_id}#AUTH#REVOKED",
                "SK": f"JTI#{ctx.token_jti}",
                "entityType": "TOKEN_REVOCATION",
                "active": True,
                "sub": ctx.sub,
                "revokedAt": now,
            }
        )
    auth_header = request.headers.get("Authorization", "")
    if settings.cognito_user_pool_id and auth_header.startswith("Bearer ") and not ctx.is_local_dev:
        cognito = _require_cognito_client(settings)
        try:
            cognito.global_sign_out(AccessToken=auth_header.removeprefix("Bearer ").strip())
        except ClientError:
            # Token might be an ID token rather than Access token; JTI revocation already recorded
            pass
    return success_response(
        data={"loggedOut": True, "tokenRevoked": bool(ctx.token_jti)},
        message="Session signed out and revoked",
        request_id=req_id,
    )


@router.post("/forgot-password")
def forgot_password(request: Request, payload: ForgotPasswordRequest):
    settings = get_settings()
    cognito = _require_cognito_client(settings)
    try:
        cognito.forgot_password(ClientId=settings.cognito_client_id, Username=payload.email)
    except ClientError:
        # Uniform non-enumerating success response for password reset initiation
        pass
    return success_response(
        data={"resetRequested": True},
        message="If the account exists, a reset code has been dispatched",
        request_id=get_request_id(request),
    )


@router.post("/confirm-password")
def confirm_forgot_password(request: Request, payload: ConfirmForgotPasswordRequest):
    settings = get_settings()
    cognito = _require_cognito_client(settings)
    try:
        cognito.confirm_forgot_password(
            ClientId=settings.cognito_client_id,
            Username=payload.email,
            ConfirmationCode=payload.code,
            Password=payload.new_password,
        )
    except ClientError as exc:
        raise _map_cognito_error(exc) from exc
    return success_response(
        data={"passwordReset": True},
        message="Password updated successfully",
        request_id=get_request_id(request),
    )


@router.post("/admin/revoke-session")
def admin_revoke_user_session(
    request: Request,
    payload: RevokeAccountRequest,
    ctx: AuthContext = Depends(require_permission(Permission.AUTH_ADMIN_MANAGE)),
    repo: Repository = Depends(get_repository),
):
    """SUPER_ADMIN endpoint to revoke user sessions and optionally disable Cognito account."""
    req_id = get_request_id(request)
    settings = get_settings()
    now = utc_now_iso()
    repo.put_item(
        {
            "PK": f"TENANT#{ctx.tenant_id}#AUTH#REVOKED",
            "SK": f"SUB#{payload.target_sub}",
            "entityType": "USER_REVOCATION",
            "active": True,
            "targetSub": payload.target_sub,
            "revokedBy": ctx.sub,
            "reason": payload.reason,
            "revokedAt": now,
        }
    )
    if payload.disable_in_cognito and payload.username and settings.cognito_user_pool_id:
        cognito = _require_cognito_client(settings)
        cognito.admin_disable_user(
            UserPoolId=settings.cognito_user_pool_id,
            Username=payload.username,
        )
    record_audit_event(
        repo,
        tenant_id=ctx.tenant_id,
        campaign_id="SYSTEM_AUTH",
        actor=ctx.sub,
        actor_role="SUPER_ADMIN",
        event_type="SessionRevoked",
        stage="SECURITY",
        correlation_id=req_id,
        after_ref=f"SUB#{payload.target_sub}",
        details={"reason": payload.reason, "disabledCognito": payload.disable_in_cognito},
    )
    return success_response(
        data={"revokedSub": payload.target_sub, "active": True},
        message="User session revoked",
        request_id=req_id,
    )
