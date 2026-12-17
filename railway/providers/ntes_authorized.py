"""Official CRIS / NTES institutional partner adapter interface (blocked until MoU/credentials)."""

from __future__ import annotations

from typing import Any

from backend.shared.config import get_settings
from railway.models.schemas import (
    ProviderHealthSnapshot,
    ProviderStatus,
    RouteSearchResult,
    StationBoardResult,
    StationInfo,
    TrainLiveStatusResult,
    TrainScheduleResult,
)
from railway.providers.base import (
    ProviderCapability,
    ProviderNotSupportedError,
    ProviderUnavailableError,
    RailwayProvider,
)
from railway.services.data_quality import now_utc_and_ist


class NTESAuthorizedProvider(RailwayProvider):
    """
    Placeholder interface for CRIS Project Pravah / NTES institutional integration.
    NEVER scrapes public NTES endpoints. Remains UNAVAILABLE unless an official B2B/Govt
    partnership credential is explicitly configured (NTES_PARTNER_ENABLED=true).
    """

    provider_id = "ntes_official"
    provider_name = "Indian Railways CRIS / NTES (Official Partner Slot)"
    is_official = True
    supported_capabilities = frozenset({ProviderCapability.TRAIN_LIVE_STATUS, ProviderCapability.TRAIN_SCHEDULE})

    def _fail_unconfigured(self) -> None:
        raise ProviderUnavailableError(
            "OFFICIAL_PARTNER_REQUIRED",
            "Official CRIS/NTES Project Pravah API requires institutional partner agreement and private specs.",
            self.provider_id,
        )

    def health(self) -> ProviderHealthSnapshot:
        cfg = get_settings()
        ret_utc, _, _ = now_utc_and_ist()
        active = bool(cfg.ntes_partner_enabled and cfg.ntes_base_url and cfg.ntes_secret_name)
        return ProviderHealthSnapshot(
            providerId=self.provider_id,
            providerName=self.provider_name,
            isOfficial=True,
            status=ProviderStatus.ACTIVE if active else ProviderStatus.UNAVAILABLE,
            authorizedForBackend=active,
            capabilities=sorted(c.value for c in self.supported_capabilities),
            lastError=None if active else "Institutional CRIS/NTES Project Pravah credentials not provisioned",
            checkedAtUtc=ret_utc,
            details={"accessModel": "Enterprise/Partner MoU via cris.org.in"},
        )

    def search_trains(self, query: str) -> list[dict[str, Any]]:
        raise ProviderNotSupportedError(self.provider_id, "search_trains")

    def get_train_details(self, train_number: str) -> TrainScheduleResult:
        self._fail_unconfigured()
        raise AssertionError("unreachable")

    def get_train_schedule(self, train_number: str) -> TrainScheduleResult:
        self._fail_unconfigured()
        raise AssertionError("unreachable")

    def get_train_running_status(self, train_number: str, journey_date: str) -> TrainLiveStatusResult:
        self._fail_unconfigured()
        raise AssertionError("unreachable")

    def search_stations(self, query: str) -> list[StationInfo]:
        raise ProviderNotSupportedError(self.provider_id, "search_stations")

    def get_station_details(self, station_code: str) -> StationInfo:
        raise ProviderNotSupportedError(self.provider_id, "get_station_details")

    def get_station_board(self, station_code: str, window_hours: int = 8) -> StationBoardResult:
        raise ProviderNotSupportedError(self.provider_id, "get_station_board")

    def search_trains_between_stations(
        self, from_station: str, to_station: str, journey_date: str | None = None
    ) -> RouteSearchResult:
        raise ProviderNotSupportedError(self.provider_id, "search_trains_between_stations")
