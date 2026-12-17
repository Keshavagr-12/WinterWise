"""FastAPI + Mangum entrypoint for AssistantApiFunction (POST /assistant/message)."""

from fastapi import Depends, FastAPI, Request
from mangum import Mangum

from ai.agent.assistant import run_assistant_turn
from backend.shared.auth import AuthContext, Permission, require_permission
from backend.shared.database import Repository, get_repository
from backend.shared.errors import get_request_id, register_exception_handlers, success_response
from backend.shared.middleware import register_security_middleware
from backend.shared.validation import AssistantMessageRequest

app = FastAPI(title="WINTERWISE Bilingual Operations Assistant API", version="1.0.0")
register_exception_handlers(app)
register_security_middleware(app)


@app.post("/assistant/message")
def post_assistant_message(
    request: Request,
    payload: AssistantMessageRequest,
    ctx: AuthContext = Depends(require_permission(Permission.AI_ASSISTANT_USE)),
    repo: Repository = Depends(get_repository),
):
    """Invoke bilingual EN/HI Strands/Bedrock assistant with 9 strictly authorized tools."""
    out = run_assistant_turn(
        repo=repo,
        ctx=ctx,
        campaign_id=payload.campaign_id,
        message=payload.message,
        language=payload.language,
    )
    return success_response(
        data=out,
        message="Assistant response generated",
        request_id=get_request_id(request),
    )


lambda_handler = Mangum(app)
