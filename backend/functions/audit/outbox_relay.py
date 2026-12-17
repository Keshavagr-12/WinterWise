"""Transactional Outbox S3 relay and crash-recovery service."""

from __future__ import annotations

import json
import threading
import time
from abc import ABC, abstractmethod
from typing import Any

from backend.shared.config import Settings, get_settings
from backend.shared.database import ConditionalCheckFailedError, Repository, get_repository
from backend.shared.validation import utc_now_iso


class ArtifactStore(ABC):
    """Object storage interface for immutable plan version & replay snapshots."""

    @abstractmethod
    def put_json(self, key: str, payload: dict[str, Any]) -> str:
        raise NotImplementedError

    @abstractmethod
    def get_json(self, key: str) -> dict[str, Any] | None:
        raise NotImplementedError


class LocalArtifactStore(ArtifactStore):
    """In-memory deterministic S3 mirror for local development and tests."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.objects: dict[str, str] = {}

    def put_json(self, key: str, payload: dict[str, Any]) -> str:
        body = json.dumps(payload, sort_keys=True, default=str)
        with self._lock:
            self.objects[key] = body
        return f"s3://local-artifacts/{key}"

    def get_json(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            raw = self.objects.get(key)
            return json.loads(raw) if raw is not None else None


class AwsS3ArtifactStore(ArtifactStore):
    """Production Amazon S3 immutable artifact writer."""

    def __init__(self, bucket_name: str, region_name: str) -> None:
        import boto3

        self._bucket = bucket_name
        self._client = boto3.client("s3", region_name=region_name)

    def put_json(self, key: str, payload: dict[str, Any]) -> str:
        body = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        self._client.put_object(
            Bucket=self._bucket,
            Key=key,
            Body=body,
            ContentType="application/json",
        )
        return f"s3://{self._bucket}/{key}"

    def get_json(self, key: str) -> dict[str, Any] | None:
        from botocore.exceptions import ClientError

        try:
            resp = self._client.get_object(Bucket=self._bucket, Key=key)
            return json.loads(resp["Body"].read().decode("utf-8"))
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "NoSuchKey":
                return None
            raise


_LOCAL_STORE = LocalArtifactStore()


def get_artifact_store(settings: Settings | None = None) -> ArtifactStore:
    cfg = settings or get_settings()
    if cfg.winterwise_env == "aws" and cfg.artifacts_bucket:
        return AwsS3ArtifactStore(bucket_name=cfg.artifacts_bucket, region_name=cfg.aws_region)
    return _LOCAL_STORE


def reset_local_artifact_store() -> None:
    global _LOCAL_STORE
    _LOCAL_STORE = LocalArtifactStore()


def flush_outbox_item(
    repo: Repository,
    store: ArtifactStore,
    outbox_item: dict[str, Any],
) -> dict[str, Any]:
    """
    Crash-safe idempotent relay of one PENDING outbox record to S3.
    Uses conditional lease acquisition, idempotent S3 PutObject, and sparse GSI1 removal.
    """
    pk = outbox_item["PK"]
    sk = outbox_item["SK"]
    now_epoch = int(time.time())
    lease_until = now_epoch + 30
    attempts = int(outbox_item.get("attempts", 0)) + 1

    try:
        repo.update_item(
            pk=pk,
            sk=sk,
            updates={"inFlightUntil": lease_until, "attempts": attempts},
            condition_fn=lambda cur: (
                cur is not None
                and cur.get("status") == "PENDING"
                and int(cur.get("inFlightUntil", 0)) < now_epoch
            ),
            condition_expression=(
                "#st = :pending AND (attribute_not_exists(inFlightUntil) OR inFlightUntil < :now)"
            ),
            expr_attr_names={"#st": "status"},
            expr_attr_values={":pending": "PENDING", ":now": now_epoch},
        )
    except ConditionalCheckFailedError:
        return {"outboxId": outbox_item.get("outboxId"), "status": "SKIPPED_IN_FLIGHT_OR_DONE"}

    try:
        s3_uri = store.put_json(outbox_item["s3Key"], outbox_item["payload"])
    except Exception:
        # Release lease immediately on S3 write error so outbox relay can retry promptly
        repo.update_item(pk=pk, sk=sk, removes=["inFlightUntil"])
        raise
    completed_at = utc_now_iso()

    repo.update_item(
        pk=pk,
        sk=sk,
        updates={"status": "COMPLETED", "s3Uri": s3_uri, "completedAt": completed_at},
        removes=["GSI1PK", "GSI1SK", "inFlightUntil"],
        condition_fn=lambda cur: cur is not None and cur.get("status") == "PENDING",
        condition_expression="#st = :pending",
        expr_attr_names={"#st": "status"},
        expr_attr_values={":pending": "PENDING"},
    )
    return {
        "outboxId": outbox_item.get("outboxId"),
        "status": "COMPLETED",
        "s3Uri": s3_uri,
        "completedAt": completed_at,
    }


def relay_pending_outbox(
    repo: Repository,
    store: ArtifactStore,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Query sparse GSI1 (OUTBOX_STATUS#PENDING) with pagination and flush to S3."""
    results: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        items, cursor = repo.query(
            pk_value="OUTBOX_STATUS#PENDING",
            index_name="GSI1",
            limit=limit,
            cursor=cursor,
        )
        for item in items:
            results.append(flush_outbox_item(repo, store, item))
        if not cursor:
            break
    return results


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    """AWS Lambda handler for OutboxRelayFunction (SFN step or EventBridge schedule)."""
    repo = get_repository()
    store = get_artifact_store()
    if event.get("mode") == "FLUSH_SINGLE_PLAN" and event.get("outboxId"):
        pk = f"TENANT#{event['tenantId']}#CAMP#{event['campaignId']}"
        items, _ = repo.query(pk, sk_prefix="OUTBOX#")
        target = next((i for i in items if i.get("outboxId") == event["outboxId"]), None)
        if target and target.get("status") == "PENDING":
            res = flush_outbox_item(repo, store, target)
            return {"flushed": [res]}
        return {"flushed": []}
    flushed = relay_pending_outbox(repo, store)
    return {"flushed": flushed}
