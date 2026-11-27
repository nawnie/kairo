"""Deterministic, source-cited Markdown splitting and context selection."""

from __future__ import annotations

from dataclasses import dataclass
import re

from .reader import PiSourceDocument


MAX_SEGMENT_BYTES = 3000
MAX_CONTEXT_BYTES = 12000
MAX_CONTEXT_SEGMENTS = 6
MAX_SEGMENTS_PER_SOURCE = 2
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_TOKEN = re.compile(r"[\w][\w'-]*", re.UNICODE)


@dataclass(frozen=True, slots=True)
class WikiSegment:
    """A bounded passage with enough provenance to reopen its source."""

    project_id: str
    source_id: str
    title: str
    heading_path: tuple[str, ...]
    line_start: int
    line_end: int
    text: str
    content_sha256: str
    source_content_sha256: str | None
    evidence_state: str
    source_freshness: str
    relevance_score: int


def split_markdown(
    document: PiSourceDocument, *, max_segment_bytes: int = MAX_SEGMENT_BYTES
) -> tuple[WikiSegment, ...]:
    """Split by Markdown section and paragraph, hard-bounding long blocks."""
    if isinstance(max_segment_bytes, bool) or not isinstance(max_segment_bytes, int) or max_segment_bytes < 128:
        raise ValueError("max_segment_bytes must be an integer of at least 128")

    heading_path: list[str] = []
    heading_levels: list[int] = []
    pending: list[tuple[int, str]] = []
    segments: list[WikiSegment] = []
    fence_marker: str | None = None

    def flush() -> None:
        if not pending:
            return
        start_line = pending[0][0]
        end_line = pending[-1][0]
        text = "\n".join(line for _, line in pending).strip()
        pending.clear()
        if not text:
            return
        parts = _bounded_parts(text, max_segment_bytes)
        for index, part in enumerate(parts):
            segments.append(
                WikiSegment(
                    project_id=document.project_id,
                    source_id=document.source_id,
                    title=document.title,
                    heading_path=tuple(heading_path),
                    line_start=start_line,
                    line_end=end_line,
                    text=part,
                    content_sha256=document.content_sha256,
                    source_content_sha256=document.source_content_sha256,
                    evidence_state=document.evidence_state,
                    source_freshness=document.source_freshness,
                    relevance_score=0,
                )
            )

    for line_number, line in enumerate(document.content.splitlines(), start=1):
        fence_match = _FENCE.match(line)
        if fence_marker is not None:
            pending.append((line_number, line))
            if fence_match and fence_match.group(1)[0] == fence_marker[0] and len(fence_match.group(1)) >= len(fence_marker):
                fence_marker = None
                flush()
            continue
        if fence_match:
            flush()
            fence_marker = fence_match.group(1)
            pending.append((line_number, line))
            continue
        match = _HEADING.match(line.strip())
        if match:
            flush()
            level = len(match.group(1))
            label = match.group(2).strip()
            while heading_levels and heading_levels[-1] >= level:
                heading_levels.pop()
                heading_path.pop()
            heading_levels.append(level)
            heading_path.append(label)
            continue
        if not line.strip():
            flush()
            continue
        pending.append((line_number, line))
    flush()
    return tuple(segments)


def select_relevant_segments(
    query: str,
    segments: tuple[WikiSegment, ...],
    *,
    max_segments: int = MAX_CONTEXT_SEGMENTS,
    max_context_bytes: int = MAX_CONTEXT_BYTES,
    max_per_source: int = MAX_SEGMENTS_PER_SOURCE,
) -> tuple[WikiSegment, ...]:
    """Rank lexical matches and return only a small, deterministic context."""
    terms = tuple(dict.fromkeys(token.casefold() for token in _TOKEN.findall(query) if len(token) > 1))
    if not terms:
        return ()
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 1 for value in (max_segments, max_context_bytes, max_per_source)):
        raise ValueError("selection limits must be positive integers")

    ranked: list[tuple[int, int, WikiSegment]] = []
    for index, segment in enumerate(segments):
        body_tokens = [token.casefold() for token in _TOKEN.findall(segment.text)]
        body_counts = {term: body_tokens.count(term) for term in terms}
        heading_tokens = {token.casefold() for token in _TOKEN.findall(" ".join(segment.heading_path))}
        title_tokens = {token.casefold() for token in _TOKEN.findall(segment.title)}
        score = sum(min(count, 4) for count in body_counts.values())
        score += 3 * sum(term in heading_tokens for term in terms)
        score += 2 * sum(term in title_tokens for term in terms)
        if score:
            ranked.append((score, index, segment))

    ranked.sort(key=lambda item: (-item[0], item[1], item[2].source_id, item[2].line_start))
    selected: list[WikiSegment] = []
    source_counts: dict[str, int] = {}
    bytes_used = 0
    for score, _, segment in ranked:
        if len(selected) >= max_segments or source_counts.get(segment.source_id, 0) >= max_per_source:
            continue
        text_bytes = len(segment.text.encode("utf-8"))
        if bytes_used + text_bytes > max_context_bytes:
            continue
        selected.append(
            WikiSegment(
                project_id=segment.project_id,
                source_id=segment.source_id,
                title=segment.title,
                heading_path=segment.heading_path,
                line_start=segment.line_start,
                line_end=segment.line_end,
                text=segment.text,
                content_sha256=segment.content_sha256,
                source_content_sha256=segment.source_content_sha256,
                evidence_state=segment.evidence_state,
                source_freshness=segment.source_freshness,
                relevance_score=score,
            )
        )
        source_counts[segment.source_id] = source_counts.get(segment.source_id, 0) + 1
        bytes_used += text_bytes
    return tuple(selected)


def _bounded_parts(text: str, max_bytes: int) -> tuple[str, ...]:
    if len(text.encode("utf-8")) <= max_bytes:
        return (text,)
    parts: list[str] = []
    remaining = text
    while remaining:
        low, high = 1, len(remaining)
        while low < high:
            middle = (low + high + 1) // 2
            if len(remaining[:middle].encode("utf-8")) <= max_bytes:
                low = middle
            else:
                high = middle - 1
        cut = low
        if cut < len(remaining):
            whitespace = remaining.rfind(" ", 0, cut + 1)
            if whitespace >= max(1, cut // 2):
                cut = whitespace
        parts.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    return tuple(part for part in parts if part)
