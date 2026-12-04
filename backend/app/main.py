"""FastAPI app factory: CORS, routers, uniform error format."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.api import eval as eval_api
from app.api import health, questions, sources, timeline, trace
from app.api import workspace as workspace_api
from app.config import get_settings
from app.services.broadcaster import Broadcaster
from app.services.workspace import Workspace
from app.version import __version__


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Live mode connects to Neo4j / Graphiti / the LLM at start-up; offline mode needs nothing."""
    s = get_settings()
    live = None
    if s.chrono_mode == "live":
        from app.services.live import LiveService

        live = LiveService(s, app.state.workspace)
        live.start()
        app.state.live = live
    yield
    if live is not None:
        live.close()


def create_app() -> FastAPI:
    app = FastAPI(title="ChronoGraph", version=__version__, lifespan=lifespan)
    s = get_settings()
    # The only app-level mutable state (CLAUDE.md conventions).
    app.state.workspace = Workspace(s.theta_hi, s.theta_lo, s.prior_k, s.trace_delay_ms, s.chrono_mode)
    app.state.broadcaster = Broadcaster()
    app.state.tasks = set()
    app.state.eval_jobs = {}
    app.state.results_dir = s.results_dir
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"error": "http_error", "detail": exc.detail})

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"error": "validation_error", "detail": exc.errors()})

    @app.exception_handler(Exception)
    async def internal_error(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=500, content={"error": type(exc).__name__, "detail": str(exc)})

    for r in (health, workspace_api, sources, questions, trace, timeline, eval_api):
        app.include_router(r.router, prefix="/api")
    return app


app = create_app()
