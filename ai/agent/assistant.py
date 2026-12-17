"""Bilingual EN/HI Operations Assistant using Bedrock Converse + deterministic fallback."""

from __future__ import annotations

import json
import re
from typing import Any

from ai.prompts.system import SYSTEM_PROMPT
from ai.safety.guardrails import detect_prompt_injection_or_forbidden_intent
from ai.tools.registry import AuthorizedToolExecutor
from backend.shared.auth import AuthContext
from backend.shared.config import Settings, get_settings
from backend.shared.database import Repository


def _build_bedrock_tool_config() -> dict[str, Any]:
    tools = [
        ("getOperationalStatus", "Get campaign operational overview, stock, demand, and active plan."),
        ("getVolunteerDetails", "Get volunteer profiles, capacities, and availability slots."),
        ("getShelterDemand", "Get shelter blanket demand, shortages, urgency, and deadlines."),
        ("simulateDisruption", "Run isolated SIMULATED What-If disruption without mutating live records."),
        ("analyzeRippleImpact", "Run deterministic Ripple Engine causal impact traversal."),
        ("generateRecoveryPlans", "Generate OR-Tools minimum-change recovery candidates (SIMULATED)."),
        ("compareRecoveryPlans", "Compare recovery alternatives by RQS, coverage, lateness, and diffs."),
        ("verifyRecoveryPlan", "Run decoupled 10-rule Independent Verifier on recovery candidates."),
        ("getAuditHistory", "Fetch recent append-only audit and replay events."),
    ]
    return {
        "tools": [
            {
                "toolSpec": {
                    "name": name,
                    "description": desc,
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {
                                "volunteerId": {"type": "string"},
                                "shelterId": {"type": "string"},
                                "eventType": {"type": "string"},
                                "affectedEntityId": {"type": "string"},
                                "delayMinutes": {"type": "integer"},
                            },
                        }
                    },
                }
            }
            for name, desc in tools
        ]
    }


