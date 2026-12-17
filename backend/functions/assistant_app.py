"""FastAPI + Mangum entrypoint for AssistantApiFunction (POST /assistant/message)."""

from fastapi import FastAPI
from mangum import Mangum

from backend.shared.errors import register_exception_handlers

app = FastAPI(title="WINTERWISE Bilingual Operations Assistant API", version="0.1.0")
register_exception_handlers(app)

lambda_handler = Mangum(app)
