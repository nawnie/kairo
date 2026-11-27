"""Conservative query-to-capability routing for Kairo's dry control plane.

This classifier is intentionally small and fail-closed. It only adds a
capability requirement when the user's wording contains a strong operational
signal; otherwise it treats the request as ordinary chat.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from .llama_router import KairoLlamaRouter, RouteRequest


@dataclass(frozen=True)
class QueryClassification:
    family: str
    required_capabilities: tuple[str, ...]
    reason: str


_VISION = re.compile(r"\b(upload|attach|look at|describe|read|count|inspect)\b.{0,30}\b(image|photo|picture|screenshot|diagram|chart)\b|\b(image|photo|picture|screenshot|diagram|chart)\b.{0,30}\b(look|describe|read|count|inspect)\b", re.I)
_TOOLS = re.compile(r"\b(call|invoke|execute|use|run)\b.{0,24}\b(tool|function|api|calculator|weather|file|command)\b|\b(tool call|function call|json tool)\b", re.I)
_LONG = re.compile(r"\b(100k|131k|256k|long[- ]context|entire document|whole document|full transcript|large document)\b", re.I)


def classify_query(query: str) -> QueryClassification:
    text = str(query or "").strip()
    if not text:
        raise ValueError("query is required")
    if _VISION.search(text):
        return QueryClassification("vision", ("chat_completion", "vision"), "explicit visual-input request")
    if _TOOLS.search(text):
        return QueryClassification("tool_agent", ("chat_completion", "tool_calls"), "explicit tool-invocation request")
    if _LONG.search(text):
        return QueryClassification("long_context", ("chat_completion", "long_context"), "explicit long-context request")
    return QueryClassification("chat", ("chat_completion",), "no stronger capability signal")


def propose_query_route(router: KairoLlamaRouter, request_id: str, query: str,
                        provenance_ref: str, verified_target_ids: tuple[str, ...] | list[str]) -> dict[str, object]:
    classification = classify_query(query)
    route = router.propose(RouteRequest(request_id, classification.required_capabilities, provenance_ref),
                           verified_target_ids)
    return route | {"query_family": classification.family, "classification_reason": classification.reason}
