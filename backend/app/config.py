"""Application settings read from environment / `.env` (SPEC §16)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    chrono_mode: Literal["offline", "live"] = "offline"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "change-me"
    llm_provider: Literal["openai", "gemini", "anthropic", "ollama"] = "openai"
    openai_api_key: str = ""
    google_api_key: str = ""
    anthropic_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434/v1"
    llm_model: str = ""
    embedding_model: str = ""
    llm_small_model: str = ""  # Graphiti's "small" model + reranker; defaults to LLM_MODEL
    llm_timeout_s: float = 180.0  # per ChronoGraph LLM call before falling back to the offline rule
    graphiti_telemetry_enabled: bool = False
    theta_hi: float = 0.7
    theta_lo: float = 0.3
    prior_k: float = 10.0
    # delay between streamed trace events so the UI can animate (ms)
    trace_delay_ms: int = 150
    results_dir: str = str(REPO_ROOT / "results")


@lru_cache
def get_settings() -> Settings:
    return Settings()
