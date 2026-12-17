# WINTERWISE — System Architecture

## 1. Unified Product Capabilities

WINTERWISE integrates three operational modes over a single domain model, FastAPI service layer, and DynamoDB single-table store:

1. **Blanket Run**: Multi-campaign humanitarian distribution across collection centres, shelters, volunteers, vehicles, routes, and tracked blanket bundles (`AVAILABLE → RESERVED → CLAIMED → PICKED_UP → DELIVERED | CANCELLED`).
2. **Fog Mode**: Disruption ingestion and isolated **Break My Plan** simulation (`TRAIN_DELAY`, `VOLUNTEER_DELAY`, `MISSED_PICKUP`, `ROAD_CLOSURE`, `VEHICLE_BREAKDOWN`, `INVENTORY_SHORTAGE`, `SHELTER_DEMAND_CHANGE`, `MULTI_DISRUPTION`). Every synthetic disruption is tagged `source: "SIMULATED"`.
3. **WINTERWISE Self-Repairing Intelligence**: Derived Operational Digital Twin (`Volunteer → Pickup → Bundle → Delivery → Shelter`), deterministic Ripple Engine, OR-Tools minimum-change recovery, decoupled 10-rule Independent Verifier, durable Step Functions human approval, bounded stale-state regeneration (`max = 3`), atomic DynamoDB application with Transactional Outbox, and non-mutating Audit & Replay.

---

## 2. High-Level AWS Architecture & Data Flow

```mermaid
flowchart LR
    UI["React + Vite + Zustand UI<br/>(Amplify Hosting + Cognito Auth)"] -->|HTTPS Bearer JWT| APIGW["API Gateway HTTP API<br/>(CognitoJwtAuthorizer)"]

    APIGW -->|"12 CRUD/Audit Routes"| CRUD["CrudApiFunction<br/>(FastAPI + Mangum)"]
    APIGW -->|"11 Workflow Routes"| WF["WorkflowApiFunction<br/>(FastAPI + Mangum)"]
    APIGW -->|"POST /assistant/message"| AI["AssistantApiFunction<br/>(Strands + Bedrock Converse)"]

    CRUD & WF --> DDB[("DynamoDB<br/>winterwise-core-hackathon<br/>PK/SK + GSI1 + GSI2")]
    AI -->|"Read-Only"| DDB
    AI -->|"InvokeModel"| BEDROCK["Amazon Bedrock<br/>(ap-south-1)"]

    WF -->|"DisruptionDetected"| EB["EventBridge<br/>winterwise-ops-bus-hackathon"]
    EB -->|"Rule"| SFN["Step Functions Standard<br/>(13-Step Recovery Workflow)"]
    EB -->|"winterwise.*"| AUD["AuditArchiverFunction"]

    SFN -->|"Tasks"| TASKS["LoadState / RippleImpact / Optimizer<br/>Verifier / ApprovalGate / Revalidate<br/>PlanApply / OutboxRelay / Notification"]
    TASKS --> DDB
    TASKS --> S3[("S3 Artifacts Bucket<br/>Immutable Versions & Replays")]
    TASKS --> SNS["SNS Alerts Topic"]
```

---

## 3. Durable 13-Step Recovery State Machine

The workflow implements **13 conceptual business steps** supported by **7 technical control states**:

```mermaid
flowchart TD
    S1["1. Train Delay Event (SIMULATED)"] --> S2["2. EventBridge Bus"]
    S2 --> S3["3. Step Functions Start<br/>(Init: revalidationAttempt = 0)"]
    S3 --> S4["4. LoadOperationalState<br/>(Capture sourceVersion)"]
    S4 --> S5["5. AnalyzeRippleImpact<br/>(Digital Twin Traversal)"]
    S5 --> S6["6. GenerateRecoveryOptions<br/>(OR-Tools CP-SAT)"]
    S6 --> S7["7. IndependentVerification<br/>(10 Hard/Soft Rules)"]
    S7 --> S8{"8. AnyFeasiblePlan?"}
    S8 -->|No| ESC["EscalateToCoordinator<br/>(NotificationFunction)"]
    S8 -->|Yes| HAP["9. HumanApprovalTask<br/>(lambda:invoke.waitForTaskToken<br/>Server-Side Token, 3600s TTL)"]
    HAP -->|"Rejected / Timeout"| REJ["Tech: RecordRejection<br/>(Zero State Mutation)"]
    HAP -->|"Approved Callback"| REV["10. RevalidateStateVersion<br/>(Version + Inventory + Volunteers)"]
    REV --> S11{"11. StateStillValid?"}
    S11 -->|Yes| APP["12. ApplyRecovery<br/>(Atomic Txn + Audit + Outbox)"]
    S11 -->|No| BUDGET{"Tech: CheckRevalidationBudget<br/>(revalidationAttempt < 3?)"}
    APP -->|"Catch: VersionConflict /<br/>VerificationInvalid"| BUDGET
    BUDGET -->|Yes| INC["Tech: IncrementRevalidationAttempt"] --> S4
    BUDGET -->|No| STALE_ESC["Tech: EscalateStaleLimitReached"]
    APP --> S13["13a. UpdateAuditAndReplay (OutboxRelay)<br/>13b. NotifyStakeholders (Idempotent SNS)"]
```

---

