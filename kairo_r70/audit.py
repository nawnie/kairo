"""Independent R70 artifact/exact/replay audit and paired rank summary."""
from __future__ import annotations

import json
import statistics
from pathlib import Path

from kairo_r43.audit import exact_model, product, replay
from kairo_r43.backend import inspect_artifact

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "datasets" / "r70"
RESULTS = ROOT / "results" / "r70"
SEEDS = (6701, 6702, 6703, 6704, 6705)
POLICIES = ("targetpool_random", "r0_frontierpool")


def main():
    rows = []
    for seed in SEEDS:
        cases = json.loads((DATA / str(seed) / "private_cases.json").read_text())
        for policy in POLICIES:
            summary = json.loads((RESULTS / str(seed) / policy / "SUMMARY.json").read_text())
            for case in cases:
                directory = RESULTS / str(seed) / policy / case["id"]
                target, states = product(case)
                retained = json.loads((directory / "RETAINED.json").read_text())
                events = json.loads((directory / "EVENTS.json").read_text())
                result = json.loads((directory / "RESULT.json").read_text())
                task = next(item for item in summary["tasks"] if item["case"] == case["id"])
                artifact = inspect_artifact(directory / "ARTIFACTS" / "state.json", case)
                challenges = result.get("challenges", [])
                rows.append({"seed": seed, "policy": policy, "case": case["id"],
                             "challenge_rank": len(challenges), "queries": task["queries"],
                             "mismatches": task["mismatches"], "artifact": artifact["matches"],
                             "exact": exact_model(retained.get("model"), target),
                             "replay": replay(case, events), "target_states": states})
    by_policy = {}
    for policy in POLICIES:
        subset = [row for row in rows if row["policy"] == policy]
        by_policy[policy] = {"trials": len(subset),
                             "mean_challenge_rank": statistics.mean(row["challenge_rank"] for row in subset),
                             "median_challenge_rank": statistics.median(row["challenge_rank"] for row in subset),
                             "artifacts": sum(row["artifact"] for row in subset),
                             "exact": sum(row["exact"] for row in subset),
                             "replays": sum(row["replay"] for row in subset),
                             "mismatches": sum(row["mismatches"] for row in subset)}
    random_mean = by_policy["targetpool_random"]["mean_challenge_rank"]
    r0 = by_policy["r0_frontierpool"]
    gate = {"threshold": "R0 mean challenge rank strictly below random",
            "passed": r0["mean_challenge_rank"] < random_mean and r0["artifacts"] == r0["exact"] == r0["replays"] == r0["trials"]}
    report = {"experiment": "R70-R0-independent-proposal-scorer", "rows": rows,
              "by_policy": by_policy, "promotion_gate": gate,
              "goal_achieved": False, "learner_truth_exposure": False}
    out = ROOT / "verification" / "R70_AUDIT.json"; out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"report": str(out), "by_policy": by_policy, "promotion_gate": gate}, indent=2))


if __name__ == "__main__": main()
