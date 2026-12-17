"""FastAPI + Mangum entrypoint for WorkflowApiFunction (11 literal routes)."""

from fastapi import FastAPI
from mangum import Mangum

from backend.functions.approvals.router import router as approvals_router
from backend.functions.impact.handler import router as impact_router
from backend.functions.planning.router import router as planning_router
from backend.functions.recovery.router import router as recovery_router
from backend.functions.scenarios.router import router as scenarios_router
from backend.shared.errors import register_exception_handlers
from backend.shared.middleware import register_security_middleware
from railway.api.router import router as railway_router

app = FastAPI(title="WINTERWISE Planning & Recovery Workflow API", version="1.0.0")
register_exception_handlers(app)
register_security_middleware(app)

app.include_router(planning_router)
app.include_router(scenarios_router)
app.include_router(impact_router)
app.include_router(recovery_router)
app.include_router(approvals_router)
app.include_router(railway_router)

lambda_handler = Mangum(app)
