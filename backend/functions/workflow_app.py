"""FastAPI + Mangum entrypoint for WorkflowApiFunction (11 literal routes)."""

from fastapi import FastAPI
from mangum import Mangum

from backend.functions.planning.router import router as planning_router
from backend.shared.errors import register_exception_handlers

app = FastAPI(title="WINTERWISE Planning & Recovery Workflow API", version="0.1.0")
register_exception_handlers(app)

app.include_router(planning_router)

lambda_handler = Mangum(app)
