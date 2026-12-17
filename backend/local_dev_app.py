"""Combined local FastAPI dev server (mounts the 3 Lambda FastAPI apps for localhost:8000)."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.functions.assistant_app import app as assistant_app
from backend.functions.crud_app import app as crud_app
from backend.functions.workflow_app import app as workflow_app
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

for sub_app in (crud_app, workflow_app, assistant_app):
    for route in sub_app.routes:
        if getattr(route, "path", None) not in {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}:
            app.router.routes.append(route)
