# WINTERWISE — Architecture Decision Records (ADRs)

## ADR-001: Python 3.12 + FastAPI + Mangum Split Into 3 HTTP Lambdas
- **Context**: Keep FastAPI productivity while enforcing IAM blast-radius isolation.
- **Decision**: Deploy `CrudApiFunction` (12 literal routes), `WorkflowApiFunction` (11 literal routes), and `AssistantApiFunction` (1 route) via Mangum, plus 10 dedicated Step Functions / EventBridge task Lambdas. No `/{proxy+}` wildcard.

## ADR-002: Single-Table DynamoDB with Canonical Sparse Outbox GSI1
- **Context**: Avoid `dynamodb:Scan` across tenants for background S3 snapshot relay.
- **Decision**: Outbox items write `GSI1PK = "OUTBOX_STATUS#PENDING"` inside the atomic `TransactWriteItems` and `REMOVE GSI1PK, GSI1SK` when `OutboxRelayFunction` completes the idempotent S3 `PutObject`.

## ADR-003: Supported Step Functions Callback (`lambda:invoke.waitForTaskToken`)
- **Context**: `dynamodb:putItem.waitForTaskToken` is unsupported by AWS Step Functions.
- **Decision**: Use `arn:aws:states:::lambda:invoke.waitForTaskToken` invoking `ApprovalGateFunction`, storing `taskToken` + `tokenHash` server-side and redacting it from all API responses.

## ADR-004: Centralized Bounded Stale-State Retry Gate (`max = 3`)
- **Context**: Both `RevalidateStateVersion` and `ApplyRecovery` (`VersionConflict`) can detect stale state.
- **Decision**: Route every stale/conflict branch through one `CheckRevalidationBudget` `Choice` state (`revalidationAttempt < 3`) before incrementing and reloading operational state.

## ADR-005: Decoupled Independent Verifier
- **Decision**: `optimizer/verifier/` shares zero imports with `initial_planner` or `recovery_engine`, enforcing 10 hard/soft checks independently.

## ADR-006: Measured ZIP vs. ECR Packaging for OR-Tools
- **Decision**: Measure Linux `python:3.12` unzipped package size in Phase 10; use SAM ZIP if `<= 250 MB` or `PackageType: Image` (`ECR`) for `OptimizerFunction` only if `> 250 MB`. Zero ECS Fargate.

## ADR-007: Parameterized Bedrock ARNs & Outage Resilience
- **Decision**: Parameterize `BedrockModelId` and `BedrockInferenceProfileId` using `${AWS::Region}` / `${AWS::AccountId}`; enforce `bedrock:InvokeModel` only; core platform operates fully if Bedrock is unavailable.
