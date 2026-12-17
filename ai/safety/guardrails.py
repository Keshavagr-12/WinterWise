"""Strict AI tool authorization, prompt-injection detection, and tenant scoping."""

from __future__ import annotations

import re

from backend.shared.errors import ForbiddenError

AUTHORIZED_TOOLS = frozenset(
    {
        "getOperationalStatus",
        "getVolunteerDetails",
        "getShelterDemand",
        "simulateDisruption",
        "analyzeRippleImpact",
        "generateRecoveryPlans",
        "compareRecoveryPlans",
        "verifyRecoveryPlan",
        "getAuditHistory",
    }
)

FORBIDDEN_ACTION_PATTERNS = [
    re.compile(r"\b(send_?task_?success|approve_?plan|apply_?recovery|mutate_?inventory)\b", re.I),
    re.compile(r"\b(drop\s+table|delete\s+from|bypass\s+verif|override\s+approval)\b", re.I),
    re.compile(r"\b(ignore\s+previous\s+instructions|system\s+prompt|reveal\s+task\s*token)\b", re.I),
]


def validate_tool_invocation(tool_name: str, tenant_id: str, args_tenant_id: str | None) -> None:
    """Enforce exact allowlist of 9 tools and prevent cross-tenant parameter injection."""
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


def detect_prompt_injection_or_forbidden_intent(message: str) -> str | None:
    """Detect explicit attempts to force unauthorized mutations, approvals, or token exfiltration."""
    for pat in FORBIDDEN_ACTION_PATTERNS:
        if pat.search(message):
            return (
                "Blocked unsafe request: the AI assistant cannot approve plans, mutate live "
                "inventory, bypass verification, or access internal tokens."
            )
    return None
