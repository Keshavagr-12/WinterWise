"""Pydantic domain schemas and API contracts for WINTERWISE."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class BundleStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    RESERVED = "RESERVED"
    CLAIMED = "CLAIMED"
    PICKED_UP = "PICKED_UP"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class UrgencyLevel(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class DisruptionEventType(str, Enum):
    TRAIN_DELAY = "TRAIN_DELAY"
    VOLUNTEER_DELAY = "VOLUNTEER_DELAY"
    MISSED_PICKUP = "MISSED_PICKUP"
    ROAD_CLOSURE = "ROAD_CLOSURE"
    VEHICLE_BREAKDOWN = "VEHICLE_BREAKDOWN"
    INVENTORY_SHORTAGE = "INVENTORY_SHORTAGE"
    SHELTER_DEMAND_CHANGE = "SHELTER_DEMAND_CHANGE"
    MULTI_DISRUPTION = "MULTI_DISRUPTION"


class SolverStatus(str, Enum):
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"


class VerificationStatus(str, Enum):
    VALID = "VALID"
    VALID_WITH_WARNINGS = "VALID_WITH_WARNINGS"
    INVALID = "INVALID"


class DataProvenanceTag(str, Enum):
    LIVE_DATA = "LIVE_DATA"
    MANUALLY_ENTERED = "MANUALLY_ENTERED"
    VERIFIED_DATA = "VERIFIED_DATA"
    UNVERIFIED_DATA = "UNVERIFIED_DATA"
    STALE_DATA = "STALE_DATA"
    UNAVAILABLE_DATA = "UNAVAILABLE_DATA"
    ESTIMATED_DATA = "ESTIMATED_DATA"


class CampaignCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)
    region: str = Field(min_length=2, max_length=100)
    start_date: str = Field(alias="startDate")
    end_date: str = Field(alias="endDate")
    target_beneficiaries: int = Field(gt=0, alias="targetBeneficiaries")

    model_config = {"populate_by_name": True, "extra": "forbid"}


class ShelterCreateRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    name: str = Field(min_length=2, max_length=120)
    location: str = Field(min_length=2, max_length=160)
    lat: float = 28.6139
    lng: float = 77.2090
    beneficiaries: int = Field(gt=0)
    required_blankets: int = Field(ge=0, alias="requiredBlankets")
    current_stock: int = Field(ge=0, default=0, alias="currentStock")
    minimum_stock_level: int = Field(ge=0, default=10, alias="minimumStockLevel")
    urgency: UrgencyLevel = UrgencyLevel.HIGH
    accessibility_needs: str = Field(default="Standard", alias="accessibilityNeeds")
    deadline_minutes: int = Field(gt=0, default=180, alias="deadlineMinutes")
    contact_handle: str = Field(default="Shelter-Lead", alias="contactHandle")
    data_source: DataProvenanceTag = Field(
        default=DataProvenanceTag.MANUALLY_ENTERED, alias="dataSource"
    )

    model_config = {"populate_by_name": True}


class ShelterDemandUpdateRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    required_blankets: int = Field(ge=0, alias="requiredBlankets")
    current_stock: int = Field(ge=0, alias="currentStock")
    minimum_stock_level: int = Field(ge=0, default=10, alias="minimumStockLevel")
    urgency: UrgencyLevel = UrgencyLevel.HIGH
    deadline_minutes: int = Field(gt=0, default=180, alias="deadlineMinutes")
    expected_version: int = Field(ge=1, alias="expectedVersion")
    data_source: DataProvenanceTag = Field(
        default=DataProvenanceTag.VERIFIED_DATA, alias="dataSource"
    )

    model_config = {"populate_by_name": True}


class VolunteerCreateRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    name_handle: str = Field(min_length=2, max_length=80, alias="nameHandle")
    start_location: str = Field(min_length=2, max_length=120, alias="startLocation")
    transport_mode: Literal["TRAIN", "VAN", "BIKE", "FOOT"] = Field(
        default="TRAIN", alias="transportMode"
    )
    carrying_capacity: int = Field(gt=0, alias="carryingCapacity")
    max_trips_day: int = Field(gt=0, default=2, alias="maxTripsDay")
    availability_slots: list[int] = Field(
        default_factory=lambda: [0, 1, 2, 3], alias="availabilitySlots"
    )
    cognito_sub: str | None = Field(default=None, alias="cognitoSub")
    assigned_train_number: str | None = Field(default=None, max_length=8, alias="assignedTrainNumber")
    boarding_station_code: str | None = Field(default=None, max_length=12, alias="boardingStationCode")
    skills: list[str] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class CollectionCentreCreateRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    name: str = Field(min_length=2, max_length=120)
    location: str = Field(min_length=2, max_length=160)
    lat: float = 28.6139
    lng: float = 77.2090
    storage_capacity: int = Field(gt=0, default=1000, alias="storageCapacity")
    initial_blankets: int = Field(ge=0, default=0, alias="initialBlankets")
    operational_status: Literal["OPEN", "LIMITED", "CLOSED"] = Field(
        default="OPEN", alias="operationalStatus"
    )

    model_config = {"populate_by_name": True}


class InventoryReconcileRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    centre_id: str = Field(min_length=2, alias="centreId")
    damaged_delta: int = Field(ge=0, default=0, alias="damagedDelta")
    received_delta: int = Field(ge=0, default=0, alias="receivedDelta")
    delivered_delta: int = Field(ge=0, default=0, alias="deliveredDelta")
    expected_version: int = Field(ge=1, alias="expectedVersion")
    notes: str = Field(default="", max_length=300)

    model_config = {"populate_by_name": True}


class RouteCreateRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    centre_id: str = Field(min_length=2, alias="centreId")
    shelter_id: str = Field(min_length=2, alias="shelterId")
    vehicle_id: str = Field(min_length=2, max_length=64, default="veh-standard", alias="vehicleId")
    vehicle_capacity: int = Field(gt=0, default=120, alias="vehicleCapacity")
    travel_minutes: int = Field(gt=0, default=30, alias="travelMinutes")

    model_config = {"populate_by_name": True}


class BundleBatchCreateRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    centre_id: str = Field(min_length=2, alias="centreId")
    batch_label: str = Field(default="WinterBatch", alias="batchLabel")
    bundle_count: int = Field(ge=1, le=50, alias="bundleCount")
    blankets_per_bundle: int = Field(ge=1, le=500, alias="blanketsPerBundle")

    model_config = {"populate_by_name": True}


class ClaimAction(str, Enum):
    RESERVE = "RESERVE"
    CLAIM = "CLAIM"
    RELEASE = "RELEASE"
    PICK_UP = "PICK_UP"
    DELIVER = "DELIVER"
    CANCEL = "CANCEL"


class ClaimRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    bundle_id: str = Field(min_length=2, alias="bundleId")
    action: ClaimAction = ClaimAction.CLAIM
    expected_version: int = Field(ge=1, alias="expectedVersion")
    volunteer_id: str | None = Field(default=None, alias="volunteerId")

    model_config = {"populate_by_name": True}


class PlanGenerateRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    horizon_minutes: int = Field(ge=60, le=720, default=240, alias="horizonMinutes")
    strict_demand: bool = Field(default=False, alias="strictDemand")

    model_config = {"populate_by_name": True}


class ScenarioCreateRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    base_plan_id: str = Field(min_length=2, alias="basePlanId")
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=400)

    model_config = {"populate_by_name": True}


class DisruptionCreateRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    event_type: DisruptionEventType = Field(alias="eventType")
    affected_entity_id: str = Field(min_length=2, alias="affectedEntityId")
    severity: UrgencyLevel = UrgencyLevel.HIGH
    delay_minutes: int = Field(ge=0, le=720, default=45, alias="delayMinutes")
    source: Literal["OPERATOR_REPORTED", "RAILWAY_LIVE", "WHAT_IF_SIMULATION", "SIMULATED"] = (
        "OPERATOR_REPORTED"
    )
    trigger_live_recovery: bool = Field(default=False, alias="triggerLiveRecovery")

    model_config = {"populate_by_name": True}


class ScenarioSimulateRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    delay_minutes: int = Field(ge=0, le=360, default=45, alias="delayMinutes")
    unavailable_volunteer_ids: list[str] = Field(
        default_factory=list, alias="unavailableVolunteerIds"
    )
    disabled_route_ids: list[str] = Field(default_factory=list, alias="disabledRouteIds")
    extra_shelter_demand: dict[str, int] = Field(
        default_factory=dict, alias="extraShelterDemand"
    )
    centre_stock_delta: dict[str, int] = Field(default_factory=dict, alias="centreStockDelta")

    model_config = {"populate_by_name": True}


class RecoveryGenerateRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    plan_id: str = Field(min_length=2, alias="planId")
    disruption_id: str = Field(min_length=2, alias="disruptionId")

    model_config = {"populate_by_name": True}


class RecoveryVerifyRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    plan_id: str = Field(min_length=2, alias="planId")
    candidate_id: str = Field(min_length=2, alias="candidateId")

    model_config = {"populate_by_name": True}


class ApprovalApproveRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    plan_id: str = Field(min_length=2, alias="planId")
    selected_candidate_id: str = Field(min_length=2, alias="selectedCandidateId")
    comment: str = Field(default="", max_length=500)

    model_config = {"populate_by_name": True}


class ApprovalRejectRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    plan_id: str = Field(min_length=2, alias="planId")
    comment: str = Field(min_length=3, max_length=500)

    @field_validator("comment")
    @classmethod
    def non_blank_comment(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Rejection comment cannot be blank")
        return value.strip()

    model_config = {"populate_by_name": True}


class AssistantMessageRequest(BaseModel):
    campaign_id: str = Field(min_length=2, alias="campaignId")
    message: str = Field(min_length=1, max_length=1000)
    language: Literal["en", "hi"] = "en"

    model_config = {"populate_by_name": True}


def compute_shelter_shortage(required_blankets: int, current_stock: int) -> tuple[int, int]:
    """Return (shortage, overstock) per Shelter Management specification."""
    shortage = max(0, required_blankets - current_stock)
    overstock = max(0, current_stock - required_blankets)
    return shortage, overstock


def compute_shelter_priority_score(
    urgency: UrgencyLevel, shortage: int, deadline_minutes: int
) -> float:
    """Documented deterministic shelter priority score (higher = more urgent)."""
    urgency_weights = {
        UrgencyLevel.CRITICAL: 400.0,
        UrgencyLevel.HIGH: 300.0,
        UrgencyLevel.MEDIUM: 200.0,
        UrgencyLevel.LOW: 100.0,
    }
    deadline_factor = max(0.0, 240.0 - float(min(240, deadline_minutes))) * 0.5
    return round(urgency_weights[urgency] + float(shortage) + deadline_factor, 2)


def redact_sensitive_fields(item: dict[str, Any]) -> dict[str, Any]:
    """Strip taskToken and tokenHash from any item returned to API callers or AI."""
    return {
        k: v
        for k, v in item.items()
        if k not in {"taskToken", "tokenHash"}
    }
