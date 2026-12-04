from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

# The suite is the offline suite (CLAUDE.md rule 2): a developer's .env with CHRONO_MODE=live must not
# change what the API tests see. Environment variables take precedence over .env in pydantic-settings.
os.environ["CHRONO_MODE"] = "offline"

import pytest

from app.engine.revision import ChronoEngine, EngineConfig
from app.engine.timeutil import to_key
from app.engine.trace import ListSink, Tracer
from app.engine.types import Claim

REPO = Path(__file__).resolve().parents[2]


def mk(s: str, p: str, o: str, valid_from: str, source: str, cue: str = "none", doc: str | None = None,
       period: int | None = None, confidence: float = 1.0) -> Claim:
    """Claim builder with ISO dates (the doc date defaults to the start date)."""
    return Claim(s, p, o, to_key(valid_from), period, cue, source, to_key(doc or valid_from), confidence)


def engine(trace: bool = True, **cfg) -> tuple[ChronoEngine, ListSink]:
    sink = ListSink()
    eng = ChronoEngine(EngineConfig(**cfg), tracer=Tracer(sink if trace else None))
    return eng, sink


@pytest.fixture
def eng():
    return engine()


@pytest.fixture(scope="session")
def proto():
    """The reference prototype, imported in tests only (SPEC §17.2)."""
    path = REPO / "reference" / "chronograph_proto.py"
    spec = importlib.util.spec_from_file_location("chronograph_proto", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["chronograph_proto"] = mod
    spec.loader.exec_module(mod)
    return mod
