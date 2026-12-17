"""FastAPI + Mangum entrypoint for CrudApiFunction (12 literal routes)."""

from fastapi import Depends, FastAPI, Request
from mangum import Mangum

from backend.functions.audit.router import router as audit_router
from backend.functions.auth.router import router as auth_router
from backend.functions.campaigns.router import router as campaigns_router
from backend.functions.claims.router import router as claims_router
from backend.functions.inventory.router import router as inventory_router
from backend.functions.shelters.router import router as shelters_router
from backend.functions.volunteers.router import router as volunteers_router
from backend.shared.config import Settings, get_settings
from backend.shared.database import get_repository, repository_health_check
from backend.shared.errors import get_request_id, register_exception_handlers, success_response
from backend.shared.middleware import register_security_middleware

app = FastAPI(title="WINTERWISE CRUD & Audit API", version="1.0.0")
register_exception_handlers(app)
register_security_middleware(app)


@app.get("/health")
def health_check(request: Request, settings: Settings = Depends(get_settings)):
    """Public health probe returning component-level operational and integration readiness."""
    repo = get_repository()
    db_health = repository_health_check(repo)
    rail_status = (
        "CONFIGURED_ACTIVE"
        if settings.enable_railway_live and bool(settings.railcore_api_key or settings.railcore_secret_name)
        else ("CONFIGURED_NOT_ACTIVE" if not settings.enable_railway_live else "UNAVAILABLE_MISSING_CREDENTIALS")
    )
    overall = "HEALTHY" if db_health["status"].startswith("HEALTHY") else "DEGRADED"
    return success_response(
        data={
            "status": overall,
            "service": "winterwise-crud-api",
            "region": settings.aws_region,
            "environment": settings.winterwise_env,
            "components": {
                "api": "HEALTHY",
                "database": db_health,
                "railwayLiveFeed": {
                    "provider": settings.railway_primary_provider,
                    "status": rail_status,
                },
                "aiAssistant": {
                    "bedrockEnabled": settings.bedrock_enabled,
                    "mode": "BEDROCK_CONVERSE" if settings.bedrock_enabled else "DETERMINISTIC_FALLBACK",
                },
            },
            "version": "1.0.0",
        },
        message="WINTERWISE subsystem health check completed",
        request_id=get_request_id(request),
    )


app.include_router(auth_router)
app.include_router(campaigns_router)
app.include_router(shelters_router)
app.include_router(volunteers_router)
app.include_router(inventory_router)
app.include_router(claims_router)
app.include_router(audit_router)

lambda_handler = Mangum(app)
