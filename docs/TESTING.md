# WINTERWISE — Testing & Traceability Strategy

## 1. Local vs. Live AWS Verification Rule

Local tests (`LocalDynamoRepository`, FastAPI `TestClient`, local workflow harness, mocked Bedrock client) verify domain, optimization, concurrency, and contract logic during Phases 2–9. **Local mock passes are never reported as proof of AWS deployment.** Phase 10 runs real integration and security tests against deployed `ap-south-1` resources.

---

## 2. Core Acceptance Tests (`A–J`) & Security/Resilience Suite

| Test | Scenario | Expected Verification Outcome | Target Phase |
|---|---|---|---|
| **Test A** | Happy path E2E | Seed → plan → `SIMULATED` fog delay → ripple → recovery → verify → approve → revalidate → apply → outbox/S3 → replay → SNS | 7, 8, 10 |
| **Test B** | Infeasible recovery | Remove stock/routes → `INFEASIBLE` diagnostics (constraints, deficit, shelters) → Coordinator escalation; no fake valid plan | 6, 7, 10 |
| **Test C** | Human rejection | Coordinator rejects → `AuditEvent` & rationale preserved; zero operational mutation | 7, 10 |
| **Test D** | Stale approval & bounded loop | Mutate inventory pre-approval → `RevalidateStateVersion` detects → regenerates (`<= 3`); 4th stale attempt escalates (`EscalateStaleLimitReached`) | 7, 10 |
| **Test E** | Concurrent claims & reservation ownership | 2 parallel `POST /claims` → 1 succeeds, 1 gets `409`; cross-volunteer claim on `RESERVED` bundle denied; expired reservation reclaimable | 3, 10 |
| **Test F** | Idempotency | Repeat `POST /claims`, disruption, `ApplyRecovery` (`IDEMP#APPLY#`), `NOTIF#` → single effect; mismatched body → `409` | 3, 7, 10 |
| **Test G** | Scenario isolation | Break My Plan simulations leave live campaign/plan/inventory byte-for-byte unchanged | 5, 10 |
| **Test H** | Auth & AI boundaries | Volunteer denied `/approve`; cross-tenant/campaign denied; AI blocked from write/approval tools & prompt injection | 3, 9, 10 |
| **Test I** | Bedrock outage fallback | Bedrock disabled/failing → planning, ripple, recovery, verification, approval, apply, replay work 100%; assistant returns graceful fallback | 9, 10 |
| **Test J** | Frontend API integration | P0/P1 screens render live API data with loading, empty, error, and success states | 8, 10 |

---

## 3. CP-SAT Mathematical Verification Cases (Phase 4 & 6)

1. **Feasible Allocation**: 2 centres (`60, 40`), 2 shelters (`50, 40`, `deadline=120`), 2 volunteers (`cap=60, 50`), 2 routes (`cap_veh=60, 50`) → `OPTIMAL`, `u=[0, 0]`, `late=[0, 0]`, Verifier `VALID`.
2. **Inventory Shortage**: Stock `40`, demand `70` → strict initial returns `INFEASIBLE` (`missing=30`); recovery returns `u=30`, `q=40`, Verifier flags shortage.
3. **Unavailable Volunteer**: Fog delay sets `avail[V1, s0]=0` → shifts to `s1` with exact `late_min`, or `INFEASIBLE` if no slot satisfies `avail`.
4. **Vehicle Capacity Failure**: Centre `100`, shelter `100`, volunteer `100`, vehicle `60`, `max_trips=1` → solver caps `q<=60` (`u=40`); synthetic `q=100` rejected `INVALID` by Independent Verifier (`VEHICLE_CAPACITY`).
