"""Combined local FastAPI dev server (mounts all 24 routes for localhost:8000)."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.functions.approvals.router import router as approvals_router
from backend.functions.assistant_app import post_assistant_message
from backend.functions.audit.router import router as audit_router
from backend.functions.campaigns.router import router as campaigns_router
from backend.functions.claims.router import router as claims_router
from backend.functions.crud_app import health_check
from backend.functions.impact.handler import router as impact_router
from backend.functions.inventory.router import router as inventory_router
from backend.functions.planning.router import router as planning_router
from backend.functions.recovery.router import router as recovery_router
from backend.functions.scenarios.router import router as scenarios_router
from backend.functions.shelters.router import router as shelters_router
from backend.functions.volunteers.router import router as volunteers_router
from backend.shared.errors import register_exception_handlers

app = FastAPI(title="WINTERWISE Local Combined Dev API", version="0.1.0")
register_exception_handlers(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_api_route("/health", health_check, methods=["GET"], tags=["Health"])
app.add_api_route("/assistant/message", post_assistant_message, methods=["POST"], tags=["Assistant"])
for router in (
    campaigns_router,
    shelters_router,
    volunteers_router,
    inventory_router,
    claims_router,
    audit_router,
    planning_router,
    scenarios_router,
    impact_router,
    recovery_router,
    approvals_router,
):
    app.include_router(router)
