from __future__ import annotations

import hashlib
import json
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "g5_generated_generic_scaling"
TARGETS = ((12, 137001), (16, 137002))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    with tempfile.TemporaryDirectory(prefix="kairo_g5_generic_scaling_") as d:
        base = Path(d)
        public, runner = base / "public", base / "runner"
        public.mkdir()
        runner.mkdir()
        shutil.copytree(ROOT / "kairo_r11", runner / "kairo_r11")
        shutil.copy2(ROOT / "g5_generated_generic_learner.py", runner / "learner.py")
        for index, (states, seed) in enumerate(TARGETS):
            rng = random.Random(seed)
            alphabet = [f"s{index}_{n}" for n in range(4)]
            outputs = [f"v{n}" for n in range(4)]
            transitions = [
                [(rng.randrange(states), rng.choice(outputs)) for _ in alphabet]
                for _ in range(states)
            ]
            public_spec = public / f"target_{index}.json"
            public_spec.write_text(json.dumps({"alphabet": alphabet}) + "\n")
            worker = subprocess.Popen(
                [sys.executable, str(ROOT / "g5_generated_generic_worker_stdin.py")],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            )
            worker.stdin.write(json.dumps({"alphabet": alphabet, "transitions": transitions}) + "\n")
            worker.stdin.flush()
            learner_command = [sys.executable, "-I", str(runner / "learner.py"), str(public_spec)]
            learner = subprocess.Popen(
                learner_command, cwd=public, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                env={**__import__("os").environ, "G5_GENERIC_QUERY_BUDGET": "200000",
                     "G5_GENERIC_SYMBOL_BUDGET": "6000000", "G5_GENERIC_MAX_MIDDLE_DEPTH": "4"},
            )
            queries = 0
            result = None
            while True:
                line = learner.stdout.readline()
                if not line:
                    break
                message = json.loads(line)
                if "result" in message:
                    result = message["result"]
                    break
                worker.stdin.write(json.dumps(message["word"]) + "\n")
                worker.stdin.flush()
                learner.stdin.write(json.dumps({"outputs": json.loads(worker.stdout.readline())}) + "\n")
                learner.stdin.flush()
                queries += 1
            learner_pid, worker_pid = learner.pid, worker.pid
            learner.stdin.close()
            worker.stdin.close()
            learner.wait(timeout=120)
            worker.wait(timeout=120)
            rows.append({
                "name": f"target_{index}", "states": states, "seed": seed,
                "alphabet": alphabet, "outputs": outputs, "private_transitions": transitions,
                "result": result or {"status": "learner_process_failed"},
                "queries_recorded": queries, "learner_command": learner_command,
                "worker_command": [sys.executable, str(ROOT / "g5_generated_generic_worker_stdin.py")],
                "learner_pid": learner_pid, "worker_pid": worker_pid,
                "learner_returncode": learner.returncode, "worker_returncode": worker.returncode,
                "learner_stderr": learner.stderr.read(),
                "private_target_not_loaded_by_learner": True,
                "learner_isolated_mode": True,
            })
    out = {
        "schema": "kairo.g5.generated.generic.scaling.v1", "targets": rows,
        "promotion_authorized": False,
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "finding": "Fresh larger generated stateful targets for generic observation-table learning; bounded exactness only.",
    }
    (OUT / "RESULT.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"targets": len(rows), "statuses": [r["result"]["status"] for r in rows], "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__":
    main()
