"""Typed append-only events with sequence and duplicate detection."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
from typing import Any, Iterable

EVENT_CLASSIFICATIONS = frozenset({"observation", "proposal", "verified_evidence",
                                   "inherited_knowledge", "unresolved_conflict"})


@dataclass(frozen=True)
class Event:
    event_id: str
    sequence: int
    timestamp: str
    run_id: str
    kairo_instance_id: str
    agent_id: str
    event_type: str
    goal_id: str
    classification: str
    payload: dict[str, Any]
    resource_snapshot_ref: str | None = None
    parent_event_id: str | None = None

    @classmethod
    def make(cls, *, run_id: str, event_type: str, payload: dict[str, Any],
             sequence: int, goal_id: str = "", agent_id: str = "watcher",
             instance_id: str = "kairo-a", classification: str = "observation",
             resource_snapshot_ref: str | None = None,
             parent_event_id: str | None = None) -> "Event":
        # Adapters should provide a stable source_event_id. Retries then remain
        # idempotent within the same task goal while genuinely new observations
        # keep a local sequence. Legacy unscoped IDs retain their old form.
        identity = payload.get("source_event_id", [run_id, sequence, event_type, payload])
        if goal_id:
            identity = [run_id, goal_id, identity]
        raw = json.dumps(identity, sort_keys=True, separators=(",", ":"))
        return cls(
            event_id="evt-" + sha256(raw.encode()).hexdigest()[:20],
            sequence=sequence,
            timestamp=datetime.now(timezone.utc).isoformat(),
            run_id=run_id,
            kairo_instance_id=instance_id,
            agent_id=agent_id,
            event_type=event_type,
            goal_id=goal_id,
            classification=classification,
            payload=payload,
            resource_snapshot_ref=resource_snapshot_ref,
            parent_event_id=parent_event_id,
        )


class EventWatcher:
    """Append-only watcher facade; observed text is data, never executable input."""

    def __init__(self, event_log: Path, run_id: str, *, instance_id: str = "kairo-a") -> None:
        self.event_log = event_log
        self.run_id = run_id
        self.instance_id = instance_id
        self.event_log.parent.mkdir(parents=True, exist_ok=True)
        self._ids = self._load_ids()
        self._sequence = self._load_sequence()

    def _load_ids(self) -> set[str]:
        if not self.event_log.exists():
            return set()
        ids: set[str] = set()
        for line in self.event_log.read_text(encoding="utf-8").splitlines():
            try:
                ids.add(json.loads(line)["event_id"])
            except (ValueError, KeyError):
                continue
        return ids

    def _load_sequence(self) -> int:
        if not self.event_log.exists():
            return 0
        seq = 0
        for line in self.event_log.read_text(encoding="utf-8").splitlines():
            try:
                seq = max(seq, int(json.loads(line)["sequence"]))
            except (ValueError, KeyError):
                continue
        return seq

    def append(self, event_type: str, payload: dict[str, Any], *, classification: str = "observation",
               goal_id: str = "",
               resource_snapshot_ref: str | None = None,
               parent_event_id: str | None = None) -> Event | None:
        if classification not in EVENT_CLASSIFICATIONS:
            raise ValueError(f"unsupported event classification: {classification}")
        event = Event.make(run_id=self.run_id, event_type=event_type, payload=payload,
                           sequence=self._sequence + 1, goal_id=goal_id,
                           instance_id=self.instance_id,
                           classification=classification,
                           resource_snapshot_ref=resource_snapshot_ref,
                           parent_event_id=parent_event_id)
        if event.event_id in self._ids:
            return None
        self._sequence += 1
        with self.event_log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(event), sort_keys=True) + "\n")
            fh.flush()
            # Do not acknowledge an observation until the append is durable.
            import os
            os.fsync(fh.fileno())
        self._ids.add(event.event_id)
        return event

    def read(self) -> list[Event]:
        if not self.event_log.exists():
            return []
        rows: list[Event] = []
        for line in self.event_log.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(Event(**json.loads(line)))
        return rows

    def sequence_gaps(self) -> list[tuple[int, int]]:
        seq = sorted(e.sequence for e in self.read())
        if not seq:
            return []
        boundaries = [0, *seq]
        return [(a, b) for a, b in zip(boundaries, boundaries[1:]) if b != a + 1]

    def stream(self, after_sequence: int = 0) -> list[Event]:
        """Return only newer typed events; a caller can expose gaps explicitly."""
        if after_sequence < 0:
            raise ValueError("after_sequence must be non-negative")
        return [event for event in self.read() if event.sequence > after_sequence]
