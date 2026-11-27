"""Bounded P6 scored-run custody and engineering-pool separation audit."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile

from kairo_assistant.benchmark import ScoredArm, freeze_arms, observe_and_admit_scored_arm


ROOT = Path(__file__).resolve().parent
RECEIPT = ROOT / "verification" / "AUDIT_P6_BENCHMARK_CUSTODY_20260914.json"


def main() -> None:
    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="kairo_p6_benchmark_") as raw:
        path = Path(raw) / "scored_arms.json"
        arms = [
            ScoredArm("SINGLE", 1, 1, 1, "1-core", 512, 0, "none", "public", "budget", "run-p6", "eval-v1"),
            ScoredArm("TALK", 2, 2, 2, "2-core", 1024, 0, "peer-proposal", "registered", "budget", "run-p6", "eval-v1"),
        ]
        freeze_arms(path, arms)
        saved = json.loads(path.read_text(encoding="utf-8"))
        checks["frozen_arm_file_is_durable"] = path.exists() and saved["schema"] == "kairo.scored-arms.v1"
        checks["run_and_evaluator_are_shared"] = (
            len({arm["run_id"] for arm in saved["arms"]}) == 1
            and len({arm["evaluator_protocol"] for arm in saved["arms"]}) == 1
            and saved["comparison_key"]
        )
        checks["engineering_pool_is_excluded"] = (
            saved["engineering_agent_pool_is_not_part_of_scored_arm"] is True
            and all("engineering_agents" not in arm for arm in saved["arms"])
        )
        checks["resource_and_topology_fields_frozen"] = all(
            all(field in arm for field in (
                "logical_agents", "physical_model_instances", "context_count",
                "cpu_budget", "ram_budget_mb", "vram_budget_mb", "communication",
                "tool_access", "stopping_policy"))
            for arm in saved["arms"]
        )

        def rejected(candidate: list[ScoredArm]) -> bool:
            try:
                freeze_arms(Path(raw) / "negative.json", candidate)
            except ValueError:
                return True
            return False

        checks["duplicate_names_rejected"] = rejected([arms[0], arms[0]])
        checks["mismatched_run_ids_rejected"] = rejected([
            arms[0],
            ScoredArm("OTHER", 1, 1, 1, "1-core", 512, 0, "none", "public", "budget", "run-other", "eval-v1"),
        ])
        checks["incomplete_arm_rejected"] = rejected([
            ScoredArm("BAD", 1, 1, 1, "1-core", 512, 0, "none", "public", "budget", "", "eval-v1"),
        ])

        runtime = {
            "logical_agents": 1, "physical_model_instances": 1, "context_count": 1,
            "cpu_budget": "1-core", "ram_budget_mb": 512, "vram_budget_mb": 0,
            "communication": "none", "tool_access": "public", "stopping_policy": "budget",
            "run_id": "run-p6", "evaluator_protocol": "eval-v1",
            "process_ids": [101], "model_instance_ids": ["model-1"], "context_ids": ["context-1"],
            "telemetry_complete": True, "observation_source": "host_process_inspection",
            "resource_snapshot": {"cpu_percent": 12.5, "ram_used_mb": 256, "vram_used_mb": 0},
        }
        engineering = {
            "included_in_scored_arm": False, "process_ids": [202],
            "model_instance_ids": ["engineering-model"], "context_ids": ["engineering-context"],
        }
        admission = observe_and_admit_scored_arm(
            path, Path(raw) / "admission.json", "SINGLE", runtime, engineering
        )
        checks["matching_runtime_admitted"] = admission["accepted"] is True and admission["status"] == "admitted"
        rejected_admission = observe_and_admit_scored_arm(
            path, Path(raw) / "rejected-admission.json", "SINGLE",
            {**runtime, "resource_snapshot": {"cpu_percent": 12.5, "ram_used_mb": 900, "vram_used_mb": 0}},
            {**engineering, "process_ids": [101]},
        )
        checks["runtime_and_pool_mismatch_rejected"] = (
            rejected_admission["accepted"] is False
            and "ram_within_budget" in rejected_admission["mismatches"]
            and "engineering_pool.process_ids_overlap" in rejected_admission["mismatches"]
        )

    receipt = {
        "schema": "kairo.p6.benchmark.custody.audit.v1",
        "checks": checks,
        "all_checks_passed": all(checks.values()),
        "arms": ["SINGLE", "TALK"],
        "run_id": "run-p6",
        "evaluator_protocol": "eval-v1",
        "promotion_authorized": False,
        "finding": (
            "Bounded scored-arm custody freezes topology, resource, communication, tool, and stopping fields "
            "while explicitly excluding the engineering agent pool from scored-arm definitions."
        ),
    }
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"all_checks_passed": receipt["all_checks_passed"], "checks": len(checks), "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__":
    main()
