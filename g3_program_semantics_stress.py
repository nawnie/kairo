"""Prepare and execute a bounded program-semantics mutation stress test."""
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

from g3_mechanism_independent import IndependentMechanismWorkflow
from kairo_r68.backend import GraphWorkflow

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_program_semantics_20260923_dev"
PROTOCOL = ROOT / "G3_PROGRAM_SEMANTICS_STRESS_PROTOCOL_DEV_2026-09-23.md"
OPS = ("begin", "left", "right", "merge", "commit", "inspect", "reopen", "close")
KNOWN = ("unknown_output_transformation", "observation_alias", "persistence_update_suppressed")
PATCHES = {
    "commit_guard_inverted": ("self.committed=self.node=='merged'", "self.committed=self.node!='merged'"),
    "merge_accepts_intermediate": ("self.node in ('left_leaf','right_leaf')", "self.node in ('left','left_leaf','right','right_leaf')"),
    "reopen_drops_pathway": ("self.pathway=list(self.persisted().get('pathway',[]))", "self.pathway=[]"),
    "left_routes_right": ("self.node='left'; self.pathway=['L']", "self.node='left'; self.pathway=['R']"),
}
SOURCE_NAMES = (
    "G3_PROGRAM_SEMANTICS_STRESS_PROTOCOL_DEV_2026-09-23.md",
    "g3_program_semantics_stress.py",
    "g3_program_semantics_learner.py",
    "g3_program_semantics_audit.py",
    "g3_mechanism_independent.py",
    "g3_mechanism_independent_learner.py",
    "kairo_r68/backend.py",
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_case(index: int, kind: str, label: str, patch_id: str | None, attempt: int = 0) -> tuple[dict, dict]:
    seed = 2026092300 + index * 9973 + attempt * 104729
    rng = random.Random(seed)
    perm = list(OPS)
    rng.shuffle(perm)
    bindings = {f"x{j}": perm[j] for j in range(len(perm))}
    inverse = {operation: token for token, operation in bindings.items()}
    side = "left" if patch_id == "left_routes_right" else rng.choice(("left", "right"))
    repeats = 1 if patch_id == "merge_accepts_intermediate" else rng.randint(2, 5)
    pre_inspections = rng.randint(0, 2)
    post_inspections = rng.randint(1, 3)
    operations = ["begin"] + [side] * repeats + ["merge"]
    operations += ["inspect"] * pre_inspections
    operations += ["commit", "reopen"] + ["inspect"] * post_inspections + ["close"]
    case_id = f"G3PS_{rng.randrange(100000, 999999)}"
    public = {"case": case_id, "word": [inverse[op] for op in operations]}
    private = {
        "case": case_id,
        "bindings": bindings,
        "expected_path": ["L" if side == "left" else "R"],
        "kind": kind,
        "cause": label,
        "patch_id": patch_id,
        "seed": seed,
        "operations": operations,
    }
    return public, private


def source_hashes() -> dict[str, str]:
    return {name: sha(ROOT / name) for name in SOURCE_NAMES}


def prepare() -> None:
    if RUN.exists():
        raise FileExistsError(f"Refusing to overwrite existing run: {RUN}")
    RUN.mkdir(parents=True)
    old_run = ROOT / "results" / "g3_mechanism_independent"
    old_public = json.loads((old_run / "PUBLIC_METRICS.json").read_text(encoding="utf-8"))
    old_labels = json.loads((old_run / "CALIBRATION_LABELS.json").read_text(encoding="utf-8"))
    calibration = [row for row in old_public["rows"] if row["split"] == "calibration"]
    public_cases, private_key = [], []
    index = 0
    used_bindings = set()
    for cause in KNOWN:
        for _ in range(4):
            attempt = 0
            while True:
                public, private = make_case(index, "known", cause, None, attempt)
                fingerprint = json.dumps(private["bindings"], sort_keys=True)
                if fingerprint not in used_bindings:
                    used_bindings.add(fingerprint)
                    break
                attempt += 1
            public_cases.append(public)
            private_key.append(private)
            index += 1
    for patch_id in PATCHES:
        for _ in range(4):
            attempt = 0
            while True:
                public, private = make_case(index, "novel", "unknown", patch_id, attempt)
                fingerprint = json.dumps(private["bindings"], sort_keys=True)
                if fingerprint not in used_bindings:
                    used_bindings.add(fingerprint)
                    break
                attempt += 1
            public_cases.append(public)
            private_key.append(private)
            index += 1
    permutation = list(range(len(public_cases)))
    random.Random(20260923).shuffle(permutation)
    public_cases = [public_cases[i] for i in permutation]
    private_key = [private_key[i] for i in permutation]
    (RUN / "PUBLIC_CASES.json").write_text(json.dumps(public_cases, indent=2) + "\n", encoding="utf-8")
    (RUN / "CAUSE_KEY.private.json").write_text(json.dumps(private_key, indent=2) + "\n", encoding="utf-8")
    (RUN / "CALIBRATION_METRICS.json").write_text(json.dumps(calibration, indent=2) + "\n", encoding="utf-8")
    (RUN / "CALIBRATION_LABELS.json").write_text(json.dumps(old_labels, indent=2) + "\n", encoding="utf-8")
    freeze = {
        "schema": "kairo.g3.program_semantics.freeze.v1",
        "protocol_sha256": sha(PROTOCOL),
        "sources": source_hashes(),
        "case_files": {name: sha(RUN / name) for name in (
            "PUBLIC_CASES.json", "CAUSE_KEY.private.json", "CALIBRATION_METRICS.json", "CALIBRATION_LABELS.json"
        )},
        "baseline_calibration_metrics_sha256": sha(old_run / "PUBLIC_METRICS.json"),
        "baseline_calibration_labels_sha256": sha(old_run / "CALIBRATION_LABELS.json"),
        "case_count": len(public_cases),
        "known_count": sum(item["kind"] == "known" for item in private_key),
        "novel_count": sum(item["kind"] == "novel" for item in private_key),
        "workflow_executions_planned": 2 * len(public_cases),
        "gpu": False,
        "training": False,
    }
    (RUN / "FREEZE.json").write_text(json.dumps(freeze, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"prepared": True, "cases": len(public_cases), "known": freeze["known_count"],
                      "novel": freeze["novel_count"], "freeze": str(RUN / "FREEZE.json")}, sort_keys=True))


