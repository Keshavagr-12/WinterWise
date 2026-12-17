"""Implementation of the 9 strictly authorized AI Operations Assistant tools."""

from __future__ import annotations

from typing import Any

from ai.safety.guardrails import validate_tool_invocation
from backend.functions.planning.problem_builder import (
    build_problem_from_records,
    load_campaign_records,
)
from backend.shared.auth import AuthContext
from backend.shared.database import Repository
from backend.shared.security import authorize_campaign_access
from backend.shared.validation import redact_sensitive_fields
from optimizer.models.domain import DeliveryAssignment
from optimizer.recovery_engine.engine import generate_recovery_candidates
from optimizer.ripple_engine.engine import analyze_ripple_impact
from optimizer.scenario_engine.simulator import run_isolated_simulation
from optimizer.verifier.verifier import verify_plan_independently


class AuthorizedToolExecutor:
    """Executes only the 9 read/simulation tools bound to verified tenant & campaign context."""

    def __init__(self, repo: Repository, ctx: AuthContext, campaign_id: str) -> None:
        self.repo = repo
        self.ctx = ctx
        self.campaign_id = campaign_id
        authorize_campaign_access(repo, ctx, campaign_id)

    def execute(self, tool_name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        params = args or {}
        validate_tool_invocation(tool_name, self.ctx.tenant_id, params.get("tenantId"))
        fn = getattr(self, f"_tool_{tool_name}")
        return fn(params)

    def _latest_plan(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        plans, _ = self.repo.query(
            f"TENANT#{self.ctx.tenant_id}#CAMP#{self.campaign_id}#TYPE#PLAN",
            index_name="GSI1",
        )
        if not plans:
            return None, None
        plan = plans[0]
        ver = int(plan.get("activeVersion", 1))
        pk_plan = f"TENANT#{self.ctx.tenant_id}#CAMP#{self.campaign_id}#PLAN#{plan['planId']}"
        snap = self.repo.get_item(pk_plan, f"VER#v{ver:04d}")
        return plan, snap

    def _tool_getOperationalStatus(self, _args: dict[str, Any]) -> dict[str, Any]:
        recs = load_campaign_records(self.repo, self.ctx.tenant_id, self.campaign_id)
        plan, snap = self._latest_plan()
        return {
            "campaign": recs["campaign"],
            "shelterCount": len(recs["shelters"]),
            "centreCount": len(recs["centres"]),
            "volunteerCount": len(recs["volunteers"]),
            "totalBlanketStock": sum(int(c.get("availableBlankets", 0)) for c in recs["centres"]),
            "totalShelterDemand": sum(int(s.get("requiredBlankets", 0)) for s in recs["shelters"]),
            "activePlan": redact_sensitive_fields(plan) if plan else None,
            "activeAssignmentsCount": len(snap.get("assignments", [])) if snap else 0,
        }

    def _tool_getVolunteerDetails(self, args: dict[str, Any]) -> dict[str, Any]:
        recs = load_campaign_records(self.repo, self.ctx.tenant_id, self.campaign_id)
        vid = args.get("volunteerId")
        vols = recs["volunteers"]
        if vid:
            vols = [v for v in vols if v["volunteerId"] == vid or vid.lower() in v.get("nameHandle", "").lower()]
        return {"volunteers": vols}

    def _tool_getShelterDemand(self, args: dict[str, Any]) -> dict[str, Any]:
        recs = load_campaign_records(self.repo, self.ctx.tenant_id, self.campaign_id)
        sid = args.get("shelterId")
        shelters = recs["shelters"]
        if sid:
            shelters = [s for s in shelters if s["shelterId"] == sid or sid.lower() in s.get("name", "").lower()]
        shelters.sort(key=lambda s: float(s.get("priorityScore", 0)), reverse=True)
        return {"shelters": shelters}

    def _tool_simulateDisruption(self, args: dict[str, Any]) -> dict[str, Any]:
        recs = load_campaign_records(self.repo, self.ctx.tenant_id, self.campaign_id)
        plan, snap = self._latest_plan()
        if not plan or not snap:
            return {"error": "No active operational plan exists yet"}
        disruption = {
            "disruptionId": "disr-ai-sim",
            "eventType": args.get("eventType", "TRAIN_DELAY"),
            "affectedEntityId": args.get("affectedEntityId", recs["volunteers"][0]["volunteerId"]),
            "delayMinutes": int(args.get("delayMinutes", 45)),
            "source": "SIMULATED",
        }
        return run_isolated_simulation(
            campaign_id=self.campaign_id,
            live_records=recs,
            base_plan_id=plan["planId"],
            base_version=int(plan.get("activeVersion", 1)),
            base_assignments=snap.get("assignments", []),
            disruption=disruption,
            overrides={"unavailableVolunteerIds": args.get("unavailableVolunteerIds", [])},
        )

    def _tool_analyzeRippleImpact(self, args: dict[str, Any]) -> dict[str, Any]:
        recs = load_campaign_records(self.repo, self.ctx.tenant_id, self.campaign_id)
        plan, snap = self._latest_plan()
        if not plan or not snap:
            return {"error": "No active operational plan exists yet"}
        disruption = {
            "disruptionId": args.get("disruptionId", "disr-ai-ripple"),
            "eventType": args.get("eventType", "TRAIN_DELAY"),
            "affectedEntityId": args.get("affectedEntityId", recs["volunteers"][0]["volunteerId"]),
            "delayMinutes": int(args.get("delayMinutes", 45)),
            "source": "SIMULATED",
        }
        rep = analyze_ripple_impact(
            campaign_id=self.campaign_id,
            records=recs,
            assignments=snap.get("assignments", []),
            disruption=disruption,
            source_version=int(plan.get("activeVersion", 1)),
        )
        return rep.model_dump()

    def _tool_generateRecoveryPlans(self, args: dict[str, Any]) -> dict[str, Any]:
        sim = self._tool_simulateDisruption(args)
        return sim.get("recovery", sim)

    def _tool_compareRecoveryPlans(self, args: dict[str, Any]) -> dict[str, Any]:
        sim = self._tool_simulateDisruption(args)
        cands = sim.get("recovery", {}).get("candidates", [])
        verifs = sim.get("verifications", {})
        comparison = [
            {
                "candidateId": c["candidate_id"],
                "strategy": c["strategy"],
                "rqs": c["metrics"]["rqs"],
                "peopleCovered": c["metrics"]["people_covered"],
                "unmetDemand": c["metrics"]["unmet_demand"],
                "lateDeliveries": c["metrics"]["late_deliveries"],
                "changedAssignments": c["metrics"]["changed_assignments"],
                "verificationStatus": verifs.get(c["candidate_id"], {}).get("status", "UNKNOWN"),
            }
            for c in cands
        ]
        return {"isolated": True, "source": "SIMULATED", "comparison": comparison}

    def _tool_verifyRecoveryPlan(self, args: dict[str, Any]) -> dict[str, Any]:
        recs = load_campaign_records(self.repo, self.ctx.tenant_id, self.campaign_id)
        plan, snap = self._latest_plan()
        if not plan or not snap:
            return {"error": "No active operational plan exists yet"}
        problem = build_problem_from_records(
            self.campaign_id, recs, source_version=int(plan.get("activeVersion", 1)), strict_demand=False
        )
        baseline = [DeliveryAssignment(**a) for a in snap.get("assignments", [])]
        rec = generate_recovery_candidates(problem, plan["planId"], baseline, "AI verification check")
        if not rec.candidates:
            return {"status": "INFEASIBLE", "infeasibility": rec.infeasibility_diagnostics}
        cand = rec.candidates[0]
        proxy = type(
            "CandProxy",
            (),
            {"candidate_id": cand.candidate_id, "status": cand.status, "assignments": cand.assignments},
        )()
        report = verify_plan_independently(problem, proxy)  # type: ignore[arg-type]
        return report.model_dump()

    def _tool_getAuditHistory(self, _args: dict[str, Any]) -> dict[str, Any]:
        items, _ = self.repo.query(
            pk_value=f"TENANT#{self.ctx.tenant_id}#CAMP#{self.campaign_id}",
            sk_prefix="AUDIT#",
            limit=25,
            scan_forward=False,
        )
        return {"events": [redact_sensitive_fields(i) for i in items]}
