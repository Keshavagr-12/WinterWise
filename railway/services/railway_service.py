"""Unified Railway Intelligence facade: caching, provider failover, reference fallback & disruptions."""

from __future__ import annotations

import threading
import time
from typing import Any

from backend.shared.database import Repository
from railway.models.schemas import (
    ConnectionEvaluateRequest,
    ConnectionFeasibilityResult,
    DataCategory,
    FreshnessState,
    ProvenanceMetadata,
    RouteSearchResult,
    StationBoardResult,
    StationInfo,
    TrainLiveStatusResult,
    TrainScheduleResult,
    VerificationState,
)
from railway.providers.base import ProviderCapability, RailwayProviderError
from railway.providers.provider_registry import ProviderRegistry
from railway.services.connection_service import evaluate_connection_feasibility
from railway.services.data_quality import now_utc_and_ist, should_accept_newer_observation
from railway.services.disruption_service import detect_and_record_train_disruption
from railway.services.timetable_service import (
    get_reference_train_schedule,
    search_reference_routes,
    search_reference_stations,
    search_reference_trains,
)

_CACHE_LOCK = threading.RLock()
_RESPONSE_CACHE: dict[str, tuple[float, Any]] = {}


def reset_railway_cache() -> None:
    """Clear railway in-memory TTL cache cleanly for tests."""
    with _CACHE_LOCK:
        _RESPONSE_CACHE.clear()


