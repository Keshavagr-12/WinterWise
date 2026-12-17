"""Deterministic two-leg Indian Railways connection feasibility evaluator."""

from __future__ import annotations

from datetime import timedelta

from backend.shared.config import get_settings
from backend.shared.errors import ValidationDomainError
from railway.models.schemas import (
    ConnectionEvaluateRequest,
    ConnectionFeasibilityResult,
    ConnectionFeasibilityStatus,
    FreshnessState,
    RouteTrainSummary,
    TrainLiveStatusResult,
)
from railway.services.data_quality import now_utc_and_ist, to_utc_and_ist


def evaluate_connection_feasibility(
    req: ConnectionEvaluateRequest,
    leg1_live: TrainLiveStatusResult | None = None,
    leg2_live: TrainLiveStatusResult | None = None,
    alternatives: list[RouteTrainSummary] | None = None,
) -> ConnectionFeasibilityResult:
    """
    Evaluate two-leg transfer feasibility using Asia/Kolkata service timestamps,
    configurable transfer buffer, station-transfer penalty, and data freshness.
    Never fabricates statistical probabilities; provides explicit deterministic categories.
    """
    cfg = get_settings()
    min_buf = (
        req.min_transfer_buffer_minutes
        if req.min_transfer_buffer_minutes is not None
        else cfg.railway_min_transfer_buffer_minutes
    )
    required_buf = min_buf + (req.station_transfer_minutes if req.different_station_transfer else 0)

    _, _, leg1_sched_utc = to_utc_and_ist(req.leg1_scheduled_arrival_ist)
    _, _, leg2_sched_utc = to_utc_and_ist(req.leg2_scheduled_departure_ist)
    if leg1_sched_utc is None or leg2_sched_utc is None:
        raise ValidationDomainError("Invalid ISO-8601 IST arrival/departure timestamps for connection")

    sched_buf_min = int((leg2_sched_utc - leg1_sched_utc).total_seconds() // 60)

    leg1_fresh = leg1_live.provenance.freshness if leg1_live else FreshnessState.UNAVAILABLE
    leg2_fresh = leg2_live.provenance.freshness if leg2_live else FreshnessState.UNAVAILABLE
    leg1_delay = leg1_live.delay_minutes if leg1_live else None
    leg2_delay = leg2_live.delay_minutes if leg2_live else None

    ret_utc, _, _ = now_utc_and_ist()
    limitations: list[str] = [
        "Rule-based deterministic evaluation only; no fabricated missed-connection percentage is calculated."
    ]
    if req.different_station_transfer:
        limitations.append(
            f"Includes inter-station transfer allowance (+{req.station_transfer_minutes}m) "
            f"at {req.transfer_station_code}."
        )

    # Hard infeasibility checks: cancelled leg or negative scheduled buffer
    if (leg1_live and leg1_live.cancelled) or (leg2_live and leg2_live.cancelled):
        return ConnectionFeasibilityResult(
            status=ConnectionFeasibilityStatus.NOT_FEASIBLE,
            leg1TrainNumber=req.leg1_train_number,
            leg2TrainNumber=req.leg2_train_number,
            transferStationCode=req.transfer_station_code.upper(),
            scheduledBufferMinutes=sched_buf_min,
            effectiveBufferMinutes=None,
            requiredMinimumBufferMinutes=required_buf,
            riskCategory="CRITICAL",
            limitations=[*limitations, "At least one train leg is reported CANCELLED."],
            leg1Freshness=leg1_fresh,
            leg2Freshness=leg2_fresh,
            leg1DelayMinutes=leg1_delay,
            leg2DelayMinutes=leg2_delay,
            alternativeTrains=alternatives or [],
            evaluatedAtUtc=ret_utc,
        )

    if sched_buf_min < required_buf:
        return ConnectionFeasibilityResult(
            status=ConnectionFeasibilityStatus.NOT_FEASIBLE,
            leg1TrainNumber=req.leg1_train_number,
            leg2TrainNumber=req.leg2_train_number,
            transferStationCode=req.transfer_station_code.upper(),
            scheduledBufferMinutes=sched_buf_min,
            effectiveBufferMinutes=sched_buf_min,
            requiredMinimumBufferMinutes=required_buf,
            riskCategory="CRITICAL",
            limitations=[
                *limitations,
                f"Scheduled transfer buffer ({sched_buf_min}m) is below minimum required ({required_buf}m).",
            ],
            leg1Freshness=leg1_fresh,
            leg2Freshness=leg2_fresh,
            leg1DelayMinutes=leg1_delay,
            leg2DelayMinutes=leg2_delay,
            alternativeTrains=alternatives or [],
            evaluatedAtUtc=ret_utc,
        )

    # Live/recent delay adjustment when trusted observations exist for leg1
    usable_live = {FreshnessState.LIVE, FreshnessState.RECENT}
    if leg1_live is None or leg1_fresh not in usable_live or leg1_delay is None:
        limitations.append(
            f"Live arrival status for train {req.leg1_train_number} is {leg1_fresh.value}; "
            "scheduled timetable feasibility does not guarantee a live connection."
        )
        return ConnectionFeasibilityResult(
            status=ConnectionFeasibilityStatus.UNKNOWN_DUE_TO_STALE_OR_MISSING_DATA,
            leg1TrainNumber=req.leg1_train_number,
            leg2TrainNumber=req.leg2_train_number,
            transferStationCode=req.transfer_station_code.upper(),
            scheduledBufferMinutes=sched_buf_min,
            effectiveBufferMinutes=None,
            requiredMinimumBufferMinutes=required_buf,
            riskCategory="UNKNOWN",
            limitations=limitations,
            leg1Freshness=leg1_fresh,
            leg2Freshness=leg2_fresh,
            leg1DelayMinutes=leg1_delay,
            leg2DelayMinutes=leg2_delay,
            alternativeTrains=alternatives or [],
            evaluatedAtUtc=ret_utc,
        )

    exp_leg1_arr = leg1_sched_utc + timedelta(minutes=leg1_delay)
    exp_leg2_dep = leg2_sched_utc + timedelta(minutes=leg2_delay or 0)
    effective_buf = int((exp_leg2_dep - exp_leg1_arr).total_seconds() // 60)

    if effective_buf < required_buf:
        status = ConnectionFeasibilityStatus.NOT_FEASIBLE
        risk = "CRITICAL"
    elif effective_buf < required_buf + 20:
        status = ConnectionFeasibilityStatus.AT_RISK
        risk = "HIGH"
    else:
        status = ConnectionFeasibilityStatus.CURRENTLY_FEASIBLE_BASED_ON_AVAILABLE_DATA
        risk = "LOW" if leg2_fresh in usable_live else "MODERATE"
        if leg2_fresh not in usable_live:
            limitations.append(
                f"Leg 2 ({req.leg2_train_number}) live feed is {leg2_fresh.value}; departure assumed on schedule."
            )

    return ConnectionFeasibilityResult(
        status=status,
        leg1TrainNumber=req.leg1_train_number,
        leg2TrainNumber=req.leg2_train_number,
        transferStationCode=req.transfer_station_code.upper(),
        scheduledBufferMinutes=sched_buf_min,
        effectiveBufferMinutes=effective_buf,
        requiredMinimumBufferMinutes=required_buf,
        riskCategory=risk,
        limitations=limitations,
        leg1Freshness=leg1_fresh,
        leg2Freshness=leg2_fresh,
        leg1DelayMinutes=leg1_delay,
        leg2DelayMinutes=leg2_delay,
        alternativeTrains=alternatives or [],
        evaluatedAtUtc=ret_utc,
    )
