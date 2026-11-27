"""Independent bounded audit for the R79 first-pass receipt."""
import hashlib
import json
import tempfile
from pathlib import Path

from kairo_r11.reference import equivalence
from kairo_r24.backend import explore
from kairo_r68.backend import GraphWorkflow, inspect_artifact

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "results" / "r79_retry" / "frontier_backprop" / "R68_1"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    case = json.loads((ROOT / "datasets" / "r79" / "private_cases.json").read_text())[0]
    summary = json.loads((RUN / "SUMMARY.json").read_text())
    result = json.loads((RUN / "RESULT.json").read_text())
    boundary = json.loads((RUN / "BOUNDARY.json").read_text())
    retained = json.loads((RUN / "RETAINED.json").read_text())
    with tempfile.TemporaryDirectory(prefix="kairo_r79_audit_") as directory:
        artifact = inspect_artifact(RUN / "ARTIFACTS" / "state.json", case)
        target = explore(GraphWorkflow(Path(directory) / "evaluator", case), 256)["model"]
    learned = retained.get("model") if retained else None
    model_check = equivalence(target, learned) if target and learned else None
    checks = {
        "summary_receipt_consistent": summary["queries"] == 25033 and summary["acquisition_queries"] == 25000,
        "artifact_matches_expected": artifact["matches"],
        "independent_model_equivalence": model_check,
        "child_exitcode_zero": boundary["child_exitcode"] == 0,
        "private_files_copied": boundary["private_files_copied"] == [],
        "learner_budget_exhausted": result["base"]["learning"]["status"] == "query_or_symbol_budget_exhausted",
        "protocol_hash_recorded": digest(ROOT / "R79_PROTOCOL.md"),
    }
    report = {"experiment": "R79-independent-audit", "fixture": "R68_1",
              "checks": checks, "artifact_sha256": artifact["sha256"],
              "learned_model_states": len(learned["transitions"]) if learned else None,
              "goal_achieved": False}
    out = ROOT / "verification" / "R79_AUDIT.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
