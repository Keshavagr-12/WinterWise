import React from "react";
import { CircleMarker, MapContainer, Polyline, Popup, TileLayer } from "react-leaflet";
import "leaflet/dist/leaflet.css";

export function DelhiMap({ centres = [], shelters = [], assignments = [], affectedShelterIds = [] }) {
  const affectedSet = new Set(affectedShelterIds);
  const centreCoords = Object.fromEntries(centres.map((c) => [c.centreId, [c.lat || 28.61, c.lng || 77.21]]));
  const shelterCoords = Object.fromEntries(shelters.map((s) => [s.shelterId, [s.lat || 28.61, s.lng || 77.25]]));

  return (
    <div className="h-56 w-full overflow-hidden rounded-lg border border-slate-800 bg-navy-950">
      <MapContainer center={[28.6139, 77.235]} zoom={11} className="h-full w-full" scrollWheelZoom={false}>
        <TileLayer
          attribution="&copy; OpenStreetMap"
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        {centres.map((c) => (
          <CircleMarker
            key={c.centreId}
            center={[c.lat || 28.61, c.lng || 77.21]}
            radius={8}
            pathOptions={{ color: "#38bdf8", fillColor: "#0ea5e9", fillOpacity: 0.8 }}
          >
            <Popup>
              <strong>{c.name}</strong>
              <br />
              Available: {c.availableBlankets} blankets
            </Popup>
          </CircleMarker>
        ))}
        {shelters.map((s) => {
          const isRisk = affectedSet.has(s.shelterId);
          return (
            <CircleMarker
              key={s.shelterId}
              center={[s.lat || 28.61, s.lng || 77.25]}
              radius={9}
              pathOptions={{
                color: isRisk ? "#ef4444" : "#22c55e",
                fillColor: isRisk ? "#dc2626" : "#16a34a",
                fillOpacity: 0.85,
              }}
            >
              <Popup>
                <strong>{s.name}</strong>
                <br />
                Demand: {s.requiredBlankets} | Urgency: {s.urgency}
              </Popup>
            </CircleMarker>
          );
        })}
        {assignments.map((a, idx) => {
          const cPos = centreCoords[a.centre_id || a.centreId];
          const sPos = shelterCoords[a.shelter_id || a.shelterId];
          if (!cPos || !sPos) return null;
          return (
            <Polyline
              key={`${a.assignment_id || idx}`}
              positions={[cPos, sPos]}
              pathOptions={{ color: a.lateness_min > 0 ? "#f59e0b" : "#34d399", weight: 2.5 }}
            />
          );
        })}
      </MapContainer>
    </div>
  );
}
