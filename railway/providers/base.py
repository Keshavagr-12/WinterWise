"""Base contract, Secrets Manager loader, circuit breaker, and SSRF-safe HTTP client for railway providers."""

from __future__ import annotations

import json
import random
import threading
import time
from abc import ABC, abstractmethod
from enum import Enum
from typing import Any
from urllib.parse import urlparse

import boto3
import httpx

from backend.shared.config import get_settings
from backend.shared.middleware import validate_outbound_url
from railway.models.schemas import (
    ProviderHealthSnapshot,
    RouteSearchResult,
    StationBoardResult,
    StationInfo,
    TrainLiveStatusResult,
    TrainScheduleResult,
)


class ProviderCapability(str, Enum):
    TRAIN_SEARCH = "search_trains"
    TRAIN_DETAILS = "get_train_details"
    TRAIN_SCHEDULE = "get_train_schedule"
    TRAIN_LIVE_STATUS = "get_train_running_status"
    STATION_SEARCH = "search_stations"
    STATION_DETAILS = "get_station_details"
    STATION_BOARD = "get_station_board"
    ROUTE_SEARCH = "search_trains_between_stations"
    TRAIN_DISRUPTIONS = "get_train_disruptions"


class RailwayProviderError(RuntimeError):
    def __init__(self, code: str, message: str, provider_id: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.provider_id = provider_id


class ProviderNotSupportedError(RailwayProviderError):
    def __init__(self, provider_id: str, capability: str) -> None:
        super().__init__("NOT_SUPPORTED", f"{provider_id} does not support {capability}", provider_id)


class ProviderUnavailableError(RailwayProviderError):
    pass


class ProviderAuthError(RailwayProviderError):
    pass


class ProviderRateLimitError(RailwayProviderError):
    pass


class ProviderMalformedPayloadError(RailwayProviderError):
    pass


class CircuitBreaker:
    """Thread-safe provider circuit breaker preventing retry storms on outages."""

    def __init__(self, failure_threshold: int = 3, recovery_seconds: float = 60.0) -> None:
        self._lock = threading.RLock()
        self._threshold = failure_threshold
        self._recovery_seconds = recovery_seconds
        self._failures = 0
        self._opened_at: float | None = None

    def is_open(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return False
            if (time.time() - self._opened_at) >= self._recovery_seconds:
                # Transition to half-open probe
                self._opened_at = None
                self._failures = max(0, self._threshold - 1)
                return False
            return True

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self._threshold:
                self._opened_at = time.time()


_SECRET_CACHE_LOCK = threading.RLock()
_SECRET_CACHE: dict[str, tuple[float, str]] = {}


def load_secret_value(secret_name: str, env_fallback: str, region_name: str = "ap-south-1") -> str:
    """Load backend-only provider secret from AWS Secrets Manager or configured environment fallback."""
    if secret_name:
        now = time.time()
        with _SECRET_CACHE_LOCK:
            cached = _SECRET_CACHE.get(secret_name)
            if cached and (now - cached[0]) < 300.0:
                return cached[1]
        try:
            sm = boto3.client("secretsmanager", region_name=region_name)
            resp = sm.get_secret_value(SecretId=secret_name)
            raw = resp.get("SecretString") or ""
            try:
                parsed = json.loads(raw)
                val = str(
                    parsed.get("apiKey")
                    or parsed.get("RAILCORE_API_KEY")
                    or parsed.get("key")
                    or raw
                )
            except json.JSONDecodeError:
                val = raw
            with _SECRET_CACHE_LOCK:
                _SECRET_CACHE[secret_name] = (now, val)
            return val
        except Exception:
            return env_fallback
    return env_fallback


class ResilientHttpMixin:
    """Shared SSRF-guarded, timeout-bounded, circuit-broken HTTP caller for provider adapters."""

    provider_id: str = "unknown"
    allowed_hosts: set[str] = set()
    max_payload_bytes: int = 2 * 1024 * 1024

    def __init__(self) -> None:
        self._breaker = CircuitBreaker()
        self.last_error: str | None = None
        self.quota_remaining: int | None = None

    def _http_request(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        max_attempts: int = 2,
    ) -> dict[str, Any]:
        if self._breaker.is_open():
            raise ProviderUnavailableError(
                "CIRCUIT_OPEN", f"Circuit breaker open for {self.provider_id}", self.provider_id
            )

        host = urlparse(url).hostname or ""
        hosts = self.allowed_hosts or ({host} if host else set())
        validate_outbound_url(url, hosts)
        timeout = get_settings().railway_timeout_seconds

        last_exc: Exception | None = None
        for attempt in range(max_attempts):
            try:
                with httpx.Client(timeout=timeout, follow_redirects=False) as client:
                    resp = client.request(method, url, headers=headers, params=params, json=json_body)
                if "X-RailCore-Credits-Remaining" in resp.headers:
                    try:
                        self.quota_remaining = int(resp.headers["X-RailCore-Credits-Remaining"])
                    except ValueError:
                        pass

                if resp.status_code in {401, 403}:
                    self.last_error = f"HTTP {resp.status_code}"
                    raise ProviderAuthError(
                        "AUTH_FAILED",
                        f"{self.provider_id} authentication rejected ({resp.status_code})",
                        self.provider_id,
                    )
                if resp.status_code == 429:
                    self.last_error = "HTTP 429 RATE_LIMITED"
                    raise ProviderRateLimitError(
                        "RATE_LIMITED",
                        f"{self.provider_id} rate limit exceeded",
                        self.provider_id,
                    )
                if resp.status_code >= 500:
                    raise ProviderUnavailableError(
                        "UPSTREAM_5XX",
                        f"{self.provider_id} upstream error HTTP {resp.status_code}",
                        self.provider_id,
                    )
                if len(resp.content) > self.max_payload_bytes:
                    raise ProviderMalformedPayloadError(
                        "PAYLOAD_TOO_LARGE",
                        f"{self.provider_id} exceeded max response payload size",
                        self.provider_id,
                    )
                try:
                    data = resp.json()
                except Exception as exc:
                    raise ProviderMalformedPayloadError(
                        "INVALID_JSON",
                        f"{self.provider_id} returned invalid JSON payload",
                        self.provider_id,
                    ) from exc

                self._breaker.record_success()
                self.last_error = None
                return {"status_code": resp.status_code, "body": data}
            except (ProviderAuthError, ProviderRateLimitError, ProviderMalformedPayloadError):
                raise
            except (httpx.TimeoutException, httpx.TransportError, ProviderUnavailableError) as exc:
                last_exc = exc
                self._breaker.record_failure()
                self.last_error = str(exc)
                if attempt + 1 < max_attempts:
                    time.sleep((0.25 * (2**attempt)) + random.uniform(0.0, 0.1))

        raise ProviderUnavailableError(
            "UNAVAILABLE",
            f"{self.provider_id} unreachable: {last_exc}",
            self.provider_id,
        )


class RailwayProvider(ABC):
    """Unified provider contract; unsupported capabilities must raise ProviderNotSupportedError."""

    provider_id: str
    provider_name: str
    is_official: bool = False
    supported_capabilities: frozenset[ProviderCapability] = frozenset()

    @abstractmethod
    def health(self) -> ProviderHealthSnapshot:
        raise NotImplementedError

    def supports(self, cap: ProviderCapability) -> bool:
        return cap in self.supported_capabilities

    @abstractmethod
    def search_trains(self, query: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def get_train_details(self, train_number: str) -> TrainScheduleResult:
        raise NotImplementedError

    @abstractmethod
    def get_train_schedule(self, train_number: str) -> TrainScheduleResult:
        raise NotImplementedError

    @abstractmethod
    def get_train_running_status(
        self, train_number: str, journey_date: str
    ) -> TrainLiveStatusResult:
        raise NotImplementedError

    @abstractmethod
    def search_stations(self, query: str) -> list[StationInfo]:
        raise NotImplementedError

    @abstractmethod
    def get_station_details(self, station_code: str) -> StationInfo:
        raise NotImplementedError

    @abstractmethod
    def get_station_board(
        self, station_code: str, window_hours: int = 8
    ) -> StationBoardResult:
        raise NotImplementedError

    @abstractmethod
    def search_trains_between_stations(
        self, from_station: str, to_station: str, journey_date: str | None = None
    ) -> RouteSearchResult:
        raise NotImplementedError

    def get_train_disruptions(
        self, train_number: str, journey_date: str
    ) -> list[dict[str, Any]]:
        status = self.get_train_running_status(train_number, journey_date)
        events: list[dict[str, Any]] = []
        if status.cancelled:
            events.append({"type": "CANCELLATION", "trainNumber": train_number, "status": status.operational_status})
        elif status.diverted:
            events.append({"type": "DIVERSION", "trainNumber": train_number, "status": status.operational_status})
        elif (status.delay_minutes or 0) >= 20:
            events.append(
                {
                    "type": "TRAIN_DELAY",
                    "trainNumber": train_number,
                    "delayMinutes": status.delay_minutes,
                    "status": status.operational_status,
                }
            )
        return events