def _select_deterministic_tools(
    message: str, executor: AuthorizedToolExecutor
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Deterministic tool routing when Bedrock is disabled or unavailable."""
    low = message.lower()
    calls: list[dict[str, Any]] = []
    results: dict[str, Any] = {}

    if any(k in low for k in ["ravi", "volunteer", "vol-", "nahi aaya", "cannot come"]):
        vols = executor.execute("getVolunteerDetails", {})
        calls.append({"tool": "getVolunteerDetails", "args": {}})
        results["volunteers"] = vols
        target_vid = "vol-ravi"
        for v in vols.get("volunteers", []):
            if v["volunteerId"].lower() in low or v.get("nameHandle", "").lower().split()[0] in low:
                target_vid = v["volunteerId"]
                break
        rip = executor.execute(
            "analyzeRippleImpact",
            {"eventType": "TRAIN_DELAY", "affectedEntityId": target_vid, "delayMinutes": 45},
        )
        calls.append({"tool": "analyzeRippleImpact", "args": {"affectedEntityId": target_vid}})
        results["ripple"] = rip

    if any(
        k in low
        for k in ["what if", "what-if", "simulate", "plan b", "compare", "recovery", "better", "kaunse shelters"]
    ):
        cmp_res = executor.execute("compareRecoveryPlans", {"delayMinutes": 45})
        calls.append({"tool": "compareRecoveryPlans", "args": {"delayMinutes": 45}})
        results["comparison"] = cmp_res

    if any(k in low for k in ["shelter", "demand", "risk", "shortage"]):
        sh_res = executor.execute("getShelterDemand", {})
        calls.append({"tool": "getShelterDemand", "args": {}})
        results["shelters"] = sh_res

    if any(k in low for k in ["audit", "history", "replay"]):
        aud = executor.execute("getAuditHistory", {})
        calls.append({"tool": "getAuditHistory", "args": {}})
        results["audit"] = aud

    if not calls:
        st = executor.execute("getOperationalStatus", {})
        calls.append({"tool": "getOperationalStatus", "args": {}})
        results["status"] = st

    return calls, results


def _format_deterministic_reply(language: str, results: dict[str, Any], degraded: bool) -> str:
    prefix_hi = "[Bedrock अनुपलब्ध — निर्धारणवादी मोड (SIMULATED)] " if degraded else ""
    prefix_en = "[Deterministic Operations Summary — SIMULATED] " if degraded else ""

    if language == "hi" or any(w in json.dumps(results) for w in []):
        pass

    if language == "hi":
        parts = [prefix_hi + "शीतकालीन राहत संचालन रिपोर्ट:"]
        if "ripple" in results:
            r = results["ripple"]
            sh_names = [s["shelter_name"] for s in r.get("shelter_impacts", [])]
            parts.append(
                f"• रिपल प्रभाव: {r.get('affected_blankets', 0)} कंबल और "
                f"{r.get('at_risk_beneficiaries', 0)} लाभार्थी प्रभावित; "
                f"प्रभावित शेल्टर: {', '.join(sh_names) if sh_names else 'कोई नहीं'}।"
            )
        if "comparison" in results:
            cands = results["comparison"].get("comparison", [])
            if cands:
                top = cands[0]
                parts.append(
                    f"• श्रेष्ठ रिकवरी विकल्प ({top['strategy']}): {top['peopleCovered']} लोग कवर, "
                    f"RQS={top['rqs']}, सत्यापन={top['verificationStatus']} (केवल समन्वयक अनुमोदन आवश्यक)।"
                )
        if "shelters" in results:
            top_sh = results["shelters"].get("shelters", [])[:3]
            parts.append("• शीर्ष शेल्टर: " + ", ".join(f"{s['name']} ({s['requiredBlankets']} कंबल)" for s in top_sh))
        if "status" in results:
            st = results["status"]
            parts.append(
                f"• अभियान स्थिति: {st['shelterCount']} शेल्टर, {st['totalBlanketStock']} स्टॉक कंबल, "
                f"{st['totalShelterDemand']} कुल मांग।"
            )
        if "audit" in results:
            parts.append(f"• ऑडिट इतिहास: {len(results['audit'].get('events', []))} रिकॉर्ड उपलब्ध।")
        return "\n".join(parts)

    parts = [prefix_en + "WINTERWISE Operations Report:"]
    if "ripple" in results:
        r = results["ripple"]
        sh_names = [s["shelter_name"] for s in r.get("shelter_impacts", [])]
        parts.append(
            f"- Ripple Impact (SIMULATED): {r.get('affected_blankets', 0)} blankets & "
            f"{r.get('at_risk_beneficiaries', 0)} beneficiaries at risk; shelters: "
            f"{', '.join(sh_names) if sh_names else 'None'}."
        )
    if "comparison" in results:
        cands = results["comparison"].get("comparison", [])
        if cands:
            top = cands[0]
            parts.append(
                f"- Top Verified Recovery ({top['strategy']}): covers {top['peopleCovered']} people, "
                f"unmet={top['unmetDemand']}, RQS={top['rqs']}, verification={top['verificationStatus']}."
            )
    if "shelters" in results:
        top_sh = results["shelters"].get("shelters", [])[:3]
        parts.append("- Top Priority Shelters: " + ", ".join(f"{s['name']} ({s['requiredBlankets']})" for s in top_sh))
    if "status" in results:
        st = results["status"]
        parts.append(
            f"- Campaign Status: {st['shelterCount']} shelters, {st['totalBlanketStock']} stock, "
            f"{st['totalShelterDemand']} total demand."
        )
    if "audit" in results:
        parts.append(f"- Audit History: {len(results['audit'].get('events', []))} recorded events.")
    return "\n".join(parts)


def run_assistant_turn(
    repo: Repository,
    ctx: AuthContext,
    campaign_id: str,
    message: str,
    language: str = "en",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Execute one assistant query via Amazon Bedrock Converse (or deterministic fallback if unavailable).
    """
    cfg = settings or get_settings()
    blocked_reason = detect_prompt_injection_or_forbidden_intent(message)
    if blocked_reason:
        return {
            "reply": blocked_reason,
            "language": language,
            "toolCalls": [],
            "degradedMode": False,
            "blocked": True,
        }

    # Auto-detect Hindi script if caller didn't explicitly toggle language
    if re.search(r"[\u0900-\u097F]", message) or any(
        w in message.lower() for w in ["nahi", "kaunse", "kya", "toh"]
    ):
        effective_lang = "hi"
    else:
        effective_lang = language

    executor = AuthorizedToolExecutor(repo, ctx, campaign_id)

    if cfg.bedrock_enabled:
        try:
            import boto3

            model_id = cfg.bedrock_inference_profile_id or cfg.bedrock_model_id
            client = boto3.client("bedrock-runtime", region_name=cfg.aws_region)
            messages: list[dict[str, Any]] = [
                {
                    "role": "user",
                    "content": [{"text": f"[language={effective_lang}] {message}"}],
                }
            ]
            tool_cfg = _build_bedrock_tool_config()
            tool_calls_log: list[dict[str, Any]] = []

            for _ in range(4):
                resp = client.converse(
                    modelId=model_id,
                    system=[{"text": SYSTEM_PROMPT}],
                    messages=messages,
                    toolConfig=tool_cfg,
                    inferenceConfig={"maxTokens": 700, "temperature": 0.1},
                )
                out_msg = resp["output"]["message"]
                messages.append(out_msg)
                stop_reason = resp.get("stopReason")
                if stop_reason != "tool_use":
                    text_parts = [c["text"] for c in out_msg.get("content", []) if "text" in c]
                    return {
                        "reply": "\n".join(text_parts),
                        "language": effective_lang,
                        "toolCalls": tool_calls_log,
                        "degradedMode": False,
                    }

                tool_results_content = []
                for block in out_msg.get("content", []):
                    if "toolUse" in block:
                        tu = block["toolUse"]
                        t_name = tu["name"]
                        t_args = tu.get("input", {})
                        tool_calls_log.append({"tool": t_name, "args": t_args})
                        res_data = executor.execute(t_name, t_args)
                        tool_results_content.append(
                            {
                                "toolResult": {
                                    "toolUseId": tu["toolUseId"],
                                    "content": [{"json": res_data}],
                                }
                            }
                        )
                messages.append({"role": "user", "content": tool_results_content})
        except Exception:
            # Graceful Bedrock outage fallback: deterministic tools keep assistant informative
            calls, results = _select_deterministic_tools(message, executor)
            return {
                "reply": _format_deterministic_reply(effective_lang, results, degraded=True),
                "language": effective_lang,
                "toolCalls": calls,
                "degradedMode": True,
            }

    calls, results = _select_deterministic_tools(message, executor)
    return {
        "reply": _format_deterministic_reply(effective_lang, results, degraded=False),
        "language": effective_lang,
        "toolCalls": calls,
        "degradedMode": False,
    }
