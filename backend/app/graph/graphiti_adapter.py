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
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.engine.cues import detect_cue, hedge_confidence, year_in
from app.engine.registry import canonical
from app.engine.timeutil import to_iso as to_iso_key
from app.engine.timeutil import to_key
from app.engine.types import Claim, Cue

SERIES_RELATIONS = {"REVENUE"}
# relations whose canonical subject is the company (the object is a person / place / amount)
COMPANY_SUBJECT = {"CEO_OF", "BOARD_MEMBER", "HQ_IN", "REVENUE", "FOUNDED_ON"}
_ROLE_OF = (r"(?:ceo|chief executive(?: officer)?|board(?: of directors)?|director|chair(?:man|person)?)"
            r"\s+(?:of|at)\s+(?:the\s+)?")
_AMOUNT = r"(?:Rs\.?\s*|INR\s*|\$|USD\s*)?\d+(?:[.,]\d+)?\s*(?:Cr|crore|lakh|million|billion|bn|mn|m)\b"

# Steers Graphiti's relation names toward the canonical set (installed graphiti-core accepts
# custom_extraction_instructions on add_episode; no custom edge-type hooks are needed).
EXTRACTION_INSTRUCTIONS = """\
Treat revenue amounts (e.g. "40 Cr") and founding dates as entities so that facts can point to them.
Always extract claims that are rumoured, reported, alleged or unconfirmed, exactly as stated: never drop a claim because
its source sounds unreliable. Keep the hedge word in the fact text; the system weighs source reliability itself.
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


def _sentences(text: str) -> list[str]:
    return [x for x in re.split(r"(?<=[.!?])\s+", text) if x.strip()]


def orient(rel: str, s: str, o: str, fact: str) -> tuple[str, str, bool]:
    """For company-subject relations, read the company off the fact text ("CEO of X", "X's board").

    Extraction models do not reliably follow a requested edge direction, so the sentence decides
    when it is explicit; otherwise the canonical-name direction is kept. Returns (s, o, swapped).
    """
    if rel not in COMPANY_SUBJECT:
        return s, o, False
    for company, other in ((s, o), (o, s)):
        if re.search(_ROLE_OF + re.escape(company), fact, re.I) or re.search(re.escape(company) + r"['’]s\b", fact):
            return company, other, company != s
    return s, o, False


def cue_for(fact: str, episode_text: str, s: str, o: str) -> Cue:
    """Cue from the fact sentence, else from episode sentences that mention both endpoints.

    Using the whole episode would let "appointed" in one sentence turn every other fact of the
    article into an update.
    """
    near = [x for x in _sentences(episode_text) if s.lower() in x.lower() and o.lower() in x.lower()]
    return detect_cue(fact, " ".join(near))[0]


def revenue_claims(text: str, names: list[str], *, source_id: str, ref: date, episode_id: str,
                   have: set[tuple[str, int]]) -> list[tuple[str, Claim]]:
    """Revenue figures straight from the text, for those Graphiti did not turn into an edge.

    Graphiti extracts entities, and amounts are usually not entities, so a restatement such as
    "restated its FY2024 revenue to 36 Cr" would otherwise never reach ChronoGraph.
    """
    out = []
    for sent in _sentences(text):
        if "revenue" not in sent.lower():
            continue
        amt = re.search(_AMOUNT, sent, re.I)
        year = year_in(re.sub(_AMOUNT, " ", sent))
        company = next((n for n in sorted(names, key=len, reverse=True) if n.lower() in sent.lower()), None)
        if not (amt and year and company) or (company, year) in have:
            continue
        cue, _ = detect_cue(sent)
        value = re.sub(r"\s+", " ", amt.group(0)).strip()
        c = Claim(company, "REVENUE", value, to_key(date(year, 12, 31) if ref.year > year else ref), year, cue,
                  source_id, to_key(ref), hedge_confidence(sent), episode_id=episode_id)
        out.append((sent, c))
    return out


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
        s, o, swapped = orient(rel, s, o, e.fact)
        flip = flip != swapped
        vf = _as_date(e.valid_at) or ref
        period = None
        if rel in SERIES_RELATIONS:
            period = year_in(e.fact) or vf.year
        cue = cue_for(e.fact, episode_text, s, o)
        c = Claim(s, rel, o, to_key(vf), period, cue, source_id, to_key(ref), hedge_confidence(e.fact),
                  episode_id=episode_id)
        out.claims.append(c)
        xf.claim = {"s": s, "p": rel, "o": o, "valid_from": vf.isoformat(), "period": period, "cue": str(cue),
                    "confidence": c.confidence, "flipped": flip}
    have = {(c.s, c.period) for c in out.claims if c.p == "REVENUE" and c.period}
    entity_names = [n.name for n in nodes] + [c.s for c in out.claims]
    for sent, c in revenue_claims(episode_text, entity_names, source_id=source_id, ref=ref, episode_id=episode_id,
                                  have=have):
        out.claims.append(c)
        out.facts.append(ExtractedFact(f"text:{episode_id}:{c.period}", "REVENUE (text pattern)", sent, c.s, c.o,
                                       None, None, None, claim={
                                           "s": c.s, "p": "REVENUE", "o": c.o, "valid_from": to_iso_key(c.valid_from),
                                           "period": c.period, "cue": str(c.cue), "confidence": c.confidence,
                                           "flipped": False}))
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
    small = getattr(settings, "llm_small_model", "") or model
    if p == "openai":
        from graphiti_core.llm_client.openai_client import OpenAIClient
        return OpenAIClient(LLMConfig(api_key=settings.openai_api_key, model=model, small_model=small))
    if p == "gemini":
        from graphiti_core.llm_client.gemini_client import GeminiClient
        return GeminiClient(LLMConfig(api_key=settings.google_api_key, model=model, small_model=small))
    if p == "anthropic":
        from graphiti_core.llm_client.anthropic_client import AnthropicClient
        return AnthropicClient(LLMConfig(api_key=settings.anthropic_api_key, model=model, small_model=small))
    if p == "ollama":
        from graphiti_core.llm_client.openai_generic_client import OpenAIGenericClient
        return OpenAIGenericClient(LLMConfig(api_key="ollama", model=model, small_model=small,
                                             base_url=settings.ollama_base_url))
    raise ValueError(f"unknown LLM_PROVIDER {p!r}")


def make_embedder(settings: Any) -> Any:
    """Anthropic has no embedding API: it borrows OpenAI's (or Gemini's) embedder."""
    p = settings.llm_provider
    if p == "gemini" or (p == "anthropic" and settings.google_api_key and not settings.openai_api_key):
        from graphiti_core.embedder.gemini import GeminiEmbedder, GeminiEmbedderConfig
        # graphiti's default Gemini embedding model id is not served to new keys; gemini-embedding-001 is
        return GeminiEmbedder(GeminiEmbedderConfig(api_key=settings.google_api_key,
                                                   embedding_model=settings.embedding_model or "gemini-embedding-001"))
    from graphiti_core.embedder.openai import OpenAIEmbedder, OpenAIEmbedderConfig
    if p == "ollama":
        return OpenAIEmbedder(OpenAIEmbedderConfig(api_key="ollama", base_url=settings.ollama_base_url,
                                                   embedding_model=settings.embedding_model or "nomic-embed-text",
                                                   embedding_dim=768))
    return OpenAIEmbedder(OpenAIEmbedderConfig(api_key=settings.openai_api_key,
                                               embedding_model=settings.embedding_model or "text-embedding-3-small"))


def make_reranker(settings: Any, llm_client: Any) -> Any:
    """Rerankers get an explicit model: graphiti's defaults (e.g. gemini-2.5-flash-lite) can be retired."""
    p = settings.llm_provider
    small = getattr(settings, "llm_small_model", "") or settings.llm_model or None
    if p == "gemini":
        from graphiti_core.cross_encoder.gemini_reranker_client import GeminiRerankerClient
        from graphiti_core.llm_client.config import LLMConfig
        return GeminiRerankerClient(LLMConfig(api_key=settings.google_api_key, model=small))
    from graphiti_core.cross_encoder.openai_reranker_client import OpenAIRerankerClient
    from graphiti_core.llm_client.config import LLMConfig
    if p == "ollama":
        return OpenAIRerankerClient(LLMConfig(api_key="ollama", model=small, base_url=settings.ollama_base_url))
    if p == "anthropic":  # the reranker needs an OpenAI-compatible model: use OpenAI's default with the OpenAI key
        return OpenAIRerankerClient(LLMConfig(api_key=settings.openai_api_key or "unused"))
    return OpenAIRerankerClient(LLMConfig(api_key=settings.openai_api_key or "unused", model=small))


