"""AWS Lambda entrypoint for OptimizerFunction (Step Functions & internal invoke)."""

from __future__ import annotations

from typing import Any

from backend.functions.recovery.workflow_runner import _run_recovery_step
from backend.shared.database import get_repository


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    """Dispatch Step Functions GenerateRecoveryOptions task."""
    repo = get_repository()
    res = _run_recovery_step(repo, event)
    return {k: v for k, v in res.items() if k != "_simProblem"}
