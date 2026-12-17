"""Bilingual EN/HI Grounded Operations Assistant (Bedrock Converse + permission-aware tools)."""

from __future__ import annotations

import re
from typing import Any

from ai.prompts.system import SYSTEM_PROMPT
from ai.safety.guardrails import (
    TOOL_REQUIRED_PERMISSION,
    detect_prompt_injection_or_forbidden_intent,
)
from ai.tools.registry import AuthorizedToolExecutor
from backend.shared.auth import AuthContext, Permission
from backend.shared.config import Settings, get_settings
from backend.shared.database import Repository
from backend.shared.validation import utc_now_iso

_TOOL_DESCRIPTIONS: list[tuple[str, str]] = [
    ("getOperationalStatus", "Get campaign operational overview, stock, demand, and active plan."),
    ("getVolunteerDetails", "Get volunteer profiles, assigned trains, capacities, and availability slots."),
    ("getShelterDemand", "Get shelter blanket demand, shortages, urgency, and deadlines."),
    ("getShelterInventory", "Get collection centre blanket stock, damaged count, and bundles."),
    ("getDeliveryStatus", "Get current distribution assignments, late deliveries, and bundle status."),
    ("getTrainStatus", "Query live Indian Railways train status with explicit freshness/unavailable state."),
    ("getTrainSchedule", "Query schedule or imported REFERENCE timetable for an Indian Railways train."),
    ("evaluateConnection", "Deterministically evaluate two-leg railway transfer feasibility."),
    ("simulateDisruption", "Run isolated SIMULATED What-If disruption without mutating live records."),
    ("analyzeRippleImpact", "Run deterministic Ripple Engine causal impact traversal."),
    ("generateRecoveryPlans", "Generate OR-Tools minimum-change recovery candidates (SIMULATED)."),
    ("compareRecoveryPlans", "Compare recovery alternatives by RQS, coverage, lateness, and diffs."),
    ("verifyRecoveryPlan", "Run decoupled 10-rule Independent Verifier on recovery candidates."),
    ("getAuditHistory", "Fetch recent append-only audit and replay events."),
    ("generateOperationalReport", "Generate a grounded summary report combining logistics & railway state."),
]


def _build_bedrock_tool_config(ctx: AuthContext) -> dict[str, Any]:
    """Expose strictly those tools allowed by the authenticated user's RBAC permissions."""
    allowed = [
        (name, desc)
        for name, desc in _TOOL_DESCRIPTIONS
        if ctx.has_permission(TOOL_REQUIRED_PERMISSION[name])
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
                                "trainNumber": {"type": "string"},
                                "journeyDate": {"type": "string"},
                                "eventType": {"type": "string"},
                                "affectedEntityId": {"type": "string"},
                                "delayMinutes": {"type": "integer"},
                            },
                        }
                    },
                }
            }
            for name, desc in allowed
        ]
    }


