"""Data models for the Mnemosyne hybrid retrieval module."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


@dataclass
class SearchContext:
    """Optional retrieval context (forward-compat scaffolding).

    v0.3 implements only ``time_anchor`` (plumbs to as_of) and
    ``current_task`` (logged for future heuristics).  Other fields are
    placeholders that the API accepts but doesn't act on yet.

    See spec §7.3 extension point #2.
    """

    conversation_history: list[dict] | None = None
    current_task: str | None = None
    agent_id: str | None = None
    time_anchor: str | None = None
    visibility: list[str] | None = None


@dataclass
class StructuredQuery:
    """Structured query placeholder (forward-compat scaffolding).

    v0.3 implements only ``text``; the remaining fields are accepted
    without error but ignored.  See spec §7.3 extension point #1.

    Forward-compat contract: implementations MUST pass through
    unrecognized fields without raising.
    """

    text: str | None = None
    must_have: list[str] = field(default_factory=list)
    must_not: list[str] = field(default_factory=list)
    after: str | None = None
    min_confidence: float | None = None


class ScoreBreakdown(BaseModel):
    """Individual scores that contribute to the final combined score."""

    bm25: float = Field(default=0.0, description="BM25 keyword relevance score")
    vector: float = Field(default=0.0, description="Vector cosine similarity score")
    hotness: float = Field(default=0.0, description="Recency / access-frequency boost")
    combined: float = Field(default=0.0, description="Weighted hybrid score")


class ScoredEntry(BaseModel):
    """A single memory entry with its retrieval scores."""

    id: str = Field(description="Unique memory identifier")
    path: str = Field(description="File path or logical path of the memory")
    content: str = Field(default="", description="Memory content / snippet")
    timestamp: Optional[datetime] = Field(
        default=None, description="Creation or modification timestamp"
    )
    scores: ScoreBreakdown = Field(
        default_factory=ScoreBreakdown, description="Breakdown of retrieval scores"
    )
    rank: int = Field(default=0, description="Final ranking position (1-indexed)")
    source: str = Field(default="manual", description="Origin of the memory entry")
    confidence: float = Field(default=1.0, description="Confidence score for the entry")
    tier_used: str = Field(default="L2", description="Content tier served (L0/L1/L2)")


class RetrievalResult(BaseModel):
    """Complete result from a retrieval operation."""

    query: str = Field(description="Original search query")
    results: list[ScoredEntry] = Field(
        default_factory=list, description="Ranked list of retrieved entries"
    )
    strategy: str = Field(description="Retrieval strategy used")
    latency_ms: float = Field(
        default=0.0, description="Total retrieval latency in milliseconds"
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Open metadata dict for extension points"
    )
