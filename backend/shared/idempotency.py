"""Deterministic hashing and idempotency helpers."""

import hashlib
import json
from typing import Any


def canonical_json(data: Any) -> str:
    """Serialize any JSON-compatible structure deterministically."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)


def compute_request_hash(payload: Any) -> str:
    """Return SHA-256 hex digest of a canonical request payload."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def compute_idempotency_key_hash(scope: str, key: str) -> str:
    """Hash an idempotency key within a tenant+operation scope."""
    return hashlib.sha256(f"{scope}:{key}".encode("utf-8")).hexdigest()[:32]


def compute_application_id(
    tenant_id: str,
    plan_id: str,
    recovery_run_id: str,
    selected_candidate_id: str,
    expected_source_version: int,
) -> str:
    """Deterministic recovery-application ID preventing duplicate plan commits."""
    raw = (
        f"{tenant_id}:{plan_id}:{recovery_run_id}:"
        f"{selected_candidate_id}:{expected_source_version}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def compute_notification_id(
    correlation_id: str,
    notification_type: str,
    plan_id: str,
    target_version: int | str,
) -> str:
    """Deterministic notification ID preventing duplicate SNS sends on retries."""
    raw = f"{correlation_id}:{notification_type}:{plan_id}:{target_version}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
