"""Controlled administrator import, validation, versioning, and rollback for reference timetables."""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timezone
from typing import Any

from backend.shared.database import Repository
from backend.shared.errors import NotFoundError, ValidationDomainError
from railway.models.schemas import (
    DataCategory,
    FreshnessState,
    ProvenanceMetadata,
    RouteSearchResult,
    RouteTrainSummary,
    StationInfo,
    TimetableImportRequest,
    TrainRouteStop,
    TrainScheduleResult,
    VerificationState,
)
from railway.services.data_quality import IST, now_utc_and_ist

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$")
_TRAIN_RE = re.compile(r"^\d{4,5}$")
_STATION_RE = re.compile(r"^[A-Z0-9]{1,10}$")


def _norm_time(val: str | None) -> str | None:
    if not val:
        return None
    s = val.strip()
    if s in {"", "--", "NA", "00:00:00", "Source", "Destination"}:
        return s if s in {"00:00:00"} else None
    if len(s) == 4 and s[1] == ":":
        s = "0" + s
    if _TIME_RE.match(s):
        return s[:5]
    return "__INVALID__"


def import_reference_timetable(
    repo: Repository,
    tenant_id: str,
    actor_sub: str,
    req: TimetableImportRequest,
) -> dict[str, Any]:
    """
    Validate and store an administrator-imported reference timetable (e.g. data.gov.in OGDL CSV).
    Validates train numbers, station codes, sequence order, times, duplicates, and negative distances.
    """
    reader = csv.DictReader(io.StringIO(req.csv_content.strip()))
    if not reader.fieldnames:
        raise ValidationDomainError("Timetable CSV header is missing")

    trains: dict[str, dict[str, Any]] = {}
    stations: dict[str, StationInfo] = {}
    seen_keys: set[tuple[str, int]] = set()
    validation_errors: list[str] = []

    for row_num, raw_row in enumerate(reader, start=2):
        row = {str(k).strip().lower(): (v or "").strip() for k, v in raw_row.items() if k}
        train_no = (
            row.get("train_number") or row.get("train no") or row.get("train_no") or row.get("trainno") or ""
        ).strip()
        train_name = (
            row.get("train_name") or row.get("train name") or row.get("trainname") or f"Train {train_no}"
        ).strip()
        st_code = (
            row.get("station_code") or row.get("station code") or row.get("stationcode") or ""
        ).strip().upper()
        st_name = (
            row.get("station_name") or row.get("station name") or row.get("stationname") or st_code
        ).strip()
        seq_raw = row.get("sequence") or row.get("seq") or row.get("stop_number") or ""
        arr_raw = row.get("scheduled_arrival") or row.get("arrival time") or row.get("arrival") or ""
        dep_raw = row.get("scheduled_departure") or row.get("departure time") or row.get("departure") or ""
        dist_raw = row.get("distance") or row.get("distance_km") or ""

        if not _TRAIN_RE.match(train_no):
            validation_errors.append(f"Row {row_num}: invalid train number '{train_no}'")
            continue
        if not _STATION_RE.match(st_code):
            validation_errors.append(f"Row {row_num}: invalid station code '{st_code}'")
            continue
        try:
            seq = int(seq_raw)
            if seq < 1:
                raise ValueError
        except ValueError:
            validation_errors.append(f"Row {row_num}: invalid stop sequence '{seq_raw}'")
            continue

        if (train_no, seq) in seen_keys:
            validation_errors.append(f"Row {row_num}: duplicate train/sequence ({train_no}, {seq})")
            continue
        seen_keys.add((train_no, seq))

        arr = _norm_time(arr_raw)
        dep = _norm_time(dep_raw)
        if arr == "__INVALID__" or dep == "__INVALID__":
            validation_errors.append(f"Row {row_num}: invalid HH:MM time '{arr_raw}' / '{dep_raw}'")
            continue

        dist: float | None = None
        if dist_raw:
            try:
                dist = float(dist_raw)
                if dist < 0:
                    validation_errors.append(f"Row {row_num}: negative distance {dist}")
                    continue
            except ValueError:
                validation_errors.append(f"Row {row_num}: invalid distance '{dist_raw}'")
                continue

        stations.setdefault(st_code, StationInfo(stationCode=st_code, stationName=st_name))
        tr = trains.setdefault(
            train_no,
            {
                "trainNumber": train_no,
                "trainName": train_name,
                "sourceStationCode": row.get("source_station") or row.get("source station") or "",
                "destinationStationCode": row.get("destination_station") or row.get("destination station") or "",
                "operatingDays": [d.strip() for d in (row.get("operating_days") or "").split(",") if d.strip()],
                "stops": [],
            },
        )
        tr["stops"].append(
            TrainRouteStop(
                sequence=seq,
                stationCode=st_code,
                stationName=st_name,
                distanceKm=dist,
                scheduledArrival=arr,
                scheduledDeparture=dep,
            ).model_dump(by_alias=True)
        )

    if validation_errors:
        raise ValidationDomainError(
            f"Timetable validation failed with {len(validation_errors)} error(s): "
            + "; ".join(validation_errors[:5])
        )
    if not trains:
        raise ValidationDomainError("No valid train schedule rows found in uploaded CSV")

    # Sort each train's stops monotonically and verify distance monotonicity when provided
    for tr in trains.values():
        tr["stops"].sort(key=lambda s: s["sequence"])
        if not tr["sourceStationCode"] and tr["stops"]:
            tr["sourceStationCode"] = tr["stops"][0]["stationCode"]
        if not tr["destinationStationCode"] and tr["stops"]:
            tr["destinationStationCode"] = tr["stops"][-1]["stationCode"]
        prev_d = -1.0
        for s in tr["stops"]:
            if s.get("distanceKm") is not None:
                if float(s["distanceKm"]) < prev_d:
                    raise ValidationDomainError(
                        f"Train {tr['trainNumber']} distance decreases at stop {s['stationCode']}"
                    )
                prev_d = float(s["distanceKm"])

    ret_utc, _, _ = now_utc_and_ist()
    warnings: list[str] = ["REFERENCE_ONLY: Static timetable data is never live running status."]
    try:
        pub_dt = datetime.fromisoformat(req.publication_date).replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - pub_dt).days > 180:
            warnings.append(
                f"Dataset publication date ({req.publication_date}) is over 180 days old; verify effective schedule."
            )
    except ValueError:
        warnings.append("Publication date not in ISO YYYY-MM-DD format.")

    pk = f"TENANT#{tenant_id}#RAILWAY#TIMETABLE"
    item = {
        "PK": pk,
        "SK": f"VERSION#{req.dataset_version}",
        "entityType": "RAILWAY_TIMETABLE_DATASET",
        "tenantId": tenant_id,
        "datasetVersion": req.dataset_version,
        "publisher": req.publisher,
        "title": req.title,
        "sourceUrl": req.source_url,
        "licence": req.licence,
        "publicationDate": req.publication_date,
        "effectiveDate": req.effective_date or req.publication_date,
        "importedAtUtc": ret_utc,
        "importedBy": actor_sub,
        "trainCount": len(trains),
        "stationCount": len(stations),
        "warnings": warnings,
        "trains": trains,
        "stations": {k: v.model_dump(by_alias=True) for k, v in stations.items()},
    }
    repo.put_item(item, condition_expression="attribute_not_exists(PK) AND attribute_not_exists(SK)")
    repo.put_item(
        {
            "PK": pk,
            "SK": "ACTIVE",
            "entityType": "RAILWAY_TIMETABLE_ACTIVE_REF",
            "activeVersion": req.dataset_version,
            "updatedAtUtc": ret_utc,
            "updatedBy": actor_sub,
        }
    )
    return {
        "datasetVersion": req.dataset_version,
        "publisher": req.publisher,
        "title": req.title,
        "licence": req.licence,
        "effectiveDate": item["effectiveDate"],
        "trainCount": len(trains),
        "stationCount": len(stations),
        "warnings": warnings,
        "importedAtUtc": ret_utc,
    }


