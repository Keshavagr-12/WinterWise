# WINTERWISE — DynamoDB Single-Table & S3 Outbox Design

## 1. Table & Index Definition

- **Table Name**: `winterwise-core-hackathon`
- **Capacity Mode**: `PAY_PER_REQUEST`
- **Protection**: Point-in-Time Recovery (PITR) enabled, Server-Side Encryption (SSE) enabled, TTL attribute `expiresAtEpoch`
- **Base Key**: `PK` (String, HASH), `SK` (String, RANGE)
- **`GSI1` (`Projection: ALL`)**: `GSI1PK` (String, HASH), `GSI1SK` (String, RANGE)
- **`GSI2` (`Projection: ALL`)**: `GSI2PK` (String, HASH), `GSI2SK` (String, RANGE)

> All `tenantId` (`<tid>`) and campaign authorizations derive exclusively from verified Cognito JWT claims and server-side membership lookups—never from untrusted client payloads.

---

## 2. Canonical Access-Pattern Matrix (`AP1–AP16`)

| ID | Access Pattern | Target | `PK` / `GSI*PK` | `SK` / `GSI*SK` | Condition / Concurrency Rule |
|---|---|---|---|---|---|
| **AP1** | List tenant campaigns by status | `GSI1` | `TENANT#<tid>#CAMP_LIST#<status>` | `UPDATED#<iso>#CAMP#<cid>` | Paginated `Query` (`Limit`, `ExclusiveStartKey`) |
| **AP2** | Get campaign metadata | Table | `TENANT#<tid>#CAMP#<cid>` | `META` | `GetItem` (`ConsistentRead=True` for mutations) |
| **AP3** | List entities in campaign (`SHELTER`, `CENTRE`, `VOL`, `VEH`, `ROUTE`, `BATCH`, `BUNDLE`, `PLAN`, `AUDIT`, `OUTBOX`) | `GSI1` | `TENANT#<tid>#CAMP#<cid>#TYPE#<TYPE>` | `<entitySk>` | Paginated `Query`; zero table `Scan` |
| **AP4** | Read/update single operational entity | Table | `TENANT#<tid>#CAMP#<cid>` | `SHELTER#<id>` / `CENTRE#<id>` / `VOL#<id>` / `VEH#<id>` / `ROUTE#<id>` / `PICKUP#<id>` / `DELIV#<id>` / `ASSIGN#<id>` | Optimistic lock: `ConditionExpression: "version = :expectedVersion"` |
| **AP5** | Volunteer Portal assignments | `GSI2` | `TENANT#<tid>#VOL#<volId>` | `CAMP#<cid>#STATUS#<status>#<entityId>` | `volId` resolved server-side from JWT `sub` |
| **AP6** | Bundle status & expiry sweep | `GSI2` | `TENANT#<tid>#BUNDLE_STATUS#<status>` | `EXPIRES#<iso>#BUNDLE#<bid>` | `Query` where `GSI2SK <= EXPIRES#<nowIso>` |
| **AP7** | Atomic bundle reserve / claim / release | Table | `TENANT#<tid>#CAMP#<cid>` + `TENANT#<tid>#IDEMP#<keyHash>` | `BUNDLE#<bid>` + `REQ` | `TransactWriteItems` checking ownership & `version` |
| **AP8** | Operational Plan `META` & immutable versions | Table | `TENANT#<tid>#CAMP#<cid>#PLAN#<pid>` | `META` / `VER#<v0001>` | `VER#` immutable (`attribute_not_exists(PK)`) |
| **AP9** | Isolated `Break My Plan` scenarios | Table | `TENANT#<tid>#SCEN#<sid>` | `META` / `EVT#<seq0001>` | Separate partition; 14d `expiresAtEpoch` TTL |
| **AP10** | Disruptions, Impact, Recovery & Verification | Table | `TENANT#<tid>#CAMP#<cid>#PLAN#<pid>` | `DISR#<ts>#<did>` / `IMPACT#<did>` / `REC#<runId>#<cid>` / `DIFF#<runId>#<cid>` / `VERIF#<runId>#<cid>` | `sourceVersion`-bound; immutable once created |
| **AP11** | Pending Approvals queue | `GSI1` | `TENANT#<tid>#CAMP#<cid>#APPR#<status>` | `EXPIRES#<iso>#RUN#<runId>` | Projection strips `taskToken` & `tokenHash` |
| **AP12** | Consume server-side Approval Task Token | Table | `TENANT#<tid>#CAMP#<cid>#PLAN#<pid>` | `APPR#<runId>` | `ConditionExpression: "#s = :pending AND attribute_not_exists(consumedAt) AND expiresAtEpoch > :now"` |
| **AP13** | Atomic PlanApply + Audit + Outbox + Idempotency | Table | `...PLAN#<pid>` + `...CAMP#<cid>` + `...IDEMP#APPLY#<appId>` | `META`, `VER#<v+1>`, `AUDIT#...`, `OUTBOX#...`, `REQ` | Single `TransactWriteItems` (<=100 distinct items / <=4 MB; staged saga if exceeded) |
| **AP14** | OutboxRelay background S3 flush | `GSI1` | **`OUTBOX_STATUS#PENDING`** *(sparse GSI1)* | `CREATED#<iso>#TENANT#<tid>#<outboxId>` | Lease via `inFlightUntil`; `REMOVE GSI1PK, GSI1SK` on completion |
| **AP15** | Append-only Audit & Replay timeline | Table | `TENANT#<tid>#CAMP#<cid>` | `AUDIT#<epochMs>#<stage>#<eid>` | `PutItem` (`attribute_not_exists(SK)`); `UpdateItem`/`DeleteItem` denied in IAM |
| **AP16** | Correlation trace & Idempotent Notification lock | `GSI2` / Table | `TENANT#<tid>#CORR#<corrId>` / `...CAMP#<cid>` | `TS#<iso>#<eid>` / `NOTIF#<notifHash>` | Prevents duplicate SNS sends across SFN retries |

