"""Combined local FastAPI dev server (mounts all 24 routes for localhost:8000)."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.functions.approvals.router import router as approvals_router
from backend.functions.assistant_app import post_assistant_message
from backend.functions.audit.router import router as audit_router
from backend.functions.auth.router import router as auth_router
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
from backend.shared.config import get_settings
from backend.shared.errors import register_exception_handlers
from backend.shared.middleware import register_security_middleware
from railway.api.router import router as railway_router

app = FastAPI(title="WINTERWISE Combined Operational API", version="1.0.0")
register_exception_handlers(app)
register_security_middleware(app)

_cfg = get_settings()
_allowed_headers = ["Authorization", "Content-Type", "Idempotency-Key", "X-Request-Id"]
if not _cfg.is_production_like:
    _allowed_headers.extend(["X-Local-User-Sub", "X-Local-Tenant-Id", "X-Local-Roles", "X-Local-Volunteer-Id"])

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cfg.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=_allowed_headers,
)

app.add_api_route("/health", health_check, methods=["GET"], tags=["Health"])
app.add_api_route("/assistant/message", post_assistant_message, methods=["POST"], tags=["Assistant"])
for router in (
    auth_router,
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
    railway_router,
):
    app.include_router(router)
