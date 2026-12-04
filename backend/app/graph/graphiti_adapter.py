"""graphiti-core integration (SPEC §10.3): Graphiti extracts, ChronoGraph decides.

``add_episode`` runs Graphiti's own LLM extraction and entity resolution. We read the entity edges
it returns, turn each into a :class:`Claim` (canonical relation and direction, valid_at → valid_from,
cue lexicon, hedge confidence) and hand those claims to the ChronoGraph engine. Graphiti's own
invalidation flags stay in Neo4j untouched; they are what "newest wins" would have concluded.

graphiti-core is imported lazily so the module (and its pure conversion helpers) load without the
``live`` extra installed.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.engine.cues import detect_cue, hedge_confidence, year_in
from app.engine.registry import canonical
from app.engine.timeutil import to_key
from app.engine.types import Claim

SERIES_RELATIONS = {"REVENUE"}

# Steers Graphiti's relation names toward the canonical set (installed graphiti-core accepts
# custom_extraction_instructions on add_episode; no custom edge-type hooks are needed).
EXTRACTION_INSTRUCTIONS = """\
Use these relation names whenever they apply (UPPER_SNAKE_CASE):
- CEO_OF: from the COMPANY to the PERSON who is its chief executive.
- EMPLOYED_BY: from a PERSON to a COMPANY they work or worked for (include past employers).
- BOARD_MEMBER: from the COMPANY to a PERSON on its board.
- HQ_IN: from the COMPANY to the place of its headquarters (keep the full place text, e.g. "Tech Park, Pune").
- REVENUE: from the COMPANY to the revenue amount as written (e.g. "12 Cr"); mention the fiscal year in the fact.
- FOUNDED_ON: from the COMPANY to its founding date.
Set valid_at to the date the fact became true (appointment date, fiscal year), not the article date,
when the text says it.
"""


def _as_date(x: Any) -> date | None:
    if x is None:
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    return datetime.fromisoformat(str(x).replace("Z", "+00:00")).date()


@dataclass
class ExtractedFact:
    """What Graphiti said, kept for the trace and for the live Graphiti-vs-ChronoGraph comparison."""

    uuid: str
    name: str
    fact: str
    source: str
    target: str
    valid_at: str | None
    invalid_at: str | None
    expired_at: str | None
    claim: dict[str, Any] | None = None
    skipped: str | None = None


@dataclass
class Extraction:
    episode_uuid: str | None
    claims: list[Claim] = field(default_factory=list)
    facts: list[ExtractedFact] = field(default_factory=list)
    llm_calls: int = 0


def edges_to_claims(nodes: list[Any], edges: list[Any], *, source_id: str, reference_time: datetime | date,
                    episode_text: str, episode_id: str, episode_uuid: str | None = None) -> Extraction:
    """Convert Graphiti ``EntityEdge`` objects (duck-typed) into ChronoGraph claims."""
    names = {n.uuid: n.name for n in nodes}
    ref = _as_date(reference_time) or date.today()
    out = Extraction(episode_uuid)
    for e in edges:
        s, o = names.get(e.source_node_uuid, "?"), names.get(e.target_node_uuid, "?")
        xf = ExtractedFact(e.uuid, e.name, e.fact, s, o, _iso(e.valid_at), _iso(e.invalid_at), _iso(e.expired_at))
        out.facts.append(xf)
        eps = list(getattr(e, "episodes", None) or [])
        if episode_uuid and eps and episode_uuid not in eps:
            xf.skipped = "edge from an earlier episode (returned because Graphiti invalidated it)"
            continue
        if "?" in (s, o):
            xf.skipped = "endpoint node not in this episode's results"
            continue
        rel, flip = canonical(e.name)
        if flip:
            s, o = o, s
        vf = _as_date(e.valid_at) or ref
        period = None
        if rel in SERIES_RELATIONS:
            period = year_in(e.fact) or vf.year
        cue, _ = detect_cue(e.fact, episode_text)
        c = Claim(s, rel, o, to_key(vf), period, cue, source_id, to_key(ref), hedge_confidence(e.fact),
                  episode_id=episode_id)
        out.claims.append(c)
        xf.claim = {"s": s, "p": rel, "o": o, "valid_from": vf.isoformat(), "period": period, "cue": str(cue),
                    "confidence": c.confidence, "flipped": flip}
    return out


def _iso(x: Any) -> str | None:
    d = _as_date(x)
    return d.isoformat() if d else None


# --------------------------------------------------------------------------- graphiti construction
class CallCounter:
    """Counts real LLM requests by wrapping the client's ``generate_response``."""

    def __init__(self) -> None:
        self.calls = 0

    def wrap(self, client: Any) -> Any:
        orig = client.generate_response

        async def counted(*a: Any, **kw: Any) -> Any:
            self.calls += 1
            return await orig(*a, **kw)

        client.generate_response = counted
        return client


