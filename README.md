# WINTERWISE — Self-Repairing Humanitarian Logistics Intelligence Platform

> **Plan → Disrupt → Understand → Simulate → Repair → Verify → Approve → Recover**

WINTERWISE unifies **Blanket Run** (humanitarian resource distribution), **Fog Mode** (transport & operational disruption intelligence), and **WINTERWISE Self-Repairing Intelligence** (Operational Digital Twin, deterministic Ripple Engine, OR-Tools minimum-change recovery, independent 10-rule verification, durable Step Functions human approval with bounded stale-state regeneration, atomic DynamoDB application + outbox, and append-only audit/replay).

## Core Architecture

- **Frontend:** React + Vite + JavaScript + Tailwind CSS + Zustand + React Router + Recharts + React Flow + Leaflet + AWS Amplify Auth
- **Backend:** Python 3.12 + FastAPI + Pydantic v2 + Mangum on AWS Lambda (3 HTTP API Lambdas + 10 orchestration/task Lambdas)
- **Optimization:** Google OR-Tools (CP-SAT) + NetworkX + Hypothesis property-based tests
- **AI Assistant (P1):** Strands Agents + Amazon Bedrock `Converse` (English & Hindi, 9 strictly authorized read/simulation tools; core platform remains fully operational if Bedrock is unavailable)
- **AWS Serverless Infrastructure (`ap-south-1`):** API Gateway HTTP API, Cognito, Lambda, DynamoDB (single-table + PITR + sparse GSIs), S3 (immutable replay/version snapshots via Transactional Outbox), EventBridge, Step Functions (Standard `.waitForTaskToken`), SNS, CloudWatch, AWS SAM / CloudFormation

## Repository Layout

- `frontend/` — Coordinator Command Centre (16 screens) & mobile-friendly Volunteer Portal
- `backend/` — FastAPI/Mangum entrypoints (`crud_app`, `workflow_app`, `assistant_app`), domain modules (`functions/`), and shared infrastructure (`shared/`)
- `optimizer/` — Pure Python + OR-Tools CP-SAT initial planner, recovery engine, scenario engine, NetworkX ripple engine, and decoupled 10-rule Independent Verifier
- `ai/` — Strands agent, 9 authorized tools, bilingual EN/HI prompts, and safety guardrails
- `infrastructure/` — AWS SAM `template.yaml`, Step Functions `recovery_workflow.asl.json`, IAM policies, EventBridge rules, deployment scripts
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
