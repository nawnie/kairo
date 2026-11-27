"""Append-only retrieval-use and explicit relevance points for Kairo.

This is retrieval bookkeeping, not recursive self-improvement. The local
SQLite ledger is a Kairo-owned sidecar; it does not modify Atlas or the wiki.
"""

from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import sqlite3
from typing import Iterable, Protocol

from .contracts import _identifier


@dataclass(frozen=True, slots=True)
class FeedbackTarget:
    """An exact node or lane named by the retrieval receipt."""

    target_type: str
    target_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.target_type, str) or self.target_type not in {"node", "lane"}:
            raise ValueError("target_type must be node or lane")
        _identifier(self.target_id, "target_id")


@dataclass(frozen=True, slots=True)
class RetrievalUse:
    """One surfaced result earns one usage point for each named target."""

    event_id: str
    retrieval_id: str
    project_id: str
    generation_id: str
    source_id: str
    source_sha256: str
    targets: tuple[FeedbackTarget, ...]
    point_delta: int = 1

    def __post_init__(self) -> None:
        for name in ("event_id", "retrieval_id", "project_id", "generation_id", "source_id"):
            _identifier(getattr(self, name), name)
        if not _valid_sha256(self.source_sha256):
            raise ValueError("source_sha256 must be a lowercase SHA-256 digest")
        if not isinstance(self.targets, tuple) or not self.targets or len(self.targets) > 32:
            raise ValueError("targets must name 1-32 exact nodes or lanes")
        if any(not isinstance(target, FeedbackTarget) for target in self.targets):
            raise ValueError("targets must contain FeedbackTarget values")
        if len(set(self.targets)) != len(self.targets):
            raise ValueError("targets must be unique")
        if type(self.point_delta) is not int or self.point_delta != 1:
            raise ValueError("each surfaced result contributes exactly one usage point")


@dataclass(frozen=True, slots=True)
class RelevanceFeedback:
    """An explicit user label; silence never creates a negative point."""

    event_id: str
    retrieval_id: str
    project_id: str
    generation_id: str
    source_id: str
    source_sha256: str
    label: str
    targets: tuple[FeedbackTarget, ...]
    point_delta: int

    def __post_init__(self) -> None:
        for name in ("event_id", "retrieval_id", "project_id", "generation_id", "source_id"):
            _identifier(getattr(self, name), name)
        if not _valid_sha256(self.source_sha256):
            raise ValueError("source_sha256 must be a lowercase SHA-256 digest")
        if not isinstance(self.label, str) or self.label not in {"relevant", "irrelevant"}:
            raise ValueError("label must be relevant or irrelevant")
        if not isinstance(self.targets, tuple) or not self.targets or len(self.targets) > 32:
            raise ValueError("targets must name 1-32 exact nodes or lanes")
        if any(not isinstance(target, FeedbackTarget) for target in self.targets):
            raise ValueError("targets must contain FeedbackTarget values")
        if len(set(self.targets)) != len(self.targets):
            raise ValueError("targets must be unique")
        expected = 1 if self.label == "relevant" else -1
        if type(self.point_delta) is not int or self.point_delta != expected:
            raise ValueError("point_delta must match the explicit relevance label")


class AtlasFeedbackSink(Protocol):
    """Narrow Atlas-owned append-only API; no database access from Kairo."""

    def record_retrieval_use(self, event: RetrievalUse) -> None: ...

    def record_relevance_feedback(self, event: RelevanceFeedback) -> None: ...


@dataclass(frozen=True, slots=True)
class ScoredTarget:
    target: FeedbackTarget
    points: int
    usage_count: int
    relevant_count: int
    irrelevant_count: int
    last_used_utc: str | None


