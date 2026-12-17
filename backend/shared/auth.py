"""Production Cognito JWKS authentication, 9-role RBAC, and identity binding."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, Request
from jwt import PyJWKClient

from backend.shared.config import Settings, get_settings
from backend.shared.database import Repository, get_repository
from backend.shared.errors import ForbiddenError, UnauthorizedError


class Role(str, Enum):
    SUPER_ADMIN = "SUPER_ADMIN"
    OPERATIONS_ADMIN = "OPERATIONS_ADMIN"
    LOGISTICS_MANAGER = "LOGISTICS_MANAGER"
    SHELTER_MANAGER = "SHELTER_MANAGER"
    COLLECTION_CENTRE_MANAGER = "COLLECTION_CENTRE_MANAGER"
    VOLUNTEER_COORDINATOR = "VOLUNTEER_COORDINATOR"
    VOLUNTEER = "VOLUNTEER"
    AUDITOR = "AUDITOR"
    READ_ONLY_VIEWER = "READ_ONLY_VIEWER"


class Permission(str, Enum):
    CAMPAIGN_CREATE = "CAMPAIGN_CREATE"
    CAMPAIGN_READ = "CAMPAIGN_READ"
    CENTRE_MANAGE = "CENTRE_MANAGE"
    SHELTER_MANAGE = "SHELTER_MANAGE"
    INVENTORY_MANAGE = "INVENTORY_MANAGE"
    INVENTORY_RECONCILE = "INVENTORY_RECONCILE"
    VOLUNTEER_MANAGE = "VOLUNTEER_MANAGE"
    CLAIM_BUNDLE = "CLAIM_BUNDLE"
    PLAN_GENERATE = "PLAN_GENERATE"
    SCENARIO_SIMULATE = "SCENARIO_SIMULATE"
    DISRUPTION_REPORT = "DISRUPTION_REPORT"
    RECOVERY_GENERATE = "RECOVERY_GENERATE"
    RECOVERY_APPROVE = "RECOVERY_APPROVE"
    RAILWAY_READ = "RAILWAY_READ"
    RAILWAY_IMPORT_TIMETABLE = "RAILWAY_IMPORT_TIMETABLE"
    AUDIT_READ = "AUDIT_READ"
    AI_ASSISTANT_USE = "AI_ASSISTANT_USE"
    AUTH_ADMIN_MANAGE = "AUTH_ADMIN_MANAGE"


ROLE_ALIASES: dict[str, str] = {
    "Coordinator": Role.OPERATIONS_ADMIN.value,
    "Volunteer": Role.VOLUNTEER.value,
    "Auditor": Role.AUDITOR.value,
    **{r.value: r.value for r in Role},
}

VALID_ROLES = frozenset(ROLE_ALIASES.keys())

_ALL_OPS_PERMS = {p for p in Permission if p != Permission.AUTH_ADMIN_MANAGE}

ROLE_PERMISSIONS: dict[str, frozenset[Permission]] = {
    Role.SUPER_ADMIN.value: frozenset(Permission),
    Role.OPERATIONS_ADMIN.value: frozenset(_ALL_OPS_PERMS),
    Role.LOGISTICS_MANAGER.value: frozenset(
        {
            Permission.CAMPAIGN_CREATE,
            Permission.CAMPAIGN_READ,
            Permission.CENTRE_MANAGE,
            Permission.SHELTER_MANAGE,
            Permission.INVENTORY_MANAGE,
            Permission.INVENTORY_RECONCILE,
            Permission.VOLUNTEER_MANAGE,
            Permission.PLAN_GENERATE,
            Permission.SCENARIO_SIMULATE,
            Permission.DISRUPTION_REPORT,
            Permission.RECOVERY_GENERATE,
            Permission.RAILWAY_READ,
            Permission.AUDIT_READ,
            Permission.AI_ASSISTANT_USE,
        }
    ),
    Role.SHELTER_MANAGER.value: frozenset(
        {
            Permission.CAMPAIGN_READ,
            Permission.SHELTER_MANAGE,
            Permission.DISRUPTION_REPORT,
            Permission.RAILWAY_READ,
            Permission.AUDIT_READ,
            Permission.AI_ASSISTANT_USE,
        }
    ),
    Role.COLLECTION_CENTRE_MANAGER.value: frozenset(
        {
            Permission.CAMPAIGN_READ,
            Permission.CENTRE_MANAGE,
            Permission.INVENTORY_MANAGE,
            Permission.INVENTORY_RECONCILE,
            Permission.DISRUPTION_REPORT,
            Permission.RAILWAY_READ,
            Permission.AUDIT_READ,
            Permission.AI_ASSISTANT_USE,
        }
    ),
    Role.VOLUNTEER_COORDINATOR.value: frozenset(
        {
            Permission.CAMPAIGN_READ,
            Permission.VOLUNTEER_MANAGE,
            Permission.CLAIM_BUNDLE,
            Permission.DISRUPTION_REPORT,
            Permission.RAILWAY_READ,
            Permission.AUDIT_READ,
            Permission.AI_ASSISTANT_USE,
        }
    ),
    Role.VOLUNTEER.value: frozenset(
        {
            Permission.CAMPAIGN_READ,
            Permission.CLAIM_BUNDLE,
            Permission.RAILWAY_READ,
            Permission.AUDIT_READ,
            Permission.AI_ASSISTANT_USE,
        }
    ),
    Role.AUDITOR.value: frozenset(
        {
            Permission.CAMPAIGN_READ,
            Permission.RAILWAY_READ,
            Permission.AUDIT_READ,
            Permission.AI_ASSISTANT_USE,
        }
    ),
    Role.READ_ONLY_VIEWER.value: frozenset(
        {
            Permission.CAMPAIGN_READ,
            Permission.RAILWAY_READ,
        }
    ),
}


def normalize_roles(raw_roles: Iterable[str]) -> frozenset[str]:
    """Normalize role names/aliases into canonical 9-role set."""
    out = set()
    for role in raw_roles:
        clean = str(role).strip()
        if clean in ROLE_ALIASES:
            out.add(ROLE_ALIASES[clean])
    return frozenset(out)


@dataclass(frozen=True)
class AuthContext:
    """Verified caller identity derived from Cognito JWKS / API Gateway or LOCAL_DEV_ONLY test harness."""

    sub: str
    tenant_id: str
    roles: frozenset[str]
    email: str = ""
    volunteer_id: str | None = None
    facility_scope_ids: frozenset[str] = frozenset()
    token_jti: str | None = None
    auth_method: str = "cognito_jwt"
    is_local_dev: bool = False

    def has_any_role(self, allowed: Iterable[str]) -> bool:
        allowed_canonical = normalize_roles(allowed)
        return bool(self.roles.intersection(allowed_canonical))

    def has_permission(self, permission: Permission) -> bool:
        return any(permission in ROLE_PERMISSIONS.get(role, frozenset()) for role in self.roles)

    @property
    def is_admin_or_coordinator(self) -> bool:
        return bool(
            self.roles.intersection(
                {Role.SUPER_ADMIN.value, Role.OPERATIONS_ADMIN.value, Role.LOGISTICS_MANAGER.value}
            )
        )


_JWKS_CACHE_LOCK = threading.RLock()
_JWKS_CLIENT_CACHE: dict[str, tuple[float, PyJWKClient]] = {}


def _get_jwk_client(issuer: str, ttl_seconds: int) -> PyJWKClient:
    jwks_uri = f"{issuer.rstrip('/')}/.well-known/jwks.json"
    now = time.time()
    with _JWKS_CACHE_LOCK:
        cached = _JWKS_CLIENT_CACHE.get(jwks_uri)
        if cached and (now - cached[0]) < ttl_seconds:
            return cached[1]
        client = PyJWKClient(jwks_uri, cache_keys=True, lifespan=ttl_seconds)
        _JWKS_CLIENT_CACHE[jwks_uri] = (now, client)
        return client


def verify_cognito_jwt(token: str, settings: Settings) -> dict[str, Any]:
    """
    Cryptographically verify Cognito RS256 JWT against User Pool JWKS.
    Validates signature, exp, nbf/iat, issuer, client_id/aud, and token_use.
    """
    if not settings.cognito_user_pool_id or not settings.cognito_client_id:
        raise UnauthorizedError("Cognito User Pool is not configured on this server")
    issuer = f"https://cognito-idp.{settings.aws_region}.amazonaws.com/{settings.cognito_user_pool_id}"
    try:
        jwk_client = _get_jwk_client(issuer, settings.jwks_cache_ttl_seconds)
        signing_key = jwk_client.get_signing_key_from_jwt(token)
        claims: dict[str, Any] = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=issuer,
            options={"verify_signature": True, "verify_exp": True, "verify_iss": True, "verify_aud": False},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Access token expired", code="TOKEN_EXPIRED") from exc
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid or tampered bearer token", code="INVALID_TOKEN") from exc

    token_use = claims.get("token_use")
    if token_use == "id":
        if claims.get("aud") != settings.cognito_client_id:
            raise UnauthorizedError("Token audience mismatch", code="INVALID_TOKEN")
    elif token_use == "access":
        if claims.get("client_id") != settings.cognito_client_id:
            raise UnauthorizedError("Token client_id mismatch", code="INVALID_TOKEN")
    else:
        raise UnauthorizedError("Unsupported token_use claim", code="INVALID_TOKEN")
    return claims


@lru_cache(maxsize=1)
def _parse_group_claim(raw_groups: str) -> tuple[str, ...]:
    return tuple(g.strip() for g in raw_groups.strip("[]").split(",") if g.strip())


def _claims_to_auth_context(
    claims: dict[str, Any], auth_method: str, is_local_dev: bool = False
) -> AuthContext:
    sub = str(claims.get("sub") or "").strip()
    tenant_id = str(claims.get("custom:tenantId") or claims.get("tenantId") or "").strip()
    if not sub or not tenant_id:
        raise UnauthorizedError("Missing verified identity or tenant claim")

    raw_groups = claims.get("cognito:groups") or claims.get("roles") or []
    if isinstance(raw_groups, str):
        raw_groups = list(_parse_group_claim(raw_groups))
    roles = normalize_roles(raw_groups)
    if not roles:
        raise ForbiddenError("Caller has no authorized WINTERWISE role")

    raw_scopes = str(claims.get("custom:facilityScopes") or "").strip()
    scopes = frozenset(s.strip() for s in raw_scopes.split(",") if s.strip())
    return AuthContext(
        sub=sub,
        tenant_id=tenant_id,
        roles=roles,
        email=str(claims.get("email") or ""),
        volunteer_id=claims.get("custom:volunteerId") or claims.get("volunteerId"),
        facility_scope_ids=scopes,
        token_jti=claims.get("jti"),
        auth_method=auth_method,
        is_local_dev=is_local_dev,
    )


def _extract_from_apigw_event(request: Request) -> AuthContext | None:
    """Read claims cryptographically verified by API Gateway CognitoJwtAuthorizer."""
    scope = request.scope or {}
    aws_event = scope.get("aws.event") or {}
    authorizer = aws_event.get("requestContext", {}).get("authorizer", {}).get("jwt", {})
    claims = authorizer.get("claims")
    if not claims:
        return None
    return _claims_to_auth_context(claims, auth_method="apigw_cognito_authorizer", is_local_dev=False)


def _enforce_not_revoked(repo: Repository, ctx: AuthContext) -> None:
    """Reject revoked sessions/tokens or disabled accounts stored in DynamoDB."""
    revoked_sub = repo.get_item(f"TENANT#{ctx.tenant_id}#AUTH#REVOKED", f"SUB#{ctx.sub}")
    if revoked_sub and revoked_sub.get("active") is True:
        raise UnauthorizedError("Account or session has been revoked", code="SESSION_REVOKED")
    if ctx.token_jti:
        revoked_jti = repo.get_item(f"TENANT#{ctx.tenant_id}#AUTH#REVOKED", f"JTI#{ctx.token_jti}")
        if revoked_jti and revoked_jti.get("active") is True:
            raise UnauthorizedError("Token has been revoked", code="TOKEN_REVOKED")


def get_auth_context(
    request: Request,
    repo: Repository = Depends(get_repository),
) -> AuthContext:
    """Resolve authenticated caller context. Rejects unverified JWTs and missing tenant claims."""
    settings = get_settings()
    apigw_ctx = _extract_from_apigw_event(request)
    if apigw_ctx is not None:
        _enforce_not_revoked(repo, apigw_ctx)
        return apigw_ctx

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer ") and not auth_header.startswith("Bearer local:"):
        token = auth_header.removeprefix("Bearer ").strip()
        claims = verify_cognito_jwt(token, settings)
        ctx = _claims_to_auth_context(claims, auth_method="cognito_jwks", is_local_dev=False)
        _enforce_not_revoked(repo, ctx)
        return ctx

    if settings.local_dev_auth_active:
        if auth_header.startswith("Bearer local:"):
            raw = auth_header.removeprefix("Bearer local:")
            try:
                claims = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise UnauthorizedError("Invalid local dev token") from exc
        elif request.headers.get("X-Local-User-Sub") and request.headers.get("X-Local-Tenant-Id"):
            claims = {
                "sub": request.headers["X-Local-User-Sub"],
                "tenantId": request.headers["X-Local-Tenant-Id"],
                "roles": request.headers.get("X-Local-Roles", "OPERATIONS_ADMIN").split(","),
                "email": request.headers.get("X-Local-Email", ""),
                "volunteerId": request.headers.get("X-Local-Volunteer-Id"),
                "custom:facilityScopes": request.headers.get("X-Local-Facility-Scopes", ""),
            }
        else:
            raise UnauthorizedError("Authentication required")

        ctx = _claims_to_auth_context(claims, auth_method="local_dev_header", is_local_dev=True)
        _enforce_not_revoked(repo, ctx)
        return ctx

    raise UnauthorizedError("Authentication required")


def require_roles(*allowed_roles: str):
    """FastAPI dependency enforcing RBAC role membership (supports 9 canonical roles + legacy aliases)."""

    def _guard(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if not ctx.has_any_role(allowed_roles):
            raise ForbiddenError(f"Role required: {', '.join(allowed_roles)}")
        return ctx

    return _guard


def require_permission(permission: Permission):
    """FastAPI dependency enforcing centralized fine-grained RBAC Permission."""

    def _guard(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if not ctx.has_permission(permission):
            raise ForbiddenError(f"Permission required: {permission.value}")
        return ctx

    return _guard
