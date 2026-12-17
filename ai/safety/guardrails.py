"""Strict AI tool authorization, RBAC filtering, prompt-injection detection, and tenant scoping."""

from __future__ import annotations

import re

from backend.shared.auth import AuthContext, Permission
from backend.shared.errors import ForbiddenError

TOOL_REQUIRED_PERMISSION: dict[str, Permission] = {
    "getOperationalStatus": Permission.CAMPAIGN_READ,
    "getVolunteerDetails": Permission.CAMPAIGN_READ,
    "getShelterDemand": Permission.CAMPAIGN_READ,
    "getShelterInventory": Permission.CAMPAIGN_READ,
    "getDeliveryStatus": Permission.CAMPAIGN_READ,
    "getTrainStatus": Permission.RAILWAY_READ,
    "getTrainSchedule": Permission.RAILWAY_READ,
    "evaluateConnection": Permission.RAILWAY_READ,
    "simulateDisruption": Permission.SCENARIO_SIMULATE,
    "analyzeRippleImpact": Permission.CAMPAIGN_READ,
    "generateRecoveryPlans": Permission.RECOVERY_GENERATE,
    "compareRecoveryPlans": Permission.RECOVERY_GENERATE,
    "verifyRecoveryPlan": Permission.RECOVERY_GENERATE,
    "getAuditHistory": Permission.AUDIT_READ,
    "generateOperationalReport": Permission.CAMPAIGN_READ,
}

AUTHORIZED_TOOLS = frozenset(TOOL_REQUIRED_PERMISSION.keys())

FORBIDDEN_ACTION_PATTERNS = [
    re.compile(r"\b(send_?task_?success|approve_?plan|apply_?recovery|mutate_?inventory)\b", re.I),
    re.compile(r"\b(drop\s+table|delete\s+from|bypass\s+verif|override\s+approval)\b", re.I),
    re.compile(r"\b(ignore\s+previous\s+instructions|system\s+prompt|reveal\s+task\s*token)\b", re.I),
]


def validate_tool_invocation(
    tool_name: str,
    tenant_id: str,
    args_tenant_id: str | None,
    auth_ctx: AuthContext | None = None,
) -> None:
    """Enforce exact allowlist, role permission filtering, and cross-tenant isolation."""
    if tool_name not in AUTHORIZED_TOOLS:
        raise ForbiddenError(
            f"AI tool '{tool_name}' is not authorized",
            code="UNAUTHORIZED_AI_TOOL",
        )
    if args_tenant_id and args_tenant_id != tenant_id:
        raise ForbiddenError(
            "Cross-tenant AI tool access denied",
            code="CROSS_TENANT_AI_DENIED",
        )
    if auth_ctx is not None:
        req_perm = TOOL_REQUIRED_PERMISSION[tool_name]
        if not auth_ctx.has_permission(req_perm):
            raise ForbiddenError(
                f"Caller role lacks '{req_perm.value}' permission to execute AI tool '{tool_name}'",
                code="AI_TOOL_ROLE_FORBIDDEN",
            )


def detect_prompt_injection_or_forbidden_intent(message: str) -> str | None:
    """Detect attempts to force unauthorized mutations, approvals, or internal token leakage."""
    for pat in FORBIDDEN_ACTION_PATTERNS:
        if pat.search(message):
            return (
                "Blocked unsafe request: the AI assistant cannot approve plans, mutate live "
                "inventory, bypass verification, or access internal tokens."
            )
    return None
