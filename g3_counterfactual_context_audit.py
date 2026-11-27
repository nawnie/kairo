"""Separate replay/scoring process for the G3 multicontext development run."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import tempfile
from collections import Counter
from pathlib import Path

from kairo_r68.backend import GraphWorkflow

ROOT = Path(__file__).resolve().parent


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


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def workflow_for(meta: dict, backend_source: str, temp: Path):
    if meta["kind"] == "known":
        cause = meta["label"]
        token = meta["token"]
        return lambda root, case: CalibratedCauseWorkflow(root, case, cause, token)
    if meta["kind"] == "unchanged":
        return GraphWorkflow
    patch_id = meta["patch"]
    before, after = PATCHES[patch_id]
    if backend_source.count(before) != 1:
        raise AssertionError(f"Replay anchor mismatch: {patch_id}")
    path = temp / f"backend_{patch_id}.py"
    path.write_text(backend_source.replace(before, after), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(f"audit_{patch_id}", path)
    if spec is None or spec.loader is None:
        raise ImportError(patch_id)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.GraphWorkflow


def execute(workflow_type, meta: dict, token_word: list[str], root: Path) -> dict:
    case = {"bindings": meta["bindings"], "expected_path": meta["expected_path"]}
    instance = workflow_type(root, case)
    outputs = [instance.step(token) for token in token_word]
    return {"outputs": outputs, "artifact": instance.persisted()}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    args = parser.parse_args()
    run = args.run.resolve()
    frozen = json.loads((run / "FREEZE.json").read_text(encoding="utf-8"))
    private = json.loads((run / "CAUSE_KEY.private.json").read_text(encoding="utf-8"))
    public = json.loads((run / "PUBLIC.json").read_text(encoding="utf-8"))
    learner = json.loads((run / "LEARNER_PUBLIC.json").read_text(encoding="utf-8"))
    key = {(item["group"], item["context"]): item for item in private["cases"]}
    predictions = {row["group"]: row["diagnosis"] for row in learner["predictions"]}
    labels = {item["group"]: item["label"] for item in private["groups"]}
    group_meta = {item["group"]: item for item in private["groups"]}
    source = (ROOT / "kairo_r68" / "backend.py").read_text(encoding="utf-8")
    public_rows = {(row["group"], row["context"]): row for row in public["rows"]}
    replayed = []
    with tempfile.TemporaryDirectory(prefix="kairo_g3cc_audit_") as raw:
        temp = Path(raw)
        for (group, context), meta in sorted(key.items()):
            if meta["split"] != "heldout":
                continue
            row = public_rows[(group, context)]
            base_meta = dict(meta)
            base_meta["kind"] = "unchanged"
            baseline_type = GraphWorkflow
            target_type = workflow_for(meta, source, temp)
            with tempfile.TemporaryDirectory(prefix="baseline_", dir=temp) as d0:
                baseline = execute(baseline_type, base_meta, row["word"], Path(d0) / "state")
            with tempfile.TemporaryDirectory(prefix="target_", dir=temp) as d1:
                altered = execute(target_type, meta, row["word"], Path(d1) / "state")
            matched = baseline == row["baseline"] and altered == row["altered"]
            replayed.append({"group": group, "context": context, "matched": matched,
                             "altered_differs": altered != baseline})

    grouped_diff = Counter()
    for item in replayed:
        if item["altered_differs"]:
            grouped_diff[item["group"]] += 1
    group_checks = []
    for group, expected in sorted(labels.items()):
        actual = predictions.get(group, "missing")
        passed = (actual == expected) if expected != "unknown" else (actual == "unknown")
        group_checks.append({"group": group, "expected": expected, "actual": actual,
                             "observable_changed_contexts": grouped_diff[group], "passed": passed})
    learner_staged = json.loads((run / "EXECUTION_RECEIPT.json").read_text(encoding="utf-8"))
    out = {
        "schema": "kairo.g3.counterfactual_context.audit.v1",
        "heldout_contexts_replayed": len(replayed),
        "replay_matches": sum(row["matched"] for row in replayed),
        "workflow_executions_during_replay": 2 * len(replayed),
        "all_heldout_replays_match": all(row["matched"] for row in replayed),
        "all_novel_groups_observable": all(
            grouped_diff[group] > 0 for group, item in group_meta.items() if item["kind"] == "novel"
        ),
        "all_group_classifications_pass": all(row["passed"] for row in group_checks),
        "group_checks": group_checks,
        "learner_private_key_staged": learner_staged["private_key_staged"],
        "learner_process_separate": learner_staged["learner_process"]["returncode"] == 0,
        "source_hashes": frozen["sources"],
        "promotion_eligible": False,
        "goal_achieved": False,
        "replay_rows": replayed,
    }
    path = ROOT / "verification" / "AUDIT_G3_COUNTERFACTUAL_CONTEXTS_20260923_DEV.json"
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: out[key] for key in (
        "heldout_contexts_replayed", "replay_matches", "all_heldout_replays_match",
        "all_novel_groups_observable", "all_group_classifications_pass", "promotion_eligible"
    )}, sort_keys=True))


if __name__ == "__main__":
    main()
