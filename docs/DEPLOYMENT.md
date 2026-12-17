# WINTERWISE — AWS Deployment, Cost Controls & Safe Teardown Guide

## 1. Local Development Execution (Zero AWS Required)

### Backend + Combined 24-Route API
```powershell
.\.venv\Scripts\uvicorn.exe backend.local_dev_app:app --reload --port 8000
```

### Frontend Command Centre & Volunteer Portal
```powershell
cd frontend
npm run dev
```

Open `http://localhost:5173`. Local authentication uses explicit development headers (`WINTERWISE_ENV=local`, `WINTERWISE_ALLOW_LOCAL_DEV_AUTH=true`). In AWS (`WINTERWISE_ENV=aws`), Cognito JWT claims (`sub`, `custom:tenantId`, `custom:volunteerId`, `cognito:groups`) are required and local dev auth headers are rejected.

---

## 2. Package Size Measurement & Packaging Strategy

Measured from `.venv/Lib/site-packages` (excluding test/dev libraries):
- **With OR-Tools + transitive scientific libs (`ortools` 81.15 MB, `pandas` 70.14 MB, `numpy` 31.43 MB + `numpy.libs` 20.18 MB):** `278.59 MB` unzipped — **exceeds AWS Lambda's 250 MB unzipped ZIP limit**.
- **Without OR-Tools/NumPy/Pandas:** `144.52 MB` unzipped (`119.53 MB` excluding runtime-provided `boto3`).

Therefore:
1. **Container Image Packaging (`infrastructure/Dockerfile.optimizer`):** Used for the 3 OR-Tools-enabled Lambdas (`WorkflowApiFunction`, `OptimizerFunction`, `AssistantApiFunction`) via `PackageType: Image` on Amazon ECR.
2. **ZIP Packaging (`infrastructure/requirements-zip.txt`):** Used for the remaining 10 lightweight Python 3.12 Lambdas (`CrudApiFunction`, `LoadStateFunction`, `RippleImpactFunction`, `VerifierFunction`, `ApprovalGateFunction`, `RevalidateFunction`, `PlanApplyFunction`, `AuditArchiverFunction`, `OutboxRelayFunction`, `NotificationFunction`). Before `sam build` for ZIP functions, ensure only `infrastructure/requirements-zip.txt` is installed into the ZIP artifact rather than root `requirements.txt` (which includes `ortools` and `pytest`).

> **Note:** Linux `manylinux` wheel sizes must be re-verified when building the Linux Docker/SAM artifact (`public.ecr.aws/lambda/python:3.12`) before pushing to ECR.

---

## 3. Pre-Deployment Verification Checklist & Owner Credentials

Run these checks **before** approving any deployment:

1. **Application Test & Lint Suite:**
   ```powershell
   .\.venv\Scripts\ruff.exe check .
   .\.venv\Scripts\pytest.exe
   cd frontend; npm run build
   ```
2. **YAML & JSON Validation:**
   - Validate `infrastructure/template.yaml` and `infrastructure/statemachine/recovery_workflow.asl.json`.
   - Validate `sam validate --lint` once AWS SAM CLI is installed.
   - Validate Step Functions ASL against `ap-south-1`:
     ```powershell
     aws stepfunctions validate-state-machine-definition --definition file://infrastructure/statemachine/recovery_workflow.asl.json --profile winterwise --region ap-south-1 --no-cli-pager
     ```
3. **IAM Least-Privilege & Boundaries:**
   - Attach `infrastructure/iam/WINTERWISE-Deployer-Discovery.json` + `infrastructure/iam/WINTERWISE-Deployer-Provisioning.json` via account admin **only** for the WINTERWISE deployment principal (never attach `AdministratorAccess`).
   - Confirm every Lambda and Step Functions execution role attaches `WinterWiseExecutionBoundary`.