def verify_freeze() -> tuple[list[dict], list[dict], dict]:
    freeze = json.loads((RUN / "FREEZE.json").read_text(encoding="utf-8"))
    if freeze["protocol_sha256"] != sha(PROTOCOL) or freeze["sources"] != source_hashes():
        raise RuntimeError("Protocol or source hash changed after freeze")
    for name, digest in freeze["case_files"].items():
        if sha(RUN / name) != digest:
            raise RuntimeError(f"Frozen input hash mismatch: {name}")
    return (
        json.loads((RUN / "PUBLIC_CASES.json").read_text(encoding="utf-8")),
        json.loads((RUN / "CAUSE_KEY.private.json").read_text(encoding="utf-8")),
        freeze,
    )


def load_mutant(source: str, patch_id: str, module_dir: Path):
    before, after = PATCHES[patch_id]
    if source.count(before) != 1:
        raise AssertionError(f"Mutation source anchor must occur once: {patch_id}")
    path = module_dir / f"backend_{patch_id}.py"
    path.write_text(source.replace(before, after), encoding="utf-8")
    name = f"kairo_r68_mutant_{patch_id}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load mutated backend: {patch_id}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.GraphWorkflow


def run_workflow(workflow_type, private_case: dict, public_case: dict, root: Path) -> dict:
    case = {"bindings": private_case["bindings"], "expected_path": private_case["expected_path"]}
    workflow = workflow_type(root, case)
    outputs = [workflow.step(action) for action in public_case["word"]]
    return {"outputs": outputs, "artifact": workflow.persisted(), "meters": dict(workflow.meters)}