def list_timetable_versions(repo: Repository, tenant_id: str) -> dict[str, Any]:
    pk = f"TENANT#{tenant_id}#RAILWAY#TIMETABLE"
    active = repo.get_item(pk, "ACTIVE")
    items, _ = repo.query(pk, sk_prefix="VERSION#")
    versions = [
        {
            "datasetVersion": i["datasetVersion"],
            "publisher": i["publisher"],
            "title": i["title"],
            "licence": i["licence"],
            "publicationDate": i["publicationDate"],
            "effectiveDate": i.get("effectiveDate"),
            "trainCount": i["trainCount"],
            "stationCount": i["stationCount"],
            "warnings": i.get("warnings", []),
            "importedAtUtc": i["importedAtUtc"],
        }
        for i in items
    ]
    return {"activeVersion": active["activeVersion"] if active else None, "versions": versions}


def rollback_timetable_version(
    repo: Repository, tenant_id: str, target_version: str, actor_sub: str
) -> dict[str, Any]:
    pk = f"TENANT#{tenant_id}#RAILWAY#TIMETABLE"
    ds = repo.get_item(pk, f"VERSION#{target_version}")
    if ds is None:
        raise NotFoundError(f"Timetable version '{target_version}' not found")
    ret_utc, _, _ = now_utc_and_ist()
    repo.put_item(
        {
            "PK": pk,
            "SK": "ACTIVE",
            "entityType": "RAILWAY_TIMETABLE_ACTIVE_REF",
            "activeVersion": target_version,
            "updatedAtUtc": ret_utc,
            "updatedBy": actor_sub,
        }
    )
    return {"activeVersion": target_version, "rolledBackAtUtc": ret_utc}


