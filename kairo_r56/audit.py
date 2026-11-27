import json
from pathlib import Path
from kairo_r43.audit import product, replay, exact_model

ROOT = Path(__file__).resolve().parents[1]; RESULTS = ROOT / "results" / "r56_retry"; DATA = ROOT / "datasets" / "r56"
POLICIES = ("targetpool_random", "targetpool_backprop", "targetpool_structured")


def main():
    cases = json.loads((DATA / "private_cases.json").read_text()); rows = []
    for policy in POLICIES:
        summary = json.loads((RESULTS / policy / "SUMMARY.json").read_text())
        for case in cases:
            directory = RESULTS / policy / case["id"]; target, states = product(case)
            retained = json.loads((directory / "RETAINED.json").read_text()); artifact = json.loads((directory / "ARTIFACTS" / "state.json").read_text()); events = json.loads((directory / "EVENTS.json").read_text())
            task = next(row for row in summary["tasks"] if row["case"] == case["id"])
            rows.append({"policy": policy, "case": case["id"], "queries": task["queries"], "challenge_queries": task["challenge_queries"], "mismatches": task["mismatches"], "artifact": artifact == case["final_expected"], "exact": exact_model(retained.get("model"), target), "replay": replay(case, events), "target_states": states})
    report = {"experiment": "R56", "tasks": rows, "task_count": len(rows), "artifacts": sum(row["artifact"] for row in rows), "exact": sum(row["exact"] for row in rows), "replays": sum(row["replay"] for row in rows), "goal_achieved": False}
    out = ROOT / "verification" / "R56_AUDIT.json"; out.write_text(json.dumps(report, indent=2) + "\n"); print(json.dumps({"report": str(out), "tasks": len(rows), "artifacts": report["artifacts"], "exact": report["exact"], "replays": report["replays"]}))


if __name__ == "__main__": main()