class GraphitiAdapter:
    """Owns one Graphiti instance; must be used from a single event loop (its driver is loop-bound)."""

    def __init__(self, settings: Any, group_id: str = "chronograph") -> None:
        os.environ.setdefault("GRAPHITI_TELEMETRY_ENABLED", "true" if settings.graphiti_telemetry_enabled else "false")
        from graphiti_core import Graphiti

        self.group_id = group_id
        self.retry_waits: tuple[float, ...] = (10.0, 30.0, 60.0)
        self.counter = CallCounter()
        llm = self.counter.wrap(make_llm_client(settings))
        self.graphiti = Graphiti(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password,
                                 llm_client=llm, embedder=make_embedder(settings),
                                 cross_encoder=make_reranker(settings, llm))

    async def setup(self) -> None:
        await self.graphiti.build_indices_and_constraints()

    async def extract(self, text: str, *, source_id: str, reference_time: datetime,
                      episode_id: str) -> Extraction:
        import asyncio
        import logging

        from graphiti_core.nodes import EpisodeType

        from app.graph.llm_live import is_transient

        before = self.counter.calls
        for attempt, wait in enumerate((*self.retry_waits, None)):
            try:
                res = await self.graphiti.add_episode(
                    name=episode_id, episode_body=text, source_description=source_id, reference_time=reference_time,
                    source=EpisodeType.text, group_id=self.group_id,
                    custom_extraction_instructions=EXTRACTION_INSTRUCTIONS)
                break
            except Exception as exc:
                # busy models (503) and free-tier per-minute limits (429) pass within a minute
                if wait is None or not is_transient(exc):
                    raise
                logging.getLogger("chronograph.live").warning(
                    "Graphiti extraction attempt %d failed (%s); retrying in %.0fs", attempt + 1, exc.__cause__ or exc,
                    wait)
                await asyncio.sleep(wait)
        out = edges_to_claims(res.nodes, res.edges, source_id=source_id, reference_time=reference_time,
                              episode_text=text, episode_id=episode_id, episode_uuid=res.episode.uuid)
        out.llm_calls = self.counter.calls - before
        return out

    async def close(self) -> None:
        await self.graphiti.close()
