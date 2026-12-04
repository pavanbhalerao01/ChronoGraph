from __future__ import annotations

from fastapi import APIRouter, Request

from app.config import get_settings
from app.version import __version__

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(request: Request) -> dict:
    s = get_settings()
    ws = request.app.state.workspace
    live = getattr(request.app.state, "live", None)
    return {
        "workspace": ws.info(),
        "status": "ok",
        "mode": s.chrono_mode,
        "neo4j": "not_used" if s.chrono_mode == "offline" else (live.neo4j_status() if live else "not_configured"),
        "llm_provider": s.llm_provider if s.chrono_mode == "live" else "offline",
        "version": __version__,
    }
