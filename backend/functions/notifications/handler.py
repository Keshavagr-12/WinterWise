"""Idempotent stakeholder notification publisher (SNS + DynamoDB status lock)."""

from __future__ import annotations

import json
import threading
from abc import ABC, abstractmethod
from typing import Any
from uuid import uuid4

from backend.shared.config import Settings, get_settings
from backend.shared.database import ConditionalCheckFailedError, Repository, get_repository
from backend.shared.idempotency import compute_notification_id
from backend.shared.validation import utc_now_iso


class NotificationPublisher(ABC):
    @abstractmethod
    def publish_sns(self, subject: str, message: dict[str, Any]) -> str:
        raise NotImplementedError


class LocalSnsPublisher(NotificationPublisher):
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.sent: list[dict[str, Any]] = []

    def publish_sns(self, subject: str, message: dict[str, Any]) -> str:
        msg_id = f"sns-{uuid4().hex[:10]}"
        with self._lock:
            self.sent.append(
                {
                    "messageId": msg_id,
                    "subject": subject,
                    "message": message,
                    "sentAt": utc_now_iso(),
                }
            )
        return msg_id


class AwsSnsPublisher(NotificationPublisher):
    def __init__(self, topic_arn: str, region_name: str) -> None:
        import boto3

        self._topic_arn = topic_arn
        self._client = boto3.client("sns", region_name=region_name)

    def publish_sns(self, subject: str, message: dict[str, Any]) -> str:
        resp = self._client.publish(
            TopicArn=self._topic_arn,
            Subject=subject[:100],
            Message=json.dumps(message, default=str),
        )
        return str(resp["MessageId"])


_LOCAL_SNS = LocalSnsPublisher()


def get_notification_publisher(settings: Settings | None = None) -> NotificationPublisher:
    cfg = settings or get_settings()
    if cfg.winterwise_env == "aws" and cfg.alerts_topic_arn:
        return AwsSnsPublisher(topic_arn=cfg.alerts_topic_arn, region_name=cfg.aws_region)
    return _LOCAL_SNS


def reset_local_sns() -> None:
    global _LOCAL_SNS
    _LOCAL_SNS = LocalSnsPublisher()


def send_idempotent_notification(
    repo: Repository,
    publisher: NotificationPublisher,
    tenant_id: str,
    campaign_id: str,
    plan_id: str,
    notification_type: str,
    target_version: int | str,
    correlation_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """
    Prevent duplicate SNS notifications on Step Functions retries using a deterministic
    NOTIF#<notifHash> conditional lock in DynamoDB before invoking SNS.
    """
    notif_id = compute_notification_id(
        correlation_id=correlation_id,
        notification_type=notification_type,
        plan_id=plan_id,
        target_version=target_version,
    )
    pk = f"TENANT#{tenant_id}#CAMP#{campaign_id}"
    sk = f"NOTIF#{notif_id}"
    now = utc_now_iso()

    existing = repo.get_item(pk, sk, consistent_read=True)
    if existing and existing.get("status") == "SENT":
        return {**existing, "deduplicated": True}

    try:
        repo.put_item(
            {
                "PK": pk,
                "SK": sk,
                "GSI1PK": f"TENANT#{tenant_id}#CAMP#{campaign_id}#TYPE#NOTIF",
                "GSI1SK": f"NOTIF#{now}#{notif_id}",
                "entityType": "NOTIFICATION_STATUS",
                "notificationId": notif_id,
                "notificationType": notification_type,
                "planId": plan_id,
                "targetVersion": target_version,
                "correlationId": correlation_id,
                "status": "SENDING",
                "createdAt": now,
            },
            condition_fn=lambda cur: cur is None or cur.get("status") == "FAILED",
            condition_expression="attribute_not_exists(PK) OR #st = :failed",
            expr_attr_names={"#st": "status"},
            expr_attr_values={":failed": "FAILED"},
        )
    except ConditionalCheckFailedError:
        cur = repo.get_item(pk, sk, consistent_read=True) or {}
        return {**cur, "deduplicated": True}

    try:
        subject = f"[WINTERWISE] {notification_type} ({campaign_id})"
        message_id = publisher.publish_sns(subject=subject, message=payload)
        updated = repo.update_item(
            pk=pk,
            sk=sk,
            updates={"status": "SENT", "messageId": message_id, "sentAt": utc_now_iso()},
        )
        return updated
    except Exception as exc:
        repo.update_item(
            pk=pk,
            sk=sk,
            updates={"status": "FAILED", "errorMessage": str(exc), "failedAt": utc_now_iso()},
        )
        raise


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    """AWS Lambda handler for NotificationFunction in Step Functions."""
    repo = get_repository()
    pub = get_notification_publisher()
    return send_idempotent_notification(
        repo=repo,
        publisher=pub,
        tenant_id=event["tenantId"],
        campaign_id=event["campaignId"],
        plan_id=event["planId"],
        notification_type=event["notificationType"],
        target_version=event.get("targetVersion", event.get("revalidationAttempt", "NA")),
        correlation_id=event["correlationId"],
        payload=event,
    )
