"""Corrected independent replay for the preserved G3 context run."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

from kairo_r68.backend import GraphWorkflow

ROOT = Path(__file__).resolve().parent
PATCHES = {
    "commit_clears_pathway": (
        "if op=='commit':\n   self.committed=self.node=='merged'; self._write(self.snapshot()); self.meters['publishes']+=1; return 'committed' if self.committed else 'commit_rejected'",
        "if op=='commit':\n   self.committed=self.node=='merged';\n   if self.node=='merged': self.pathway=[]\n   self._write(self.snapshot()); self.meters['publishes']+=1; return 'committed' if self.committed else 'commit_rejected'",
    ),
    "reopen_resets_runtime_node": (
        "self.node=self.persisted().get('node','root'); self.pathway=list(self.persisted().get('pathway',[])); self.committed=bool(self.persisted().get('committed')); return 'reopened'",
        "self.node=self.persisted().get('node','root'); self.pathway=list(self.persisted().get('pathway',[])); self.committed=bool(self.persisted().get('committed')); self.node='root'; return 'reopened'",
    ),
    "right_branch_stalls": (
        "elif self.node=='right': self.node='right_leaf'",
        "elif self.node=='right': pass",
    ),
}


class CalibratedCauseWorkflow(GraphWorkflow):
    def __init__(self, root, case, cause, token):
        self.cause = cause
        self.token = token
        super().__init__(root, case)

    def _write(self, value):
        if self.cause == "persistence_update_suppressed" and self.node == "merged":
            return None
        return super()._write(value)

    def step(self, action):
        out = super().step(action)
        if self.cause == "unknown_output_transformation" and out == "path_verified":
            return f"opaque-inspection::{self.token}"
        if self.cause == "observation_alias" and out in ("left_taken", "right_taken"):
            return f"opaque-branch::{self.token}"
        return out


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_target(meta: dict, backend_source: str, temp: Path):
    if meta["kind"] == "known":
        cause, token = meta["label"], meta["token"]
        return lambda root, case: CalibratedCauseWorkflow(root, case, cause, token)
    if meta["kind"] == "unchanged":
        return GraphWorkflow
    patch = meta["patch"]
    before, after = PATCHES[patch]
    if backend_source.count(before) != 1:
        raise AssertionError(f"Replay mutation anchor mismatch: {patch}")
    path = temp / f"backend_{patch}.py"
    path.write_text(backend_source.replace(before, after), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(f"recheck_{patch}", path)
    if spec is None or spec.loader is None:
        raise ImportError(patch)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.GraphWorkflow


def execute(workflow_type, meta: dict, word: list[str], root: Path) -> dict:
    case = {"bindings": meta["bindings"], "expected_path": meta["expected_path"]}
    instance = workflow_type(root, case)
    outputs = [instance.step(token) for token in word]
    return {"outputs": outputs, "artifact": instance.persisted(),
            "meters": dict(instance.meters)}


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: py -3.12 g3_counterfactual_context_recheck.py <run-dir>")
    run = Path(sys.argv[1]).resolve()
    freeze = json.loads((run / "FREEZE.json").read_text(encoding="utf-8"))
    private = json.loads((run / "CAUSE_KEY.private.json").read_text(encoding="utf-8"))
    public = json.loads((run / "PUBLIC_METRICS.json").read_text(encoding="utf-8"))
    learner = json.loads((run / "LEARNER_PUBLIC.json").read_text(encoding="utf-8"))
    execution = json.loads((run / "EXECUTION_RECEIPT.json").read_text(encoding="utf-8"))
    current_sources = {name: sha(ROOT / name) for name in freeze["sources"]}
    source_match = current_sources == freeze["sources"]
    inputs_match = all(sha(run / name) == digest for name, digest in freeze["inputs"].items())
    generated_metrics_match = sha(run / "PUBLIC_METRICS.json") == execution["metrics_sha256"]
    generated_learner_match = sha(run / "LEARNER_PUBLIC.json") == execution["learner_sha256"]
    freeze_receipt_match = sha(run / "FREEZE.json") == execution["freeze_sha256"]
    if not source_match or not inputs_match or not generated_metrics_match or not generated_learner_match or not freeze_receipt_match:
        raise RuntimeError("Frozen source or input hash mismatch; recheck stopped")

    private_cases = {(item["group"], item["context"]): item for item in private["cases"]}
    public_rows = {(item["group"], item["context"]): item for item in public["rows"]}
    predictions = {item["group"]: item["diagnosis"] for item in learner["predictions"]}
    group_expectations = {item["group"]: item for item in private["groups"]}
    backend_source = (ROOT / "kairo_r68" / "backend.py").read_text(encoding="utf-8")
    replay_rows = []
    with tempfile.TemporaryDirectory(prefix="kairo_g3cc_recheck_") as raw:
        temp = Path(raw)
        for key, meta in sorted(private_cases.items()):
            if meta["split"] != "heldout":
                continue
            row = public_rows[key]
            target_type = load_target(meta, backend_source, temp)
            base_meta = dict(meta)
            base_meta["kind"] = "unchanged"
            with tempfile.TemporaryDirectory(prefix="base_", dir=temp) as base_dir:
                baseline = execute(GraphWorkflow, base_meta, row["word"], Path(base_dir) / "state")
            with tempfile.TemporaryDirectory(prefix="altered_", dir=temp) as altered_dir:
                altered = execute(target_type, meta, row["word"], Path(altered_dir) / "state")
            replay_rows.append({"group": key[0], "context": key[1],
                                "baseline_match": baseline == row["baseline"],
                                "altered_match": altered == row["altered"],
                                "altered_differs": altered != baseline})

    changed_by_group = Counter(row["group"] for row in replay_rows if row["altered_differs"])
    group_checks = []
    for group, meta in sorted(group_expectations.items()):
        if meta["split"] != "heldout":
            continue
        expected = meta["label"]
        actual = predictions.get(group, "missing")
        changed = changed_by_group[group]
        group_checks.append({
            "group": group, "kind": meta["kind"], "expected": expected,
            "actual": actual,
            "classification_pass": actual == expected if expected != "unknown" else actual == "unknown",
            "observable_changed_contexts": changed,
            "novel_observability_pass": meta["kind"] != "novel" or changed > 0,
        })

    out = {
        "schema": "kairo.g3.counterfactual_context.recheck.v1",
        "method": "separate-process replay of frozen heldout traces and private evaluator key",
        "original_frozen_audit_failure": "audit read PUBLIC.json instead of PUBLIC_METRICS.json; it also omitted meters in replay comparison",
        "frozen_source_hashes_match": source_match,
        "frozen_input_hashes_match": inputs_match,
        "generated_metrics_hash_match": generated_metrics_match,
        "generated_learner_hash_match": generated_learner_match,
        "freeze_receipt_hash_match": freeze_receipt_match,
        "learner_private_key_staged": execution["learner_process"]["private_key_staged"],
        "learner_returncode": execution["learner_process"]["returncode"],
        "heldout_contexts_replayed": len(replay_rows),
        "workflow_executions_during_recheck": 2 * len(replay_rows),
        "all_baseline_and_altered_traces_match": all(r["baseline_match"] and r["altered_match"] for r in replay_rows),
        "replay_match_count": sum(r["baseline_match"] and r["altered_match"] for r in replay_rows),
        "all_novel_mutations_observable": all(r["novel_observability_pass"] for r in group_checks),
        "all_group_classifications_pass": all(r["classification_pass"] for r in group_checks),
        "group_checks": group_checks,
        "recheck_process": {"pid": os.getpid(), "python": sys.version.split()[0]},
        "recheck_source_sha256": sha(Path(__file__).resolve()),
        "promotion_eligible": False,
        "goal_achieved": False,
        "replay_rows": replay_rows,
    }
    path = ROOT / "verification" / "RECHECK_G3_COUNTERFACTUAL_CONTEXTS_20260923_DEV.json"
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: out[key] for key in (
        "heldout_contexts_replayed", "workflow_executions_during_recheck",
        "all_baseline_and_altered_traces_match", "replay_match_count",
        "all_novel_mutations_observable", "all_group_classifications_pass",
        "promotion_eligible"
    )}, sort_keys=True))


if __name__ == "__main__":
    main()
