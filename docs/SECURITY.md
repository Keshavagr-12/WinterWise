# WINTERWISE — Security, IAM & Threat Model

## 1. Identity, Tenant & Campaign Authorization

- **Authentication**: Amazon Cognito User Pool (`Coordinator`, `Volunteer`, `Auditor` groups). API Gateway HTTP API `CognitoJwtAuthorizer` validates JWTs on 23 of 24 routes (`GET /health` is public).
- **Tenant & Campaign Isolation**: `tenantId` is extracted solely from verified JWT claims (`custom:tenantId`), never from request bodies. Every endpoint verifies caller membership in the requested `campaignId`.
- **Volunteer Identity Binding**: For `Volunteer` callers, `volunteerId` is resolved server-side from Cognito `sub` → `VOL#` assignment records; volunteers cannot approve plans (`403 FORBIDDEN`) or claim bundles reserved by another volunteer (`403`/`409`).

---

## 2. Step Functions Callback & Task-Token Security

- `ApprovalGateFunction` generates a server-side `approvalId`, stores `taskToken` + `tokenHash = sha256(taskToken)` + `allowedCandidateIds` + `expiresAtEpoch` in `APPR#<runId>`.
- All public `GET` DTOs and AI tool outputs strip `taskToken` and `tokenHash`.
- `WorkflowApiFunction` holds `states:SendTaskSuccess` / `states:SendTaskFailure` (`Resource: "*"` — documented AWS Step Functions constraint because `SendTask*` does not accept state machine ARNs), gated in code by `Coordinator` JWT validation, campaign ownership, `selectedCandidateId in allowedCandidateIds`, and an atomic `consumedAt` conditional `UpdateItem`. Expired/unknown tokens return `410 GONE`.

---

## 3. Least-Privilege IAM Architecture

- **Permissions Boundary**: Every execution role attaches `winterwise-exec-boundary`.
- **Separated Deployment Policies (`WINTERWISE-Developer`, no `AdministratorAccess`)**:
  - `WINTERWISE-Deployer-Discovery`: read-only `Describe*`/`List*`/`ValidateTemplate`.
  - `WINTERWISE-Deployer-Provisioning`: `winterwise-*` resource-scoped creation/updates with `aws:RequestTag/Project=WINTERWISE`, `iam:CreateRole` conditioned on `iam:PermissionsBoundary`, `iam:PassRole` conditioned on `iam:PassedToService`, and zero `iam:CreateServiceLinkedRole`.
- **Runtime Role Separation**:
  - `AssistantApiRole`: `dynamodb:{GetItem,Query}` **read-only**, `bedrock:InvokeModel` on parameterized model/profile ARNs (`${AWS::Region}`, `${AWS::AccountId}`), simulation Lambda invokes only. **Zero** DB writes, **zero** `SendTaskSuccess`.
  - `OptimizerRole` & `VerifierRole`: cannot `UpdateItem` or `DeleteItem` on active `Plan META` or `BUNDLE#`.
  - `PlanApplyRole`: **only** role allowed to atomically update `Plan META` & impacted allocations via `TransactWriteItems`.
  - `AuditArchiverRole`: `PutItem` (`attribute_not_exists(SK)`) + `s3:PutObject` (`tenants/*/replays/*`) only; **zero** `UpdateItem`/`DeleteItem`.
  - `StateMachineRole`: separated from all Lambda execution roles.

---

## 4. Planned `iam:SimulatePrincipalPolicy` Checks (Phase 10 Gate)

| Role | Action & Resource | Expected |
|---|---|---|
| `AssistantApiRole` | `dynamodb:PutItem` on `CoreTable` | `ImplicitDeny` |
| `AssistantApiRole` | `states:SendTaskSuccess` on `*` | `ImplicitDeny` |
| `OptimizerRole` / `VerifierRole` | `dynamodb:UpdateItem` on `CoreTable` | `ImplicitDeny` |
| `AuditArchiverRole` | `dynamodb:UpdateItem` / `DeleteItem` on `CoreTable` | `ImplicitDeny` |
| `CrudApiRole` | `states:SendTaskSuccess` on `*` | `ImplicitDeny` |
| `WINTERWISE-Developer` | `iam:CreateRole` without boundary | `ImplicitDeny` |
| `WINTERWISE-Developer` | `iam:PassRole` to `ec2.amazonaws.com` | `ImplicitDeny` |
