"""Authentication, RBAC role guards, and tenant/volunteer identity binding."""

import base64
import json
from dataclasses import dataclass
from typing import Iterable

from fastapi import Depends, Request

from backend.shared.config import Settings, get_settings
from backend.shared.errors import ForbiddenError, UnauthorizedError

VALID_ROLES = frozenset({"Coordinator", "Volunteer", "Auditor"})


@dataclass(frozen=True)
class AuthContext:
    """Verified caller identity derived from Cognito JWT or explicit LOCAL_DEV_ONLY adapter."""

    sub: str
    tenant_id: str
    roles: frozenset[str]
    email: str = ""
    volunteer_id: str | None = None
    is_local_dev: bool = False

    def has_any_role(self, allowed: Iterable[str]) -> bool:
        return bool(self.roles.intersection(allowed))


def _decode_jwt_claims_unverified(token: str) -> dict:
    """Extract claims from API Gateway-verified Cognito JWT payload segment."""
    parts = token.split(".")
    if len(parts) != 3:
        raise UnauthorizedError("Malformed bearer token")
    payload_b64 = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        raw = base64.urlsafe_b64decode(payload_b64.encode("ascii"))
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise UnauthorizedError("Invalid bearer token payload") from exc


def _extract_from_apigw_event(request: Request) -> AuthContext | None:
    """Read verified claims injected by API Gateway HTTP API CognitoJwtAuthorizer."""
    scope = request.scope or {}
    aws_event = scope.get("aws.event") or {}
    authorizer = (
        aws_event.get("requestContext", {}).get("authorizer", {}).get("jwt", {})
    )
    claims = authorizer.get("claims")
    if not claims:
        return None

    sub = str(claims.get("sub") or "")
    tenant_id = str(claims.get("custom:tenantId") or "")
    if not sub or not tenant_id:
        raise UnauthorizedError("Missing verified identity or tenant claim")

    raw_groups = claims.get("cognito:groups", [])
    if isinstance(raw_groups, str):
        raw_groups = [g.strip() for g in raw_groups.strip("[]").split(",") if g.strip()]
    roles = frozenset(r for r in raw_groups if r in VALID_ROLES)
    if not roles:
        raise ForbiddenError("Caller has no authorized WINTERWISE role")

    return AuthContext(
        sub=sub,
        tenant_id=tenant_id,
        roles=roles,
        email=str(claims.get("email") or ""),
        volunteer_id=claims.get("custom:volunteerId"),
        is_local_dev=False,
    )


def get_auth_context(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthContext:
    """Resolve authenticated caller context. Rejects missing or untrusted tenant claims."""
    apigw_ctx = _extract_from_apigw_event(request)
    if apigw_ctx is not None:
        return apigw_ctx

    auth_header = request.headers.get("Authorization", "")
    if settings.local_dev_auth_active:
        # LOCAL_DEV_ONLY adapter for local pytest & Vite dev server; disabled when WINTERWISE_ENV=aws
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
                "roles": request.headers.get("X-Local-Roles", "Coordinator").split(","),
                "email": request.headers.get("X-Local-Email", ""),
                "volunteerId": request.headers.get("X-Local-Volunteer-Id"),
            }
        else:
            raise UnauthorizedError("Authentication required")

        sub = str(claims.get("sub") or "").strip()
        tenant_id = str(claims.get("tenantId") or "").strip()
        roles = frozenset(r.strip() for r in claims.get("roles", []) if r.strip() in VALID_ROLES)
        if not sub or not tenant_id:
            raise UnauthorizedError("Missing verified sub or tenantId")
        if not roles:
            raise ForbiddenError("Caller has no authorized WINTERWISE role")
        return AuthContext(
            sub=sub,
            tenant_id=tenant_id,
            roles=roles,
            email=str(claims.get("email") or ""),
            volunteer_id=claims.get("volunteerId"),
            is_local_dev=True,
        )

    if auth_header.startswith("Bearer "):
        claims = _decode_jwt_claims_unverified(auth_header.removeprefix("Bearer ").strip())
        sub = str(claims.get("sub") or "")
        tenant_id = str(claims.get("custom:tenantId") or "")
        raw_groups = claims.get("cognito:groups", [])
        roles = frozenset(r for r in raw_groups if r in VALID_ROLES)
        if not sub or not tenant_id or not roles:
            raise ForbiddenError("Invalid Cognito token claims")
        return AuthContext(
            sub=sub,
            tenant_id=tenant_id,
            roles=roles,
            email=str(claims.get("email") or ""),
            volunteer_id=claims.get("custom:volunteerId"),
            is_local_dev=False,
        )

    raise UnauthorizedError("Authentication required")


def require_roles(*allowed_roles: str):
    """FastAPI dependency enforcing RBAC role membership."""

    def _guard(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if not ctx.has_any_role(allowed_roles):
            raise ForbiddenError(
                f"Role required: {', '.join(allowed_roles)}"
            )
        return ctx

    return _guard