def _active_dataset(repo: Repository, tenant_id: str) -> dict[str, Any] | None:
    pk = f"TENANT#{tenant_id}#RAILWAY#TIMETABLE"
    active = repo.get_item(pk, "ACTIVE")
    if not active:
        return None
    return repo.get_item(pk, f"VERSION#{active['activeVersion']}")


def _build_reference_provenance(ds: dict[str, Any]) -> ProvenanceMetadata:
    ret_utc, ret_ist, _ = now_utc_and_ist()
    return ProvenanceMetadata(
        providerId="reference_timetable",
        providerName=f"{ds['publisher']} ({ds['title']})",
        isOfficial=False,
        dataCategory=DataCategory.REFERENCE,
        freshness=FreshnessState.UNKNOWN,
        verificationState=VerificationState.UNVERIFIED,
        sourceObservationAtUtc=None,
        sourceObservationAtIst=None,
        retrievedAtUtc=ret_utc,
        retrievedAtIst=ret_ist,
        sourceTimezone=str(IST),
        datasetVersion=ds["datasetVersion"],
        effectiveDate=ds.get("effectiveDate") or ds.get("publicationDate"),
        licence=ds.get("licence"),
        warnings=ds.get("warnings", []),
    )


def get_reference_train_schedule(
    repo: Repository, tenant_id: str, train_number: str
) -> TrainScheduleResult | None:
    ds = _active_dataset(repo, tenant_id)
    if not ds:
        return None
    tr = ds.get("trains", {}).get(train_number.strip())
    if not tr:
        return None
    return TrainScheduleResult(
        trainNumber=tr["trainNumber"],
        trainName=tr["trainName"],
        sourceStationCode=tr["sourceStationCode"],
        destinationStationCode=tr["destinationStationCode"],
        operatingDays=tr.get("operatingDays", []),
        stops=[TrainRouteStop(**s) for s in tr.get("stops", [])],
        provenance=_build_reference_provenance(ds),
    )


def search_reference_trains(repo: Repository, tenant_id: str, q: str) -> list[dict[str, Any]]:
    ds = _active_dataset(repo, tenant_id)
    if not ds:
        return []
    term = q.strip().lower()
    out = []
    for tr in ds.get("trains", {}).values():
        if term in tr["trainNumber"].lower() or term in tr["trainName"].lower():
            out.append(
                {
                    "trainNumber": tr["trainNumber"],
                    "trainName": tr["trainName"],
                    "sourceStationCode": tr["sourceStationCode"],
                    "destinationStationCode": tr["destinationStationCode"],
                    "dataCategory": DataCategory.REFERENCE.value,
                    "datasetVersion": ds["datasetVersion"],
                }
            )
    return out[:25]


def search_reference_stations(repo: Repository, tenant_id: str, q: str) -> list[StationInfo]:
    ds = _active_dataset(repo, tenant_id)
    if not ds:
        return []
    term = q.strip().lower()
    out = []
    for st in ds.get("stations", {}).values():
        if term in st["stationCode"].lower() or term in st["stationName"].lower():
            out.append(StationInfo(**st))
    return out[:25]


def search_reference_routes(
    repo: Repository, tenant_id: str, from_station: str, to_station: str
) -> RouteSearchResult | None:
    ds = _active_dataset(repo, tenant_id)
    if not ds:
        return None
    frm = from_station.strip().upper()
    to = to_station.strip().upper()
    matches: list[RouteTrainSummary] = []
    for tr in ds.get("trains", {}).values():
        stops = tr.get("stops", [])
        idx_from = next((i for i, s in enumerate(stops) if s["stationCode"] == frm), None)
        idx_to = next((i for i, s in enumerate(stops) if s["stationCode"] == to), None)
        if idx_from is not None and idx_to is not None and idx_from < idx_to:
            matches.append(
                RouteTrainSummary(
                    trainNumber=tr["trainNumber"],
                    trainName=tr["trainName"],
                    fromStation=frm,
                    toStation=to,
                    scheduledDeparture=stops[idx_from].get("scheduledDeparture"),
                    scheduledArrival=stops[idx_to].get("scheduledArrival"),
                    operatingDays=tr.get("operatingDays", []),
                )
            )
    return RouteSearchResult(
        fromStation=frm,
        toStation=to,
        trains=matches,
        provenance=_build_reference_provenance(ds),
    )
