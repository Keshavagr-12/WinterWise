"""FastAPI + Mangum entrypoint for WorkflowApiFunction (11 literal routes)."""

from fastapi import FastAPI
from mangum import Mangum

from backend.functions.approvals.router import router as approvals_router
from backend.functions.impact.handler import router as impact_router
from backend.functions.planning.router import router as planning_router
from backend.functions.recovery.router import router as recovery_router
from backend.functions.scenarios.router import router as scenarios_router
from backend.shared.errors import register_exception_handlers

app = FastAPI(title="WINTERWISE Planning & Recovery Workflow API", version="0.1.0")
register_exception_handlers(app)

app.include_router(planning_router)
app.include_router(scenarios_router)
app.include_router(impact_router)
app.include_router(recovery_router)
app.include_router(approvals_router)

lambda_handler = Mangum(app)