4. **Indian Railways Live Provider Secret Setup (After Deploy):**
   - Official CRIS/NTES access requires institutional partner onboarding and remains `UNAVAILABLE` without a partner agreement.
   - `RailCore` (`https://ir.railcore.tech/v1`) is the configured live adapter and defaults to `CONFIGURED_NOT_ACTIVE`. To enable live train lookups after deployment, store your key cleanly in AWS Secrets Manager (`winterwise/railcore-api-key-<EnvironmentName>`, key `RAILCORE_API_KEY`) and set `ENABLE_RAILWAY_LIVE=true`. **Never place API keys in `.env` commits or Vite `VITE_*` frontend variables.**
5. **Bedrock Readiness in `ap-south-1`:**
   - Verify model access / inference profile availability for `qwen.qwen3-32b-v1:0` (or configured model) before toggling `BedrockEnabled=true`.

---

## 4. AWS Budget Alerts (50%, 80%, 100%)

> **Important:** AWS Budget notifications are **alerts**, not guaranteed hard spending limits.

Create a \$10 USD 4-day hackathon budget alert before deploying (`ap-south-1` workloads still trigger `us-east-1` billing metrics via AWS Budgets):
- **Threshold 50%** (\$5.00 actual/forecasted) → SNS / Coordinator email alert.
- **Threshold 80%** (\$8.00) → SNS / Coordinator email alert.
- **Threshold 100%** (\$10.00) → SNS / Coordinator email alert.

### Realistic 4-Day Cost Estimate (Hackathon Demo Load in `ap-south-1`)
| Service | Expected 4-Day Hackathon Usage | Estimated Cost |
| --- | --- | --- |
| AWS Lambda + API Gateway HTTP API | ~5,000 requests, 512–1024 MB | \$0.00 – \$0.25 (Free Tier covers most) |
| Amazon DynamoDB (`PAY_PER_REQUEST` + PITR) | < 10 MB storage, < 50k R/W units | \$0.05 – \$0.40 |
| AWS Step Functions (`STANDARD`) | ~200 recovery workflows × ~16 transitions | \$0.08 |
| Amazon ECR | 1 shared ~350 MB compressed Python 3.12 image | \$0.04 |
| Amazon S3 + CloudWatch Logs (14d retention) | < 100 MB artifacts + < 200 MB logs | \$0.05 |
| Amazon EventBridge + SNS + Cognito | Free Tier (< 1M events, < 50k MAU) | \$0.00 |
| Amazon Bedrock (`BedrockEnabled=false` until live demo) | ~100 Converse turns (optional P1) | \$0.10 – \$0.60 |
| **Total Estimated 4-Day Cost** | Tagged `Project=WINTERWISE`, `Environment=Hackathon` | **\$0.32 – \$1.42 USD** |

---

## 5. Deployment Steps (Requires Explicit Approval + SAM CLI + Docker)

```powershell
# 1. Build container + SAM artifacts (with Docker Desktop running)
sam build --template-file infrastructure/template.yaml

# 2. Review CloudFormation Change Set before executing
sam deploy `
  --template-file .aws-sam/build/template.yaml `
  --stack-name winterwise-hackathon `
  --region ap-south-1 `
  --profile winterwise `
  --capabilities CAPABILITY_NAMED_IAM `
  --resolve-s3 `
  --resolve-image-repos `
  --no-execute-changeset `
  --parameter-overrides EnvironmentName=Hackathon BedrockEnabled=false
```

Inspect the Change Set resources and IAM changes in CloudFormation before executing.

---

## 6. Safe Teardown After Hackathon

1. Empty the versioned/artifact S3 bucket (and any SAM managed S3/ECR repo):
   ```powershell
   aws s3 rm s3://winterwise-artifacts-618048991020-ap-south-1 --recursive --profile winterwise --region ap-south-1 --no-cli-pager
   ```
2. Delete the CloudFormation stack cleanly:
   ```powershell
   aws cloudformation delete-stack --stack-name winterwise-hackathon --profile winterwise --region ap-south-1 --no-cli-pager
   ```
3. Verify `DELETE_COMPLETE` and confirm zero orphaned ECR repositories or CloudWatch LogGroups remain.
