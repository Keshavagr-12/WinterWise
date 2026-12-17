"""RailCore (railcore.tech) Indian Railways adapter built strictly to documented v1 endpoints."""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from backend.shared.config import get_settings
from railway.models.schemas import (
    DataCategory,
    FreshnessState,
    ProvenanceMetadata,
    ProviderHealthSnapshot,
    ProviderStatus,
    RouteSearchResult,
    RouteTrainSummary,
    StationBoardEntry,
    StationBoardResult,
    StationInfo,
    TrainLiveStatusResult,
    TrainRouteStop,
    TrainScheduleResult,
    VerificationState,
)
from railway.providers.base import (
    ProviderCapability,
    ProviderMalformedPayloadError,
    ProviderNotSupportedError,
    ProviderUnavailableError,
    RailwayProvider,
    ResilientHttpMixin,
    load_secret_value,
)
from railway.services.data_quality import classify_observation_freshness, now_utc_and_ist, to_utc_and_ist


class RailCoreProvider(ResilientHttpMixin, RailwayProvider):
    """
    Third-party API adapter for https://ir.railcore.tech/v1.
    Remains CONFIGURED_NOT_ACTIVE until ENABLE_RAILWAY_LIVE=true and RAILCORE_KEY is configured.
    """

    provider_id = "railcore"
    provider_name = "RailCore Indian Railways API"
    is_official = False
    supported_capabilities = frozenset(
        {
            ProviderCapability.TRAIN_SEARCH,
            ProviderCapability.TRAIN_DETAILS,
            ProviderCapability.TRAIN_SCHEDULE,
            ProviderCapability.TRAIN_LIVE_STATUS,
            ProviderCapability.STATION_SEARCH,
            ProviderCapability.STATION_DETAILS,
            ProviderCapability.STATION_BOARD,
            ProviderCapability.ROUTE_SEARCH,
            ProviderCapability.TRAIN_DISRUPTIONS,
        }
    )

    def __init__(self, hmac_secret: str = "") -> None:
        super().__init__()
        self._hmac_secret = hmac_secret
        cfg = get_settings()
        host = urlparse(cfg.railcore_base_url).hostname or "ir.railcore.tech"
        self.allowed_hosts = {host}

    def _api_key(self) -> str:
        cfg = get_settings()
        return load_secret_value(cfg.railcore_secret_name, cfg.railcore_api_key, cfg.aws_region).strip()

    def _require_active(self) -> tuple[str, str]:
        cfg = get_settings()
        if not cfg.enable_railway_live:
            raise ProviderUnavailableError(
                "CONFIGURED_NOT_ACTIVE",
                "RailCore live integration is disabled (set ENABLE_RAILWAY_LIVE=true with valid key)",
                self.provider_id,
            )
        key = self._api_key()
        if not key:
            raise ProviderUnavailableError(
                "MISSING_CREDENTIALS",
                "RAILCORE_API_KEY / AWS Secrets Manager secret is not configured",
                self.provider_id,
            )
        return cfg.railcore_base_url.rstrip("/"), key

    def _headers(self, key: str, method: str, path: str) -> dict[str, str]:
        hdrs = {"X-RailCore-Key": key, "Accept": "application/json"}
        if self._hmac_secret:
            ts = str(int(time.time()))
            nonce = uuid4().hex
            msg = f"{method.upper()}:{path}:{ts}:{nonce}".encode("utf-8")
            sig = hmac.new(self._hmac_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
            hdrs["X-RailCore-Timestamp"] = ts
            hdrs["X-RailCore-Nonce"] = nonce
            hdrs["X-RailCore-Signature"] = sig
        return hdrs

    def _validate_train_number(self, train_number: str) -> str:
        clean = train_number.strip()
        if not re.fullmatch(r"\d{4,5}", clean):
            raise ProviderMalformedPayloadError(
                "INVALID_TRAIN_NUMBER", f"Invalid Indian Railways train number '{train_number}'", self.provider_id
            )
        return clean

    def _validate_station_code(self, station_code: str) -> str:
        clean = station_code.strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{1,8}", clean):
            raise ProviderMalformedPayloadError(
                "INVALID_STATION_CODE", f"Invalid Indian Railways station code '{station_code}'", self.provider_id
            )
        return clean

    def health(self) -> ProviderHealthSnapshot:
        cfg = get_settings()
        ret_utc, _, _ = now_utc_and_ist()
        has_key = bool(self._api_key())
        if self._breaker.is_open():
            status = ProviderStatus.CIRCUIT_OPEN
        elif not cfg.enable_railway_live or not has_key:
            status = ProviderStatus.CONFIGURED_NOT_ACTIVE
        elif self.last_error:
            status = ProviderStatus.DEGRADED
        else:
            status = ProviderStatus.ACTIVE
        return ProviderHealthSnapshot(
            providerId=self.provider_id,
            providerName=self.provider_name,
            isOfficial=False,
            status=status,
            authorizedForBackend=has_key and cfg.enable_railway_live,
            capabilities=sorted(c.value for c in self.supported_capabilities),
            quotaRemaining=self.quota_remaining,
            lastError=self.last_error,
            checkedAtUtc=ret_utc,
            details={
                "baseUrl": cfg.railcore_base_url,
                "enableRailwayLive": cfg.enable_railway_live,
                "credentialsConfigured": has_key,
            },
        )

    def _extract_data(self, resp: dict[str, Any]) -> dict[str, Any]:
        body = resp["body"]
        if not isinstance(body, dict) or not body.get("success") or not isinstance(body.get("data"), dict):
            raise ProviderMalformedPayloadError(
                "MALFORMED_RESPONSE", "RailCore response missing 'success: true' or 'data' object", self.provider_id
            )
        return body["data"]

    def get_train_running_status(self, train_number: str, journey_date: str) -> TrainLiveStatusResult:
        train_no = self._validate_train_number(train_number)
        base_url, key = self._require_active()
        path = f"/trains/{train_no}/live"
        resp = self._http_request(
            "GET",
            f"{base_url}{path}",
            headers=self._headers(key, "GET", path),
            params={"date": journey_date},
        )
        data = self._extract_data(resp)
        obs_raw = data.get("last_updated_at") or data.get("last_reported_at")
        obs_utc, obs_ist, _ = to_utc_and_ist(obs_raw)
        ret_utc, ret_ist, _ = now_utc_and_ist()
        validation_errors: list[str] = []
        if not obs_utc:
            validation_errors.append("Provider omitted verifiable source observation timestamp")

        freshness = classify_observation_freshness(
            source_observation_ts=obs_utc,
            data_category=DataCategory.LIVE_STATUS,
            provider_available=True,
            capable=True,
            has_validation_errors=bool(validation_errors),
        )
        stops: list[TrainRouteStop] = []
        for idx, s in enumerate(data.get("route") or [], start=1):
            stops.append(
                TrainRouteStop(
                    sequence=int(s.get("sequence", idx)),
                    stationCode=s["station_code"],
                    stationName=s.get("station_name") or s["station_code"],
                    distanceKm=s.get("distance_km"),
                    scheduledArrival=s.get("scheduled_arrival"),
                    scheduledDeparture=s.get("scheduled_departure"),
                    expectedArrival=s.get("estimated_arrival"),
                    expectedDeparture=s.get("estimated_departure"),
                    actualArrival=s.get("actual_arrival"),
                    actualDeparture=s.get("actual_departure"),
                    arrivalDelayMinutes=s.get("arrival_delay_minutes"),
                    departureDelayMinutes=s.get("departure_delay_minutes"),
                    platformNumber=s.get("platform_number"),
                    stationState=s.get("station_state"),
                )
            )
        op_status = str(data.get("status") or "UNKNOWN")
        cancelled = op_status == "CANCELLED" or bool((data.get("cancellation") or {}).get("fully_cancelled"))
        diverted = op_status == "DIVERTED"
        rescheduled = op_status == "RESCHEDULED"
        return TrainLiveStatusResult(
            trainNumber=str(data.get("train_number") or train_no),
            trainName=str(data.get("train_name") or ""),
            journeyDate=str(data.get("run_date") or journey_date),
            operationalStatus=op_status,
            currentStationCode=data.get("current_station_code"),
            currentStationName=data.get("current_station_name"),
            delayMinutes=data.get("delay_minutes"),
            cancelled=cancelled,
            diverted=diverted,
            rescheduled=rescheduled,
            route=stops,
            provenance=ProvenanceMetadata(
                providerId=self.provider_id,
                providerName=self.provider_name,
                isOfficial=False,
                dataCategory=DataCategory.LIVE_STATUS,
                freshness=freshness,
                verificationState=(
                    VerificationState.VERIFIED
                    if freshness in {FreshnessState.LIVE, FreshnessState.RECENT}
                    else VerificationState.UNVERIFIED
                ),
                sourceObservationAtUtc=obs_utc,
                sourceObservationAtIst=obs_ist,
                retrievedAtUtc=ret_utc,
                retrievedAtIst=ret_ist,
                serviceDate=str(data.get("run_date") or journey_date),
                validationErrors=validation_errors,
            ),
        )

    def get_station_board(self, station_code: str, window_hours: int = 8) -> StationBoardResult:
        code = self._validate_station_code(station_code)
        base_url, key = self._require_active()
        path = f"/stations/{code}/live"
        resp = self._http_request(
            "GET",
            f"{base_url}{path}",
            headers=self._headers(key, "GET", path),
            params={"window_hours": window_hours},
        )
        data = self._extract_data(resp)
        ret_utc, ret_ist, _ = now_utc_and_ist()
        entries: list[StationBoardEntry] = []
        newest_obs_utc: str | None = None
        newest_obs_ist: str | None = None
        for tr in data.get("trains") or []:
            obs_u, obs_i, _ = to_utc_and_ist(tr.get("last_reported_at"))
            if obs_u and (not newest_obs_utc or obs_u > newest_obs_utc):
                newest_obs_utc, newest_obs_ist = obs_u, obs_i
            entries.append(
                StationBoardEntry(
                    trainNumber=str(tr["train_number"]),
                    trainName=str(tr.get("train_name") or ""),
                    scheduledDeparture=tr.get("scheduled_departure"),
                    expectedDeparture=tr.get("estimated_departure"),
                    delayMinutes=tr.get("departure_delay_minutes"),
                    platformNumber=tr.get("platform_number"),
                    status=str(tr.get("status") or "UNKNOWN"),
                    cancelled=bool((tr.get("cancellation") or {}).get("fully_cancelled")),
                )
            )
        freshness = classify_observation_freshness(newest_obs_utc, DataCategory.LIVE_STATUS)
        return StationBoardResult(
            stationCode=code,
            entries=entries,
            provenance=ProvenanceMetadata(
                providerId=self.provider_id,
                providerName=self.provider_name,
                isOfficial=False,
                dataCategory=DataCategory.LIVE_STATUS,
                freshness=freshness,
                verificationState=(
                    VerificationState.VERIFIED
                    if freshness in {FreshnessState.LIVE, FreshnessState.RECENT}
                    else VerificationState.UNVERIFIED
                ),
                sourceObservationAtUtc=newest_obs_utc,
                sourceObservationAtIst=newest_obs_ist,
                retrievedAtUtc=ret_utc,
                retrievedAtIst=ret_ist,
            ),
        )

    def search_trains(self, query: str) -> list[dict[str, Any]]:
        base_url, key = self._require_active()
        path = "/trains/search"
        resp = self._http_request(
            "GET",
            f"{base_url}{path}",
            headers=self._headers(key, "GET", path),
            params={"q": query.strip()},
        )
        data = self._extract_data(resp)
        return list(data.get("trains") or [])

    def get_train_details(self, train_number: str) -> TrainScheduleResult:
        return self.get_train_schedule(train_number)

    def get_train_schedule(self, train_number: str) -> TrainScheduleResult:
        train_no = self._validate_train_number(train_number)
        base_url, key = self._require_active()
        path = f"/trains/{train_no}/schedule"
        resp = self._http_request("GET", f"{base_url}{path}", headers=self._headers(key, "GET", path))
        data = self._extract_data(resp)
        ret_utc, ret_ist, _ = now_utc_and_ist()
        stops = [
            TrainRouteStop(
                sequence=int(s.get("sequence", idx)),
                stationCode=s["station_code"],
                stationName=s.get("station_name") or s["station_code"],
                distanceKm=s.get("distance_km"),
                scheduledArrival=s.get("scheduled_arrival"),
                scheduledDeparture=s.get("scheduled_departure"),
            )
            for idx, s in enumerate(data.get("route") or data.get("stops") or [], start=1)
        ]
        return TrainScheduleResult(
            trainNumber=str(data.get("train_number") or train_no),
            trainName=str(data.get("train_name") or ""),
            sourceStationCode=str(data.get("source_station_code") or (stops[0].station_code if stops else "")),
            destinationStationCode=str(
                data.get("destination_station_code") or (stops[-1].station_code if stops else "")
            ),
            operatingDays=list(data.get("operating_days") or []),
            stops=stops,
            provenance=ProvenanceMetadata(
                providerId=self.provider_id,
                providerName=self.provider_name,
                isOfficial=False,
                dataCategory=DataCategory.SCHEDULE,
                freshness=FreshnessState.RECENT,
                verificationState=VerificationState.VERIFIED,
                retrievedAtUtc=ret_utc,
                retrievedAtIst=ret_ist,
            ),
        )

    def search_stations(self, query: str) -> list[StationInfo]:
        base_url, key = self._require_active()
        path = "/stations/search"
        resp = self._http_request(
            "GET",
            f"{base_url}{path}",
            headers=self._headers(key, "GET", path),
            params={"q": query.strip()},
        )
        data = self._extract_data(resp)
        return [
            StationInfo(
                stationCode=str(s["station_code"]).upper(),
                stationName=str(s.get("station_name") or s["station_code"]),
                state=s.get("state"),
                zone=s.get("zone"),
            )
            for s in (data.get("stations") or [])
        ]

    def get_station_details(self, station_code: str) -> StationInfo:
        code = self._validate_station_code(station_code)
        base_url, key = self._require_active()
        path = f"/stations/{code}"
        resp = self._http_request("GET", f"{base_url}{path}", headers=self._headers(key, "GET", path))
        data = self._extract_data(resp)
        return StationInfo(
            stationCode=str(data.get("station_code") or code).upper(),
            stationName=str(data.get("station_name") or code),
            state=data.get("state"),
            zone=data.get("zone"),
        )

    def search_trains_between_stations(
        self, from_station: str, to_station: str, journey_date: str | None = None
    ) -> RouteSearchResult:
        frm = self._validate_station_code(from_station)
        to = self._validate_station_code(to_station)
        base_url, key = self._require_active()
        path = "/routes/trains"
        params: dict[str, Any] = {"from": frm, "to": to}
        if journey_date:
            params["date"] = journey_date
        resp = self._http_request("GET", f"{base_url}{path}", headers=self._headers(key, "GET", path), params=params)
        data = self._extract_data(resp)
        ret_utc, ret_ist, _ = now_utc_and_ist()
        trains = [
            RouteTrainSummary(
                trainNumber=str(t["train_number"]),
                trainName=str(t.get("train_name") or ""),
                fromStation=frm,
                toStation=to,
                scheduledDeparture=t.get("scheduled_departure"),
                scheduledArrival=t.get("scheduled_arrival"),
                operatingDays=list(t.get("operating_days") or []),
            )
            for t in (data.get("trains") or [])
        ]
        if not trains and not data:
            raise ProviderNotSupportedError(self.provider_id, "search_trains_between_stations")
        return RouteSearchResult(
            fromStation=frm,
            toStation=to,
            journeyDate=journey_date,
            trains=trains,
            provenance=ProvenanceMetadata(
                providerId=self.provider_id,
                providerName=self.provider_name,
                isOfficial=False,
                dataCategory=DataCategory.SCHEDULE,
                freshness=FreshnessState.RECENT,
                verificationState=VerificationState.VERIFIED,
                retrievedAtUtc=ret_utc,
                retrievedAtIst=ret_ist,
            ),
        )
