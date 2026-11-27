"""Frozen scored-arm topology contract, separate from engineering agent count."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Mapping


@dataclass(frozen=True)
class ScoredArm:
    name: str
    logical_agents: int
    physical_model_instances: int
    context_count: int
    cpu_budget: str
    ram_budget_mb: int
    vram_budget_mb: int
    communication: str
    tool_access: str
    stopping_policy: str
    run_id: str = ""
    evaluator_protocol: str = ""

    def validate(self) -> None:
        if (self.logical_agents < 1 or self.physical_model_instances < 1
                or self.context_count < 1):
            raise ValueError("scored arm counts must be positive")
        if self.ram_budget_mb < 1 or self.vram_budget_mb < 0:
            raise ValueError("invalid resource budget")
        if (not self.cpu_budget or not self.communication or not self.tool_access
                or not self.stopping_policy or not self.run_id
                or not self.evaluator_protocol):
            raise ValueError("scored arm contract is incomplete")


_RUNTIME_MATCH_FIELDS = (
    "logical_agents", "physical_model_instances", "context_count", "cpu_budget",
    "ram_budget_mb", "vram_budget_mb", "communication", "tool_access",
    "stopping_policy", "run_id", "evaluator_protocol",
)


def _atomic_json_write(path: Path, payload: Mapping[str, Any], prefix: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def observe_and_admit_scored_arm(
    frozen_path: Path,
    receipt_path: Path,
    arm_name: str,
    runtime: Mapping[str, Any],
    engineering_pool: Mapping[str, Any],
) -> dict[str, Any]:
    """Record a fail-closed admission decision from host-observed runtime facts.

    The caller supplies facts captured from the live run. This function checks
    that the observed topology, identity, process/model/context inventory, and
    resource snapshot match the frozen arm and that the separately declared
    engineering pool has no shared process, model, or context identifiers.
    It is custody evidence, not OS-isolation proof.
    """
    if receipt_path.exists():
        raise FileExistsError(
            f"admission receipt already exists: {receipt_path}; use a new path for a new run"
        )
    frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
    if frozen.get("schema") != "kairo.scored-arms.v1":
        raise ValueError("unsupported frozen scored-arm receipt")
    arm = next((item for item in frozen.get("arms", []) if item.get("name") == arm_name), None)
    if arm is None:
        raise KeyError(arm_name)

    mismatches: dict[str, Any] = {}

    def mismatch(name: str, expected: Any, observed: Any) -> None:
        if expected != observed:
            mismatches[name] = {"expected": expected, "observed": observed}

    for field in _RUNTIME_MATCH_FIELDS:
        mismatch(field, arm.get(field), runtime.get(field))

    required_lists = ("process_ids", "model_instance_ids", "context_ids")
    for field in required_lists:
        value = runtime.get(field)
        if not isinstance(value, list) or not value or len(set(value)) != len(value):
            mismatches[field] = {"expected": "non-empty unique list", "observed": value}
    if isinstance(runtime.get("model_instance_ids"), list):
        mismatch("model_instance_count", arm.get("physical_model_instances"),
                 len(runtime["model_instance_ids"]))
    if isinstance(runtime.get("context_ids"), list):
        mismatch("context_count", arm.get("context_count"), len(runtime["context_ids"]))

    if runtime.get("telemetry_complete") is not True:
        mismatches["telemetry_complete"] = {"expected": True, "observed": runtime.get("telemetry_complete")}
    if runtime.get("observation_source") != "host_process_inspection":
        mismatches["observation_source"] = {
            "expected": "host_process_inspection", "observed": runtime.get("observation_source")
        }
    snapshot = runtime.get("resource_snapshot")
    if not isinstance(snapshot, dict):
        mismatches["resource_snapshot"] = {"expected": "cpu_percent, ram_used_mb, vram_used_mb", "observed": snapshot}
    else:
        for field in ("cpu_percent", "ram_used_mb", "vram_used_mb"):
            if not isinstance(snapshot.get(field), (int, float)) or snapshot.get(field) < 0:
                mismatches[f"resource_snapshot.{field}"] = {
                    "expected": "non-negative numeric value", "observed": snapshot.get(field)
                }
        if isinstance(snapshot.get("ram_used_mb"), (int, float)):
            mismatch("ram_within_budget", True, snapshot["ram_used_mb"] <= arm["ram_budget_mb"])
        if isinstance(snapshot.get("vram_used_mb"), (int, float)):
            mismatch("vram_within_budget", True, snapshot["vram_used_mb"] <= arm["vram_budget_mb"])

    if not isinstance(engineering_pool, Mapping):
        mismatches["engineering_pool_manifest"] = {"expected": "separate mapping", "observed": engineering_pool}
        engineering_pool = {}
    if engineering_pool.get("included_in_scored_arm") is not False:
        mismatches["engineering_pool.included_in_scored_arm"] = {
            "expected": False, "observed": engineering_pool.get("included_in_scored_arm")
        }
    for field in required_lists:
        value = engineering_pool.get(field)
        if not isinstance(value, list) or len(set(value)) != len(value):
            mismatches[f"engineering_pool.{field}"] = {"expected": "unique list", "observed": value}
    for field in required_lists:
        observed = runtime.get(field)
        engineering = engineering_pool.get(field)
        if isinstance(observed, list) and isinstance(engineering, list):
            overlap = sorted(set(observed).intersection(engineering), key=str)
            if overlap:
                mismatches[f"engineering_pool.{field}_overlap"] = {"expected": [], "observed": overlap}

    payload = {
        "schema": "kairo.scored-admission.v1",
        "arm_name": arm_name,
        "status": "admitted" if not mismatches else "rejected",
        "accepted": not mismatches,
        "frozen_receipt_sha256": sha256(frozen_path.read_bytes()).hexdigest(),
        "comparison_key": frozen.get("comparison_key"),
        "declared_arm": arm,
        "observed_runtime": dict(runtime),
        "engineering_pool_manifest": dict(engineering_pool),
        "mismatches": mismatches,
        "promotion_authorized": False,
        "os_isolation_verified": False,
    }
    _atomic_json_write(receipt_path, payload, "scored-admission.")
    return payload


def freeze_arms(path: Path, arms: list[ScoredArm]) -> str:
    if not arms:
        raise ValueError("at least one scored arm is required")
    if path.exists():
        raise FileExistsError(
            f"scored arm receipt already exists: {path}; use a new path for a new run"
        )
    names = [arm.name for arm in arms]
    if any(not name for name in names) or len(set(names)) != len(names):
        raise ValueError("scored arm names must be unique and non-empty")
    run_ids = {arm.run_id for arm in arms}
    protocols = {arm.evaluator_protocol for arm in arms}
    if len(run_ids) != 1 or len(protocols) != 1:
        raise ValueError("scored arms must share run_id and evaluator_protocol")
    for arm in arms:
        arm.validate()
    comparison_key = sha256(f"{arms[0].run_id}\n{arms[0].evaluator_protocol}".encode()).hexdigest()
    payload = {"schema": "kairo.scored-arms.v1", "comparison_key": comparison_key,
               "arms": [asdict(a) for a in arms],
               "engineering_agent_pool_is_not_part_of_scored_arm": True}
    _atomic_json_write(path, payload, "scored-arms.")
    return str(path)