## 4. FastAPI + Mangum & Task Lambda Ownership

| Component | Entrypoint | Responsibility |
|---|---|---|
| `CrudApiFunction` | `backend/functions/crud_app.py` | Campaigns, Shelters, Volunteers, Inventory, Atomic Claims, Audit read, Health (12 routes) |
| `WorkflowApiFunction` | `backend/functions/workflow_app.py` | Planning, Scenarios, Disruptions, Impact, Recovery, Verification, Approval Callbacks (11 routes) |
| `AssistantApiFunction` | `backend/functions/assistant_app.py` | Bilingual EN/HI Strands Agent with 9 authorized read/simulation tools (`POST /assistant/message`) |
| `LoadStateFunction` | `backend/functions/planning/load_state.py` | Authoritative state & version snapshot loader for Step Functions |
| `RippleImpactFunction` | `backend/functions/impact/handler.py` | Deterministic NetworkX ripple analysis |
| `OptimizerFunction` | `optimizer/lambda_handler.py` | OR-Tools CP-SAT initial planner, scenario engine, and minimum-change recovery |
| `VerifierFunction` | `optimizer/verifier/lambda_handler.py` | Decoupled 10-rule Independent Verifier |
| `ApprovalGateFunction` | `backend/functions/approvals/gate.py` | `.waitForTaskToken` gate storing server-side `taskToken` & `tokenHash` |
| `RevalidateFunction` | `backend/functions/approvals/revalidate.py` | Pre-apply state version, inventory, reservation & volunteer revalidation |
| `PlanApplyFunction` | `backend/functions/recovery/apply.py` | Idempotent `TransactWriteItems` (plan v+1, `AUDIT#`, `OUTBOX#`) |
| `OutboxRelayFunction` | `backend/functions/audit/outbox_relay.py` | Sparse `GSI1` sweep writing deterministic immutable S3 snapshots |
| `AuditArchiverFunction` | `backend/functions/audit/archiver.py` | EventBridge append-only audit consumer |
| `NotificationFunction` | `backend/functions/notifications/handler.py` | Idempotent SNS publisher & `NotificationStatus` writer |

---

## 5. OR-Tools CP-SAT Optimization & Independent Verifier

### 5.1 Mathematical Formulation (`optimizer/`)
- **Variables** (per route `r = (i_r, j_r, k_r, travel_min_r)` and 30-min slot `s ∈ S`):
  - `q[r, s] ∈ [0, M_r]` (`IntVar`): blankets delivered (`M_r = min(stock[i_r], demand[j_r], cap_veh[k_r])`)
  - `z[r, s] ∈ {0, 1}` (`BoolVar`): route activation
  - `y[v, r, s] ∈ {0, 1}` (`BoolVar`): volunteer assignment
  - `u[j] ∈ [0, demand[j]]` (`IntVar`): unmet demand
  - `late_min[r, s] ∈ [0, 240]` (`IntVar`): capped delivery lateness (`MAX_LATENESS_CAP = 240` min)
- **Linear Hard Constraints**:
  1. `z[r, s] <= route_enabled[r]`, `q[r, s] <= M_r * z[r, s]`, and `q[r, s] >= z[r, s]`
  2. `sum_v y[v, r, s] == z[r, s]`, `y[v, r, s] <= avail[v, s]`, `q[r, s] <= sum_v cap_vol[v] * y[v, r, s]`, `q[r, s] <= cap_veh[k_r] * z[r, s]`
  3. `sum_r y[v, r, s] <= 1` (slot non-overlap) and `sum_{r,s} y[v, r, s] <= max_trips_day[v]`
  4. `sum_{r: i_r == i, s} q[r, s] <= stock[i]` (inventory conservation)
  5. `sum_{r: j_r == j, s} q[r, s] + u[j] == demand[j]` (shelter demand balance)
  6. `late_min[r, s] >= arrival_min[r, s] - deadline[j_r] - BIG_T * (1 - z[r, s])` and `late_min[r, s] <= 240 * z[r, s]`
- **Normalized Objective & Descriptive RQS**:
  - `U_norm, L_norm, V_norm, C_norm` each normalized to integer `[0..1000]`.
  - Profiles: `MIN_CHANGE (0.45, 0.20, 0.15, 0.20)`, `MAX_COVERAGE (0.65, 0.20, 0.075, 0.075)`, `FASTEST_ETA (0.35, 0.45, 0.10, 0.10)`.
  - `RQS = round(clamp(100 - (0.050*U_norm + 0.025*L_norm + 0.0125*V_norm + 0.0125*C_norm), 0, 100), 2)` — descriptive only; never overrides feasibility.

### 5.2 Independent Verifier (`optimizer/verifier/`)
Imports zero solver internals. Validates 10 rules (`INVENTORY_CONSERVATION`, `NO_DUPLICATE_ALLOCATION`, `VOLUNTEER_AVAILABILITY`, `NO_SCHEDULE_CONFLICTS`, `VEHICLE_CAPACITY`, `PICKUP_FEASIBILITY`, `DELIVERY_DEADLINES`, `SHELTER_DEMAND_BOUNDS`, `PRIORITY_RULES`, `RESOURCE_CONSISTENCY`) and returns `VALID`, `VALID_WITH_WARNINGS`, or `INVALID`.
