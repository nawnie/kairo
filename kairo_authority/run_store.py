"""Run-scoped, append-only, hash-chained state for Kairo skill runs.

What this file does, in plain terms:

* When a skill run starts, Kairo PINS the typed task goal, the exact skill
  contract fingerprint, the goal-skill binding, and the run's parameters. The
  goal text itself is written into the first log entry, so the active goal can
  always be re-derived from the log rather than trusted from memory.
* Every later fact Kairo accepts about the run (a verified tool observation,
  a goal revision, the run finishing) is APPENDED as a new entry whose hash
  covers the previous entry's hash. The newest entry hash is the run's
  "active observation hash" that the executor and MCP gateway already compare
  against signed receipts (both only require a lowercase SHA-256 that changes
  when Kairo's accepted state changes).
* Decisions (allow / deny / abstain) go into a SEPARATE hash chain per run.
  Keeping them apart matters: recording a decision must not change the
  observation hash that the decision itself was signed against.
* Before any hash is handed out, the whole chain is re-verified (and, when a
  directory is configured, compared byte-for-byte with its JSONL copy on
  disk). A broken chain quarantines the run and every later request fails
  closed with ``RunLogTamperedError``.

This store lives inside one Kairo process. It does not coordinate several
processes or brokers; that needs the future Kairo authority service.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import threading
from typing import Any, Mapping

from kairo_assistant.goal_skill_binding import KairoGoalSkillBinding
from kairo_assistant.skill_contract import SkillContract
from kairo_assistant.task_goal import KairoTaskGoal


# ---------------------------------------------------------------------------
# Section: log format constants and error types
# ---------------------------------------------------------------------------

LOG_SCHEMA = "kairo.authority.run-log.v1"
OBSERVATION_CHAIN = "observations"
DECISION_CHAIN = "decisions"
_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")


class RunStateError(PermissionError):
    """The run is unknown, already used, or already finished.

    It subclasses PermissionError on purpose: the executor and gateway treat
    PermissionError as "denied", which is the correct fail-closed outcome.
    """


class RunLogTamperedError(PermissionError):
    """A run log failed hash-chain or on-disk verification; Kairo refuses to decide."""


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _require_run_id(run_id: object) -> str:
    if not isinstance(run_id, str) or _ID_RE.fullmatch(run_id) is None:
        raise RunStateError("run id must be a short stable identifier")
    return run_id


# ---------------------------------------------------------------------------
# Section: one log entry and one hash chain
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RunLogEntry:
    """One immutable fact in a run's history, linked to the entry before it."""

    run_id: str
    chain: str
    sequence: int
    kind: str
    recorded_at: str
    payload_json: str
    previous_sha256: str
    entry_sha256: str

    def body(self) -> dict[str, Any]:
        return {"schema": LOG_SCHEMA, "run_id": self.run_id, "chain": self.chain,
                "sequence": self.sequence, "kind": self.kind,
                "recorded_at": self.recorded_at, "payload_json": self.payload_json,
                "previous_sha256": self.previous_sha256}

    def expected_sha256(self) -> str:
        return _sha256_text(LOG_SCHEMA + "\0" + _canonical(self.body()))

    def payload(self) -> dict[str, Any]:
        return json.loads(self.payload_json)

    def to_line(self) -> str:
        return _canonical({**self.body(), "entry_sha256": self.entry_sha256})


def genesis_sha256(run_id: str, chain: str) -> str:
    """The fixed 'previous hash' of a chain's first entry, unique per run and chain."""
    return _sha256_text(f"{LOG_SCHEMA}\0genesis\0{chain}\0{run_id}")


