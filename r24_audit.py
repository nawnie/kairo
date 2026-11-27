"""Audit a fresh R24 SQLite policy run without rerunning or changing it."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "r24-20260913"
POLICIES = ("cold", "retain", "random_challenges", "plan_challenges")
CASES = ("A", "B", "C", "D")


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    rows = {}
    for policy in POLICIES:
        summary = load(RUN / policy / "SUMMARY.json")
        assert [row["case"] for row in summary["tasks"]] == list(CASES)
        tasks = []
        for case in CASES:
            dest = RUN / policy / case
            row = load(dest / "SUMMARY.json")
            io = load(dest / "DATABASE_IO.json")
            artifact = dest / "ARTIFACTS" / "inventory.sqlite"
            assert row["policy"] == policy and row["case"] == case
            assert row["status"] == "success" and row["artifact_verified"] is True
            assert io["persisted_expected_match"] is True
            assert io["independent_artifact_read"]["integrity_check"] == "ok"
            tasks.append({
                "case": case,
                "status": row["status"],
                "artifact_verified": row["artifact_verified"],
                "queries": row["queries"],
                "input_symbols": row["input_symbols"],
                "challenge_queries": row["challenge_queries"],
                "challenge_symbols": row["challenge_symbols"],
                "execution_actions": row["execution_actions"],
                "final_equivalent": row["final_equivalent"],
                "artifact_sha256": io["artifact_sha256"],
                "artifact_file_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
            })
        rows[policy] = {
            "tasks": tasks,
            "all_artifacts_verified": all(x["artifact_verified"] for x in tasks),
            "all_success": all(x["status"] == "success" for x in tasks),
            "exact_models": sum(x["final_equivalent"] is True for x in tasks),
            "queries": sum(x["queries"] for x in tasks),
            "input_symbols": sum(x["input_symbols"] for x in tasks),
            "challenge_queries": sum(x["challenge_queries"] for x in tasks),
            "challenge_symbols": sum(x["challenge_symbols"] for x in tasks),
            "execution_actions": sum(x["execution_actions"] for x in tasks),
        }
    challenge_shapes = {
        policy: [(x["challenge_queries"], x["challenge_symbols"]) for x in rows[policy]["tasks"]]
        for policy in ("random_challenges", "plan_challenges")
    }
    out = {
        "schema": "kairo.r24.sqlite.independent.audit.v1",
        "run": "results/r24-20260913",
        "protocol": "R24_PROTOCOL.md",
        "policies": rows,
        "checks": {
            "all_policies_have_four_successful_verified_artifacts": all(
                rows[p]["all_success"] and rows[p]["all_artifacts_verified"] for p in POLICIES
            ),
            "all_final_models_non_exact": all(rows[p]["exact_models"] == 0 for p in POLICIES),
            "random_and_plan_challenge_shapes_match": challenge_shapes["random_challenges"] == challenge_shapes["plan_challenges"],
            "durable_artifact_hashes_match_independent_read": all(
                x["artifact_sha256"] == x["artifact_file_sha256"]
                for p in POLICIES for x in rows[p]["tasks"]
            ),
        },
        "promotion_authorized": False,
        "goal_achieved": False,
        "finding": "Fresh SQLite transaction run: durable artifact correctness passes for all policies, while finite projected model equivalence is non-exact for every policy; challenge policies are cost-matched but show no model-equivalence gain.",
    }
    assert all(out["checks"].values())
    path = ROOT / "verification" / "AUDIT_R24_SQLITE_20260913.json"
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"schema": out["schema"], "checks": out["checks"], "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__":
    main()
