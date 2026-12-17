# WINTERWISE — API Documentation (24 Literal Routes)

## 1. Standard Envelopes & Headers

- **Authentication**: `Authorization: Bearer <Cognito_JWT>` on all routes except `GET /health`.
- **Idempotency**: Required `Idempotency-Key` header on `POST /claims` and `POST /scenarios/{id}/disruptions`; same payload returns original response, mismatched payload returns `409 IDEMPOTENCY_CONFLICT`.
- **Success Envelope**:
```json
{
  "success": true,
  "data": {},
  "message": "Operation completed",
  "requestId": "req-001"
}
```
- **Error Envelope** (never exposes stack traces, secrets, or internal task tokens):
```json
{
  "success": false,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Invalid request",
    "requestId": "req-001"
  }
}
```

---

## 2. Complete 24-Route Inventory & Lambda Mapping

| # | Method | Path | Lambda | Authorizer | Roles Allowed | Request / Response Summary |
|---|---|---|---|---|---|---|
| 1 | `GET` | `/health` | `CrudApiFunction` | `NONE` | Public | Returns `{ status, region, version, mode }` |
| 2 | `POST` | `/campaigns` | `CrudApiFunction` | Cognito JWT | `Coordinator` | Create campaign (`name, region, startDate, endDate, targetBeneficiaries, seedDemo?`) → `201` |
| 3 | `GET` | `/campaigns` | `CrudApiFunction` | Cognito JWT | `Coordinator, Volunteer, Auditor` | Paginated tenant campaign list (`?status=&cursor=`) |
| 4 | `GET` | `/campaigns/{id}` | `CrudApiFunction` | Cognito JWT | `Coordinator, Volunteer, Auditor` | Campaign details + KPI summary |
| 5 | `POST` | `/shelters` | `CrudApiFunction` | Cognito JWT | `Coordinator` | Register shelter (`campaignId, name, location, beneficiaries, requiredBlankets, currentStock, urgency, deadline`) |
| 6 | `GET` | `/shelters` | `CrudApiFunction` | Cognito JWT | `Coordinator, Volunteer, Auditor` | List campaign shelters (`shortage`, `overstock`, `priorityScore`) |
| 7 | `POST` | `/volunteers` | `CrudApiFunction` | Cognito JWT | `Coordinator` | Register volunteer (`campaignId, nameHandle, startLocation, availabilitySlots, transportMode, capacity, maxTripsDay`) |
| 8 | `GET` | `/volunteers` | `CrudApiFunction` | Cognito JWT | `Coordinator, Volunteer, Auditor` | List campaign volunteers & availability |
| 9 | `POST` | `/inventory/bundles` | `CrudApiFunction` | Cognito JWT | `Coordinator` | Create donation batch & tracked bundles (`AVAILABLE`) |
| 10 | `GET` | `/inventory` | `CrudApiFunction` | Cognito JWT | `Coordinator, Volunteer, Auditor` | List centres, stock counts, and bundle lifecycles |
| 11 | `POST` | `/claims` | `CrudApiFunction` | Cognito JWT | `Coordinator, Volunteer` | Atomic reserve/claim/release (`bundleId, action, expectedVersion`); `409` on race |
| 12 | `GET` | `/audit` | `CrudApiFunction` | Cognito JWT | `Coordinator, Volunteer, Auditor` | Append-only audit events & replay snapshots (`?campaignId=&planId=&mode=replay&cursor=`) |
| 13 | `POST` | `/plans/generate` | `WorkflowApiFunction` | Cognito JWT | `Coordinator` | Run OR-Tools initial planner + Verifier; persist `v1` on `VALID`/`VALID_WITH_WARNINGS` |
| 14 | `GET` | `/plans/{id}` | `WorkflowApiFunction` | Cognito JWT | `Coordinator, Volunteer, Auditor` | Get active plan, Digital Twin graph, active disruptions, pending approval summary (redacts `taskToken`) |
| 15 | `POST` | `/scenarios` | `WorkflowApiFunction` | Cognito JWT | `Coordinator` | Create isolated Break My Plan scenario bound to `sourcePlanVersion` |
| 16 | `POST` | `/scenarios/{id}/disruptions` | `WorkflowApiFunction` | Cognito JWT | `Coordinator` | Record disruption (`source="SIMULATED"` when synthetic); triggers EventBridge recovery if live scenario |
| 17 | `POST` | `/scenarios/{id}/simulate` | `WorkflowApiFunction` | Cognito JWT | `Coordinator` | Execute isolated What-If simulation without mutating live operational state |
| 18 | `GET` | `/scenarios/{id}/impact` | `WorkflowApiFunction` | Cognito JWT | `Coordinator, Volunteer, Auditor` | Return Ripple Engine causal graph (`nodes, edges, affectedEntities, shelterShortages`) |
| 19 | `POST` | `/recovery/generate` | `WorkflowApiFunction` | Cognito JWT | `Coordinator` | Run OR-Tools minimum-change recovery (`MIN_CHANGE`, `MAX_COVERAGE`, `FASTEST_ETA`) + `PlanDiff` |
| 20 | `GET` | `/recovery/{id}/options` | `WorkflowApiFunction` | Cognito JWT | `Coordinator, Volunteer, Auditor` | List candidate plans, normalized metrics, `RQS`, diffs, and verification summaries |
| 21 | `POST` | `/recovery/{id}/verify` | `WorkflowApiFunction` | Cognito JWT | `Coordinator` | Run decoupled 10-rule Independent Verifier (`VALID | VALID_WITH_WARNINGS | INVALID`) |
| 22 | `POST` | `/approvals/{id}/approve` | `WorkflowApiFunction` | Cognito JWT | **`Coordinator` only** | Atomic `consumedAt` lock + `SendTaskSuccess` + revalidation; `409` stale / `410` expired |
| 23 | `POST` | `/approvals/{id}/reject` | `WorkflowApiFunction` | Cognito JWT | **`Coordinator` only** | Atomic `consumedAt` lock + `SendTaskFailure(HumanRejected)`; zero operational mutation |
| 24 | `POST` | `/assistant/message` | `AssistantApiFunction` | Cognito JWT | `Coordinator, Volunteer, Auditor` | Bilingual EN/HI Strands + Bedrock assistant (9 authorized tools, graceful fallback if Bedrock down) |
