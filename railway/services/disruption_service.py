"""Deduplicated railway disruption detector linked to operational journeys."""

from __future__ import annotations

import hashlib
from typing import Any

from backend.shared.database import ConditionalCheckFailedError, Repository
from backend.shared.events import get_event_bus
from railway.models.schemas import FreshnessState, TrainLiveStatusResult
from railway.services.data_quality import now_utc_and_ist


def detect_and_record_train_disruption(
    repo: Repository,
    tenant_id: str,
    campaign_id: str | None,
    status: TrainLiveStatusResult,
    delay_threshold_minutes: int = 20,
) -> dict[str, Any] | None:
    """
    Evaluate a verified TrainLiveStatusResult for operational disruption (cancellation, diversion,
    or delay >= delay_threshold_minutes). Deduplicates identical signals in DynamoDB.
    """
    if status.provenance.freshness not in {FreshnessState.LIVE, FreshnessState.RECENT}:
        return None

    disr_type: str | None = None
    severity = "HIGH"
    delay = status.delay_minutes or 0
    if status.cancelled:
        disr_type = "TRAIN_CANCELLATION"
        severity = "CRITICAL"
    elif status.diverted:
        disr_type = "TRAIN_DIVERSION"
        severity = "CRITICAL"
    elif delay >= delay_threshold_minutes:
        disr_type = "TRAIN_DELAY"
        severity = "CRITICAL" if delay >= 60 else "HIGH"

    if not disr_type:
        return None

    bucket = (delay // 15) * 15
    fp_raw = f"{status.train_number}:{status.journey_date}:{disr_type}:{bucket}:{status.cancelled}:{status.diverted}"
    fp = hashlib.sha256(fp_raw.encode("utf-8")).hexdigest()[:16]

    pk = f"TENANT#{tenant_id}#RAILWAY#DISRUPTIONS"
    sk = f"RAIL_DISR#{status.train_number}#{status.journey_date}#{fp}"
    ret_utc, _, _ = now_utc_and_ist()

    affected_vols: list[str] = []
    if campaign_id:
        vols, _ = repo.query(f"TENANT#{tenant_id}#CAMP#{campaign_id}#TYPE#VOL", index_name="GSI1")
        affected_vols = [
            v["volunteerId"] for v in vols if str(v.get("assignedTrainNumber") or "") == status.train_number
        ]

    item = {
        "PK": pk,
        "SK": sk,
        "GSI1PK": f"TENANT#{tenant_id}#CAMP#{campaign_id or 'GLOBAL'}#TYPE#RAIL_DISR",
        "GSI1SK": f"DETECTED#{ret_utc}#{fp}",
        "entityType": "RAILWAY_DISRUPTION",
        "disruptionKey": fp,
        "tenantId": tenant_id,
        "campaignId": campaign_id,
        "trainNumber": status.train_number,
        "journeyDate": status.journey_date,
        "disruptionType": disr_type,
        "severity": severity,
        "delayMinutes": delay,
        "source": "RAILWAY_LIVE",
        "providerId": status.provenance.provider_id,
        "sourceObservationAtUtc": status.provenance.source_observation_at_utc,
        "detectedAtUtc": ret_utc,
        "affectedVolunteerIds": affected_vols,
    }
    try:
        repo.put_item(item, condition_expression="attribute_not_exists(PK) AND attribute_not_exists(SK)")
    except ConditionalCheckFailedError:
        return {"deduplicated": True, **item}

    get_event_bus().publish(
        source="winterwise.railway",
        detail_type="RailwayDisruptionDetected",
        detail={k: v for k, v in item.items() if k not in {"PK", "SK", "GSI1PK", "GSI1SK"}},
    )
    return {"deduplicated": False, **item}


def list_recorded_rail_disruptions(
    repo: Repository, tenant_id: str, campaign_id: str | None = None
) -> list[dict[str, Any]]:
    if campaign_id:
        items, _ = repo.query(
            f"TENANT#{tenant_id}#CAMP#{campaign_id}#TYPE#RAIL_DISR",
            index_name="GSI1",
            scan_forward=False,
        )
        return items
    items, _ = repo.query(f"TENANT#{tenant_id}#RAILWAY#DISRUPTIONS", sk_prefix="RAIL_DISR#", scan_forward=False)
    return items
