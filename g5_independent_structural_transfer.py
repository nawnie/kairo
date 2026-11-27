"""Run an independent learner on generated sealed structural task grammars."""

from __future__ import annotations

import hashlib
import json
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent
OUT = ROOT / os.environ.get("G5_STRUCTURAL_OUT", "results/g5_independent_structural")
GRAMMAR = os.environ.get("G5_STRUCTURAL_GRAMMAR", "phase_latch_v1")


def make_target(phases: int, seed: int):
    rng = random.Random(seed)
    if GRAMMAR == "phase_latch_v1":
        alphabet = ["advance", "flip", "commit"]
    elif GRAMMAR == "counter_gate_v1":
        alphabet = ["tick", "arm", "commit", "reset"]
    elif GRAMMAR == "toggle_gate_v1":
        alphabet = ["pulse", "toggle", "seal"]
    else:
        raise ValueError(f"unknown grammar: {GRAMMAR}")
    outputs = [f"signal_{i}" for i in range(7)]
    states = phases * 2
    transitions = []
    for state in range(states):
        phase, latch = divmod(state, 2)
        row = []
        for action_index, action in enumerate(alphabet):
            if GRAMMAR == "phase_latch_v1":
                if action == "advance":
                    next_phase, next_latch = (phase + 1) % phases, latch
                elif action == "flip":
                    next_phase, next_latch = (phase + 1 + (seed % phases)) % phases, 1 - latch
                else:
                    next_phase, next_latch = (phase + 1 + latch) % phases, 0
            elif GRAMMAR == "counter_gate_v1" and action == "tick":
                next_phase, next_latch = (phase + 1) % phases, latch
            elif GRAMMAR == "counter_gate_v1" and action == "arm":
                next_phase, next_latch = (phase + 2) % phases, 1 - latch
            elif GRAMMAR == "counter_gate_v1" and action == "commit":
                next_phase, next_latch = (phase + (1 if latch else 0)) % phases, 0
            elif GRAMMAR == "counter_gate_v1" and action == "reset":
                next_phase, next_latch = 0, 0
            elif action == "pulse":
                next_phase, next_latch = (phase + (2 if latch else 1)) % phases, latch
            elif action == "toggle":
                next_phase, next_latch = (phase + 1 + (seed % phases)) % phases, 1 - latch
            elif action == "seal":
                next_phase, next_latch = (phase + (1 if latch else 0)) % phases, 0
            next_state = next_phase * 2 + next_latch
            token = outputs[(phase * 3 + latch * 2 + action_index + rng.randrange(0, 3)) % len(outputs)]
            row.append({"next": next_state, "output": token})
        transitions.append(row)
    return {"grammar": GRAMMAR, "alphabet": alphabet, "transitions": transitions, "phases": phases, "seed": seed}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    with tempfile.TemporaryDirectory(prefix="kairo_g5_phase_latch_") as raw:
        base = Path(raw)
        for index, (phases, seed) in enumerate(((3, 207001), (4, 207002))):
            target = make_target(phases, seed)
            public = base / f"public_{index}"
            private = base / f"private_{index}"
            public.mkdir()
            private.mkdir()
            public_path = public / "task.json"
            private_path = private / "task.json"
            public_path.write_text(json.dumps({"alphabet": target["alphabet"], "query_budget": 30000, "max_suffix_depth": 3, "check_depth": 6}) + "\n", encoding="utf-8")
            private_path.write_text(json.dumps(target) + "\n", encoding="utf-8")
            worker = subprocess.Popen([sys.executable, str(ROOT / "g5_phase_latch_worker.py"), str(private_path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            learner_command = [sys.executable, "-I", str(ROOT / "g5_independent_structural_learner.py"), str(public_path)]
            learner = subprocess.Popen(learner_command, cwd=public, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            queries = 0
            result = None
            while True:
                line = learner.stdout.readline()
                if not line:
                    break
                request = json.loads(line)
                if "result" in request:
                    result = request["result"]
                    break
                queries += 1
                worker.stdin.write(json.dumps({"word": request["word"]}) + "\n")
                worker.stdin.flush()
                response = json.loads(worker.stdout.readline())
                learner.stdin.write(json.dumps({"outputs": response}) + "\n")
                learner.stdin.flush()
            learner.stdin.close()
            worker.stdin.close()
            learner.wait(timeout=60)
            worker.wait(timeout=60)
            result = result or {"status": "learner_process_failed", "model": None}
            artifact = OUT / f"target_{index}_model.json"
            artifact.write_text(json.dumps(result.get("model"), indent=2, sort_keys=True) + "\n", encoding="utf-8")
            rows.append({
                "name": f"{GRAMMAR}_{index}", "phases": phases, "states": len(target["transitions"]),
                "alphabet": target["alphabet"], "private_transitions": target["transitions"],
                "result": result, "queries": queries, "learner_command": learner_command,
                "learner_pid": learner.pid, "worker_pid": worker.pid,
                "learner_returncode": learner.returncode, "worker_returncode": worker.returncode,
                "learner_stderr": learner.stderr.read(), "private_target_not_loaded_by_learner": True,
                "learner_isolated_mode": True, "public_spec_has_no_seed_or_truth": True,
                "artifact": str(artifact), "artifact_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
            })
    payload = {"schema": "kairo.g5.independent.structural.transfer.v1", "grammar": GRAMMAR, "targets": rows, "promotion_authorized": False, "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    (OUT / "RESULT.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"targets": len(rows), "statuses": [row["result"].get("status") for row in rows], "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__":
    main()
