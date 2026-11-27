"""Read-only adapter for the existing bounded Qu wiki reader surface."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
from typing import Mapping, Protocol


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class PiReaderClient(Protocol):
    """Injected transport exposing only the three approved read operations."""

    def status(self) -> Mapping[str, object]: ...

    def search(self, *, project_id: str, query: str, limit: int) -> Mapping[str, object]: ...

    def source(self, *, project_id: str, source_id: str) -> Mapping[str, object]: ...


class McpToolCaller(Protocol):
    """A host-owned caller for a registered MCP connection."""

    def call_tool(self, name: str, arguments: Mapping[str, object]) -> Mapping[str, object]: ...


class PiMcpReaderClient:
    """Normalize the fixed ``pi_relay_*`` read tools into adapter responses.

    The caller/connection is injected by the owning host. This class does not
    launch processes, open network connections, read credentials, or expose
    any tool except status, search, and source.
    """

    def __init__(self, caller: McpToolCaller):
        self._caller = caller

    def status(self) -> Mapping[str, object]:
        return self._call("pi_relay_status", {})

    def search(self, *, project_id: str, query: str, limit: int) -> Mapping[str, object]:
        return self._call(
            "pi_relay_search",
            {"project_id": project_id, "query": query, "limit": limit},
        )

    def source(self, *, project_id: str, source_id: str) -> Mapping[str, object]:
        return self._call("pi_relay_source", {"project_id": project_id, "source_id": source_id})

    def _call(self, name: str, arguments: Mapping[str, object]) -> Mapping[str, object]:
        response = self._caller.call_tool(name, arguments)
        if not isinstance(response, Mapping) or response.get("isError") is not False:
            raise ValueError("registered Pi reader call failed")
        content = response.get("content")
        if not isinstance(content, list) or len(content) != 1:
            raise ValueError("registered Pi reader returned an invalid content envelope")
        block = content[0]
        if not isinstance(block, Mapping) or block.get("type") != "text" or not isinstance(block.get("text"), str):
            raise ValueError("registered Pi reader returned an invalid text result")
        try:
            payload = json.loads(block["text"], object_pairs_hook=_reject_duplicate_keys)
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError("registered Pi reader returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("registered Pi reader returned a non-object payload")
        if "error" in payload:
            raise ValueError("registered Pi reader returned an error")
        return payload


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key in Pi reader response")
        result[key] = value
    return result


@dataclass(frozen=True, slots=True)
class PiSourceHit:
    generation_id: str
    source_id: str
    project_id: str
    title: str
    line_start: int
    line_end: int
    snippet: str
    content_sha256: str
    source_content_sha256: str | None
    evidence_state: str
    source_freshness: str


@dataclass(frozen=True, slots=True)
class PiReaderStatus:
    generation_id: str
    source_count: int
    indexed_project_ids: tuple[str, ...]
    freshness: str
    snapshot_fetched_at_utc: str
    execution_authority: str = "none"


@dataclass(frozen=True, slots=True)
class PiSourceDocument:
    generation_id: str
    source_id: str
    project_id: str
    title: str
    content: str
    content_sha256: str
    source_content_sha256: str | None
    evidence_state: str
    source_freshness: str


@dataclass(frozen=True, slots=True)
class PiSearchResult:
    generation_id: str
    freshness: str
    hits: tuple[PiSourceHit, ...]
    execution_authority: str = "none"


class PiReadOnlyAdapter:
    """Project-scoped wrapper that verifies source identity and full-content hash.

    ``authorized_project_ids`` must come from the trusted host/connection grant,
    not a query or model proposal. The server remains the authorization
    authority; this adapter provides an additional request/result boundary and
    has no write, import, shell, arbitrary URL, or filesystem operation.
    """

    def __init__(self, client: PiReaderClient, authorized_project_ids: frozenset[str]):
        if not isinstance(authorized_project_ids, frozenset) or not authorized_project_ids:
            raise ValueError("a non-empty trusted project grant is required")
        if any(not isinstance(value, str) or not _ID.fullmatch(value) for value in authorized_project_ids):
            raise ValueError("project grant contains an invalid project ID")
        self._client = client
        self._authorized_project_ids = authorized_project_ids

    def status(self) -> PiReaderStatus:
        result = self._client.status()
        if not isinstance(result, Mapping) or result.get("execution_authority") != "none":
            raise ValueError("Pi status response is invalid")
        generation_id = result.get("generation_id")
        source_count = result.get("source_count")
        project_ids = result.get("indexed_project_ids")
        freshness = result.get("freshness")
        fetched_at = result.get("snapshot_fetched_at_utc")
        if not isinstance(generation_id, str) or not _ID.fullmatch(generation_id):
            raise ValueError("Pi status has an invalid generation ID")
        if isinstance(source_count, bool) or not isinstance(source_count, int) or source_count < 0:
            raise ValueError("Pi status has an invalid source count")
        if not isinstance(project_ids, (list, tuple)) or len(project_ids) > 256:
            raise ValueError("Pi status has an invalid indexed-project list")
        if any(not isinstance(value, str) or not _ID.fullmatch(value) for value in project_ids):
            raise ValueError("Pi status has an invalid indexed project ID")
        if not isinstance(freshness, str) or freshness not in {"fresh", "stale", "unknown"}:
            raise ValueError("Pi status has an invalid freshness state")
        if not isinstance(fetched_at, str) or len(fetched_at) > 64:
            raise ValueError("Pi status has an invalid snapshot timestamp")
        visible_project_ids = tuple(value for value in project_ids if value in self._authorized_project_ids)
        return PiReaderStatus(generation_id, source_count, visible_project_ids, freshness, fetched_at)

    def search(self, *, project_id: str, query: str, limit: int = 5) -> PiSearchResult:
        self._require_project(project_id)
        if not isinstance(query, str) or not query.strip() or len(query) > 1000:
            raise ValueError("query must contain 1-1000 characters")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
            raise ValueError("limit must be between 1 and 10")
        response = self._client.search(project_id=project_id, query=query, limit=limit)
        if not isinstance(response, Mapping) or response.get("execution_authority") != "none":
            raise ValueError("Pi search response is invalid")
        generation_id = response.get("generation_id")
        freshness = response.get("freshness")
        rows = response.get("results")
        if not isinstance(generation_id, str) or not _ID.fullmatch(generation_id):
            raise ValueError("Pi search response has an invalid generation ID")
        if not isinstance(freshness, str) or freshness not in {"fresh", "stale", "unknown"}:
            raise ValueError("Pi search response has an invalid freshness state")
        if not isinstance(rows, list) or len(rows) > limit:
            raise ValueError("Pi search response exceeds its requested result limit")
        hits = tuple(self._hit(row, generation_id, project_id) for row in rows)
        return PiSearchResult(generation_id, freshness, hits)

    def source(self, *, project_id: str, source_id: str) -> PiSourceDocument:
        self._require_project(project_id)
        if not isinstance(source_id, str) or not _ID.fullmatch(source_id):
            raise ValueError("source_id is invalid")
        response = self._client.source(project_id=project_id, source_id=source_id)
        if not isinstance(response, Mapping) or response.get("execution_authority") != "none":
            raise ValueError("Pi source response is invalid")
        generation_id = response.get("generation_id")
        actual_source_id = response.get("source_id")
        actual_project_id = response.get("project_id")
        content = response.get("content")
        content_hash = response.get("sha256")
        source_content_hash = response.get("source_content_sha256")
        if response.get("content_truncated") is not False:
            raise ValueError("truncated Pi source content cannot be treated as complete evidence")
        if generation_id is None or not isinstance(generation_id, str) or not _ID.fullmatch(generation_id):
            raise ValueError("Pi source response has an invalid generation ID")
        if actual_source_id != source_id or actual_project_id != project_id:
            raise ValueError("Pi source response does not match the requested source scope")
        if (
            not isinstance(content, str)
            or len(content.encode("utf-8")) > 65536
            or not isinstance(content_hash, str)
            or not _SHA256.fullmatch(content_hash)
        ):
            raise ValueError("Pi source response is missing complete content or its digest")
        if source_content_hash is not None and (
            not isinstance(source_content_hash, str)
            or not _SHA256.fullmatch(source_content_hash)
        ):
            raise ValueError("Pi source response has an invalid upstream source digest")
        if hashlib.sha256(content.encode("utf-8")).hexdigest() != content_hash:
            raise ValueError("Pi source content digest mismatch")
        freshness = response.get("source_freshness")
        if freshness not in {"fresh", "stale", "unknown", "current"}:
            raise ValueError("Pi source response has an invalid freshness state")
        title = response.get("title")
        evidence_state = response.get("evidence_state")
        if not isinstance(title, str) or not isinstance(evidence_state, str):
            raise ValueError("Pi source response is missing source metadata")
        return PiSourceDocument(
            generation_id=generation_id,
            source_id=source_id,
            project_id=project_id,
            title=title,
            content=content,
            content_sha256=content_hash,
            source_content_sha256=source_content_hash,
            evidence_state=evidence_state,
            source_freshness=freshness,
        )

    def _require_project(self, project_id: str) -> None:
        if not isinstance(project_id, str) or project_id not in self._authorized_project_ids:
            raise PermissionError("project is outside the trusted grant")

    @staticmethod
    def _hit(row: object, generation_id: str, project_id: str) -> PiSourceHit:
        if not isinstance(row, Mapping):
            raise ValueError("Pi search result is malformed")
        source_id = row.get("source_id")
        result_project_id = row.get("project_id")
        content_hash = row.get("sha256")
        source_content_hash = row.get("source_content_sha256")
        title = row.get("title")
        snippet = row.get("snippet")
        line_start = row.get("line_start")
        line_end = row.get("line_end")
        evidence_state = row.get("evidence_state")
        source_freshness = row.get("source_freshness")
        if not isinstance(source_id, str) or not _ID.fullmatch(source_id):
            raise ValueError("Pi search result has an invalid source ID")
        if result_project_id != project_id:
            raise ValueError("Pi search result escaped the requested project scope")
        if not isinstance(content_hash, str) or not _SHA256.fullmatch(content_hash):
            raise ValueError("Pi search result has an invalid indexed-content digest")
        if source_content_hash is not None and (
            not isinstance(source_content_hash, str)
            or not _SHA256.fullmatch(source_content_hash)
        ):
            raise ValueError("Pi search result has an invalid upstream source digest")
        if not isinstance(title, str) or not isinstance(snippet, str):
            raise ValueError("Pi search result is missing title or snippet")
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 1 for value in (line_start, line_end)) or line_end < line_start:
            raise ValueError("Pi search result has invalid line bounds")
        if not isinstance(evidence_state, str) or not isinstance(source_freshness, str) or source_freshness not in {"fresh", "stale", "unknown", "current"}:
            raise ValueError("Pi search result has invalid evidence metadata")
        return PiSourceHit(
            generation_id=generation_id,
            source_id=source_id,
            project_id=project_id,
            title=title,
            line_start=line_start,
            line_end=line_end,
            snippet=snippet,
            content_sha256=content_hash,
            source_content_sha256=source_content_hash,
            evidence_state=evidence_state,
            source_freshness=source_freshness,
        )
