"""Bounded, source-grounded knowledge queries for Kairo.

This package is additive to Kairo's research and execution-authority lanes.
It does not train a model, mutate wiki records, or authorize actions.
"""

from .contracts import EvidenceFact, EvidenceRelation, EvidenceSnapshot, KnowledgeQuery
from .feedback import (
    AtlasFeedbackSink,
    FeedbackTarget,
    RelevanceFeedback,
    RetrievalUse,
    ScoredTarget,
    SQLiteFeedbackLedger,
)
from .host import (
    HostPiToolCaller,
    build_host_pi_knowledge_runner,
    build_kairo_pi_reader_broker,
    build_kairo_pi_reader_server_spec,
)
from .reader import (
    PiMcpReaderClient,
    PiReadOnlyAdapter,
    PiReaderStatus,
    PiSearchResult,
    PiSourceDocument,
    PiSourceHit,
)
from .routes import explain_connection
from .runner import KairoKnowledgeRunner, KairoWikiAnswer, KairoWikiSource
from .segments import WikiSegment, select_relevant_segments, split_markdown
from .skill import (
    KairoKnowledgeReadCompletionVerifier,
    KairoKnowledgeReadResultVerifier,
    build_one_shot_knowledge_read_contract,
)

__all__ = [
    "EvidenceFact",
    "EvidenceRelation",
    "EvidenceSnapshot",
    "KnowledgeQuery",
    "AtlasFeedbackSink",
    "FeedbackTarget",
    "RelevanceFeedback",
    "RetrievalUse",
    "ScoredTarget",
    "SQLiteFeedbackLedger",
    "HostPiToolCaller",
    "build_host_pi_knowledge_runner",
    "build_kairo_pi_reader_broker",
    "build_kairo_pi_reader_server_spec",
    "KairoKnowledgeRunner",
    "KairoWikiAnswer",
    "KairoWikiSource",
    "KairoKnowledgeReadResultVerifier",
    "KairoKnowledgeReadCompletionVerifier",
    "build_one_shot_knowledge_read_contract",
    "WikiSegment",
    "select_relevant_segments",
    "split_markdown",
    "PiMcpReaderClient",
    "PiReadOnlyAdapter",
    "PiReaderStatus",
    "PiSearchResult",
    "PiSourceDocument",
    "PiSourceHit",
    "explain_connection",
]
