# WINTERWISE — Self-Repairing Humanitarian Logistics Intelligence Platform

> **Plan → Disrupt → Understand → Simulate → Repair → Verify → Approve → Recover**

WINTERWISE unifies **Blanket Run** (humanitarian resource distribution), **Fog Mode** (transport & operational disruption intelligence), and **WINTERWISE Self-Repairing Intelligence** (Operational Digital Twin, deterministic Ripple Engine, OR-Tools minimum-change recovery, independent 10-rule verification, durable Step Functions human approval with bounded stale-state regeneration, atomic DynamoDB application + Transactional Outbox to S3, and append-only audit/replay).

## Core Architecture

- **Frontend:** React + Vite + JavaScript + Tailwind CSS + Zustand + React Router + Recharts + React Flow + Leaflet + AWS Amplify Auth (16 Command Centre screens + mobile Volunteer Portal)
- **Backend:** Python 3.12 + FastAPI + Pydantic v2 + Mangum on AWS Lambda (3 HTTP API Lambdas covering all 24 literal routes + 10 orchestration/outbox/notification Lambdas)
- **Optimization:** Google OR-Tools (CP-SAT) + NetworkX + Hypothesis property-based tests
- **AI Assistant:** Amazon Bedrock `Converse` / Strands tool architecture (English & Hindi, 9 strictly authorized read/simulation tools; deterministic fallback keeps core platform operational when Bedrock is unavailable)
- **AWS Serverless Infrastructure (`ap-south-1`):** API Gateway HTTP API, Cognito, Lambda (ZIP + ECR image for OR-Tools), DynamoDB (single-table + PITR + sparse `GSI1`/`GSI2`), S3 (immutable replay/audit artifacts via Transactional Outbox), EventBridge, Step Functions (`STANDARD` `.waitForTaskToken`), SNS, CloudWatch (14-day retention), AWS SAM / CloudFormation

## Quick Local Run (No AWS Deployment Required)

1. **Start Combined Backend API (all 24 literal routes):**
   ```powershell
   .\.venv\Scripts\uvicorn.exe backend.local_dev_app:app --reload --port 8000
   ```
2. **Start React Command Centre:**
   ```powershell
   cd frontend
   npm run dev
   ```
3. Open `http://localhost:5173`, sign in on **Login** (`Coordinator` / `Volunteer` / `Auditor`), and click **Seed Delhi Winter Relief** on **Overview**.

## Verification Status (Local Simulation & Unit/Integration/E2E)

- `ruff check .` — `All checks passed!`
- `pytest` — `26 passed` across unit, IaC/IAM contract checks, concurrency (`TransactWriteItems` claims + reservation expiry), OR-Tools mathematical cases + Hypothesis properties, Phase 5–7 E2E workflow tests (happy path, infeasible escalation, rejection, bounded stale-state regeneration max 3, scenario isolation), Phase 8 24-route E2E contract test, and Phase 9 AI authorization boundary / prompt-injection / Bedrock outage fallback tests.
- `cd frontend; npm run build` — clean Vite production bundle (`0` errors).

> **Note:** Local tests run against the thread-safe local DynamoDB/EventBridge/S3/Step Functions emulators. Live AWS integration tests run only after explicit AWS SAM deployment approval.

## Repository Layout

- `frontend/` — Coordinator Command Centre (16 screens) & mobile-friendly Volunteer Portal
- `backend/` — FastAPI/Mangum entrypoints (`crud_app`, `workflow_app`, `assistant_app`, `local_dev_app`), domain & workflow functions (`functions/`), and shared infrastructure (`shared/`)
- `optimizer/` — OR-Tools CP-SAT initial planner, recovery engine, scenario engine, NetworkX ripple engine, and decoupled 10-rule Independent Verifier
- `ai/` — Bilingual EN/HI assistant, 9 authorized read/simulation tools, prompts, and safety guardrails
- `infrastructure/` — AWS SAM `template.yaml`, Step Functions `recovery_workflow.asl.json`, `Dockerfile.optimizer`, parameter files, and least-privilege IAM policies
- `tests/` — Unit, integration, E2E, concurrency, security, and fixture suites
- `docs/` — Architecture, Database Design, API Contracts, Security & IAM, Testing Strategy, Decisions, Deployment, Demo Script

## Synthetic Demo Data Notice

The included **Delhi Winter Relief 2026** demonstration scenario (`5` shelters, `3` collection centres, `8` volunteers, `600` blankets, `500` initial demand) uses synthetic data and explicitly labels simulated fog/train delays as `source: "SIMULATED"`.

## Documentation

- [Architecture Overview](docs/ARCHITECTURE.md)
- [Database & Outbox Design](docs/DATABASE_DESIGN.md)
- [API Contracts (24 Routes)](docs/API_DOCUMENTATION.md)
- [Security & IAM Architecture](docs/SECURITY.md)
- [Testing & Traceability Matrix](docs/TESTING.md)
- [Architecture Decisions (ADRs)](docs/DECISIONS.md)
- [AWS Deployment & Cost Guide](docs/DEPLOYMENT.md)
- [3-Minute Demo Script](docs/DEMO_SCRIPT.md)