class RailwayService:
    """Cohesive railway lookup service preserving provenance, monotonicity, and honest unavailability."""

    def __init__(self, registry: ProviderRegistry | None = None) -> None:
        self.registry = registry or ProviderRegistry()

    def _cache_get(self, key: str) -> Any | None:
        now = time.time()
        with _CACHE_LOCK:
            entry = _RESPONSE_CACHE.get(key)
            if entry and entry[0] > now:
                return entry[1]
            if entry:
                _RESPONSE_CACHE.pop(key, None)
        return None

    def _cache_set(self, key: str, value: Any, ttl_seconds: float) -> None:
        with _CACHE_LOCK:
            _RESPONSE_CACHE[key] = (time.time() + ttl_seconds, value)

    def get_providers_health(self) -> list[dict[str, Any]]:
        return [h.model_dump(by_alias=True) for h in self.registry.list_health()]

    def search_trains(self, repo: Repository, tenant_id: str, query: str) -> dict[str, Any]:
        try:
            res = self.registry.execute_with_failover(
                ProviderCapability.TRAIN_SEARCH, lambda p: p.search_trains(query)
            )
            return {"results": res, "dataCategory": DataCategory.SCHEDULE.value}
        except RailwayProviderError as exc:
            ref = search_reference_trains(repo, tenant_id, query)
            return {
                "results": ref,
                "dataCategory": DataCategory.REFERENCE.value,
                "providerNote": str(exc),
            }

    def search_stations(self, repo: Repository, tenant_id: str, query: str) -> dict[str, Any]:
        try:
            res = self.registry.execute_with_failover(
                ProviderCapability.STATION_SEARCH, lambda p: p.search_stations(query)
            )
            return {
                "results": [s.model_dump(by_alias=True) for s in res],
                "dataCategory": DataCategory.SCHEDULE.value,
            }
        except RailwayProviderError as exc:
            ref: list[StationInfo] = search_reference_stations(repo, tenant_id, query)
            return {
                "results": [s.model_dump(by_alias=True) for s in ref],
                "dataCategory": DataCategory.REFERENCE.value,
                "providerNote": str(exc),
            }

    def get_train_schedule(
        self, repo: Repository, tenant_id: str, train_number: str
    ) -> TrainScheduleResult | None:
        try:
            return self.registry.execute_with_failover(
                ProviderCapability.TRAIN_SCHEDULE, lambda p: p.get_train_schedule(train_number)
            )
        except RailwayProviderError:
            return get_reference_train_schedule(repo, tenant_id, train_number)

    def get_train_running_status(
        self,
        repo: Repository,
        tenant_id: str,
        train_number: str,
        journey_date: str,
        campaign_id: str | None = None,
    ) -> TrainLiveStatusResult:
        """
        Retrieve live train status with 90s TTL cache, monotonic observation precedence,
        automatic disruption recording, and explicit UNAVAILABLE disclosure when providers are inactive.
        Never falls back to static timetables disguised as live status!
        """
        cache_key = f"live:{tenant_id}:{train_number}:{journey_date}"
        cached: TrainLiveStatusResult | None = self._cache_get(cache_key)
        if cached is not None:
            return cached

        ret_utc, ret_ist, _ = now_utc_and_ist()
        obs_pk = f"TENANT#{tenant_id}#RAILWAY#OBS"
        obs_sk = f"TRAIN#{train_number}#{journey_date}"
        existing_obs = repo.get_item(obs_pk, obs_sk)

        try:
            fresh = self.registry.execute_with_failover(
                ProviderCapability.TRAIN_LIVE_STATUS,
                lambda p: p.get_train_running_status(train_number, journey_date),
            )
            # Monotonic check: never overwrite a newer valid observation with an older one
            if existing_obs and not should_accept_newer_observation(
                existing_obs.get("provenance", {}).get("sourceObservationAtUtc"),
                fresh.provenance.source_observation_at_utc,
            ):
                prior = TrainLiveStatusResult(**existing_obs["statusPayload"])
                prior.provenance.warnings = [
                    *prior.provenance.warnings,
                    "Ignored older upstream observation to preserve newer timestamp monotonicity.",
                ]
                return prior

            repo.put_item(
                {
                    "PK": obs_pk,
                    "SK": obs_sk,
                    "entityType": "RAILWAY_OBSERVATION",
                    "statusPayload": fresh.model_dump(by_alias=True),
                    "provenance": fresh.provenance.model_dump(by_alias=True),
                    "updatedAtUtc": ret_utc,
                }
            )
            detect_and_record_train_disruption(repo, tenant_id, campaign_id, fresh)
            self._cache_set(cache_key, fresh, ttl_seconds=90.0)
            return fresh
        except RailwayProviderError as exc:
            # Return UNAVAILABLE cleanly (with any prior observation shown separately in message/warnings)
            msg = (
                f"Live running status unavailable ({exc.message}). Current status cannot be verified."
            )
            warnings = []
            if existing_obs:
                prev_ts = existing_obs.get("provenance", {}).get("sourceObservationAtIst")
                warnings.append(f"Last stored observation was at {prev_ts}; marked non-live on failure.")
            return TrainLiveStatusResult(
                trainNumber=train_number,
                trainName="",
                journeyDate=journey_date,
                operationalStatus="UNAVAILABLE",
                provenance=ProvenanceMetadata(
                    providerId=exc.provider_id,
                    providerName="Railway Live Feed",
                    isOfficial=False,
                    dataCategory=DataCategory.LIVE_STATUS,
                    freshness=FreshnessState.UNAVAILABLE,
                    verificationState=VerificationState.UNVERIFIED,
                    retrievedAtUtc=ret_utc,
                    retrievedAtIst=ret_ist,
                    serviceDate=journey_date,
                    warnings=warnings,
                    validationErrors=[exc.message],
                ),
                message=msg,
            )

    def get_station_board(self, station_code: str, window_hours: int = 8) -> StationBoardResult:
        ret_utc, ret_ist, _ = now_utc_and_ist()
        try:
            return self.registry.execute_with_failover(
                ProviderCapability.STATION_BOARD,
                lambda p: p.get_station_board(station_code, window_hours),
            )
        except RailwayProviderError as exc:
            return StationBoardResult(
                stationCode=station_code.upper(),
                entries=[],
                provenance=ProvenanceMetadata(
                    providerId=exc.provider_id,
                    providerName="Railway Live Station Board",
                    isOfficial=False,
                    dataCategory=DataCategory.LIVE_STATUS,
                    freshness=FreshnessState.UNAVAILABLE,
                    verificationState=VerificationState.UNVERIFIED,
                    retrievedAtUtc=ret_utc,
                    retrievedAtIst=ret_ist,
                    validationErrors=[exc.message],
                ),
                message=f"Live station board unavailable: {exc.message}",
            )

    def search_routes(
        self,
        repo: Repository,
        tenant_id: str,
        from_station: str,
        to_station: str,
        journey_date: str | None = None,
    ) -> RouteSearchResult:
        try:
            return self.registry.execute_with_failover(
                ProviderCapability.ROUTE_SEARCH,
                lambda p: p.search_trains_between_stations(from_station, to_station, journey_date),
            )
        except RailwayProviderError as exc:
            ref = search_reference_routes(repo, tenant_id, from_station, to_station)
            if ref is not None:
                return ref
            ret_utc, ret_ist, _ = now_utc_and_ist()
            return RouteSearchResult(
                fromStation=from_station.upper(),
                toStation=to_station.upper(),
                journeyDate=journey_date,
                trains=[],
                provenance=ProvenanceMetadata(
                    providerId="none",
                    providerName="Railway Route Search",
                    isOfficial=False,
                    dataCategory=DataCategory.SCHEDULE,
                    freshness=FreshnessState.UNAVAILABLE,
                    verificationState=VerificationState.UNVERIFIED,
                    retrievedAtUtc=ret_utc,
                    retrievedAtIst=ret_ist,
                    validationErrors=[exc.message],
                ),
            )

    def evaluate_connection(
        self,
        repo: Repository,
        tenant_id: str,
        req: ConnectionEvaluateRequest,
        campaign_id: str | None = None,
    ) -> ConnectionFeasibilityResult:
        leg1 = self.get_train_running_status(
            repo, tenant_id, req.leg1_train_number, req.leg1_journey_date, campaign_id=campaign_id
        )
        leg2_date = req.leg2_journey_date or req.leg1_journey_date
        leg2 = self.get_train_running_status(
            repo, tenant_id, req.leg2_train_number, leg2_date, campaign_id=campaign_id
        )
        # Check reference timetable for alternative onward trains from transfer station when available
        alt_search = search_reference_routes(repo, tenant_id, req.transfer_station_code, req.transfer_station_code)
        alts = alt_search.trains if alt_search else []
        return evaluate_connection_feasibility(req, leg1_live=leg1, leg2_live=leg2, alternatives=alts)
