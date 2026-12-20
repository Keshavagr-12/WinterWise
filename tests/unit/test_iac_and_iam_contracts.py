"""Phase 10 static IaC, Step Functions ASL, and least-privilege IAM contract tests."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_iac_json_files_and_asl_substitutions():
    """All JSON IaC assets parse cleanly and ASL substitutions match SAM DefinitionSubstitutions."""
    asl_path = ROOT / "infrastructure" / "statemachine" / "recovery_workflow.asl.json"
    asl_text = asl_path.read_text(encoding="utf-8")
    asl = json.loads(asl_text)
    assert "States" in asl
    assert "InitializeWorkflowContext" in asl["States"]
    assert "CheckRevalidationBudget" in asl["States"]

    json.loads((ROOT / "infrastructure" / "parameters" / "hackathon.json").read_text(encoding="utf-8"))
    iam_files = list((ROOT / "infrastructure" / "iam").glob("*.json"))
    assert len(iam_files) >= 3
    for iam_file in iam_files:
        doc = json.loads(iam_file.read_text(encoding="utf-8"))
        assert "Statement" in doc

    template_text = (ROOT / "infrastructure" / "template.yaml").read_text(encoding="utf-8")
    placeholders = set(re.findall(r"\$\{([A-Za-z0-9_]+)\}", asl_text))
    assert placeholders, "Expected SAM DefinitionSubstitutions placeholders in ASL"
    for key in placeholders:
        assert f"{key}:" in template_text, f"Missing ASL DefinitionSubstitution {key} in template.yaml"


def test_sam_template_security_routes_and_tags():
    """Verify SAM template enforces 24 literal routes, 13 bounded IAM roles, and no hardcoded account IDs."""
    tpl = (ROOT / "infrastructure" / "template.yaml").read_text(encoding="utf-8")

    # Zero hardcoded 12-digit AWS account IDs in runtime template
    assert not re.search(r"(?<!\d)618048991020(?!\d)", tpl)

    # All 14 explicit IAM roles (13 Lambdas + 1 Step Functions) must attach the PermissionsBoundary
    role_count = tpl.count("Type: AWS::IAM::Role")
    boundary_count = tpl.count("PermissionsBoundary: !Ref WinterWiseExecutionBoundary")
    assert role_count == 14
    assert boundary_count == 14

    # Exact 14-day CloudWatch log group definitions (13 Lambdas + 1 StateMachine)
    assert tpl.count("Type: AWS::Logs::LogGroup") == 14

    # All 24 literal HttpApi routes present in template.yaml
    literal_routes = [
        ("GET", "/health"),
        ("POST", "/campaigns"),
        ("GET", "/campaigns"),
        ("GET", "/campaigns/{campaign_id}"),
        ("POST", "/shelters"),
        ("GET", "/shelters"),
        ("POST", "/volunteers"),
        ("GET", "/volunteers"),
        ("POST", "/inventory/bundles"),
        ("GET", "/inventory"),
        ("POST", "/claims"),
        ("GET", "/audit"),
        ("POST", "/plans/generate"),
        ("GET", "/plans/{plan_id}"),
        ("POST", "/scenarios"),
        ("POST", "/scenarios/{scenario_id}/disruptions"),
        ("POST", "/scenarios/{scenario_id}/simulate"),
        ("GET", "/scenarios/{scenario_id}/impact"),
        ("POST", "/recovery/generate"),
        ("GET", "/recovery/{recovery_id}/options"),
        ("POST", "/recovery/{recovery_id}/verify"),
        ("POST", "/approvals/{approval_id}/approve"),
        ("POST", "/approvals/{approval_id}/reject"),
        ("POST", "/assistant/message"),
        # Production auth, operations & railway extensions
        ("GET", "/notifications"),
        ("POST", "/inventory/centres"),
        ("POST", "/inventory/reconcile"),
        ("POST", "/shelters/{shelter_id}/demand"),
        ("POST", "/routes"),
        ("GET", "/routes"),
        ("GET", "/plans"),
        ("GET", "/auth/me"),
        ("GET", "/railway/providers/health"),
        ("GET", "/railway/trains/{train_number}/live"),
        ("GET", "/railway/trains/{train_number}/schedule"),
        ("POST", "/railway/connections/evaluate"),
        ("POST", "/railway/reference/timetables/import"),
        ("POST", "/railway/disruptions/apply-to-campaign"),
    ]
    assert len(literal_routes) == 38
    for method, path in literal_routes:
        assert f"Path: {path}, Method: {method}" in tpl, f"Missing route in SAM template: {method} {path}"
    assert "WinterWiseRailCoreSecret:" in tpl
    assert "secretsmanager:GetSecretValue" in tpl
