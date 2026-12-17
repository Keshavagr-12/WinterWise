# WINTERWISE — 3-Minute End-to-End Demonstration Script

**Scenario:** *Delhi Winter Relief 2026* (SYNTHETIC)  
**Baseline:** 5 shelters (`500` blanket demand), 3 collection centres (`600` blankets), 8 volunteers, deterministic OR-Tools initial distribution plan (`v1`).

---

## Scene 1 — Operational Baseline & Digital Twin (0:00 – 0:35)
1. **Login / Seed:** Authenticate as Coordinator (`Delhi Relief Coordinator`) or click **Seed Delhi Winter Relief** on **Overview** (`POST /campaigns`, `shelters`, `volunteers`, `inventory/bundles`, `plans/generate`).
2. **Active Distribution Plan:** Open **Planning** to show `v1` (`OPTIMAL`, 500/500 allocated, 6 hard constraints satisfied).
3. **Digital Twin:** Open **Network / Digital Twin** to show the interactive React Flow dependency graph (`Centre → Bundle → Pickup → Volunteer → Delivery → Shelter`) and live **Delhi Leaflet Map**.

## Scene 2 — Fog Mode & Deterministic Ripple Impact (0:35 – 1:15)
4. **Inject Fog Disruption:** Open **Break My Plan** (or **Recovery Workspace**), confirm explicit `SIMULATED` badge, select Volunteer `Rohan` (`TRAIN_DELAY`, `90 min` dense fog on Delhi suburban rail).
5. **Isolated Simulation vs. Operational Impact:** Click **Run Isolated Scenario Simulation** (`POST /scenarios`, `disruptions`, `simulate`) — verify active plan `v1` remains untouched (`Test G`).
6. **Ripple Engine View:** Open **Ripple View** (`GET /scenarios/{id}/impact`) showing downstream affected entities: delayed pickups, impacted shelter deliveries (`ISBT Kashmere Gate`, `Yamuna Pushta`), lateness minutes, and dependency paths.

## Scene 3 — Minimum-Change OR-Tools Recovery & Independent Verification (1:15 – 2:00)
7. **Recovery Workspace (4 Zones):** Open **Recovery Workspace** and click **Generate Recovery** (`POST /recovery/generate`):
   - **Left Zone:** Fog disruption & affected entities.
   - **Centre Zone:** Digital Twin + Delhi map highlighting impacted routes.
   - **Right Zone:** Multiple OR-Tools recovery candidates ranked by **Recovery Quality Score (RQS)** with minimum operational diff (`Previous → Proposed`, reason, trade-off).
   - **Bottom Zone:** **Independent Verifier** 10-rule results (`VALID` / `VALID_WITH_WARNINGS`) — proving zero dependency on solver internals.

## Scene 4 — Human Approval, Stale-State Regeneration & Atomic Apply (2:00 – 2:40)
8. **Human Approval Gate:** Coordinator reviews candidate diff and clicks **Approve Recovery** (`POST /approvals/{id}/approve`). Show how concurrent state mutations increment `version`, fail `RevalidateStateVersion` safely (`v1 != v2`), reject stale approvals (`409 STALE_STATE`), and trigger bounded regeneration (max `3` attempts).
9. **Atomic Recovery Application:** With fresh state valid, `PlanApplyFunction` executes an atomic DynamoDB `TransactWriteItems` (marking approval `CONSUMED`, bumping active plan `v1 → v2`, saving immutable `VER#v0002`, updating affected bundles/deliveries, and writing an `OUTBOX#` record).

## Scene 5 — Audit Replay, Volunteer Portal & Bilingual AI Assistant (2:40 – 3:00)
10. **Audit & Replay:** Open **Replay** and **Audit** (`GET /audit`) to reconstruct the exact disruption → verification → approval → application timeline without mutating live records.
11. **Volunteer Portal:** Switch to Mobile Volunteer view (`Volunteer` login) showing assigned pickups, atomic bundle claim (`POST /claims` with `Idempotency-Key`), and notifications.
12. **Bilingual Operations Assistant:** Ask in **English** (*"Why was recovery plan chosen?"*) or **Hindi** (*"अमित की योजना और आश्रय मांग बताएं"*). Point out that core deterministic recovery continues functioning even when Bedrock is disabled or unavailable (`Test I`).