class _HashChain:
    """Append-only list of entries where each entry hash covers its predecessor."""

    def __init__(self, run_id: str, chain: str, path: Path | None) -> None:
        self.run_id = run_id
        self.chain = chain
        self.path = path
        self.entries: list[RunLogEntry] = []

    @property
    def head(self) -> str:
        return self.entries[-1].entry_sha256 if self.entries else genesis_sha256(
            self.run_id, self.chain)

    def append(self, kind: str, payload: Mapping[str, Any]) -> RunLogEntry:
        # Build the new entry on top of the current head, then mirror it to disk.
        provisional = RunLogEntry(
            run_id=self.run_id, chain=self.chain, sequence=len(self.entries),
            kind=kind, recorded_at=datetime.now(timezone.utc).isoformat(),
            payload_json=_canonical(dict(payload)), previous_sha256=self.head,
            entry_sha256="0" * 64)
        entry = replace(provisional, entry_sha256=provisional.expected_sha256())
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(entry.to_line() + "\n")
                stream.flush()
        self.entries.append(entry)
        return entry

    def verify(self) -> str:
        """Recompute every link; compare with the disk copy; return the verified head."""
        previous = genesis_sha256(self.run_id, self.chain)
        for position, entry in enumerate(self.entries):
            if (not isinstance(entry, RunLogEntry) or entry.run_id != self.run_id
                    or entry.chain != self.chain or entry.sequence != position
                    or entry.previous_sha256 != previous
                    or _SHA256_RE.fullmatch(entry.entry_sha256 or "") is None
                    or entry.expected_sha256() != entry.entry_sha256):
                raise RunLogTamperedError(
                    f"{self.chain} log for run {self.run_id} is broken at entry {position}")
            previous = entry.entry_sha256
        if self.path is not None:
            try:
                on_disk = self.path.read_text(encoding="utf-8").splitlines()
            except FileNotFoundError:
                on_disk = []
            except (OSError, UnicodeDecodeError) as exc:
                raise RunLogTamperedError(
                    f"{self.chain} log file for run {self.run_id} is unreadable") from exc
            if on_disk != [entry.to_line() for entry in self.entries]:
                raise RunLogTamperedError(
                    f"{self.chain} log file for run {self.run_id} differs from Kairo's chain")
        return previous


# ---------------------------------------------------------------------------
# Section: per-run record and read-only snapshot handed to the decision policy
# ---------------------------------------------------------------------------

@dataclass
class _RunRecord:
    run_id: str
    goal: KairoTaskGoal
    contract: SkillContract
    contract_sha256: str
    binding: KairoGoalSkillBinding
    binding_sha256: str
    observations: _HashChain
    decisions: _HashChain
    open: bool = True
    quarantine_reason: str | None = None
    final_status: str | None = None


@dataclass(frozen=True)
class RunSnapshot:
    """Verified view of one run, re-derived from its observation log."""

    run_id: str
    goal: KairoTaskGoal
    goal_sha256: str
    pinned_goal_sha256: str
    contract: SkillContract
    contract_sha256: str
    binding: KairoGoalSkillBinding
    binding_sha256: str
    parameters: dict[str, Any]
    observation_sha256: str
    verified_outputs: dict[str, dict[str, Any]]
    observed_request_ids: frozenset[str]
    open: bool
    observation_entries: int = field(default=0)


# ---------------------------------------------------------------------------
# Section: the run store
# ---------------------------------------------------------------------------

