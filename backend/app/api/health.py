from __future__ import annotations

from fastapi import APIRouter

from app.config import get_settings
from app.version import __version__

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    s = get_settings()
    return {
        "status": "ok",
        "mode": s.chrono_mode,
        "neo4j": "not_used" if s.chrono_mode == "offline" else "unknown",
        "llm_provider": s.llm_provider if s.chrono_mode == "live" else "offline",
        "version": __version__,
    }