def _select_deterministic_tools(
    message: str, executor: AuthorizedToolExecutor, ctx: AuthContext
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Permission-aware deterministic tool routing when Bedrock is disabled or unavailable."""
    low = message.lower()
    calls: list[dict[str, Any]] = []
    results: dict[str, Any] = {}

    # Detect explicit out-of-domain requests (ticketing/hotels/unrelated topics)
    if any(k in low for k in ["book ticket", "book a flight", "pnr booking", "weather forecast", "stock price"]):
        results["outOfScope"] = True
        return calls, results

    # Railway queries
    train_match = re.search(r"\b(\d{4,5})\b", low)
    if train_match or any(k in low for k in ["train", "rail", "delay", "delayed", "station", "ट्रेन", "रेल", "विलंब"]):
        tno = train_match.group(1) if train_match else None
        if tno and ctx.has_permission(Permission.RAILWAY_READ):
            tr_res = executor.execute("getTrainStatus", {"trainNumber": tno})
            calls.append({"tool": "getTrainStatus", "args": {"trainNumber": tno}})
            results["trainStatus"] = tr_res

    # Disruption What-If & recovery queries (role-gated)
    if any(
        k in low
        for k in [
            "cannot come",
            "nahi aaya",
            "unavailable",
            "volunteer",
            "ripple",
            "स्वयंसेवक",
            "नहीं आया",
            "प्रभावित",
        ]
    ):
        vols = executor.execute("getVolunteerDetails", {})
        calls.append({"tool": "getVolunteerDetails", "args": {}})
        results["volunteers"] = vols
        vol_list = vols.get("volunteers", [])
        target_vid = None
        for v in vol_list:
            first_token = v.get("nameHandle", "").lower().split()[0] if v.get("nameHandle") else ""
            if v["volunteerId"].lower() in low or (first_token and first_token in low):
                target_vid = v["volunteerId"]
                break
        if not target_vid and vol_list:
            target_vid = vol_list[0]["volunteerId"]
        if target_vid and results.get("volunteers"):
            rip = executor.execute(
                "analyzeRippleImpact",
                {"eventType": "TRAIN_DELAY", "affectedEntityId": target_vid, "delayMinutes": 45},
            )
            calls.append({"tool": "analyzeRippleImpact", "args": {"affectedEntityId": target_vid}})
            results["ripple"] = rip

    if any(
        k in low
        for k in [
            "what if",
            "what-if",
            "simulate",
            "plan b",
            "compare",
            "recovery",
            "kaunse shelters",
            "शेल्टर प्रभावित",
            "रिकवरी",
        ]
    ):
        if ctx.has_permission(Permission.RECOVERY_GENERATE):
            cmp_res = executor.execute("compareRecoveryPlans", {"delayMinutes": 45})
            calls.append({"tool": "compareRecoveryPlans", "args": {"delayMinutes": 45}})
            results["comparison"] = cmp_res

    if any(k in low for k in ["shelter", "demand", "shortage", "unmet", "शेल्टर", "मांग", "कमी"]):
        sh_res = executor.execute("getShelterDemand", {})
        calls.append({"tool": "getShelterDemand", "args": {}})
        results["shelters"] = sh_res

    if any(k in low for k in ["inventory", "stock", "centre", "blanket", "स्टॉक", "कंबल", "इन्वेंटरी"]):
        inv = executor.execute("getShelterInventory", {})
        calls.append({"tool": "getShelterInventory", "args": {}})
        results["inventory"] = inv

    if any(k in low for k in ["delivery", "deliveries", "late", "approval", "pending"]):
        st = executor.execute("getOperationalStatus", {})
        deliv = executor.execute("getDeliveryStatus", {})
        calls.append({"tool": "getOperationalStatus", "args": {}})
        calls.append({"tool": "getDeliveryStatus", "args": {}})
        results["status"] = st
        results["deliveries"] = deliv

    if any(k in low for k in ["audit", "history", "replay"]):
        if ctx.has_permission(Permission.AUDIT_READ):
            aud = executor.execute("getAuditHistory", {})
            calls.append({"tool": "getAuditHistory", "args": {}})
            results["audit"] = aud

    if any(k in low for k in ["report", "summary", "overview"]) or not calls:
        rep = executor.execute("generateOperationalReport", {})
        calls.append({"tool": "generateOperationalReport", "args": {}})
        results["report"] = rep
        if "status" not in results:
            results["status"] = rep["summary"]

    return calls, results


def _format_deterministic_reply(language: str, results: dict[str, Any], degraded: bool) -> str:
    now_utc = utc_now_iso()
    if results.get("outOfScope"):
        if language == "hi":
            return (
                "यह प्रश्न WINTERWISE मानवीय रसद, रेलवे व्यवधान या रिकवरी संचालन के दायरे से बाहर है। "
                "मैं शेल्टर मांग, इन्वेंटरी, ट्रेन स्थिति और सत्यापित रिकवरी योजनाओं में सहायता कर सकता हूँ।"
            )
        return (
            "I cannot complete requests outside WINTERWISE humanitarian logistics and railway "
            "disruption intelligence (retrieved at " + now_utc + "). Ask about blanket shortages, "
            "shelter demand, train running status, ripple impact, or verified recovery plans."
        )

    sim_tag = " · SIMULATED" if ("ripple" in results or "comparison" in results) else ""
    if language == "hi":
        hdr = (
            f"[Bedrock अनुपलब्ध — निर्धारणवादी ग्राउंडेड मोड{sim_tag} | समय: {now_utc}]"
            if degraded
            else f"[WINTERWISE संचालन रिपोर्ट{sim_tag} | समय: {now_utc}]"
        )
        parts = [hdr]
        if "trainStatus" in results:
            ts = results["trainStatus"]
            fresh = ts.get("provenance", {}).get("freshness", "UNKNOWN")
            parts.append(
                f"• ट्रेन {ts.get('trainNumber')}: स्थिति={ts.get('operationalStatus')} "
                f"(डेटा श्रेणी={fresh}; विवरण: {ts.get('message') or ts.get('delayMinutes', 'उपलब्ध')})"
            )
        if "ripple" in results and "error" not in results["ripple"]:
            r = results["ripple"]
            sh_names = [s["shelter_name"] for s in r.get("shelter_impacts", [])]
            parts.append(
                f"• रिपल प्रभाव (SIMULATED): {r.get('affected_blankets', 0)} कंबल प्रभावित; "
                f"शेल्टर: {', '.join(sh_names) if sh_names else 'कोई नहीं'}।"
            )
        if "comparison" in results:
            cands = results["comparison"].get("comparison", [])
            if cands:
                top = cands[0]
                parts.append(
                    f"• श्रेष्ठ रिकवरी विकल्प ({top['strategy']}): {top['peopleCovered']} लोग कवर, "
                    f"RQS={top['rqs']}, सत्यापन={top['verificationStatus']} (समन्वयक अनुमोदन आवश्यक)।"
                )
        if "shelters" in results:
            top_sh = results["shelters"].get("shelters", [])[:3]
            sh_txt = ", ".join(f"{s['name']} (कमी={s.get('shortage', 0)})" for s in top_sh) or "कोई शेल्टर नहीं"
            parts.append(f"• शीर्ष शेल्टर मांग: {sh_txt}")
        if "status" in results:
            st = results["status"]
            parts.append(
                f"• अभियान स्थिति: {st['shelterCount']} शेल्टर, {st['totalBlanketStock']} स्टॉक, "
                f"{st['totalShelterDemand']} कुल मांग, लंबित अनुमोदन={st.get('pendingApprovalsCount', 0)}।"
            )
        return "\n".join(parts)

    hdr = (
        f"[Bedrock Unavailable — Deterministic Grounded Mode{sim_tag} | Retrieved: {now_utc}]"
        if degraded
        else f"[WINTERWISE Grounded Operations Summary{sim_tag} | Retrieved: {now_utc}]"
    )
    parts = [hdr]
    if "trainStatus" in results:
        ts = results["trainStatus"]
        prov = ts.get("provenance", {})
        parts.append(
            f"- Train {ts.get('trainNumber')} ({prov.get('dataCategory', 'LIVE_STATUS')} / "
            f"freshness={prov.get('freshness', 'UNKNOWN')}): status={ts.get('operationalStatus')}, "
            f"delay={ts.get('delayMinutes')}, msg={ts.get('message') or 'verified'}"
        )
    if "ripple" in results and "error" not in results["ripple"]:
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
                f"- Top Verified Recovery (SIMULATED / {top['strategy']}): covers {top['peopleCovered']} people, "
                f"unmet={top['unmetDemand']}, RQS={top['rqs']}, verification={top['verificationStatus']}."
            )
    if "shelters" in results:
        top_sh = results["shelters"].get("shelters", [])[:3]
        parts.append(
            "- Highest-Demand Shelters: "
            + (", ".join(f"{s['name']} (shortage={s.get('shortage', 0)})" for s in top_sh) or "None registered")
        )
    if "inventory" in results:
        inv = results["inventory"]
        parts.append(
            f"- Inventory (OPERATIONAL_RECORDS): available={inv.get('totalAvailableBlankets', 0)}, "
            f"damaged={inv.get('totalDamagedBlankets', 0)} across {len(inv.get('centres', []))} centres."
        )
    if "deliveries" in results:
        d = results["deliveries"]
        parts.append(
            f"- Delivery Tracking: plan={d.get('planId') or 'None'} v{d.get('activeVersion') or 0}, "
            f"lateDeliveries={d.get('lateDeliveriesCount', 0)}."
        )
    if "status" in results:
        st = results["status"]
        parts.append(
            f"- Campaign Status (VERIFIED_OPERATIONAL_STORE): {st['shelterCount']} shelters, "
            f"{st['totalBlanketStock']} blanket stock, {st['totalShelterDemand']} total demand, "
            f"pendingApprovals={st.get('pendingApprovalsCount', 0)}."
        )
    if "audit" in results:
        parts.append(f"- Audit History: {len(results['audit'].get('events', []))} append-only records.")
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
    Execute one grounded assistant query via Bedrock Converse or permission-aware deterministic fallback.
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
                {"role": "user", "content": [{"text": f"[language={effective_lang}] {message}"}]}
            ]
            tool_cfg = _build_bedrock_tool_config(ctx)
            tool_calls_log: list[dict[str, Any]] = []

            for _ in range(4):
                resp = client.converse(
                    modelId=model_id,
                    system=[{"text": SYSTEM_PROMPT}],
                    messages=messages,
                    toolConfig=tool_cfg,
                    inferenceConfig={"maxTokens": 800, "temperature": 0.1},
                )
                out_msg = resp["output"]["message"]
                messages.append(out_msg)
                if resp.get("stopReason") != "tool_use":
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
            calls, results = _select_deterministic_tools(message, executor, ctx)
            return {
                "reply": _format_deterministic_reply(effective_lang, results, degraded=True),
                "language": effective_lang,
                "toolCalls": calls,
                "degradedMode": True,
            }

    calls, results = _select_deterministic_tools(message, executor, ctx)
    return {
        "reply": _format_deterministic_reply(effective_lang, results, degraded=False),
        "language": effective_lang,
        "toolCalls": calls,
        "degradedMode": False,
    }
