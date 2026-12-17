"""Data freshness, timezone conversion (Asia/Kolkata <-> UTC), monotonic precedence & conflicts."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from backend.shared.config import Settings, get_settings
from railway.models.schemas import (
    DataCategory,
    FreshnessState,
    ProvenanceMetadata,
    TrainLiveStatusResult,
    VerificationState,
)

IST = ZoneInfo("Asia/Kolkata")


def to_utc_and_ist(iso_ts: str | None) -> tuple[str | None, str | None, datetime | None]:
    """Parse an ISO-8601 timestamp (defaulting naive timestamps to Asia/Kolkata) into UTC and IST ISO."""
    if not iso_ts:
        return None, None, None
    cleaned = iso_ts.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError:
        return None, None, None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    utc_dt = dt.astimezone(timezone.utc)
    ist_dt = dt.astimezone(IST)
    return utc_dt.isoformat(), ist_dt.isoformat(), utc_dt


def now_utc_and_ist() -> tuple[str, str, datetime]:
    now_utc = datetime.now(timezone.utc)
    return now_utc.isoformat(), now_utc.astimezone(IST).isoformat(), now_utc


def classify_observation_freshness(
    source_observation_ts: str | None,
    data_category: DataCategory,
    provider_available: bool = True,
    capable: bool = True,
    has_validation_errors: bool = False,
    now_utc: datetime | None = None,
    settings: Settings | None = None,
) -> FreshnessState:
    """
    Classify railway data freshness strictly.
    Never returns LIVE unless source_observation_ts exists, parses cleanly,
    passes validation, and age <= live threshold.
    """
    if not capable:
        return FreshnessState.NOT_SUPPORTED
    if not provider_available:
        return FreshnessState.UNAVAILABLE
    if has_validation_errors:
        return FreshnessState.UNKNOWN
    if data_category in {DataCategory.REFERENCE, DataCategory.SCHEDULE, DataCategory.HISTORICAL}:
        return FreshnessState.UNKNOWN if not source_observation_ts else FreshnessState.RECENT

    if not source_observation_ts:
        return FreshnessState.UNKNOWN
    _, _, obs_dt = to_utc_and_ist(source_observation_ts)
    if obs_dt is None:
        return FreshnessState.UNKNOWN

    cfg = settings or get_settings()
    ref_now = now_utc or datetime.now(timezone.utc)
    age_seconds = (ref_now - obs_dt).total_seconds()
    # Future clock skew > 120s is treated suspiciously as UNKNOWN
    if age_seconds < -120:
        return FreshnessState.UNKNOWN
    if age_seconds <= cfg.railway_live_freshness_seconds:
        return FreshnessState.LIVE
    if age_seconds <= cfg.railway_recent_freshness_seconds:
        return FreshnessState.RECENT
    return FreshnessState.STALE


def should_accept_newer_observation(
    existing_obs_utc: str | None,
    incoming_obs_utc: str | None,
) -> bool:
    """Prevent an older observation from overwriting a newer valid observation."""
    if not existing_obs_utc:
        return True
    if not incoming_obs_utc:
        return False
    _, _, cur_dt = to_utc_and_ist(existing_obs_utc)
    _, _, new_dt = to_utc_and_ist(incoming_obs_utc)
    if cur_dt is None:
        return True
    if new_dt is None:
        return False
    return new_dt >= cur_dt


def detect_source_conflict(
    obs_a: TrainLiveStatusResult,
    obs_b: TrainLiveStatusResult,
    delay_tolerance_minutes: int = 15,
) -> TrainLiveStatusResult:
    """
    Detect irreconcilable disagreements between two credible railway observations
    (e.g., cancelled vs running, or delay diverging beyond tolerance) without hiding conflict.
    """
    conflict_reasons: list[str] = []
    if obs_a.cancelled != obs_b.cancelled:
        conflict_reasons.append(
            f"Cancellation disagreement: {obs_a.provenance.provider_id}={obs_a.cancelled} vs "
            f"{obs_b.provenance.provider_id}={obs_b.cancelled}"
        )
    if obs_a.delay_minutes is not None and obs_b.delay_minutes is not None:
        if abs(obs_a.delay_minutes - obs_b.delay_minutes) > delay_tolerance_minutes:
            conflict_reasons.append(
                f"Delay disagreement: {obs_a.delay_minutes}m vs {obs_b.delay_minutes}m"
            )
    if not conflict_reasons:
        # Prefer newer valid observation
        if should_accept_newer_observation(
            obs_a.provenance.source_observation_at_utc,
            obs_b.provenance.source_observation_at_utc,
        ):
            return obs_b
        return obs_a

    # Preserve primary payload but mark CONFLICTING with preserved conflict warnings
    merged_prov = ProvenanceMetadata(
        **obs_a.provenance.model_dump(),
    )
    merged_prov.freshness = FreshnessState.CONFLICTING
    merged_prov.verification_state = VerificationState.CONFLICTING
    merged_prov.warnings = [*merged_prov.warnings, *conflict_reasons]
    out = obs_a.model_copy(update={"provenance": merged_prov})
    return out
