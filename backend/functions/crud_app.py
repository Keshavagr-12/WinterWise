"""FastAPI + Mangum entrypoint for CrudApiFunction (12 literal routes)."""

from fastapi import Depends, FastAPI, Request
from mangum import Mangum

from backend.shared.config import Settings, get_settings
from backend.shared.errors import get_request_id, register_exception_handlers, success_response

app = FastAPI(title="WINTERWISE CRUD & Audit API", version="0.1.0")
register_exception_handlers(app)


@app.get("/health")
def health_check(request: Request, settings: Settings = Depends(get_settings)):
    """Public health probe returning runtime mode and configured region."""
    return success_response(
        data={
            "status": "OK",
            "service": "winterwise-crud-api",
            "region": settings.aws_region,
            "environment": settings.winterwise_env,
            "storageBackend": settings.storage_backend,
            "bedrockEnabled": settings.bedrock_enabled,
            "version": "0.1.0",
        },
        message="WINTERWISE operational health check passed",
        request_id=get_request_id(request),
    )


lambda_handler = Mangum(app)
