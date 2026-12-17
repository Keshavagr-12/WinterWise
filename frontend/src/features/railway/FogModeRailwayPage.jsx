import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Clock, Train, Upload } from "lucide-react";
import { StateBanner } from "../../components/StateBanner.jsx";
import { api } from "../../services/apiClient.js";
import { useWinterWiseStore } from "../../stores/useWinterWiseStore.js";

function FreshnessBadge({ freshness, category }) {
  const styles = {
    LIVE: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    RECENT: "border-sky-500/40 bg-sky-500/15 text-sky-300",
    STALE: "border-amber-500/40 bg-amber-500/15 text-amber-300",
    CONFLICTING: "border-red-500/40 bg-red-500/15 text-red-300",
    UNAVAILABLE: "border-red-500/40 bg-red-500/15 text-red-200",
    UNKNOWN: "border-slate-600 bg-slate-800 text-slate-300",
    NOT_SUPPORTED: "border-slate-700 bg-slate-900 text-slate-400",
  };
  return (
    <span className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[10px] font-semibold ${styles[freshness] || styles.UNKNOWN}`}>
      {category ? `${category} · ` : ""}
      {freshness || "UNKNOWN"}
    </span>
  );
}

export function FogModeRailwayPage() {
  const { session, activeCampaignId, activePlanId, railwayProviders, refreshCampaignWorkspace } =
    useWinterWiseStore();

  const [trainQuery, setTrainQuery] = useState("12951");
  const [journeyDate, setJourneyDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [stationCode, setStationCode] = useState("NDLS");
  const [routeFrom, setRouteFrom] = useState("MMCT");
  const [routeTo, setRouteTo] = useState("NDLS");

  const [liveStatus, setLiveStatus] = useState(null);
  const [schedule, setSchedule] = useState(null);
  const [stationBoard, setStationBoard] = useState(null);
  const [routeResults, setRouteResults] = useState(null);
  const [connResult, setConnResult] = useState(null);
  const [timetables, setTimetables] = useState({ activeVersion: null, versions: [] });

  // Connection form
  const [leg1Train, setLeg1Train] = useState("12951");
  const [leg2Train, setLeg2Train] = useState("12302");
  const [xferStation, setXferStation] = useState("NDLS");
  const [leg1Arr, setLeg1Arr] = useState(() => `${new Date().toISOString().slice(0, 10)}T08:32:00+05:30`);
  const [leg2Dep, setLeg2Dep] = useState(() => `${new Date().toISOString().slice(0, 10)}T09:30:00+05:30`);

  // Timetable CSV Importer
  const [pubName, setPubName] = useState("OGD India (data.gov.in)");
  const [dsTitle, setDsTitle] = useState("Indian Railways Timetable");
  const [dsUrl, setDsUrl] = useState("https://data.gov.in/catalog/indian-railways-train-time-table");
  const [licence, setLicence] = useState("OGDL-India");
  const [pubDate, setPubDate] = useState("2025-01-01");
  const [dsVersion, setDsVersion] = useState("");
  const [csvContent, setCsvContent] = useState("");

  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const [notice, setNotice] = useState(null);

  useEffect(() => {
    if (session) {
      api.railwayListTimetables(session).then(setTimetables).catch(() => {});
    }
  }, [session]);

  const checkLive = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    setSchedule(null);
    try {
      const data = await api.railwayTrainLive(session, trainQuery.trim(), journeyDate, activeCampaignId || "");
      setLiveStatus(data);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };

  const checkSchedule = async () => {
    setBusy(true);
    setErr(null);
    try {
      const data = await api.railwayTrainSchedule(session, trainQuery.trim());
      setSchedule(data);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };

  const checkBoard = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      setStationBoard(await api.railwayStationBoard(session, stationCode.trim().toUpperCase()));
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };

  const checkRoutes = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      setRouteResults(
        await api.railwaySearchRoutes(session, {
          fromStation: routeFrom.trim().toUpperCase(),
          toStation: routeTo.trim().toUpperCase(),
          journeyDate,
        })
      );
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };

  const evaluateConnection = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const res = await api.railwayEvaluateConnection(
        session,
        {
          leg1TrainNumber: leg1Train.trim(),
          leg2TrainNumber: leg2Train.trim(),
          transferStationCode: xferStation.trim().toUpperCase(),
          leg1JourneyDate: journeyDate,
          leg1ScheduledArrivalIst: leg1Arr,
          leg2ScheduledDepartureIst: leg2Dep,
        },
        activeCampaignId || ""
      );
      setConnResult(res);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };

  const applyToCampaign = async () => {
    if (!activeCampaignId || !activePlanId) {
      setErr("Create a campaign and generate an initial operational plan before applying railway disruptions.");
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      const res = await api.railwayApplyDisruptionToCampaign(session, {
        campaignId: activeCampaignId,
        planId: activePlanId,
        trainNumber: trainQuery.trim(),
        journeyDate,
      });
      setNotice(res.triggered ? "Live rail delay triggered WINTERWISE recovery workflow!" : "No volunteer recovery required.");
      await refreshCampaignWorkspace();
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };

  const importCsv = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await api.railwayImportTimetable(session, {
        publisher: pubName,
        title: dsTitle,
        sourceUrl: dsUrl,
        licence,
        publicationDate: pubDate,
        effectiveDate: pubDate,
        datasetVersion: dsVersion || `ref-${Date.now()}`,
        csvContent,
      });
      setNotice("Reference timetable validated and activated (REFERENCE_ONLY).");
      setTimetables(await api.railwayListTimetables(session));
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-bold text-white">
            <Train className="h-5 w-5 text-amber-400" /> FOG MODE — Indian Railways Intelligence
          </h1>
          <p className="text-xs text-slate-400">
            Provider-independent train tracking, reference timetables, two-leg connection checks &amp; disruption detection.
          </p>
        </div>
      </div>

      <StateBanner loading={busy} error={err} onDismiss={() => setErr(null)} />
      {notice && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-2.5 text-xs text-emerald-200">
          {notice}
        </div>
      )}

      {/* Provider Health Status */}
      <div className="grid gap-3 md:grid-cols-3">
        {railwayProviders.map((p) => (
          <div key={p.providerId} className="rounded-xl border border-slate-800 bg-navy-900 p-3.5 text-xs">
            <div className="flex items-center justify-between font-semibold text-white">
              <span>{p.providerName}</span>
              <span
                className={`rounded px-1.5 py-0.5 text-[10px] ${
                  p.status === "ACTIVE"
                    ? "bg-emerald-500/20 text-emerald-300"
                    : "bg-amber-500/15 text-amber-300"
                }`}
              >
                {p.status}
              </span>
            </div>
            <div className="mt-1 text-[11px] text-slate-400">
              Official: {p.isOfficial ? "Yes" : "Third-Party"} · Backend Authorized:{" "}
              {p.authorizedForBackend ? "Yes" : "No"}
            </div>
            {p.lastError && <div className="mt-1 text-[11px] text-red-300">{p.lastError}</div>}
          </div>
        ))}
      </div>

      {/* Live Train Status & Schedule Lookup */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
          <h2 className="text-sm font-semibold text-amber-300">Train Live Running Status &amp; Reference Schedule</h2>
          <form onSubmit={checkLive} className="flex flex-wrap gap-2">
            <input
              required
              placeholder="Train No (e.g. 12951)"
              value={trainQuery}
              onChange={(e) => setTrainQuery(e.target.value)}
              className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-white"
            />
            <input
              type="date"
              required
              value={journeyDate}
              onChange={(e) => setJourneyDate(e.target.value)}
              className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-white"
            />
            <button className="rounded bg-amber-500 px-3 py-1.5 font-semibold text-slate-950">
              Query Live Status
            </button>
            <button
              type="button"
              onClick={checkSchedule}
              className="rounded border border-slate-700 bg-navy-800 px-3 py-1.5 text-slate-200"
            >
              View Schedule / Reference
            </button>
          </form>

          {liveStatus && (
            <div className="space-y-2 rounded-lg border border-slate-800 bg-navy-950 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-white">
                  {liveStatus.trainNumber} {liveStatus.trainName} — {liveStatus.operationalStatus}
                </span>
                <FreshnessBadge
                  freshness={liveStatus.provenance?.freshness}
                  category={liveStatus.provenance?.dataCategory}
                />
              </div>
              {liveStatus.message && (
                <div className="flex items-start gap-1.5 text-amber-300">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" />
                  <span>{liveStatus.message}</span>
                </div>
              )}
              <div className="grid grid-cols-2 gap-1 text-[11px] text-slate-400">
                <div>Provider: {liveStatus.provenance?.providerId}</div>
                <div>Delay: {liveStatus.delayMinutes ?? "Unknown"} min</div>
                <div>Source Obs (IST): {liveStatus.provenance?.sourceObservationAtIst || "None"}</div>
                <div>Retrieved (IST): {liveStatus.provenance?.retrievedAtIst}</div>
              </div>
              {["LIVE", "RECENT"].includes(liveStatus.provenance?.freshness) && (
                <button
                  onClick={applyToCampaign}
                  className="mt-1 rounded bg-red-500/80 px-3 py-1 text-[11px] font-semibold text-white"
                >
                  Trigger WINTERWISE Recovery From This Train Delay
                </button>
              )}
            </div>
          )}

          {schedule && (
            <div className="space-y-2 rounded-lg border border-slate-800 bg-navy-950 p-3">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-white">
                  {schedule.trainNumber} {schedule.trainName} ({schedule.sourceStationCode} → {schedule.destinationStationCode})
                </span>
                <FreshnessBadge
                  freshness={schedule.provenance?.freshness}
                  category={schedule.provenance?.dataCategory}
                />
              </div>
              <div className="text-[11px] text-slate-400">
                Provider: {schedule.provenance?.providerName} · Licence: {schedule.provenance?.licence || "API"} · Effective:{" "}
                {schedule.provenance?.effectiveDate || "Live Schedule"}
              </div>
              <div className="max-h-36 overflow-y-auto space-y-1">
                {(schedule.stops || []).map((st) => (
                  <div key={st.sequence} className="flex justify-between border-b border-slate-800/50 py-1 text-[11px]">
                    <span>
                      #{st.sequence} {st.stationCode} — {st.stationName}
                    </span>
                    <span className="font-mono text-slate-300">
                      Arr {st.scheduledArrival || "--"} / Dep {st.scheduledDeparture || "--"}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Two-Leg Connection Feasibility */}
        <div className="space-y-3 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold text-emerald-300">
            <Clock className="h-4 w-4" /> Deterministic Two-Leg Connection Feasibility
          </h2>
          <form onSubmit={evaluateConnection} className="grid grid-cols-2 gap-2">
            <input
              placeholder="Leg 1 Train (e.g. 12951)"
              value={leg1Train}
              onChange={(e) => setLeg1Train(e.target.value)}
              className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white"
            />
            <input
              placeholder="Leg 2 Train (e.g. 12302)"
              value={leg2Train}
              onChange={(e) => setLeg2Train(e.target.value)}
              className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white"
            />
            <input
              placeholder="Transfer Station (NDLS)"
              value={xferStation}
              onChange={(e) => setXferStation(e.target.value)}
              className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white"
            />
            <input
              placeholder="Leg 1 Arrival IST ISO"
              value={leg1Arr}
              onChange={(e) => setLeg1Arr(e.target.value)}
              className="rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white"
            />
            <input
              placeholder="Leg 2 Departure IST ISO"
              value={leg2Dep}
              onChange={(e) => setLeg2Dep(e.target.value)}
              className="col-span-2 rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white"
            />
            <button className="col-span-2 rounded bg-emerald-500 py-1.5 font-semibold text-slate-950">
              Evaluate Connection Safety
            </button>
          </form>

          {connResult && (
            <div className="space-y-1.5 rounded-lg border border-slate-800 bg-navy-950 p-3">
              <div className="flex items-center justify-between font-semibold text-white">
                <span>Status: {connResult.status}</span>
                <span className="text-amber-300">Risk: {connResult.riskCategory}</span>
              </div>
              <div className="text-[11px] text-slate-300">
                Scheduled Buffer: {connResult.scheduledBufferMinutes}m · Min Required: {connResult.requiredMinimumBufferMinutes}m · Leg1 Freshness: {connResult.leg1Freshness}
              </div>
              {(connResult.limitations || []).map((lim, i) => (
                <div key={i} className="text-[11px] text-slate-400">
                  • {lim}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Station Board, Route Search & Controlled Reference Timetable Importer */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
          <h2 className="text-sm font-semibold text-white">Station Board &amp; Trains Between Stations</h2>
          <form onSubmit={checkBoard} className="flex gap-2">
            <input
              placeholder="Station Code (e.g. NDLS)"
              value={stationCode}
              onChange={(e) => setStationCode(e.target.value)}
              className="rounded border border-slate-700 bg-navy-950 px-3 py-1.5 text-white"
            />
            <button className="rounded bg-sky-500 px-3 py-1.5 font-semibold text-slate-950">
              Station Live Board
            </button>
          </form>
          {stationBoard && (
            <div className="rounded border border-slate-800 bg-navy-950 p-2.5 text-[11px]">
              <FreshnessBadge
                freshness={stationBoard.provenance?.freshness}
                category={stationBoard.provenance?.dataCategory}
              />{" "}
              {stationBoard.message || `${stationBoard.entries?.length || 0} trains returned`}
            </div>
          )}

          <form onSubmit={checkRoutes} className="flex flex-wrap gap-2 pt-2">
            <input
              placeholder="From (MMCT)"
              value={routeFrom}
              onChange={(e) => setRouteFrom(e.target.value)}
              className="w-28 rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white"
            />
            <input
              placeholder="To (NDLS)"
              value={routeTo}
              onChange={(e) => setRouteTo(e.target.value)}
              className="w-28 rounded border border-slate-700 bg-navy-950 px-2.5 py-1.5 text-white"
            />
            <button className="rounded border border-slate-700 bg-navy-800 px-3 py-1.5 text-slate-100">
              Find Direct Trains
            </button>
          </form>
          {routeResults && (
            <div className="rounded border border-slate-800 bg-navy-950 p-2.5 text-[11px]">
              <FreshnessBadge
                freshness={routeResults.provenance?.freshness}
                category={routeResults.provenance?.dataCategory}
              />
              <div className="mt-1">
                {(routeResults.trains || []).map((t) => (
                  <div key={t.trainNumber}>
                    {t.trainNumber} {t.trainName} ({t.scheduledDeparture || "--"} → {t.scheduledArrival || "--"})
                  </div>
                ))}
                {!routeResults.trains?.length && (
                  <span className="text-slate-400">No direct trains in active provider or imported reference dataset.</span>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Admin Reference Timetable CSV Import & Rollback */}
        <div className="space-y-3 rounded-xl border border-slate-800 bg-navy-900 p-4 text-xs">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold text-white">
            <Upload className="h-4 w-4 text-sky-400" /> Reference Timetable Dataset Manager (OGDL / Licensed CSV)
          </h2>
          <form onSubmit={importCsv} className="space-y-2">
            <div className="grid grid-cols-2 gap-2">
              <input value={pubName} onChange={(e) => setPubName(e.target.value)} placeholder="Publisher" className="rounded border border-slate-700 bg-navy-950 px-2 py-1" />
              <input value={licence} onChange={(e) => setLicence(e.target.value)} placeholder="Licence (e.g. OGDL-India)" className="rounded border border-slate-700 bg-navy-950 px-2 py-1" />
              <input value={dsTitle} onChange={(e) => setDsTitle(e.target.value)} placeholder="Dataset Title" className="rounded border border-slate-700 bg-navy-950 px-2 py-1" />
              <input value={dsVersion} onChange={(e) => setDsVersion(e.target.value)} placeholder="Version ID (e.g. ogdl-2025-v1)" className="rounded border border-slate-700 bg-navy-950 px-2 py-1" />
              <input value={dsUrl} onChange={(e) => setDsUrl(e.target.value)} placeholder="Source URL" className="rounded border border-slate-700 bg-navy-950 px-2 py-1" />
              <input type="date" value={pubDate} onChange={(e) => setPubDate(e.target.value)} className="rounded border border-slate-700 bg-navy-950 px-2 py-1" />
            </div>
            <textarea
              required
              rows={3}
              value={csvContent}
              onChange={(e) => setCsvContent(e.target.value)}
              placeholder="Paste licensed CSV with Train No,Train Name,SEQ,Station Code,Station Name,Arrival time,Departure Time,Distance"
              className="w-full rounded border border-slate-700 bg-navy-950 p-2 font-mono text-[11px] text-slate-200"
            />
            <button className="rounded bg-sky-500 px-3 py-1.5 font-semibold text-slate-950">
              Validate &amp; Activate Reference Dataset
            </button>
          </form>
          {timetables.versions?.length > 0 && (
            <div className="space-y-1 text-[11px]">
              <div className="text-slate-400">Active Version: {timetables.activeVersion}</div>
              {timetables.versions.map((v) => (
                <div key={v.datasetVersion} className="flex items-center justify-between rounded border border-slate-800 bg-navy-950 px-2.5 py-1">
                  <span>
                    <CheckCircle2 className="mr-1 inline h-3 w-3 text-sky-400" />
                    {v.datasetVersion} ({v.trainCount} trains · {v.licence})
                  </span>
                  {timetables.activeVersion !== v.datasetVersion && (
                    <button
                      onClick={async () => {
                        await api.railwayRollbackTimetable(session, v.datasetVersion);
                        setTimetables(await api.railwayListTimetables(session));
                      }}
                      className="text-amber-300 underline"
                    >
                      Rollback
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