def make_llm_client(settings: Any) -> Any:
    """graphiti-core LLM client for ``LLM_PROVIDER`` (openai | gemini | anthropic | ollama)."""
    from graphiti_core.llm_client.config import LLMConfig

    p = settings.llm_provider
    model = settings.llm_model or None
    if p == "openai":
        from graphiti_core.llm_client.openai_client import OpenAIClient
        return OpenAIClient(LLMConfig(api_key=settings.openai_api_key, model=model, small_model=model))
    if p == "gemini":
        from graphiti_core.llm_client.gemini_client import GeminiClient
        return GeminiClient(LLMConfig(api_key=settings.google_api_key, model=model, small_model=model))
    if p == "anthropic":
        from graphiti_core.llm_client.anthropic_client import AnthropicClient
        return AnthropicClient(LLMConfig(api_key=settings.anthropic_api_key, model=model, small_model=model))
    if p == "ollama":
        from graphiti_core.llm_client.openai_generic_client import OpenAIGenericClient
        return OpenAIGenericClient(LLMConfig(api_key="ollama", model=model, small_model=model,
                                             base_url=settings.ollama_base_url))
    raise ValueError(f"unknown LLM_PROVIDER {p!r}")


def make_embedder(settings: Any) -> Any:
    """Anthropic has no embedding API: it borrows OpenAI's (or Gemini's) embedder."""
    p = settings.llm_provider
    if p == "gemini" or (p == "anthropic" and settings.google_api_key and not settings.openai_api_key):
        from graphiti_core.embedder.gemini import GeminiEmbedder, GeminiEmbedderConfig
        kw = {"embedding_model": settings.embedding_model} if settings.embedding_model else {}
        return GeminiEmbedder(GeminiEmbedderConfig(api_key=settings.google_api_key, **kw))
    from graphiti_core.embedder.openai import OpenAIEmbedder, OpenAIEmbedderConfig
    if p == "ollama":
        return OpenAIEmbedder(OpenAIEmbedderConfig(api_key="ollama", base_url=settings.ollama_base_url,
                                                   embedding_model=settings.embedding_model or "nomic-embed-text",
                                                   embedding_dim=768))
    return OpenAIEmbedder(OpenAIEmbedderConfig(api_key=settings.openai_api_key,
                                               embedding_model=settings.embedding_model or "text-embedding-3-small"))


def make_reranker(settings: Any, llm_client: Any) -> Any:
    p = settings.llm_provider
    if p == "gemini":
        from graphiti_core.cross_encoder.gemini_reranker_client import GeminiRerankerClient
        from graphiti_core.llm_client.config import LLMConfig
        return GeminiRerankerClient(LLMConfig(api_key=settings.google_api_key))
    from graphiti_core.cross_encoder.openai_reranker_client import OpenAIRerankerClient
    from graphiti_core.llm_client.config import LLMConfig
    if p == "ollama":
        return OpenAIRerankerClient(LLMConfig(api_key="ollama", model=settings.llm_model,
                                              base_url=settings.ollama_base_url))
    return OpenAIRerankerClient(LLMConfig(api_key=settings.openai_api_key or "unused"))


class GraphitiAdapter:
    """Owns one Graphiti instance; must be used from a single event loop (its driver is loop-bound)."""

    def __init__(self, settings: Any, group_id: str = "chronograph") -> None:
        os.environ.setdefault("GRAPHITI_TELEMETRY_ENABLED", "true" if settings.graphiti_telemetry_enabled else "false")
        from graphiti_core import Graphiti

        self.group_id = group_id
        self.counter = CallCounter()
        llm = self.counter.wrap(make_llm_client(settings))
        self.graphiti = Graphiti(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password,
                                 llm_client=llm, embedder=make_embedder(settings),
                                 cross_encoder=make_reranker(settings, llm))

    async def setup(self) -> None:
        await self.graphiti.build_indices_and_constraints()

    async def extract(self, text: str, *, source_id: str, reference_time: datetime,
                      episode_id: str) -> Extraction:
        from graphiti_core.nodes import EpisodeType

        before = self.counter.calls
        res = await self.graphiti.add_episode(
            name=episode_id, episode_body=text, source_description=source_id, reference_time=reference_time,
            source=EpisodeType.text, group_id=self.group_id, custom_extraction_instructions=EXTRACTION_INSTRUCTIONS)
        out = edges_to_claims(res.nodes, res.edges, source_id=source_id, reference_time=reference_time,
                              episode_text=text, episode_id=episode_id, episode_uuid=res.episode.uuid)
        out.llm_calls = self.counter.calls - before
        return out

    async def close(self) -> None:
        await self.graphiti.close()
