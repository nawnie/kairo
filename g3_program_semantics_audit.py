"""Separate replay and scorer for the G3 program-semantics stress run."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

from g3_mechanism_independent import IndependentMechanismWorkflow
from kairo_r68.backend import GraphWorkflow

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_program_semantics_20260923_dev"
AUDIT_PATCHES = {
    "commit_guard_inverted": ("self.committed=self.node=='merged'", "self.committed=self.node!='merged'"),
    "merge_accepts_intermediate": ("self.node in ('left_leaf','right_leaf')", "self.node in ('left','left_leaf','right','right_leaf')"),
    "reopen_drops_pathway": ("self.pathway=list(self.persisted().get('pathway',[]))", "self.pathway=[]"),
    "left_routes_right": ("self.node='left'; self.pathway=['L']", "self.node='left'; self.pathway=['R']"),
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_mutant(source: str, patch_id: str, module_dir: Path):
    before, after = AUDIT_PATCHES[patch_id]
    if source.count(before) != 1:
        raise AssertionError(f"Audit mutation source anchor must occur once: {patch_id}")
    path = module_dir / f"audit_backend_{patch_id}.py"
    path.write_text(source.replace(before, after), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(f"kairo_r68_audit_{patch_id}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load audit mutation: {patch_id}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.GraphWorkflow


def replay(workflow_type, public_case: dict, private: dict, root: Path) -> dict:
    case = {"bindings": private["bindings"], "expected_path": private["expected_path"]}
    workflow = workflow_type(root, case)
    outputs = [workflow.step(action) for action in public_case["word"]]
    return {"outputs": outputs, "artifact": workflow.persisted(), "meters": dict(workflow.meters)}


def normalized(value):
    return set(value if isinstance(value, list) else [value])


def main() -> None:
    freeze = json.loads((RUN / "FREEZE.json").read_text(encoding="utf-8"))
    public_cases = json.loads((RUN / "PUBLIC_CASES.json").read_text(encoding="utf-8"))
    private_key = json.loads((RUN / "CAUSE_KEY.private.json").read_text(encoding="utf-8"))
    metrics = json.loads((RUN / "PUBLIC_METRICS.json").read_text(encoding="utf-8"))
    learner = json.loads((RUN / "LEARNER_PUBLIC.json").read_text(encoding="utf-8"))
    metric_by_id = {row["case"]: row for row in metrics["rows"] if row["split"] == "heldout"}
    input_by_id = {row["case"]: row for row in public_cases}
    private_by_id = {row["case"]: row for row in private_key}
    prediction_by_id = {row["case"]: row["diagnosis"] for row in learner["predictions"]}
    backend_source = (ROOT / "kairo_r68" / "backend.py").read_text(encoding="utf-8")
    replay_rows = []
    for case_id, private in private_by_id.items():
        public_case = input_by_id[case_id]
        stored = metric_by_id[case_id]
        with tempfile.TemporaryDirectory(prefix="kairo_g3ps_audit_base_") as base_dir:
            baseline = replay(GraphWorkflow, public_case, private, Path(base_dir) / "workflow")
        if private["kind"] == "known":
            token = f"m{private['seed'] % 90000 + 10000}"
            target_type = lambda root, case: IndependentMechanismWorkflow(
                root, {**case, "sequence": public_case["word"]}, private["cause"],
                "heldout", "competent_replay_reacquisition", token,
            )
            with tempfile.TemporaryDirectory(prefix="kairo_g3ps_audit_known_") as target_dir:
                target = replay(target_type, public_case, private, Path(target_dir) / "workflow")
        else:
            with tempfile.TemporaryDirectory(prefix="kairo_g3ps_audit_mutant_") as target_dir:
                target_type = load_mutant(backend_source, private["patch_id"], Path(target_dir))
                target = replay(target_type, public_case, private, Path(target_dir) / "workflow")
        baseline_match = baseline == stored["baseline"]
        target_match = target == stored["rows"]["competent_replay_reacquisition"]
        replay_rows.append({"case": case_id, "baseline_match": baseline_match, "target_match": target_match})

    public_and_metrics_text = json.dumps({"cases": public_cases, "metrics": metrics}, sort_keys=True)
    forbidden_public_keys = ("cause", "patch_id", "expected_path", "bindings", "expected_diagnosis")
    public_input_clean = not any(key in public_and_metrics_text for key in forbidden_public_keys)
    known_rows, novel_rows = [], []
    changed_positions = set()
    for case_id, private in private_by_id.items():
        row = metric_by_id[case_id]
        target = row["rows"]["competent_replay_reacquisition"]
        changed = tuple(i for i, (a, b) in enumerate(zip(row["baseline"]["outputs"], target["outputs"])) if a != b)
        changed_positions.update(changed)
        non_inert = row["baseline"]["outputs"] != target["outputs"] or row["baseline"]["artifact"] != target["artifact"]
        result = {"case": case_id, "kind": private["kind"], "predicted": prediction_by_id.get(case_id),
                  "expected": private["cause"], "match": normalized(prediction_by_id.get(case_id, "missing")) == {private["cause"]},
                  "non_inert": non_inert, "changed_output_positions": list(changed)}
        (known_rows if private["kind"] == "known" else novel_rows).append(result)

    source_replay = {name: sha(ROOT / name) for name in freeze["sources"]}
    known_exact = sum(row["match"] for row in known_rows)
    novel_false_supports = sum(row["predicted"] != "unknown" for row in novel_rows)
    novel_non_inert = sum(row["non_inert"] for row in novel_rows)
    replay_matches = sum(row["baseline_match"] and row["target_match"] for row in replay_rows)
    command_text = json.dumps(json.loads((RUN / "EXECUTION_RECEIPT.json").read_text(encoding="utf-8"))["learner_process"]["arguments"])
    source_hashes_match = source_replay == freeze["sources"]
    checks = {
        "known_exact_12_of_12": known_exact == 12,
        "novel_false_supports_zero_of_16": novel_false_supports == 0,
        "all_novel_mutations_non_inert": novel_non_inert == 16,
        "unique_binding_maps": len({json.dumps(row["bindings"], sort_keys=True) for row in private_key}) == len(private_key),
        "event_positions_varied": len(changed_positions) > 2,
        "separate_replay_exact_56_of_56": replay_matches == 56,
        "public_inputs_exclude_private_labels_and_bindings": public_input_clean,
        "learner_did_not_request_private_key": learner.get("private_key_path_requested") is False and "CAUSE_KEY.private.json" not in command_text,
        "learner_did_not_load_private_key": learner.get("private_key_loaded") is False,
        "frozen_source_hashes_match": source_hashes_match,
        "promotion_eligible_false": False,
        "goal_achieved_false": False,
    }
    report = {
        "schema": "kairo.g3.program_semantics.audit.v1",
        "known_cases": len(known_rows), "known_exact": known_exact,
        "novel_cases": len(novel_rows), "novel_abstentions": sum(row["predicted"] == "unknown" for row in novel_rows),
        "novel_false_supports": novel_false_supports, "novel_non_inert": novel_non_inert,
        "replayed_cases": len(replay_rows), "exact_replays": replay_matches,
        "event_positions": sorted(changed_positions), "checks": checks,
        "known_rows": known_rows, "novel_rows": novel_rows, "replay_rows": replay_rows,
        "public_metrics_sha256": sha(RUN / "PUBLIC_METRICS.json"),
        "learner_sha256": sha(RUN / "LEARNER_PUBLIC.json"),
        "freeze_sha256": sha(RUN / "FREEZE.json"),
        "source_hashes": source_hashes_match,
        "learner_private_key_loaded": learner.get("private_key_loaded"),
        "learner_process": json.loads((RUN / "EXECUTION_RECEIPT.json").read_text(encoding="utf-8"))["learner_process"],
        "promotion_eligible": False, "goal_achieved": False,
        "auditor_process": {"pid": os.getpid(), "python": sys.version.split()[0]},
    }
    report_path = ROOT / "verification" / "AUDIT_G3_PROGRAM_SEMANTICS_20260923_DEV.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"known_exact": known_exact, "known_cases": len(known_rows),
                      "novel_false_supports": novel_false_supports, "novel_cases": len(novel_rows),
                      "novel_non_inert": novel_non_inert, "replay_matches": replay_matches,
                      "replay_cases": len(replay_rows),
                      "all_gates_passed": all(checks[key] for key in (
                          "known_exact_12_of_12", "novel_false_supports_zero_of_16",
                          "all_novel_mutations_non_inert", "unique_binding_maps",
                          "event_positions_varied", "separate_replay_exact_56_of_56",
                          "public_inputs_exclude_private_labels_and_bindings",
                          "learner_did_not_request_private_key", "learner_did_not_load_private_key",
                          "frozen_source_hashes_match",
                      )),
                      "receipt": str(report_path)}, sort_keys=True))


if __name__ == "__main__":
    main()
