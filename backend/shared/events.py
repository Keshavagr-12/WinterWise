"""EventBridge and SNS adapter abstractions (local recording + AWS boto3)."""

from __future__ import annotations

import json
import threading
from abc import ABC, abstractmethod
from typing import Any
from uuid import uuid4

from backend.shared.config import Settings, get_settings
from backend.shared.validation import utc_now_iso


class EventBus(ABC):
    """Domain event publisher abstraction."""

    @abstractmethod
    def publish(
        self,
        source: str,
        detail_type: str,
        detail: dict[str, Any],
    ) -> str:
        raise NotImplementedError


class LocalEventBus(EventBus):
    """In-memory EventBridge bus for local development and tests."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.events: list[dict[str, Any]] = []

    def publish(
        self,
        source: str,
        detail_type: str,
        detail: dict[str, Any],
    ) -> str:
        event_id = f"evt-{uuid4().hex[:12]}"
        with self._lock:
            self.events.append(
                {
                    "eventId": event_id,
                    "source": source,
                    "detailType": detail_type,
                    "detail": detail,
                    "publishedAt": utc_now_iso(),
                }
            )
        return event_id


class AwsEventBus(EventBus):
    """Production Amazon EventBridge publisher."""

    def __init__(self, bus_name: str, region_name: str) -> None:
        import boto3

        self._bus_name = bus_name
        self._client = boto3.client("events", region_name=region_name)

    def publish(
        self,
        source: str,
        detail_type: str,
        detail: dict[str, Any],
    ) -> str:
        resp = self._client.put_events(
            Entries=[
                {
                    "EventBusName": self._bus_name,
                    "Source": source,
                    "DetailType": detail_type,
                    "Detail": json.dumps(detail, default=str),
                }
            ]
        )
        entries = resp.get("Entries", [])
        if entries and entries[0].get("ErrorCode"):
            raise RuntimeError(f"EventBridge PutEvents failed: {entries[0]}")
        return (entries[0].get("EventId") if entries else None) or f"evt-{uuid4().hex[:12]}"


_LOCAL_BUS = LocalEventBus()


def get_event_bus(settings: Settings | None = None) -> EventBus:
    cfg = settings or get_settings()
    if cfg.winterwise_env == "aws":
        return AwsEventBus(bus_name=cfg.event_bus_name, region_name=cfg.aws_region)
    return _LOCAL_BUS


def reset_local_event_bus() -> None:
    global _LOCAL_BUS
    _LOCAL_BUS = LocalEventBus()
