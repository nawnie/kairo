"""Prepare, freeze, and run the G3 multicontext development experiment."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from kairo_r68.backend import GraphWorkflow

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_counterfactual_contexts_20260923_dev"
PROTOCOL = ROOT / "G3_COUNTERFACTUAL_CONTEXTS_PROTOCOL_DEV_2026-09-23.md"
SOURCE_NAMES = (
    PROTOCOL.name,
    "g3_counterfactual_contexts_dev.py",
    "g3_counterfactual_context_learner.py",
    "g3_counterfactual_context_audit.py",
    "kairo_r68/backend.py",
)
CONTEXTS = (
    ("begin", "left", "left", "merge", "inspect", "inspect", "commit", "inspect", "close"),
    ("begin", "right", "right", "right", "merge", "commit", "reopen", "inspect", "commit", "close"),
    ("begin", "right", "merge", "inspect", "commit", "reopen", "inspect", "close"),
    ("begin", "left", "right", "merge", "inspect", "commit", "reopen", "close"),
    ("begin", "left", "left", "left", "merge", "inspect", "commit", "reopen", "inspect", "commit", "close"),
    ("begin", "right", "right", "merge", "commit", "inspect", "close"),
)
KNOWN_CAUSES = (
    "unknown_output_transformation",
    "observation_alias",
    "persistence_update_suppressed",
)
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


def build_group(rng: random.Random, group: str, split: str, kind: str,
                label: str, patch: str | None, seed_base: int) -> tuple[list[dict], list[dict], dict]:
    public_rows, private_rows = [], []
    bindings_used = set()
    for i, template in enumerate(CONTEXTS):
        seed = seed_base + i * 1009
        case_rng = random.Random(seed)
        operations = list(template)
        permuted = list(("begin", "left", "right", "merge", "commit", "inspect", "reopen", "close"))
        case_rng.shuffle(permuted)
        bindings = {f"a{j}": op for j, op in enumerate(permuted)}
        fingerprint = json.dumps(bindings, sort_keys=True)
        if fingerprint in bindings_used:
            raise AssertionError("Duplicate bindings within group")
        bindings_used.add(fingerprint)
        inverse = {op: token for token, op in bindings.items()}
        word = [inverse[op] for op in operations]
        first_branch = next(op for op in operations if op in ("left", "right"))
        expected_path = ["L"] if first_branch == "left" else ["R"]
        context = f"C{case_rng.randrange(100000, 999999)}"
        token = f"m{case_rng.randrange(10000, 99999)}"
        public_rows.append({"group": group, "context": context, "split": split, "word": word})
        private_rows.append({
            "group": group, "context": context, "split": split, "kind": kind,
            "label": label, "patch": patch, "bindings": bindings,
            "expected_path": expected_path, "operations": operations,
            "seed": seed, "token": token,
        })
    group_key = {"group": group, "split": split, "kind": kind, "label": label, "patch": patch}
    return public_rows, private_rows, group_key


def source_hashes() -> dict[str, str]:
    return {name: sha(ROOT / name) for name in SOURCE_NAMES}


def prepare() -> None:
    if RUN.exists():
        raise FileExistsError(f"Refusing to overwrite existing run: {RUN}")
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError(f"Expected Python 3.12; found {sys.version.split()[0]}")
    RUN.mkdir(parents=True)
    rng = random.Random(2026092307)
    public_rows, private_cases, private_groups, calibration = [], [], [], {}
    group_number = 0

    def add_group(split: str, kind: str, label: str, patch: str | None, seed_base: int):
        nonlocal group_number
        group = f"SYS_{rng.randrange(10000000, 99999999)}"
        rows, cases, group_key = build_group(rng, group, split, kind, label, patch, seed_base)
        public_rows.extend(rows)
        private_cases.extend(cases)
        private_groups.append(group_key)
        if split == "calibration":
            calibration[group] = label
        group_number += 1

    for i, cause in enumerate(KNOWN_CAUSES):
        add_group("calibration", "known", cause, None, 20260923000 + i * 10000)
    for i, cause in enumerate(KNOWN_CAUSES):
        add_group("heldout", "known", cause, None, 20260963000 + i * 10000)
    for i, patch in enumerate(PATCHES):
        add_group("heldout", "novel", "unknown", patch, 20261003000 + i * 10000)
    add_group("heldout", "unchanged", "unknown", None, 20261043000)

    rng.shuffle(public_rows)
    (RUN / "PUBLIC.json").write_text(json.dumps({
        "schema": "kairo.g3.counterfactual_context.public.v1", "rows": public_rows
    }, indent=2) + "\n", encoding="utf-8")
    (RUN / "CALIBRATION_LABELS.json").write_text(json.dumps(calibration, indent=2) + "\n", encoding="utf-8")
    (RUN / "CAUSE_KEY.private.json").write_text(json.dumps({
        "schema": "kairo.g3.counterfactual_context.private.v1",
        "groups": private_groups, "cases": private_cases,
    }, indent=2) + "\n", encoding="utf-8")
    freeze = {
        "schema": "kairo.g3.counterfactual_context.freeze.v1",
        "protocol_sha256": sha(PROTOCOL),
        "sources": source_hashes(),
        "inputs": {name: sha(RUN / name) for name in (
            "PUBLIC.json", "CALIBRATION_LABELS.json", "CAUSE_KEY.private.json")},
        "group_count": len(private_groups), "contexts_per_group": len(CONTEXTS),
        "context_comparisons_planned": len(public_rows),
        "primary_workflow_executions_planned": 2 * len(public_rows),
        "heldout_contexts_for_replay": sum(row["split"] == "heldout" for row in public_rows),
        "max_actions_per_workflow": max(len(row["word"]) for row in public_rows),
        "gpu": False, "training": False, "network": False, "downloads": False,
        "promotion_eligible": False, "goal_achieved": False,
    }
    (RUN / "FREEZE.json").write_text(json.dumps(freeze, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"prepared": True, "groups": freeze["group_count"],
                      "contexts": freeze["context_comparisons_planned"],
                      "primary_executions": freeze["primary_workflow_executions_planned"],
                      "heldout_replay_contexts": freeze["heldout_contexts_for_replay"],
                      "freeze": str(RUN / "FREEZE.json")}, sort_keys=True))


def verify_freeze() -> tuple[dict, dict, dict, dict]:
    freeze = json.loads((RUN / "FREEZE.json").read_text(encoding="utf-8"))
    if freeze["protocol_sha256"] != sha(PROTOCOL) or freeze["sources"] != source_hashes():
        raise RuntimeError("Protocol or source hash changed after freeze")
    for name, digest in freeze["inputs"].items():
        if sha(RUN / name) != digest:
            raise RuntimeError(f"Frozen input hash mismatch: {name}")
    public = json.loads((RUN / "PUBLIC.json").read_text(encoding="utf-8"))
    labels = json.loads((RUN / "CALIBRATION_LABELS.json").read_text(encoding="utf-8"))
    private = json.loads((RUN / "CAUSE_KEY.private.json").read_text(encoding="utf-8"))
    return freeze, public, labels, private


def mutated_backend(source: str, patch_id: str, directory: Path):
    before, after = PATCHES[patch_id]
    if source.count(before) != 1:
        raise AssertionError(f"Mutation anchor must occur once: {patch_id}")
    path = directory / f"backend_{patch_id}.py"
    path.write_text(source.replace(before, after), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(f"primary_{patch_id}", path)
    if spec is None or spec.loader is None:
        raise ImportError(patch_id)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.GraphWorkflow


def execute(workflow_type, meta: dict, word: list[str], root: Path) -> dict:
    case = {"bindings": meta["bindings"], "expected_path": meta["expected_path"]}
    instance = workflow_type(root, case)
    outputs = [instance.step(token) for token in word]
    return {"outputs": outputs, "artifact": instance.persisted(),
            "meters": dict(instance.meters)}


def run() -> None:
    freeze, public, labels, private = verify_freeze()
    private_cases = {(item["group"], item["context"]): item for item in private["cases"]}
    private_groups = {item["group"]: item for item in private["groups"]}
    backend_source = (ROOT / "kairo_r68" / "backend.py").read_text(encoding="utf-8")
    public_rows = []
    execution_count = 0
    for item in public["rows"]:
        meta = private_cases[(item["group"], item["context"])]
        base_meta = dict(meta)
        base_meta["kind"] = "unchanged"
        group_meta = private_groups[item["group"]]
        with tempfile.TemporaryDirectory(prefix="kairo_g3cc_base_") as base_dir:
            baseline = execute(GraphWorkflow, base_meta, item["word"], Path(base_dir) / "state")
        if group_meta["kind"] == "known":
            target_type = lambda root, case, cause=group_meta["label"], token=meta["token"]: CalibratedCauseWorkflow(
                root, case, cause, token)
        elif group_meta["kind"] == "unchanged":
            target_type = GraphWorkflow
        else:
            with tempfile.TemporaryDirectory(prefix="kairo_g3cc_mutant_") as mod_dir:
                workflow_type = mutated_backend(backend_source, group_meta["patch"], Path(mod_dir))
                with tempfile.TemporaryDirectory(prefix="kairo_g3cc_target_") as target_dir:
                    altered = execute(workflow_type, meta, item["word"], Path(target_dir) / "state")
            public_rows.append({"group": item["group"], "context": item["context"],
                                "split": item["split"], "word": item["word"],
                                "baseline": baseline, "altered": altered})
            execution_count += 2
            continue
        with tempfile.TemporaryDirectory(prefix="kairo_g3cc_target_") as target_dir:
            altered = execute(target_type, meta, item["word"], Path(target_dir) / "state")
        public_rows.append({"group": item["group"], "context": item["context"],
                            "split": item["split"], "word": item["word"],
                            "baseline": baseline, "altered": altered})
        execution_count += 2

    metrics = {"schema": "kairo.g3.counterfactual_context.public_metrics.v1", "rows": public_rows}
    (RUN / "PUBLIC_METRICS.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    learner_staged = None
    with tempfile.TemporaryDirectory(prefix="kairo_g3cc_learner_") as stage_raw:
        stage = Path(stage_raw)
        shutil.copyfile(RUN / "PUBLIC_METRICS.json", stage / "PUBLIC_METRICS.json")
        shutil.copyfile(RUN / "CALIBRATION_LABELS.json", stage / "CALIBRATION_LABELS.json")
        command = [sys.executable, str(ROOT / "g3_counterfactual_context_learner.py"),
                   "--public", str(stage / "PUBLIC_METRICS.json"),
                   "--calibration", str(stage / "CALIBRATION_LABELS.json"),
                   "--output", str(stage / "LEARNER_PUBLIC.json")]
        child = subprocess.run(command, cwd=stage, capture_output=True, text=True, check=False)
        if child.returncode != 0:
            raise RuntimeError(f"Public learner failed: {child.stderr}\n{child.stdout}")
        if (stage / "CAUSE_KEY.private.json").exists():
            raise AssertionError("Private key was staged beside learner input")
        shutil.copyfile(stage / "LEARNER_PUBLIC.json", RUN / "LEARNER_PUBLIC.json")
        learner_staged = {"command": command, "returncode": child.returncode,
                          "stdout": child.stdout.strip(), "stderr": child.stderr.strip(),
                          "private_key_staged": False,
                          "staged_files": sorted(path.name for path in stage.iterdir())}
    receipt = {
        "schema": "kairo.g3.counterfactual_context.execution.v1",
        "freeze_sha256": sha(RUN / "FREEZE.json"),
        "metrics_sha256": sha(RUN / "PUBLIC_METRICS.json"),
        "learner_sha256": sha(RUN / "LEARNER_PUBLIC.json"),
        "workflow_executions": execution_count,
        "learner_process": learner_staged,
        "gpu": False, "training": False, "network": False, "downloads": False,
        "promotion_eligible": False, "goal_achieved": False,
    }
    (RUN / "EXECUTION_RECEIPT.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    audit_command = [sys.executable, str(ROOT / "g3_counterfactual_context_audit.py"), "--run", str(RUN)]
    audited = subprocess.run(audit_command, cwd=ROOT, capture_output=True, text=True, check=False)
    if audited.returncode != 0:
        raise RuntimeError(f"Separate audit process failed: {audited.stderr}\n{audited.stdout}")
    print(json.dumps({"workflow_executions": execution_count,
                      "heldout_contexts_for_replay": freeze["heldout_contexts_for_replay"],
                      "learner_pid_separate_process": True,
                      "audit_stdout": audited.stdout.strip(),
                      "freeze_sha256": receipt["freeze_sha256"]}, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("prepare", "run"))
    args = parser.parse_args()
    if args.command == "prepare":
        prepare()
    else:
        run()


if __name__ == "__main__":
    main()
