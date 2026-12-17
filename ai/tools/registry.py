"""Implementation of all 15 RBAC-gated AI Operations Assistant tools (zero DB mutations)."""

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
from backend.shared.validation import redact_sensitive_fields, utc_now_iso
from optimizer.models.domain import DeliveryAssignment
from optimizer.recovery_engine.engine import generate_recovery_candidates
from optimizer.ripple_engine.engine import analyze_ripple_impact
from optimizer.scenario_engine.simulator import run_isolated_simulation
from optimizer.verifier.verifier import verify_plan_independently
from railway.models.schemas import ConnectionEvaluateRequest
from railway.services.railway_service import RailwayService


class AuthorizedToolExecutor:
    """Executes authorized read, deterministic simulation, and railway lookup tools in tenant scope."""

    def __init__(self, repo: Repository, ctx: AuthContext, campaign_id: str) -> None:
        self.repo = repo
        self.ctx = ctx
        self.campaign_id = campaign_id
        self.railway = RailwayService()
        authorize_campaign_access(repo, ctx, campaign_id)

    def execute(self, tool_name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        params = args or {}
        validate_tool_invocation(tool_name, self.ctx.tenant_id, params.get("tenantId"), auth_ctx=self.ctx)
        fn = getattr(self, f"_tool_{tool_name}")
        out = fn(params)
        if isinstance(out, dict) and "retrievedAtUtc" not in out:
            out["retrievedAtUtc"] = utc_now_iso()
        return out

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
        pending_approvals: list[dict[str, Any]] = []
        if plan:
            pk_plan = f"TENANT#{self.ctx.tenant_id}#CAMP#{self.campaign_id}#PLAN#{plan['planId']}"
            apprs, _ = self.repo.query(pk_plan, sk_prefix="APPR#")
            pending_approvals = [redact_sensitive_fields(a) for a in apprs if a.get("status") == "PENDING"]

        return {
            "campaign": recs["campaign"],
            "shelterCount": len(recs["shelters"]),
            "centreCount": len(recs["centres"]),
            "volunteerCount": len(recs["volunteers"]),
            "totalBlanketStock": sum(int(c.get("availableBlankets", 0)) for c in recs["centres"]),
            "totalShelterDemand": sum(int(s.get("requiredBlankets", 0)) for s in recs["shelters"]),
            "totalShortage": sum(int(s.get("shortage", 0)) for s in recs["shelters"]),
            "activePlan": redact_sensitive_fields(plan) if plan else None,
            "activeAssignmentsCount": len(snap.get("assignments", [])) if snap else 0,
            "pendingApprovalsCount": len(pending_approvals),
            "pendingApprovals": pending_approvals,
            "dataSource": "VERIFIED_OPERATIONAL_STORE",
        }

    def _tool_getVolunteerDetails(self, args: dict[str, Any]) -> dict[str, Any]:
        recs = load_campaign_records(self.repo, self.ctx.tenant_id, self.campaign_id)
        vid = args.get("volunteerId")
        vols = recs["volunteers"]
        if vid:
            vols = [v for v in vols if v["volunteerId"] == vid or vid.lower() in v.get("nameHandle", "").lower()]
        return {"volunteers": vols, "count": len(vols), "dataSource": "OPERATIONAL_RECORDS"}

    def _tool_getShelterDemand(self, args: dict[str, Any]) -> dict[str, Any]:
        recs = load_campaign_records(self.repo, self.ctx.tenant_id, self.campaign_id)
        sid = args.get("shelterId")
        shelters = list(recs["shelters"])
        if sid:
            shelters = [s for s in shelters if s["shelterId"] == sid or sid.lower() in s.get("name", "").lower()]
        shelters.sort(key=lambda s: (int(s.get("shortage", 0)), float(s.get("priorityScore", 0))), reverse=True)
        return {"shelters": shelters, "dataSource": "OPERATIONAL_RECORDS"}

    def _tool_getShelterInventory(self, _args: dict[str, Any]) -> dict[str, Any]:
        recs = load_campaign_records(self.repo, self.ctx.tenant_id, self.campaign_id)
        return {
            "centres": recs["centres"],
            "bundleCount": len(recs["bundles"]),
            "totalAvailableBlankets": sum(int(c.get("availableBlankets", 0)) for c in recs["centres"]),
            "totalDamagedBlankets": sum(int(c.get("damagedBlankets", 0)) for c in recs["centres"]),
            "dataSource": "OPERATIONAL_RECORDS",
        }

    def _tool_getDeliveryStatus(self, _args: dict[str, Any]) -> dict[str, Any]:
        recs = load_campaign_records(self.repo, self.ctx.tenant_id, self.campaign_id)
        plan, snap = self._latest_plan()
        assignments = snap.get("assignments", []) if snap else []
        late = [a for a in assignments if int(a.get("lateness_min", a.get("latenessMin", 0))) > 0]
        return {
            "planId": plan.get("planId") if plan else None,
            "activeVersion": plan.get("activeVersion") if plan else None,
            "planStatus": plan.get("status") if plan else "NO_PLAN",
            "assignments": assignments,
            "lateDeliveriesCount": len(late),
            "bundlesDelivered": sum(
                int(b.get("quantity", 0)) for b in recs["bundles"] if b.get("status") == "DELIVERED"
            ),
            "dataSource": "OPERATIONAL_RECORDS",
        }

    def _tool_getTrainStatus(self, args: dict[str, Any]) -> dict[str, Any]:
        train_no = str(args.get("trainNumber") or "").strip()
        jdate = str(args.get("journeyDate") or utc_now_iso()[:10])
        if not train_no:
            return {"error": "trainNumber is required to query live railway status"}
        res = self.railway.get_train_running_status(
            self.repo, self.ctx.tenant_id, train_no, jdate, campaign_id=self.campaign_id
        )
        return res.model_dump(by_alias=True)

    def _tool_getTrainSchedule(self, args: dict[str, Any]) -> dict[str, Any]:
        train_no = str(args.get("trainNumber") or "").strip()
        if not train_no:
            return {"error": "trainNumber is required to query schedule"}
        sched = self.railway.get_train_schedule(self.repo, self.ctx.tenant_id, train_no)
        if sched is None:
            return {
                "trainNumber": train_no,
                "status": "UNAVAILABLE",
                "message": "No active railway schedule provider or imported reference timetable contains this train.",
            }
        return sched.model_dump(by_alias=True)

    def _tool_evaluateConnection(self, args: dict[str, Any]) -> dict[str, Any]:
        req = ConnectionEvaluateRequest(
            leg1TrainNumber=str(args["leg1TrainNumber"]),
            leg2TrainNumber=str(args["leg2TrainNumber"]),
            transferStationCode=str(args["transferStationCode"]),
            leg1JourneyDate=str(args.get("leg1JourneyDate") or utc_now_iso()[:10]),
            leg1ScheduledArrivalIst=str(args["leg1ScheduledArrivalIst"]),
            leg2ScheduledDepartureIst=str(args["leg2ScheduledDepartureIst"]),
        )
        return self.railway.evaluate_connection(
            self.repo, self.ctx.tenant_id, req, campaign_id=self.campaign_id
        ).model_dump(by_alias=True)

    def _tool_simulateDisruption(self, args: dict[str, Any]) -> dict[str, Any]:
        recs = load_campaign_records(self.repo, self.ctx.tenant_id, self.campaign_id)
        plan, snap = self._latest_plan()
        if not plan or not snap:
            return {"error": "No active operational plan exists yet"}
        if not recs["volunteers"] and not args.get("affectedEntityId"):
            return {"error": "No volunteers registered in this campaign to simulate disruption"}
        target_entity = args.get("affectedEntityId") or recs["volunteers"][0]["volunteerId"]
        disruption = {
            "disruptionId": "disr-ai-sim",
            "eventType": args.get("eventType", "TRAIN_DELAY"),
            "affectedEntityId": target_entity,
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
        if not recs["volunteers"] and not args.get("affectedEntityId"):
            return {"error": "No volunteers registered in this campaign"}
        target_entity = args.get("affectedEntityId") or recs["volunteers"][0]["volunteerId"]
        disruption = {
            "disruptionId": args.get("disruptionId", "disr-ai-ripple"),
            "eventType": args.get("eventType", "TRAIN_DELAY"),
            "affectedEntityId": target_entity,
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

    def _tool_verifyRecoveryPlan(self, _args: dict[str, Any]) -> dict[str, Any]:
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

    def _tool_generateOperationalReport(self, _args: dict[str, Any]) -> dict[str, Any]:
        status = self._tool_getOperationalStatus({})
        inv = self._tool_getShelterInventory({})
        deliv = self._tool_getDeliveryStatus({})
        return {
            "summary": status,
            "inventory": inv,
            "deliveries": {
                "planId": deliv["planId"],
                "activeVersion": deliv["activeVersion"],
                "lateDeliveriesCount": deliv["lateDeliveriesCount"],
            },
            "railwayProviders": self.railway.get_providers_health(),
            "dataSource": "VERIFIED_OPERATIONAL_STORE",
        }
