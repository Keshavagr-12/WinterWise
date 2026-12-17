"""Loko (lokox.devh.in) permission-gated adapter — prohibits unauthorized server-side polling."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from backend.shared.config import get_settings
from railway.models.schemas import (
    DataCategory,
    FreshnessState,
    ProvenanceMetadata,
    ProviderHealthSnapshot,
    ProviderStatus,
    RouteSearchResult,
    RouteTrainSummary,
    StationBoardResult,
    StationInfo,
    TrainLiveStatusResult,
    TrainScheduleResult,
    VerificationState,
)
from railway.providers.base import (
    ProviderCapability,
    ProviderNotSupportedError,
    ProviderUnavailableError,
    RailwayProvider,
    ResilientHttpMixin,
)
from railway.services.data_quality import now_utc_and_ist


class LokoProvider(ResilientHttpMixin, RailwayProvider):
    """
    Adapter for https://loko.devh.in/docs (base: https://lokox.devh.in).
    Public terms forbid automated backend/server polling without prior permission.
    Disabled by default unless LOKO_SERVER_PERMISSION_GRANTED=true is explicitly set.
    """

    provider_id = "loko"
    provider_name = "Loko Public Rail Tool (Permission-Gated)"
    is_official = False
    supported_capabilities = frozenset(
        {
            ProviderCapability.TRAIN_SEARCH,
            ProviderCapability.STATION_SEARCH,
            ProviderCapability.ROUTE_SEARCH,
        }
    )

    def __init__(self) -> None:
        super().__init__()
        host = urlparse(get_settings().loko_base_url).hostname or "lokox.devh.in"
        self.allowed_hosts = {host}

    def _require_permission(self) -> str:
        cfg = get_settings()
        if not cfg.loko_server_permission_granted:
            raise ProviderUnavailableError(
                "BLOCKED_PERMISSION_REQUIRED",
                "Loko terms prohibit automated server-side calls without prior developer permission "
                "(set LOKO_SERVER_PERMISSION_GRANTED=true only after obtaining written permission).",
                self.provider_id,
            )
        return cfg.loko_base_url.rstrip("/")

    def health(self) -> ProviderHealthSnapshot:
        cfg = get_settings()
        ret_utc, _, _ = now_utc_and_ist()
        allowed = bool(cfg.loko_server_permission_granted)
        return ProviderHealthSnapshot(
            providerId=self.provider_id,
            providerName=self.provider_name,
            isOfficial=False,
            status=ProviderStatus.ACTIVE if allowed else ProviderStatus.BLOCKED_PERMISSION_REQUIRED,
            authorizedForBackend=allowed,
            capabilities=sorted(c.value for c in self.supported_capabilities),
            lastError=None if allowed else "Server-side permission not granted per Loko Acceptable Use Policy",
            checkedAtUtc=ret_utc,
            details={"clientRateLimitPerSec": 4, "docsUrl": "https://loko.devh.in/docs"},
        )

    def search_trains(self, query: str) -> list[dict[str, Any]]:
        base = self._require_permission()
        resp = self._http_request("GET", f"{base}/api/v1/search/train", params={"q": query.strip()})
        body = resp["body"]
        return body if isinstance(body, list) else []

    def search_stations(self, query: str) -> list[StationInfo]:
        base = self._require_permission()
        resp = self._http_request("GET", f"{base}/api/v1/search/station", params={"q": query.strip()})
        body = resp["body"]
        if not isinstance(body, list):
            return []
        return [
            StationInfo(stationCode=str(item.get("code", "")).upper(), stationName=str(item.get("name", "")))
            for item in body
            if item.get("code")
        ]

    def search_trains_between_stations(
        self, from_station: str, to_station: str, journey_date: str | None = None
    ) -> RouteSearchResult:
        base = self._require_permission()
        payload = {"from": from_station.strip().upper(), "to": to_station.strip().upper()}
        if journey_date:
            payload["date"] = journey_date
        resp = self._http_request("POST", f"{base}/api/v1/search/route", json_body=payload)
        body = resp["body"] if isinstance(resp["body"], dict) else {}
        ret_utc, ret_ist, _ = now_utc_and_ist()
        trains = [
            RouteTrainSummary(
                trainNumber=str(t.get("number", "")),
                trainName=str(t.get("name", "")),
                fromStation=payload["from"],
                toStation=payload["to"],
            )
            for t in (body.get("trains") or [])
            if t.get("number")
        ]
        return RouteSearchResult(
            fromStation=payload["from"],
            toStation=payload["to"],
            journeyDate=journey_date,
            trains=trains,
            provenance=ProvenanceMetadata(
                providerId=self.provider_id,
                providerName=self.provider_name,
                isOfficial=False,
                dataCategory=DataCategory.SCHEDULE,
                freshness=FreshnessState.RECENT,
                verificationState=VerificationState.UNVERIFIED,
                retrievedAtUtc=ret_utc,
                retrievedAtIst=ret_ist,
            ),
        )

    def get_train_details(self, train_number: str) -> TrainScheduleResult:
        raise ProviderNotSupportedError(self.provider_id, "get_train_details")

    def get_train_schedule(self, train_number: str) -> TrainScheduleResult:
        raise ProviderNotSupportedError(self.provider_id, "get_train_schedule")

    def get_train_running_status(self, train_number: str, journey_date: str) -> TrainLiveStatusResult:
        raise ProviderNotSupportedError(self.provider_id, "get_train_running_status")

    def get_station_details(self, station_code: str) -> StationInfo:
        raise ProviderNotSupportedError(self.provider_id, "get_station_details")

    def get_station_board(self, station_code: str, window_hours: int = 8) -> StationBoardResult:
        raise ProviderNotSupportedError(self.provider_id, "get_station_board")
