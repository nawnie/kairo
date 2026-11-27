"""Strict immutable contracts for bounded Kairo knowledge queries."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")

RELATION_TYPES = frozenset(
    {
        "belongs_to",
        "references",
        "depends_on",
        "supports",
        "contradicts",
        "supersedes",
        "related_to",
    }
)
REVIEW_STATES = frozenset({"reviewed", "unreviewed", "disputed", "superseded"})


def _identifier(value: str, field: str) -> None:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{field} must be a bounded stable identifier")


def _digest(value: str, field: str) -> None:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")


def _optional_id(value: str | None, field: str) -> None:
    if value is not None:
        _identifier(value, field)


def _timestamp(value: str | None, field: str) -> None:
    if value is None:
        return
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError(f"{field} must be a bounded ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")


def _ordered_interval(valid_from: str | None, valid_until: str | None) -> None:
    if valid_from is not None and valid_until is not None:
        start = datetime.fromisoformat(valid_from.replace("Z", "+00:00"))
        end = datetime.fromisoformat(valid_until.replace("Z", "+00:00"))
        if start >= end:
            raise ValueError("valid_from_utc must precede valid_until_utc")


@dataclass(frozen=True, slots=True)
class EvidenceFact:
    """A structured claim with source identity, not a raw conversation dump."""

    fact_id: str
    project_id: str
    subject_id: str
    predicate: str
    object_id: str
    source_id: str
    source_sha256: str
    review_state: str = "unreviewed"
    lane_ids: tuple[str, ...] = ()
    environment_id: str | None = None
    applicable_version: str | None = None
    valid_from_utc: str | None = None
    valid_until_utc: str | None = None

    def __post_init__(self) -> None:
        for name in ("fact_id", "project_id", "subject_id", "object_id", "source_id"):
            _identifier(getattr(self, name), name)
        if not isinstance(self.predicate, str) or not self.predicate or len(self.predicate) > 128:
            raise ValueError("predicate must contain 1-128 characters")
        _digest(self.source_sha256, "source_sha256")
        if not isinstance(self.review_state, str) or self.review_state not in REVIEW_STATES:
            raise ValueError("unsupported review_state")
        if not isinstance(self.lane_ids, tuple) or len(self.lane_ids) > 32:
            raise ValueError("lane_ids must be a tuple of at most 32 identifiers")
        for lane_id in self.lane_ids:
            _identifier(lane_id, "lane_id")
        if len(set(self.lane_ids)) != len(self.lane_ids):
            raise ValueError("lane_ids must be unique")
        _optional_id(self.environment_id, "environment_id")
        if self.applicable_version is not None and (
            not isinstance(self.applicable_version, str) or not self.applicable_version or len(self.applicable_version) > 128
        ):
            raise ValueError("applicable_version must contain 1-128 characters")
        _timestamp(self.valid_from_utc, "valid_from_utc")
        _timestamp(self.valid_until_utc, "valid_until_utc")
        _ordered_interval(self.valid_from_utc, self.valid_until_utc)


@dataclass(frozen=True, slots=True)
class EvidenceRelation:
    """An explicit typed edge. Similar wording never creates an edge."""

    relation_id: str
    project_id: str
    source_id: str
    source_sha256: str
    from_id: str
    relation_type: str
    to_id: str
    review_state: str = "unreviewed"
    supporting_fact_ids: tuple[str, ...] = ()
    environment_id: str | None = None
    applicable_version: str | None = None
    valid_from_utc: str | None = None
    valid_until_utc: str | None = None

    def __post_init__(self) -> None:
        for name in ("relation_id", "project_id", "source_id", "from_id", "to_id"):
            _identifier(getattr(self, name), name)
        _digest(self.source_sha256, "source_sha256")
        if not isinstance(self.relation_type, str) or self.relation_type not in RELATION_TYPES:
            raise ValueError("unsupported relation_type")
        if not isinstance(self.review_state, str) or self.review_state not in REVIEW_STATES:
            raise ValueError("unsupported review_state")
        if not isinstance(self.supporting_fact_ids, tuple) or len(self.supporting_fact_ids) > 32:
            raise ValueError("supporting_fact_ids must be a tuple of at most 32 identifiers")
        for fact_id in self.supporting_fact_ids:
            _identifier(fact_id, "supporting_fact_id")
        if len(set(self.supporting_fact_ids)) != len(self.supporting_fact_ids):
            raise ValueError("supporting_fact_ids must be unique")
        _optional_id(self.environment_id, "environment_id")
        if self.applicable_version is not None and (
            not isinstance(self.applicable_version, str) or not self.applicable_version or len(self.applicable_version) > 128
        ):
            raise ValueError("applicable_version must contain 1-128 characters")
        _timestamp(self.valid_from_utc, "valid_from_utc")
        _timestamp(self.valid_until_utc, "valid_until_utc")
        _ordered_interval(self.valid_from_utc, self.valid_until_utc)


@dataclass(frozen=True, slots=True)
class EvidenceSnapshot:
    """A bounded, caller-authorized view of evidence for one project."""

    snapshot_id: str
    generation_id: str
    project_id: str
    facts: tuple[EvidenceFact, ...]
    relations: tuple[EvidenceRelation, ...]
    complete: bool
    source_cursor: str
    freshness: str
    snapshot_fetched_at_utc: str

    def __post_init__(self) -> None:
        for name in ("snapshot_id", "generation_id", "project_id"):
            _identifier(getattr(self, name), name)
        if not isinstance(self.source_cursor, str) or len(self.source_cursor) > 256:
            raise ValueError("source_cursor must be a string of at most 256 characters")
        if not isinstance(self.freshness, str) or self.freshness not in {"fresh", "stale", "unknown"}:
            raise ValueError("freshness must be fresh, stale, or unknown")
        _timestamp(self.snapshot_fetched_at_utc, "snapshot_fetched_at_utc")
        if not isinstance(self.complete, bool):
            raise ValueError("complete must be boolean")
        if not isinstance(self.facts, tuple) or len(self.facts) > 1000:
            raise ValueError("facts must be a tuple of at most 1000 items")
        if not isinstance(self.relations, tuple) or len(self.relations) > 5000:
            raise ValueError("relations must be a tuple of at most 5000 items")
        if any(not isinstance(item, EvidenceFact) or item.project_id != self.project_id for item in self.facts):
            raise ValueError("snapshot contains invalid facts or evidence outside its project scope")
        if any(not isinstance(item, EvidenceRelation) or item.project_id != self.project_id for item in self.relations):
            raise ValueError("snapshot contains evidence outside its project scope")
        if len({item.fact_id for item in self.facts}) != len(self.facts):
            raise ValueError("fact IDs must be unique within a snapshot")
        if len({item.relation_id for item in self.relations}) != len(self.relations):
            raise ValueError("relation IDs must be unique within a snapshot")


@dataclass(frozen=True, slots=True)
class KnowledgeQuery:
    """One bounded directed route query; the caller supplies exact object IDs."""

    project_id: str
    start_id: str
    target_id: str
    allowed_relation_types: tuple[str, ...] = ("references", "depends_on", "supports")
    environment_id: str | None = None
    applicable_version: str | None = None
    as_of_utc: str | None = None
    max_hops: int = 2
    max_nodes: int = 100
    max_edges_examined: int = 500

    def __post_init__(self) -> None:
        for name in ("project_id", "start_id", "target_id"):
            _identifier(getattr(self, name), name)
        if not isinstance(self.allowed_relation_types, tuple) or not self.allowed_relation_types:
            raise ValueError("allowed_relation_types must be a non-empty tuple")
        if len(self.allowed_relation_types) > len(RELATION_TYPES):
            raise ValueError("too many relation types")
        if any(not isinstance(value, str) or value not in RELATION_TYPES for value in self.allowed_relation_types):
            raise ValueError("query contains an unsupported relation type")
        if len(set(self.allowed_relation_types)) != len(self.allowed_relation_types):
            raise ValueError("relation types must be unique")
        _optional_id(self.environment_id, "environment_id")
        if self.applicable_version is not None and (
            not isinstance(self.applicable_version, str) or not self.applicable_version or len(self.applicable_version) > 128
        ):
            raise ValueError("applicable_version must contain 1-128 characters")
        _timestamp(self.as_of_utc, "as_of_utc")
        for name, value, ceiling in (
            ("max_hops", self.max_hops, 2),
            ("max_nodes", self.max_nodes, 100),
            ("max_edges_examined", self.max_edges_examined, 500),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= ceiling:
                raise ValueError(f"{name} must be between 1 and {ceiling}")