def execute() -> None:
    public_cases, private_key, freeze = verify_freeze()
    old_run = ROOT / "results" / "g3_mechanism_independent"
    combined_rows = json.loads((RUN / "CALIBRATION_METRICS.json").read_text(encoding="utf-8"))
    backend_source = (ROOT / "kairo_r68" / "backend.py").read_text(encoding="utf-8")
    private_by_id = {row["case"]: row for row in private_key}
    started = 0
    for public_case in public_cases:
        private = private_by_id[public_case["case"]]
        workflow_case = {
            "id": private["case"], "bindings": private["bindings"],
            "expected_path": private["expected_path"], "sequence": public_case["word"],
        }
        with tempfile.TemporaryDirectory(prefix="kairo_g3ps_base_") as base_dir:
            baseline = run_workflow(GraphWorkflow, private, public_case, Path(base_dir) / "workflow")
        if private["kind"] == "known":
            token = f"m{private['seed'] % 90000 + 10000}"
            with tempfile.TemporaryDirectory(prefix="kairo_g3ps_known_") as target_dir:
                target = run_workflow(
                    lambda root, case: IndependentMechanismWorkflow(
                        root, workflow_case, private["cause"], "heldout", "competent_replay_reacquisition", token
                    ),
                    private, public_case, Path(target_dir) / "workflow",
                )
        else:
            with tempfile.TemporaryDirectory(prefix="kairo_g3ps_mutant_") as target_dir:
                workflow_type = load_mutant(backend_source, private["patch_id"], Path(target_dir))
                target = run_workflow(workflow_type, private, public_case, Path(target_dir) / "workflow")
        combined_rows.append({"split": "heldout", "case": public_case["case"], "baseline": baseline,
                              "rows": {"competent_replay_reacquisition": target}})
        started += 2
    public_metrics = {"schema": "kairo.g3.program_semantics.public.v1", "rows": combined_rows}
    metrics_path = RUN / "PUBLIC_METRICS.json"
    metrics_path.write_text(json.dumps(public_metrics, indent=2) + "\n", encoding="utf-8")
    learner_out = RUN / "LEARNER_PUBLIC.json"
    with tempfile.TemporaryDirectory(prefix="kairo_g3ps_public_") as stage_raw:
        stage = Path(stage_raw)
        shutil.copyfile(metrics_path, stage / "PUBLIC_METRICS.json")
        shutil.copyfile(RUN / "CALIBRATION_LABELS.json", stage / "CALIBRATION_LABELS.json")
        staged_out = stage / "LEARNER_PUBLIC.json"
        command = [sys.executable, str(ROOT / "g3_program_semantics_learner.py"),
                   "--public", str(stage / "PUBLIC_METRICS.json"),
                   "--calibration", str(stage / "CALIBRATION_LABELS.json"),
                   "--output", str(staged_out)]
        child = subprocess.Popen(command, cwd=stage, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        stdout, stderr = child.communicate()
        if child.returncode != 0:
            raise RuntimeError(f"Public learner failed ({child.returncode}): {stderr}\n{stdout}")
        if (stage / "CAUSE_KEY.private.json").exists():
            raise AssertionError("Private key was staged beside learner inputs")
        shutil.copyfile(staged_out, learner_out)
        command_report = {"arguments": command, "private_key_path_passed": False,
                          "private_key_staged": False, "child_pid": child.pid,
                          "child_returncode": child.returncode, "stdout": stdout.strip()}
    receipt = {"schema": "kairo.g3.program_semantics.execution.v1", "freeze_sha256": sha(RUN / "FREEZE.json"),
               "public_metrics_sha256": sha(metrics_path), "learner_public_sha256": sha(learner_out),
               "workflow_executions": started, "learner_process": command_report,
               "gpu": False, "training": False, "promotion_eligible": False, "goal_achieved": False}
    (RUN / "EXECUTION_RECEIPT.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"workflow_executions": started, "learner_pid": child.pid,
                      "metrics_sha256": receipt["public_metrics_sha256"], "freeze_sha256": receipt["freeze_sha256"]}, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("prepare", "run"))
    args = parser.parse_args()
    prepare() if args.command == "prepare" else execute()


if __name__ == "__main__":
    main()
