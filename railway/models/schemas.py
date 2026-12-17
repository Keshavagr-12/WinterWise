"""Canonical provider-independent Indian Railways schemas, provenance, and freshness states."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class DataCategory(str, Enum):
    LIVE_STATUS = "LIVE_STATUS"
    SCHEDULE = "SCHEDULE"
    REFERENCE = "REFERENCE"
    HISTORICAL = "HISTORICAL"


class FreshnessState(str, Enum):
    LIVE = "LIVE"
    RECENT = "RECENT"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"
    UNAVAILABLE = "UNAVAILABLE"
    CONFLICTING = "CONFLICTING"
    NOT_SUPPORTED = "NOT_SUPPORTED"


class ProviderStatus(str, Enum):
    ACTIVE = "ACTIVE"
    CONFIGURED_NOT_ACTIVE = "CONFIGURED_NOT_ACTIVE"
    DEGRADED = "DEGRADED"
    CIRCUIT_OPEN = "CIRCUIT_OPEN"
    BLOCKED_PERMISSION_REQUIRED = "BLOCKED_PERMISSION_REQUIRED"
    UNAVAILABLE = "UNAVAILABLE"


class VerificationState(str, Enum):
    VERIFIED = "VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    CONFLICTING = "CONFLICTING"


class ConnectionFeasibilityStatus(str, Enum):
    SCHEDULED_FEASIBLE = "SCHEDULED_FEASIBLE"
    CURRENTLY_FEASIBLE_BASED_ON_AVAILABLE_DATA = "CURRENTLY_FEASIBLE_BASED_ON_AVAILABLE_DATA"
    AT_RISK = "AT_RISK"
    NOT_FEASIBLE = "NOT_FEASIBLE"
    UNKNOWN_DUE_TO_STALE_OR_MISSING_DATA = "UNKNOWN_DUE_TO_STALE_OR_MISSING_DATA"


class ProvenanceMetadata(BaseModel):
    provider_id: str = Field(alias="providerId")
    provider_name: str = Field(alias="providerName")
    is_official: bool = Field(default=False, alias="isOfficial")
    data_category: DataCategory = Field(alias="dataCategory")
    freshness: FreshnessState
    verification_state: VerificationState = Field(alias="verificationState")
    source_observation_at_utc: str | None = Field(default=None, alias="sourceObservationAtUtc")
    source_observation_at_ist: str | None = Field(default=None, alias="sourceObservationAtIst")
    retrieved_at_utc: str = Field(alias="retrievedAtUtc")
    retrieved_at_ist: str = Field(alias="retrievedAtIst")
    source_timezone: str = Field(default="Asia/Kolkata", alias="sourceTimezone")
    service_date: str | None = Field(default=None, alias="serviceDate")
    dataset_version: str | None = Field(default=None, alias="datasetVersion")
    effective_date: str | None = Field(default=None, alias="effectiveDate")
    licence: str | None = None
    correlation_id: str | None = Field(default=None, alias="correlationId")
    warnings: list[str] = Field(default_factory=list)
    validation_errors: list[str] = Field(default_factory=list, alias="validationErrors")

    model_config = {"populate_by_name": True}


class TrainRouteStop(BaseModel):
    sequence: int = Field(ge=1)
    station_code: str = Field(min_length=1, max_length=12, alias="stationCode")
    station_name: str = Field(alias="stationName")
    day_offset: int = Field(ge=0, default=0, alias="dayOffset")
    distance_km: float | None = Field(default=None, alias="distanceKm")
    scheduled_arrival: str | None = Field(default=None, alias="scheduledArrival")
    scheduled_departure: str | None = Field(default=None, alias="scheduledDeparture")
    expected_arrival: str | None = Field(default=None, alias="expectedArrival")
    expected_departure: str | None = Field(default=None, alias="expectedDeparture")
    actual_arrival: str | None = Field(default=None, alias="actualArrival")
    actual_departure: str | None = Field(default=None, alias="actualDeparture")
    arrival_delay_minutes: int | None = Field(default=None, alias="arrivalDelayMinutes")
    departure_delay_minutes: int | None = Field(default=None, alias="departureDelayMinutes")
    platform_number: str | None = Field(default=None, alias="platformNumber")
    station_state: str | None = Field(default=None, alias="stationState")

    @field_validator("station_code")
    @classmethod
    def upper_station(cls, v: str) -> str:
        return v.strip().upper()

    model_config = {"populate_by_name": True}


class TrainLiveStatusResult(BaseModel):
    train_number: str = Field(alias="trainNumber")
    train_name: str = Field(default="", alias="trainName")
    journey_date: str = Field(alias="journeyDate")
    operational_status: str = Field(alias="operationalStatus")
    current_station_code: str | None = Field(default=None, alias="currentStationCode")
    current_station_name: str | None = Field(default=None, alias="currentStationName")
    next_station_code: str | None = Field(default=None, alias="nextStationCode")
    delay_minutes: int | None = Field(default=None, alias="delayMinutes")
    cancelled: bool = False
    diverted: bool = False
    rescheduled: bool = False
    platform_number: str | None = Field(default=None, alias="platformNumber")
    route: list[TrainRouteStop] = Field(default_factory=list)
    provenance: ProvenanceMetadata
    message: str = ""

    model_config = {"populate_by_name": True}


class TrainScheduleResult(BaseModel):
    train_number: str = Field(alias="trainNumber")
    train_name: str = Field(alias="trainName")
    source_station_code: str = Field(alias="sourceStationCode")
    destination_station_code: str = Field(alias="destinationStationCode")
    operating_days: list[str] = Field(default_factory=list, alias="operatingDays")
    stops: list[TrainRouteStop] = Field(default_factory=list)
    provenance: ProvenanceMetadata

    model_config = {"populate_by_name": True}


class StationInfo(BaseModel):
    station_code: str = Field(alias="stationCode")
    station_name: str = Field(alias="stationName")
    state: str | None = None
    zone: str | None = None

    model_config = {"populate_by_name": True}


class StationBoardEntry(BaseModel):
    train_number: str = Field(alias="trainNumber")
    train_name: str = Field(alias="trainName")
    scheduled_departure: str | None = Field(default=None, alias="scheduledDeparture")
    expected_departure: str | None = Field(default=None, alias="expectedDeparture")
    delay_minutes: int | None = Field(default=None, alias="delayMinutes")
    platform_number: str | None = Field(default=None, alias="platformNumber")
    status: str = "UNKNOWN"
    cancelled: bool = False

    model_config = {"populate_by_name": True}


class StationBoardResult(BaseModel):
    station_code: str = Field(alias="stationCode")
    entries: list[StationBoardEntry] = Field(default_factory=list)
    provenance: ProvenanceMetadata
    message: str = ""

    model_config = {"populate_by_name": True}


class RouteTrainSummary(BaseModel):
    train_number: str = Field(alias="trainNumber")
    train_name: str = Field(alias="trainName")
    from_station: str = Field(alias="fromStation")
    to_station: str = Field(alias="toStation")
    scheduled_departure: str | None = Field(default=None, alias="scheduledDeparture")
    scheduled_arrival: str | None = Field(default=None, alias="scheduledArrival")
    operating_days: list[str] = Field(default_factory=list, alias="operatingDays")

    model_config = {"populate_by_name": True}


class RouteSearchResult(BaseModel):
    from_station: str = Field(alias="fromStation")
    to_station: str = Field(alias="toStation")
    journey_date: str | None = Field(default=None, alias="journeyDate")
    trains: list[RouteTrainSummary] = Field(default_factory=list)
    provenance: ProvenanceMetadata

    model_config = {"populate_by_name": True}


class TimetableImportRequest(BaseModel):
    publisher: str = Field(min_length=2, max_length=120)
    title: str = Field(min_length=2, max_length=160)
    source_url: str = Field(min_length=8, max_length=500, alias="sourceUrl")
    licence: str = Field(min_length=2, max_length=120)
    publication_date: str = Field(alias="publicationDate")
    effective_date: str | None = Field(default=None, alias="effectiveDate")
    dataset_version: str = Field(min_length=1, max_length=64, alias="datasetVersion")
    csv_content: str = Field(min_length=10, max_length=1_500_000, alias="csvContent")

    model_config = {"populate_by_name": True}


class ConnectionEvaluateRequest(BaseModel):
    leg1_train_number: str = Field(min_length=4, max_length=6, alias="leg1TrainNumber")
    leg2_train_number: str = Field(min_length=4, max_length=6, alias="leg2TrainNumber")
    transfer_station_code: str = Field(min_length=2, max_length=10, alias="transferStationCode")
    leg1_journey_date: str = Field(alias="leg1JourneyDate")
    leg2_journey_date: str | None = Field(default=None, alias="leg2JourneyDate")
    leg1_scheduled_arrival_ist: str = Field(alias="leg1ScheduledArrivalIst")
    leg2_scheduled_departure_ist: str = Field(alias="leg2ScheduledDepartureIst")
    min_transfer_buffer_minutes: int | None = Field(
        default=None, ge=5, le=240, alias="minTransferBufferMinutes"
    )
    different_station_transfer: bool = Field(default=False, alias="differentStationTransfer")
    station_transfer_minutes: int = Field(default=0, ge=0, le=180, alias="stationTransferMinutes")

    model_config = {"populate_by_name": True}


class ConnectionFeasibilityResult(BaseModel):
    status: ConnectionFeasibilityStatus
    leg1_train_number: str = Field(alias="leg1TrainNumber")
    leg2_train_number: str = Field(alias="leg2TrainNumber")
    transfer_station_code: str = Field(alias="transferStationCode")
    scheduled_buffer_minutes: int = Field(alias="scheduledBufferMinutes")
    effective_buffer_minutes: int | None = Field(default=None, alias="effectiveBufferMinutes")
    required_minimum_buffer_minutes: int = Field(alias="requiredMinimumBufferMinutes")
    risk_category: str = Field(alias="riskCategory")
    limitations: list[str] = Field(default_factory=list)
    leg1_freshness: FreshnessState = Field(alias="leg1Freshness")
    leg2_freshness: FreshnessState = Field(alias="leg2Freshness")
    leg1_delay_minutes: int | None = Field(default=None, alias="leg1DelayMinutes")
    leg2_delay_minutes: int | None = Field(default=None, alias="leg2DelayMinutes")
    alternative_trains: list[RouteTrainSummary] = Field(default_factory=list, alias="alternativeTrains")
    evaluated_at_utc: str = Field(alias="evaluatedAtUtc")

    model_config = {"populate_by_name": True}


class ProviderHealthSnapshot(BaseModel):
    provider_id: str = Field(alias="providerId")
    provider_name: str = Field(alias="providerName")
    is_official: bool = Field(alias="isOfficial")
    status: ProviderStatus
    authorized_for_backend: bool = Field(alias="authorizedForBackend")
    capabilities: list[str]
    quota_remaining: int | None = Field(default=None, alias="quotaRemaining")
    last_error: str | None = Field(default=None, alias="lastError")
    checked_at_utc: str = Field(alias="checkedAtUtc")
    details: dict[str, Any] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}
