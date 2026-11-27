"""Persistent bounded Kairo assistant state machine."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from hashlib import sha256
import json
from pathlib import Path
import os
import tempfile
from typing import Any

from .events import Event, EventWatcher
from .task_goal import KairoTaskGoal


class Mode(StrEnum):
    SLEEP = "SLEEP"
    WATCH = "WATCH"
    EXPLORE = "EXPLORE"
    ASSIST = "ASSIST"


@dataclass
class ResourceGovernor:
    profile: str = "idle"
    max_actions: int = 8
    actions_used: int = 0
    vram_reserve_mb: int = 1024

    def allow(self, *, actions: int = 1) -> bool:
        return self.actions_used + actions <= self.max_actions

    def charge(self, *, actions: int = 1) -> None:
        if not self.allow(actions=actions):
            raise RuntimeError("exploration budget exhausted")
        self.actions_used += actions


class AssistantDaemon:
    def __init__(self, state_dir: Path, *, run_id: str = "assistant-v01") -> None:
        self.state_dir = state_dir
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = state_dir / "state.json"
        self.watcher = EventWatcher(state_dir / "events.jsonl", run_id)
        self.mode = Mode.SLEEP
        self.goal = ""
        self.task_goal: KairoTaskGoal | None = None
        self.queue: list[dict[str, Any]] = []
        self.last_event_id: str | None = None
        self.known_files: dict[str, str] = {}
        self.models: list[dict[str, Any]] = []
        self.experiments: list[dict[str, Any]] = []
        self.population: list[dict[str, Any]] = [{"instance_id": "kairo-a", "communication": "none"}]
        self.approvals: list[dict[str, Any]] = []
        self.governor = ResourceGovernor()
        self._load()

    def _load(self) -> None:
        if not self.state_path.exists():
            return
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.mode = Mode(state.get("mode", Mode.SLEEP))
        self.goal = state.get("goal", "")
        raw_task_goal = state.get("task_goal")
        if raw_task_goal is not None:
            self.task_goal = KairoTaskGoal.from_dict(raw_task_goal)
            if self.goal != self.task_goal.request_summary:
                raise ValueError("persisted free-text goal does not match the typed task goal")
        self.queue = list(state.get("queue", []))
        self.last_event_id = state.get("last_event_id")
        self.known_files = dict(state.get("known_files", {}))
        self.models = list(state.get("models", []))
        self.experiments = list(state.get("experiments", []))
        self.population = list(state.get("population", self.population))
        self.approvals = list(state.get("approvals", []))
        self.governor = ResourceGovernor(**state.get("governor", {}))

    def checkpoint(self) -> None:
        state = {"mode": self.mode.value, "goal": self.goal, "queue": self.queue,
                 "task_goal": self.task_goal.to_dict() if self.task_goal is not None else None,
                 "last_event_id": self.last_event_id, "known_files": self.known_files,
                 "models": self.models, "experiments": self.experiments,
                 "population": self.population, "approvals": self.approvals,
                 "governor": asdict(self.governor)}
        payload = json.dumps(state, indent=2, sort_keys=True) + "\n"
        # Replace the checkpoint atomically so a killed or interrupted daemon
        # leaves either the previous valid state or the complete new state.
        fd, temporary = tempfile.mkstemp(prefix="state.", suffix=".tmp", dir=self.state_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.state_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def set_mode(self, mode: Mode) -> None:
        self.mode = Mode(mode)
        self.checkpoint()

    def set_context(self, *, goal: str = "", models: list[dict[str, Any]] | None = None,
                    experiments: list[dict[str, Any]] | None = None,
                    population: list[dict[str, Any]] | None = None,
                    approvals: list[dict[str, Any]] | None = None) -> None:
        # Legacy caller text remains display context and cannot silently retain
        # typed-goal status after the context changes.
        self.goal = goal
        self.task_goal = None
        if models is not None:
            self.models = list(models)
        if experiments is not None:
            self.experiments = list(experiments)
        if population is not None:
            self.population = list(population)
        if approvals is not None:
            self.approvals = list(approvals)
        self.checkpoint()

    def set_task_goal(self, goal: KairoTaskGoal) -> None:
        """Persist Kairo's typed task context; this grants no execution authority."""
        if not isinstance(goal, KairoTaskGoal):
            raise TypeError("goal must be a KairoTaskGoal")
        self.task_goal = goal
        self.goal = goal.request_summary
        self.checkpoint()

    def active_goal_sha256(self) -> str:
        if self.task_goal is None or self.goal != self.task_goal.request_summary:
            raise PermissionError("no consistent typed Kairo task goal is active")
        return self.task_goal.fingerprint()

    def active_observation_log_sha256(self) -> str:
        """Fingerprint current log bytes; this does not authenticate their truth."""
        try:
            payload = self.watcher.event_log.read_bytes()
        except FileNotFoundError:
            payload = b""
        return sha256(b"kairo.observation-log.v1\0" + payload).hexdigest()

    def active_context_fingerprints(self) -> dict[str, str]:
        """Return content identities for the goal and observation log, not proof."""
        goal_digest = self.active_goal_sha256()
        observation_digest = self.active_observation_log_sha256()
        combined = sha256(b"kairo.active-context.v1\0"
                          + bytes.fromhex(goal_digest)
                          + bytes.fromhex(observation_digest)).hexdigest()
        return {"task_goal_sha256": goal_digest,
                "observation_log_sha256": observation_digest,
                "active_context_sha256": combined}

    def observe(self, event_type: str, payload: dict[str, Any], *,
                classification: str = "observation",
                resource_snapshot_ref: str | None = None,
                parent_event_id: str | None = None) -> Event | None:
        goal_id = ""
        if self.task_goal is not None:
            self.active_goal_sha256()  # Reject an inconsistent mutable display field.
            goal_id = self.task_goal.goal_id
        event = self.watcher.append(event_type, payload, classification=classification,
                                    goal_id=goal_id,
                                    resource_snapshot_ref=resource_snapshot_ref,
                                    parent_event_id=parent_event_id)
        if event is None:
            return None
        self.last_event_id = event.event_id
        if self.mode == Mode.WATCH and event_type in {"file_changed", "git_changed", "receipt_added", "process_changed"}:
            self.queue.append({"event_id": event.event_id, "event_type": event_type,
                               "reason": "registered change", "status": "queued",
                               "source_sha256": event.payload.get("sha256")})
        self.checkpoint()
        return event

    def scan_files(self, paths: list[Path]) -> list[Event]:
        """Detect registered file changes; never interprets file contents as commands."""
        emitted: list[Event] = []
        for path in paths:
            if path.is_symlink():
                # Registered observation must not follow a redirect outside the
                # caller's intended evidence surface.
                continue
            target = path.resolve()
            if not target.is_file():
                continue
            digest = sha256(target.read_bytes()).hexdigest()
            key = str(target)
            if self.known_files.get(key) != digest:
                normalized = target.as_posix().lower()
                event_type = ("receipt_added" if ("/verification/" in normalized
                                                   or target.name.lower().startswith("result"))
                              else "file_changed")
                event = self.observe(event_type, {"source_event_id": f"file:{key}:{digest}",
                                                  "path": key, "sha256": digest})
                if event is not None:
                    emitted.append(event)
                self.known_files[key] = digest
        self.checkpoint()
        return emitted

    def explore_one(self) -> dict[str, Any] | None:
        if not self.queue:
            return None
        if not self.governor.allow():
            raise RuntimeError("exploration budget exhausted")
        item = self.queue.pop(0)
        self.governor.charge()
        item["status"] = "triaged"
        self.checkpoint()
        return item

    def snapshot(self) -> dict[str, Any]:
        events = self.watcher.read()
        logical_agents = sum(int(item.get("logical_agents", 1)) for item in self.population)
        physical_models = sum(int(item.get("physical_model_instances", 1)) for item in self.population)
        population_summary = {
            "instance_count": len(self.population),
            "communication_states": [item.get("communication", "unknown") for item in self.population],
            "disagreement_count": sum(int(item.get("disagreement_count", 0)) for item in self.population),
            "verified_cost_saved": sum(float(item.get("verified_cost_saved", 0)) for item in self.population),
            "unresolved_conflict_count": sum(int(item.get("unresolved_conflict_count", 0))
                                              for item in self.population),
        }
        typed_goal = None
        context_fingerprints = None
        if self.task_goal is not None and self.goal == self.task_goal.request_summary:
            typed_goal = {"goal_id": self.task_goal.goal_id,
                          "fingerprint_sha256": self.active_goal_sha256()}
            context_fingerprints = self.active_context_fingerprints()
        return {"mode": self.mode.value, "goal": self.goal, "typed_goal": typed_goal,
                "context_fingerprints": context_fingerprints, "queue": list(self.queue),
                "last_event_id": self.last_event_id, "event_count": len(events),
                "sequence_gaps": self.watcher.sequence_gaps(),
                "waiting_reason": "queued_work" if self.queue else "no_work",
                "last_observation": events[-1].event_id if events else None,
                "models": list(self.models), "experiments": list(self.experiments),
                "population": list(self.population), "approvals": list(self.approvals),
                "population_summary": population_summary,
                "resource_scope": {"logical_agents": logical_agents,
                                   "physical_model_instances": physical_models},
                "resource_governor": asdict(self.governor),
                "evidence_boundary": "events are observations; proposals require independent verification"}
