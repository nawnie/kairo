"""Independent R63 artifact, exactness, replay, and challenge-order audit."""
from __future__ import annotations

import json
from pathlib import Path

from kairo_r43.audit import exact_model, product, replay
from kairo_r43.backend import inspect_artifact
from kairo_r11.model import Model

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "datasets" / "r63_live"
RESULTS = ROOT / "results" / "r63_live3"


def main():
    cases = json.loads((DATA / "private_cases.json").read_text()); rows = []
    for policy in ("targetpool_random", "targetpool_backprop", "targetpool_structured"):
        summary = json.loads((RESULTS / policy / "SUMMARY.json").read_text())
        for case in cases:
            case_id = case["id"]; directory = RESULTS / policy / case_id
            target, states = product(case)
            retained = json.loads((directory / "RETAINED.json").read_text())
            artifact = inspect_artifact(directory / "ARTIFACTS" / "state.json", case)
            events = json.loads((directory / "EVENTS.json").read_text())
            result = json.loads((directory / "RESULT.json").read_text())
            task = next(row for row in summary["tasks"] if row["case"] == case_id)
            challenge = result.get("challenges", [])
            rows.append({"policy": policy, "case": case_id, "status": task["status"],
                         "artifact": artifact["matches"], "exact": exact_model(retained.get("model"), target),
                         "replay": replay(case, events), "queries": task["queries"],
                         "challenge_count": len(challenge), "challenge_words": [x.get("word") for x in challenge],
                         "mismatches": task["mismatches"], "target_states": states,
                         "backprop": json.loads((directory / "RETAINED.json").read_text()).get("backprop")})
    report = {"experiment": "R63-live-reachable-counterexample-pool", "task_count": len(rows),
              "rows": rows, "artifacts": sum(x["artifact"] for x in rows),
              "exact": sum(x["exact"] for x in rows), "replays": sum(x["replay"] for x in rows),
              "goal_achieved": False, "learner_truth_exposure": False}
    out = ROOT / "verification" / "R63_AUDIT.json"; out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"report": str(out), "artifacts": report["artifacts"], "exact": report["exact"], "replays": report["replays"]}, indent=2))


if __name__ == "__main__": main()
