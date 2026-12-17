"""Comprehensive tests for provider-independent Indian Railways integration (Section 6.13)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.functions.workflow_app import app as workflow_app
from backend.shared.config import Settings
from backend.shared.database import get_repository, reset_local_repository
from backend.shared.middleware import reset_rate_limiter, validate_outbound_url
from railway.models.schemas import (
    ConnectionEvaluateRequest,
    ConnectionFeasibilityStatus,
    DataCategory,
    FreshnessState,
    ProviderStatus,
    TimetableImportRequest,
)
from railway.providers.base import ProviderCapability, ProviderRateLimitError, ProviderUnavailableError
from railway.providers.loko import LokoProvider
from railway.providers.ntes_authorized import NTESAuthorizedProvider
from railway.providers.provider_registry import ProviderRegistry
from railway.providers.railcore import RailCoreProvider
from railway.services.connection_service import evaluate_connection_feasibility
from railway.services.data_quality import (
    classify_observation_freshness,
    detect_source_conflict,
    should_accept_newer_observation,
)
from railway.services.railway_service import RailwayService, reset_railway_cache
from railway.services.timetable_service import (
    import_reference_timetable,
    rollback_timetable_version,
)


def _coord_hdrs(tenant: str = "t-rail") -> dict[str, str]:
    return {"X-Local-User-Sub": "coord-rail", "X-Local-Tenant-Id": tenant, "X-Local-Roles": "OPERATIONS_ADMIN"}


def test_inactive_providers_report_honest_status_and_never_fabricate_live_data():
    """Without credentials/permissions, providers return CONFIGURED_NOT_ACTIVE / UNAVAILABLE / BLOCKED."""
    reset_local_repository()
    reset_rate_limiter()
    reset_railway_cache()

    client = TestClient(workflow_app)
    h_resp = client.get("/railway/providers/health", headers=_coord_hdrs())
    assert h_resp.status_code == 200
    providers = {p["providerId"]: p for p in h_resp.json()["data"]["providers"]}
    assert providers["railcore"]["status"] == ProviderStatus.CONFIGURED_NOT_ACTIVE.value
    assert providers["ntes_official"]["status"] == ProviderStatus.UNAVAILABLE.value
    assert providers["loko"]["status"] == ProviderStatus.BLOCKED_PERMISSION_REQUIRED.value

    live_resp = client.get("/railway/trains/12951/live?journeyDate=2026-12-17", headers=_coord_hdrs())
    assert live_resp.status_code == 200
    data = live_resp.json()["data"]
    assert data["operationalStatus"] == "UNAVAILABLE"
    assert data["provenance"]["freshness"] == FreshnessState.UNAVAILABLE.value
    assert "cannot be verified" in data["message"].lower()


def test_loko_prohibits_unauthorized_server_polling_and_ssrf_guard_blocks_private_hosts():
    loko = LokoProvider()
    with pytest.raises(ProviderUnavailableError) as exc:
        loko.search_trains("12951")
    assert exc.value.code == "BLOCKED_PERMISSION_REQUIRED"

    ntes = NTESAuthorizedProvider()
    with pytest.raises(ProviderUnavailableError) as nexc:
        ntes.get_train_running_status("12951", "2026-12-17")
    assert nexc.value.code == "OFFICIAL_PARTNER_REQUIRED"

    with pytest.raises(ValueError):
        validate_outbound_url("http://ir.railcore.tech/v1/trains/12951/live", {"ir.railcore.tech"})
    with pytest.raises(ValueError):
        validate_outbound_url("https://169.254.169.254/latest/meta-data", {"ir.railcore.tech"})
    with pytest.raises(ValueError):
        validate_outbound_url("https://127.0.0.1/admin", {"127.0.0.1"})


def test_railcore_live_parsing_freshness_monotonicity_and_conflict_detection():
    """Verify RailCore documented JSON parsing, freshness windows, monotonic precedence & conflict detection."""
    reset_local_repository()
    reset_railway_cache()
    now_ist = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    obs_fresh = now_ist.isoformat()
    obs_stale = (now_ist - timedelta(hours=2)).isoformat()

    live_payload = {
        "success": True,
        "data": {
            "train_number": "12723",
            "train_name": "Telangana Express",
            "run_date": "2026-12-17",
            "status": "RUNNING",
            "current_station_code": "BZA",
            "current_station_name": "Vijayawada Junction",
            "delay_minutes": 45,
            "last_updated_at": obs_fresh,
            "route": [
                {
                    "sequence": 1,
                    "station_code": "HYB",
                    "station_name": "Hyderabad Deccan",
                    "scheduled_departure": "2026-12-17T06:00:00+05:30",
                    "estimated_departure": "2026-12-17T06:45:00+05:30",
                    "departure_delay_minutes": 45,
                    "platform_number": "3",
                    "station_state": "DEPARTED",
                }
            ],
        },
    }
    stale_payload = {
        "success": True,
        "data": {
            **live_payload["data"],
            "delay_minutes": 10,
            "last_updated_at": obs_stale,
        },
    }

    active_settings = Settings(
        WINTERWISE_ENV="local",
        ENABLE_RAILWAY_LIVE=True,
        RAILCORE_API_KEY="rc_test_secret_key_placeholder",
    )

    with (
        patch("railway.providers.railcore.get_settings", return_value=active_settings),
        patch("railway.providers.provider_registry.get_settings", return_value=active_settings),
        patch("railway.providers.base.validate_outbound_url", return_value="https://ir.railcore.tech/v1/trains/12723/live"),
        patch.object(
            RailCoreProvider,
            "_http_request",
            return_value={"status_code": 200, "body": live_payload},
        ),
    ):
        svc = RailwayService()
        repo = get_repository()
        res = svc.get_train_running_status(repo, "t-rc", "12723", "2026-12-17")
        assert res.provenance.freshness == FreshnessState.LIVE
        assert res.delay_minutes == 45
        assert res.provenance.source_observation_at_ist is not None

        # Verify monotonic precedence rejects older stale payload
        assert not should_accept_newer_observation(
            res.provenance.source_observation_at_utc,
            obs_stale,
        )

    # Freshness classification checks
    assert (
        classify_observation_freshness(obs_stale, DataCategory.LIVE_STATUS, settings=active_settings)
        == FreshnessState.STALE
    )
    assert (
        classify_observation_freshness(None, DataCategory.LIVE_STATUS, settings=active_settings)
        == FreshnessState.UNKNOWN
    )

    # Conflicting source detection (cancellation disagreement)
    with (
        patch("railway.providers.railcore.get_settings", return_value=active_settings),
        patch("railway.providers.base.validate_outbound_url", return_value="https://ir.railcore.tech/v1/trains/12723/live"),
        patch.object(
            RailCoreProvider,
            "_http_request",
            return_value={
                "status_code": 200,
                "body": {**stale_payload, "data": {**stale_payload["data"], "status": "CANCELLED"}},
            },
        ),
    ):
        other = RailCoreProvider().get_train_running_status("12723", "2026-12-17")
        conflicted = detect_source_conflict(res, other)
        assert conflicted.provenance.freshness == FreshnessState.CONFLICTING


def test_provider_errors_circuit_breaker_and_authorized_failover():
    active_settings = Settings(
        WINTERWISE_ENV="local",
        ENABLE_RAILWAY_LIVE=True,
        RAILCORE_API_KEY="rc_test_secret_key_placeholder",
    )
    rc = RailCoreProvider()
    with (
        patch("railway.providers.railcore.get_settings", return_value=active_settings),
        patch("railway.providers.base.get_settings", return_value=active_settings),
        patch("railway.providers.base.validate_outbound_url", return_value="https://ir.railcore.tech/v1/trains/12951/live"),
    ):
        with patch("httpx.Client.request", side_effect=httpx.TimeoutException("read timeout")):
            with pytest.raises(ProviderUnavailableError):
                rc.get_train_running_status("12951", "2026-12-17")
            # 3 failures open circuit breaker
            with pytest.raises(ProviderUnavailableError):
                rc.get_train_running_status("12951", "2026-12-17")
            assert rc._breaker.is_open()

        rc._breaker.record_success()
        rate_resp = httpx.Response(429, headers={"X-RailCore-Credits-Remaining": "0"}, text="rate limited")
        with patch("httpx.Client.request", return_value=rate_resp):
            with pytest.raises(ProviderRateLimitError):
                rc.get_train_running_status("12951", "2026-12-17")
            assert rc.quota_remaining == 0

    # Unauthorized Loko cannot be selected by failover
    reg = ProviderRegistry([LokoProvider(), NTESAuthorizedProvider()])
    with pytest.raises(ProviderUnavailableError):
        reg.execute_with_failover(
            ProviderCapability.ROUTE_SEARCH,
            lambda p: p.search_trains_between_stations("NDLS", "HWH"),
        )


def test_reference_timetable_import_validation_rollback_and_connection_feasibility():
    reset_local_repository()
    reset_rate_limiter()
    reset_railway_cache()
    client = TestClient(workflow_app)

    good_csv = (
        "Train No,Train Name,SEQ,Station Code,Station Name,Arrival time,"
        "Departure Time,Distance,Source Station,Destination Station\n"
        "12951,Mumbai Tejas Rajdhani,1,MMCT,Mumbai Central,00:00,17:00,0,MMCT,NDLS\n"
        "12951,Mumbai Tejas Rajdhani,2,NDLS,New Delhi,08:32,08:32,1386,MMCT,NDLS\n"
        "12302,Howrah Rajdhani,1,NDLS,New Delhi,16:50,16:50,0,NDLS,HWH\n"
        "12302,Howrah Rajdhani,2,HWH,Howrah Jn,09:55,09:55,1449,NDLS,HWH\n"
    )
    bad_csv = (
        "Train No,Train Name,SEQ,Station Code,Station Name,Arrival time,Departure Time,Distance\n"
        "BAD,Broken,1,NDLS,New Delhi,99:99,16:50,-10\n"
    )

    # Validation rejects malformed timetable rows
    bad_resp = client.post(
        "/railway/reference/timetables/import",
        headers=_coord_hdrs(),
        json={
            "publisher": "OGD India",
            "title": "Invalid Timetable",
            "sourceUrl": "https://data.gov.in/catalog/indian-railways-train-time-table",
            "licence": "OGDL-India",
            "publicationDate": "2024-01-01",
            "datasetVersion": "v-bad",
            "csvContent": bad_csv,
        },
    )
    assert bad_resp.status_code == 422

    # Valid OGDL reference timetable import succeeds and stays strictly labelled REFERENCE
    ok_resp = client.post(
        "/railway/reference/timetables/import",
        headers=_coord_hdrs(),
        json={
            "publisher": "OGD India (data.gov.in)",
            "title": "Indian Railways Time Table",
            "sourceUrl": "https://data.gov.in/catalog/indian-railways-train-time-table",
            "licence": "OGDL-India",
            "publicationDate": "2024-01-01",
            "effectiveDate": "2024-01-01",
            "datasetVersion": "ogdl-2024-v1",
            "csvContent": good_csv,
        },
    )
    assert ok_resp.status_code == 201
    assert ok_resp.json()["data"]["trainCount"] == 2

    sched_resp = client.get("/railway/trains/12951/schedule", headers=_coord_hdrs())
    assert sched_resp.status_code == 200
    assert sched_resp.json()["data"]["provenance"]["dataCategory"] == "REFERENCE"

    # Rollback test across two versions
    repo = get_repository()
    import_reference_timetable(
        repo,
        "t-rail",
        "coord-rail",
        TimetableImportRequest(
            publisher="OGD",
            title="Update",
            sourceUrl="https://data.gov.in/test",
            licence="OGDL-India",
            publicationDate="2025-01-01",
            datasetVersion="ogdl-2025-v2",
            csvContent=good_csv,
        ),
    )
    rb = rollback_timetable_version(repo, "t-rail", "ogdl-2024-v1", "coord-rail")
    assert rb["activeVersion"] == "ogdl-2024-v1"

    # Connection feasibility across midnight with missing live data -> UNKNOWN_DUE_TO_STALE_OR_MISSING_DATA
    conn_req = ConnectionEvaluateRequest(
        leg1TrainNumber="12951",
        leg2TrainNumber="12302",
        transferStationCode="NDLS",
        leg1JourneyDate="2026-12-17",
        leg2JourneyDate="2026-12-18",
        leg1ScheduledArrivalIst="2026-12-18T08:32:00+05:30",
        leg2ScheduledDepartureIst="2026-12-18T09:30:00+05:30",
        minTransferBufferMinutes=30,
    )
    conn_unknown = evaluate_connection_feasibility(conn_req, leg1_live=None, leg2_live=None)
    assert conn_unknown.status == ConnectionFeasibilityStatus.UNKNOWN_DUE_TO_STALE_OR_MISSING_DATA
    assert conn_unknown.scheduled_buffer_minutes == 58

    # Tight inter-station connection -> NOT_FEASIBLE
    conn_tight = evaluate_connection_feasibility(
        ConnectionEvaluateRequest(
            leg1TrainNumber="12951",
            leg2TrainNumber="12302",
            transferStationCode="NDLS",
            leg1JourneyDate="2026-12-17",
            leg1ScheduledArrivalIst="2026-12-18T08:32:00+05:30",
            leg2ScheduledDepartureIst="2026-12-18T09:05:00+05:30",
            minTransferBufferMinutes=30,
            differentStationTransfer=True,
            stationTransferMinutes=25,
        )
    )
    assert conn_tight.status == ConnectionFeasibilityStatus.NOT_FEASIBLE
