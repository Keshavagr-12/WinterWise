import React, { useMemo } from "react";
import ReactFlow, { Background, Controls, MarkerType } from "reactflow";
import "reactflow/dist/style.css";

const TYPE_COLUMN_X = {
  COLLECTION_CENTRE: 20,
  VOLUNTEER: 20,
  BUNDLE: 230,
  PICKUP: 260,
  ROUTE: 470,
  DELIVERY: 510,
  SHELTER: 770,
};

const NODE_COLORS = {
  DISRUPTED: { border: "#ef4444", bg: "#450a0a", text: "#fecaca" },
  RIPPLE_AT_RISK: { border: "#f59e0b", bg: "#451a03", text: "#fde68a" },
  NORMAL: { border: "#334155", bg: "#0f172a", text: "#e2e8f0" },
};

export function DigitalTwinGraph({ nodes = [], edges = [], height = 340 }) {
  const { rfNodes, rfEdges } = useMemo(() => {
    const colCounts = {};
    const filteredNodes = nodes.filter((n) => n.type !== "BUNDLE").slice(0, 28);
    const visibleIds = new Set(filteredNodes.map((n) => n.nodeId));

    const builtNodes = filteredNodes.map((n) => {
      const col = n.type;
      const idx = colCounts[col] || 0;
      colCounts[col] = idx + 1;
      const palette = NODE_COLORS[n.impactState] || NODE_COLORS.NORMAL;
      return {
        id: n.nodeId,
        position: {
          x: TYPE_COLUMN_X[col] ?? 220,
          y: 20 + idx * 72 + (col === "VOLUNTEER" ? 210 : 0),
        },
        data: {
          label: `${n.type.slice(0, 3)}: ${n.label || n.id}`,
        },
        style: {
          background: palette.bg,
          color: palette.text,
          border: `1.5px solid ${palette.border}`,
          borderRadius: 8,
          fontSize: 11,
          padding: "6px 8px",
          width: 175,
        },
      };
    });

    const builtEdges = edges
      .filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target))
      .map((e, i) => {
        const hit = e.impactState === "RIPPLE_AT_RISK";
        return {
          id: `e-${i}-${e.source}-${e.target}`,
          source: e.source,
          target: e.target,
          animated: hit,
          style: { stroke: hit ? "#f59e0b" : "#475569", strokeWidth: hit ? 2.2 : 1.2 },
          markerEnd: { type: MarkerType.ArrowClosed, color: hit ? "#f59e0b" : "#475569" },
        };
      });

    return { rfNodes: builtNodes, rfEdges: builtEdges };
  }, [nodes, edges]);

  return (
    <div style={{ height }} className="w-full rounded-lg border border-slate-800 bg-navy-950">
      <ReactFlow nodes={rfNodes} edges={rfEdges} fitView>
        <Background color="#1e293b" gap={18} />
        <Controls />
      </ReactFlow>
    </div>
  );
}