class KairoRunStore:
    """Kairo's system of record for run goal, observations, and decisions.

    ``root`` is optional. When given, each run's two chains are mirrored as
    JSONL files under ``root/<sha256(run_id)[:32]>/`` (hashed so run ids that
    contain ':' are still valid Windows file names). Tests pass a temporary
    directory; production should pass a directory only Kairo can write.
    """

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root is not None else None
        self._runs: dict[str, _RunRecord] = {}
        self._lock = threading.RLock()

    # -- starting a run: pin goal, contract, binding, and parameters --------

    def open_run(self, *, run_id: str, task_goal: KairoTaskGoal,
                 contract: SkillContract, goal_skill_binding: KairoGoalSkillBinding,
                 parameters: Mapping[str, Any]) -> tuple[str, str]:
        """Pin a run and return (goal hash, initial observation hash)."""
        _require_run_id(run_id)
        if type(task_goal) is not KairoTaskGoal:
            raise RunStateError("run requires a typed KairoTaskGoal")
        if not isinstance(contract, SkillContract):
            raise RunStateError("run requires a validated SkillContract")
        if type(goal_skill_binding) is not KairoGoalSkillBinding:
            raise RunStateError("run requires a typed KairoGoalSkillBinding")
        with self._lock:
            # Run ids are single-use: re-opening a finished run would let old
            # receipts and observations be replayed into a "new" run.
            if run_id in self._runs:
                raise RunStateError("run id has already been used")
            directory = None
            if self.root is not None:
                directory = self.root / hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:32]
                if directory.exists():
                    raise RunStateError("a log directory for this run id already exists")
            observations = _HashChain(run_id, OBSERVATION_CHAIN,
                                      directory / "observations.jsonl" if directory else None)
            decisions = _HashChain(run_id, DECISION_CHAIN,
                                   directory / "decisions.jsonl" if directory else None)
            record = _RunRecord(
                run_id=run_id, goal=task_goal, contract=contract,
                contract_sha256=contract.fingerprint(), binding=goal_skill_binding,
                binding_sha256=goal_skill_binding.fingerprint(),
                observations=observations, decisions=decisions)
            observations.append("run_started", {
                "goal_json": task_goal.to_json(),
                "goal_sha256": task_goal.fingerprint(),
                "contract_sha256": record.contract_sha256,
                "skill_id": contract.skill_id,
                "skill_version": contract.version,
                "goal_skill_binding_sha256": record.binding_sha256,
                "parameters": dict(parameters),
            })
            self._runs[run_id] = record
            snapshot = self._snapshot_locked(record)
            return snapshot.goal_sha256, snapshot.observation_sha256

    # -- read paths used by the executor, gateway, and decision policy -------

    def is_open(self, run_id: str) -> bool:
        with self._lock:
            record = self._runs.get(run_id) if isinstance(run_id, str) else None
            return bool(record and record.open and record.quarantine_reason is None)

    def snapshot(self, run_id: str, *, allow_closed: bool = False) -> RunSnapshot:
        """Verify the run's chains and return Kairo's current view of the run."""
        with self._lock:
            record = self._record_locked(run_id, allow_closed=allow_closed)
            return self._snapshot_locked(record)

    def active_goal_sha256(self, run_id: str) -> str:
        return self.snapshot(run_id).goal_sha256

    def active_observation_sha256(self, run_id: str) -> str:
        return self.snapshot(run_id).observation_sha256

    def decisions(self, run_id: str) -> tuple[dict[str, Any], ...]:
        with self._lock:
            record = self._record_locked(run_id, allow_closed=True)
            record.decisions.verify()
            return tuple(entry.payload() for entry in record.decisions.entries)

    # -- write paths: only Kairo's own authority should call these -----------

    def append_observation(self, run_id: str, payload: Mapping[str, Any]) -> str:
        """Append one verified observation and return the new active observation hash."""
        with self._lock:
            record = self._record_locked(run_id)
            self._verify_locked(record)
            entry = record.observations.append("verified_observation", payload)
            return entry.entry_sha256

    def revise_goal(self, run_id: str, task_goal: KairoTaskGoal, *, reason: str) -> str:
        """Record that Kairo's goal for this run changed; outstanding receipts go stale."""
        if type(task_goal) is not KairoTaskGoal:
            raise RunStateError("goal revision requires a typed KairoTaskGoal")
        with self._lock:
            record = self._record_locked(run_id)
            self._verify_locked(record)
            record.observations.append("goal_revised", {
                "goal_json": task_goal.to_json(),
                "goal_sha256": task_goal.fingerprint(),
                "reason": str(reason)[:512],
            })
            record.goal = task_goal
            return task_goal.fingerprint()

    def append_decision(self, run_id: str, payload: Mapping[str, Any], *,
                        allow_closed: bool = False) -> str:
        with self._lock:
            record = self._record_locked(run_id, allow_closed=allow_closed)
            self._verify_locked(record)
            return record.decisions.append("decision", payload).entry_sha256

    def close_run(self, run_id: str, *, status: str) -> None:
        """Write the terminal entry and stop accepting decisions for this run."""
        with self._lock:
            record = self._record_locked(run_id)
            self._verify_locked(record)
            record.observations.append("run_finished", {"status": str(status)[:64]})
            record.open = False
            record.final_status = str(status)[:64]

    # -- internals ----------------------------------------------------------

    def _record_locked(self, run_id: str, *, allow_closed: bool = False) -> _RunRecord:
        _require_run_id(run_id)
        record = self._runs.get(run_id)
        if record is None:
            raise RunStateError("unknown Kairo run id")
        if record.quarantine_reason is not None:
            raise RunLogTamperedError(
                f"run {run_id} is quarantined: {record.quarantine_reason}")
        if not record.open and not allow_closed:
            raise RunStateError("Kairo run is already finished")
        return record

    def _verify_locked(self, record: _RunRecord) -> tuple[str, str]:
        try:
            observation_head = record.observations.verify()
            decision_head = record.decisions.verify()
        except RunLogTamperedError as exc:
            # Quarantine is sticky: once Kairo has seen a broken chain it will
            # not trust this run again in this process.
            record.quarantine_reason = str(exc)
            raise
        return observation_head, decision_head

    def _snapshot_locked(self, record: _RunRecord) -> RunSnapshot:
        observation_head, _ = self._verify_locked(record)
        entries = record.observations.entries
        try:
            first = entries[0].payload()
            if entries[0].kind != "run_started":
                raise ValueError("first entry is not run_started")
            pinned_goal = KairoTaskGoal.from_json(first["goal_json"])
            pinned_goal_hash = pinned_goal.fingerprint()
            if (pinned_goal_hash != first["goal_sha256"]
                    or first["contract_sha256"] != record.contract_sha256
                    or record.contract.fingerprint() != record.contract_sha256
                    or first["goal_skill_binding_sha256"] != record.binding_sha256
                    or record.binding.fingerprint() != record.binding_sha256):
                raise ValueError("pinned run identity differs from Kairo's in-memory state")
            # Re-derive the active goal and verified outputs from the log only.
            active_goal = pinned_goal
            outputs: dict[str, dict[str, Any]] = {}
            observed: set[str] = set()
            for entry in entries[1:]:
                payload = entry.payload()
                if entry.kind == "goal_revised":
                    active_goal = KairoTaskGoal.from_json(payload["goal_json"])
                    if active_goal.fingerprint() != payload["goal_sha256"]:
                        raise ValueError("logged goal revision does not match its hash")
                elif entry.kind == "verified_observation":
                    outputs[payload["step_id"]] = dict(payload["values"])
                    observed.add(payload["request_id"])
            if active_goal.fingerprint() != record.goal.fingerprint():
                raise ValueError("active goal in memory differs from the logged goal")
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            record.quarantine_reason = f"run log content is inconsistent: {exc}"
            raise RunLogTamperedError(record.quarantine_reason) from exc
        return RunSnapshot(
            run_id=record.run_id, goal=active_goal, goal_sha256=active_goal.fingerprint(),
            pinned_goal_sha256=pinned_goal_hash, contract=record.contract,
            contract_sha256=record.contract_sha256, binding=record.binding,
            binding_sha256=record.binding_sha256, parameters=dict(first["parameters"]),
            observation_sha256=observation_head, verified_outputs=outputs,
            observed_request_ids=frozenset(observed), open=record.open,
            observation_entries=len(entries))