---

## 3. Bundle Reservation & Claim State Machine

`InventoryBundle` transitions enforced conditionally in DynamoDB:
- `AVAILABLE` → `RESERVED`: sets `reservedByVolunteerId = resolvedVolId`, `reservationExpiresAtEpoch = now + 900`, `version += 1`.
- `RESERVED` → `CLAIMED`: requires `reservedByVolunteerId == resolvedVolId` AND `reservationExpiresAtEpoch > now` (cross-volunteer claim attempts fail with `403`/`409`).
- `RESERVED` → `AVAILABLE`: explicit owner/Coordinator release OR expiry (`reservationExpiresAtEpoch <= now`).
- `CLAIMED` → `PICKED_UP` → `DELIVERED`: owner or Coordinator only.
- `AVAILABLE | RESERVED | CLAIMED` → `CANCELLED`: Coordinator only.

---

## 4. Transactional Outbox & S3 Replay Integrity

1. **Same-Transaction Durability**: `PlanApplyFunction` commits `Plan META`, `VER#<v+1>`, `AUDIT#<epochMs>#APPLY#<eid>`, `IDEMP#APPLY#<appId>`, and `OUTBOX#<epochMs>#<oid>` (`status="PENDING"`, `GSI1PK="OUTBOX_STATUS#PENDING"`) in one `TransactWriteItems`.
2. **Deterministic S3 Keys**:
   - Plan versions: `tenants/<tid>/campaigns/<cid>/plans/<pid>/versions/v<nnnn>.json`
   - Replay snapshots: `tenants/<tid>/campaigns/<cid>/replays/<epochMs>_<stage>_<eid>.json`
   - Temporary simulations (`14d` S3 lifecycle): `tenants/<tid>/scenarios/<sid>/tmp-whatif/<simId>.json` (`Tag: ArtifactClass=tmp-whatif`)
3. **Crash Recovery**:
   - *Crash before S3 write*: `OutboxRelayFunction` polls `GSI1PK = OUTBOX_STATUS#PENDING` (every 1m + direct SFN step), acquires conditional `inFlightUntil` lease, writes deterministic S3 object, then atomically sets `status="COMPLETED"` and `REMOVE GSI1PK, GSI1SK`.
   - *Crash after S3 write, before `COMPLETED`*: Idempotent `PutObject` safely rewrites identical content to the versioned S3 key and completes the outbox item.
   - *Duplicate `ApplyRecovery` invocation*: `IDEMP#APPLY#<appId>` pre-check and conditional `Put` return the stored `appliedResult` without double mutation.
