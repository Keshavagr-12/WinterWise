# WINTERWISE — Self-Repairing Humanitarian Logistics Intelligence Platform

> **Plan → Disrupt → Understand → Simulate → Repair → Verify → Approve → Recover**

WINTERWISE unifies **Blanket Run** (humanitarian logistics, collection centres, shelter demand/shortage management, volunteer tracking, and inventory reconciliation), **Fog Mode** (provider-independent Indian Railways disruption intelligence, reference timetable validation, two-leg connection feasibility, and freshness/provenance engine), and **WINTERWISE Self-Repairing Intelligence** (Operational Digital Twin, deterministic Ripple Engine, OR-Tools minimum-change recovery, independent 10-rule verification, durable Step Functions human approval with bounded stale-state regeneration, atomic DynamoDB application + Transactional Outbox to S3, and append-only audit/replay).

## Production Architecture Highlights

- **Frontend (`frontend/`):** React + Vite + Tailwind CSS + Zustand + React Flow + Leaflet + AWS Amplify Cognito Auth (`17` Command Centre screens including **FOG MODE Indian Railways Console**, mobile volunteer bundle portal, and empty-DB onboarding forms — zero demo buttons or hardcoded seed profiles).
- **Backend (`backend/`):** Python 3.12 + FastAPI + Pydantic v2 + Mangum across 3 HTTP API Lambdas (`crud_app`, `workflow_app`, `assistant_app`) + 10 orchestration/outbox/notification Lambdas, guarded by HTTP security headers, SSRF allowlists, payload caps, rate limiting, and **Amazon Cognito RS256 JWKS verification + 9-role RBAC + Separation of Duties**.
- **Indian Railways Layer (`railway/`):** Provider-independent adapters (`NTESAuthorizedProvider` official partner slot, `RailCoreProvider` documented v1 live adapter, `LokoProvider` permission-gated adapter disabled by default, `timetable_service` for `data.gov.in`/OGDL licensed CSV import & rollback, `connection_service`, and `data_quality` freshness states `LIVE`/`RECENT`/`STALE`/`UNKNOWN`/`UNAVAILABLE`/`CONFLICTING`/`NOT_SUPPORTED`).
- **Optimization (`optimizer/`):** Google OR-Tools CP-SAT initial & recovery optimization, NetworkX Digital Twin + Ripple Engine, and completely decoupled 10-rule Independent Verifier.
- **Grounded AI Assistant (`ai/`):** Amazon Bedrock `Converse` + deterministic fallback (English & Hindi, **15 RBAC-filtered read/simulation/railway tools**, provenance/timestamp citations, prompt-injection defense, zero DB mutations).
- **AWS Serverless Infrastructure (`ap-south-1`):** `infrastructure/template.yaml` (API Gateway HTTP API, Cognito User Pool w/ MFA + 9 groups, Secrets Manager for `RAILCORE_API_KEY`, DynamoDB PITR + TTL + sparse GSIs, S3 TLS-only artifacts + Transactional Outbox, EventBridge + DLQ, Step Functions `STANDARD`, SNS, CloudWatch 14-day retention).

## Quick Local Run (No AWS Deployment Required)

1. **Start Combined Backend API:**
   ```powershell
   .\.venv\Scripts\uvicorn.exe backend.local_dev_app:app --reload --port 8000
   ```
2. **Start React Command Centre:**
   ```powershell
   cd frontend
   npm run dev
   ```
3. Open `http://localhost:5173`. Production environments start with an empty database and require creating campaigns, collection centres, shelters, volunteers, and routes (or importing an OGDL reference timetable CSV) through real APIs.

> **Live Railway Data Notice:** `RailCore` remains `CONFIGURED_NOT_ACTIVE` until `ENABLE_RAILWAY_LIVE=true` and `RAILCORE_API_KEY` / `RAILCORE_SECRET_NAME` are provisioned. Reference timetables are strictly labelled `REFERENCE` and never presented as live train running status.

## Verification Status

- `ruff check .` — `All checks passed!`
- `pytest` — `35 passed` across unit, IaC/IAM contracts, Cognito RS256 JWKS / 9-role RBAC / Separation of Duties security tests, Indian Railways provider/freshness/conflict/connection/timetable tests, concurrency (`TransactWriteItems` claims + reservation expiry), OR-Tools + Hypothesis properties, E2E workflows (empty-DB onboarding + live rail delay recovery + happy/infeasible/reject/stale regeneration/isolation), and AI guardrails/fallback tests.
- `cd frontend; npm run build` — clean Vite production build (`0` errors).

> **Note:** Local tests run against isolated thread-safe local DynamoDB/EventBridge/S3/Step Functions emulators and test fixtures under `tests/fixtures/` only. Live AWS integration tests run only after explicit AWS SAM deployment approval.

## Documentation

- [Architecture Overview](docs/ARCHITECTURE.md)
- [Database & Outbox Design](docs/DATABASE_DESIGN.md)
- [API Contracts](docs/API_DOCUMENTATION.md)
- [Security & IAM Architecture](docs/SECURITY.md)
- [Testing & Traceability Matrix](docs/TESTING.md)
- [Architecture Decisions (ADRs)](docs/DECISIONS.md)
- [AWS Deployment & Cost Guide](docs/DEPLOYMENT.md)
- [3-Minute Demo Script](docs/DEMO_SCRIPT.md)
