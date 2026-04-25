from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
ROOT_DIR = BACKEND_DIR.parent
RUNTIME_DEPS_DIR = ROOT_DIR / ".runtime_deps"

for path in (BACKEND_DIR, ROOT_DIR, RUNTIME_DEPS_DIR):
    if path.exists():
        path_str = str(path)
        if path_str not in sys.path:
            sys.path.insert(0, path_str)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import get_settings
from routers.query import router as query_router
from routers.schema import router as schema_router
from routers.sessions import router as sessions_router

settings = get_settings()
app = FastAPI(title=settings.app_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
        "http://127.0.0.1:3000",
        "http://localhost:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(query_router)
app.include_router(schema_router)
app.include_router(sessions_router)


@app.get("/api/v1/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "env": settings.app_env}