class SQLiteFeedbackLedger:
    """Kairo-owned append-only point ledger with idempotent event receipts.

    The ledger is a sidecar store and does not write to the wiki index. Every
    relevance label must refer to a target previously surfaced for the same
    retrieval and source, which prevents penalizing an unrelated node or lane.
    """

    def __init__(self, database: str | Path) -> None:
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS retrieval_feedback_events (
                    event_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    retrieval_id TEXT NOT NULL,
                    generation_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL,
                    target_type TEXT NOT NULL CHECK(target_type IN ('node', 'lane')),
                    target_id TEXT NOT NULL,
                    event_kind TEXT NOT NULL CHECK(event_kind IN ('usage', 'relevance')),
                    label TEXT NOT NULL,
                    point_delta INTEGER NOT NULL CHECK(point_delta IN (-1, 1)),
                    created_at_utc TEXT NOT NULL,
                    UNIQUE(project_id, retrieval_id, source_id, target_type, target_id, event_kind)
                )
                """
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_feedback_score "
                "ON retrieval_feedback_events(project_id, target_type, target_id)"
            )

    def record_retrieval_use(self, event: RetrievalUse) -> None:
        self._append_many(
            tuple(
                dict(
                    event_id=_event_id(event.event_id, target, "usage"),
                    project_id=event.project_id,
                    retrieval_id=event.retrieval_id,
                    generation_id=event.generation_id,
                    source_id=event.source_id,
                    source_sha256=event.source_sha256,
                    target=target,
                    event_kind="usage",
                    label="used",
                    point_delta=1,
                )
                for target in event.targets
            )
        )

    def record_relevance_feedback(self, event: RelevanceFeedback) -> None:
        append_events = []
        for target in event.targets:
            if not self._was_surfaced(event, target):
                raise ValueError("relevance feedback target was not surfaced by this retrieval")
            append_events.append(
                dict(
                    event_id=_event_id(event.event_id, target, "relevance"),
                    project_id=event.project_id,
                    retrieval_id=event.retrieval_id,
                    generation_id=event.generation_id,
                    source_id=event.source_id,
                    source_sha256=event.source_sha256,
                    target=target,
                    event_kind="relevance",
                    label=event.label,
                    point_delta=event.point_delta,
                )
            )
        self._append_many(tuple(append_events))

    def score(self, *, project_id: str, target: FeedbackTarget) -> ScoredTarget:
        with self._connect() as db:
            row = db.execute(
                """
                SELECT COALESCE(SUM(point_delta), 0) AS points,
                       SUM(CASE WHEN event_kind = 'usage' THEN 1 ELSE 0 END) AS usage_count,
                       SUM(CASE WHEN event_kind = 'relevance' AND label = 'relevant' THEN 1 ELSE 0 END) AS relevant_count,
                       SUM(CASE WHEN event_kind = 'relevance' AND label = 'irrelevant' THEN 1 ELSE 0 END) AS irrelevant_count,
                       MAX(CASE WHEN event_kind = 'usage' THEN created_at_utc END) AS last_used_utc
                FROM retrieval_feedback_events
                WHERE project_id = ? AND target_type = ? AND target_id = ?
                """,
                (project_id, target.target_type, target.target_id),
            ).fetchone()
        return ScoredTarget(
            target=target,
            points=int(row["points"] or 0),
            usage_count=int(row["usage_count"] or 0),
            relevant_count=int(row["relevant_count"] or 0),
            irrelevant_count=int(row["irrelevant_count"] or 0),
            last_used_utc=row["last_used_utc"],
        )

    def rank_targets(
        self, *, project_id: str, targets: Iterable[FeedbackTarget]
    ) -> tuple[ScoredTarget, ...]:
        unique = tuple(dict.fromkeys(targets))
        scored = tuple(self.score(project_id=project_id, target=target) for target in unique)
        return tuple(sorted(scored, key=lambda item: (-item.points, item.target.target_type, item.target.target_id)))

    def _was_surfaced(self, event: RelevanceFeedback, target: FeedbackTarget) -> bool:
        with self._connect() as db:
            row = db.execute(
                """
                SELECT 1 FROM retrieval_feedback_events
                WHERE project_id = ? AND retrieval_id = ? AND source_id = ?
                  AND generation_id = ? AND source_sha256 = ?
                  AND target_type = ? AND target_id = ?
                  AND event_kind = 'usage'
                """,
                (event.project_id, event.retrieval_id, event.source_id,
                 event.generation_id, event.source_sha256, target.target_type, target.target_id),
            ).fetchone()
        return row is not None

    def _append_many(self, events: tuple[dict[str, object], ...]) -> None:
        created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        with self._connect() as db:
            for values in events:
                try:
                    db.execute(
                        """
                        INSERT INTO retrieval_feedback_events
                        (event_id, project_id, retrieval_id, generation_id, source_id, source_sha256,
                         target_type, target_id, event_kind, label, point_delta, created_at_utc)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (values["event_id"], values["project_id"], values["retrieval_id"],
                         values["generation_id"], values["source_id"], values["source_sha256"], values["target"].target_type,
                         values["target"].target_id, values["event_kind"], values["label"],
                         values["point_delta"], created_at),
                    )
                except sqlite3.IntegrityError:
                    existing = db.execute(
                        "SELECT * FROM retrieval_feedback_events WHERE event_id = ?",
                        (values["event_id"],),
                    ).fetchone()
                    if existing is None or any(
                        existing[column] != expected
                        for column, expected in (
                            ("project_id", values["project_id"]),
                            ("retrieval_id", values["retrieval_id"]),
                            ("generation_id", values["generation_id"]),
                            ("source_id", values["source_id"]),
                            ("source_sha256", values["source_sha256"]),
                            ("target_type", values["target"].target_type),
                            ("target_id", values["target"].target_id),
                            ("event_kind", values["event_kind"]),
                            ("label", values["label"]),
                            ("point_delta", values["point_delta"]),
                        )
                    ):
                        raise ValueError("feedback event ID was reused with different content")

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.database, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


def _valid_sha256(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(
        char in "0123456789abcdef" for char in value
    )


def _event_id(base_id: str, target: FeedbackTarget, event_kind: str) -> str:
    payload = f"{base_id}\0{target.target_type}\0{target.target_id}\0{event_kind}".encode("utf-8")
    return "evt_" + hashlib.sha256(payload).hexdigest()
