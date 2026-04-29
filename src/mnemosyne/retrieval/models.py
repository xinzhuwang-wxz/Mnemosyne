"""Data models for the Mnemosyne hybrid retrieval module."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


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
