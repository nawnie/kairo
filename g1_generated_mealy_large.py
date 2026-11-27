"""Fresh larger generated Mealy-family stress run for the G1 gap."""
from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / os.environ.get("G1_MEALY_LARGE_OUT", "g1_generated_mealy_large")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    targets = []
    with tempfile.TemporaryDirectory(prefix="kairo_g1_mealy_large_") as directory:
        base = Path(directory)
        public, private = base / "public", base / "private"
        public.mkdir(); private.mkdir()
        target_spec = os.environ.get("G1_MEALY_LARGE_TARGETS", "[[10,109001],[12,109002]]")
        alphabet_size = int(os.environ.get("G1_MEALY_ALPHABET_SIZE", "6"))
        output_size = int(os.environ.get("G1_MEALY_OUTPUT_SIZE", "7"))
        for case_index, (states, seed) in enumerate(json.loads(target_spec)):
            rng = random.Random(seed)
            alphabet = [f"z{n}" for n in range(alphabet_size)]
            transitions = [{a: [rng.randrange(states), f"q{rng.randrange(output_size)}"] for a in alphabet} for _ in range(states)]
            protocol = {"seed": 22121, "initial_suffix_depth": 1, "round_budget": 16,
                        "middle_depth": 3, "max_middle_depth": 6, "query_budget": 750000,
                        "symbol_budget": 12000000, "random_probes": 240,
                        "random_max_length": 18, "selective_suffix_depth": 1}
            name = f"target_{case_index}"
            pub = public / f"{name}.json"; priv = private / f"{name}.json"
            pub.write_text(json.dumps({"alphabet": alphabet, "protocol": protocol}) + "\n")
            priv.write_text(json.dumps({"alphabet": alphabet, "transitions": transitions}) + "\n")
            vendored = public / "kairo_r11"; vendored.mkdir(exist_ok=True)
            for engine in ("__init__.py", "learn.py", "model.py"):
                (vendored / engine).write_bytes((ROOT / "kairo_r11" / engine).read_bytes())
            worker = subprocess.Popen([sys.executable, str(ROOT / "g1_generated_mealy_worker.py"), str(priv)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            learner = subprocess.Popen([sys.executable, "-I", str(ROOT / "g1_generated_mealy_learner.py"), str(pub)], cwd=public, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            queries = 0
            while True:
                message = json.loads(learner.stdout.readline())
                if message.get("type") == "result":
                    result = message["result"]; break
                queries += 1
                worker.stdin.write(json.dumps({"word": message["word"]}) + "\n"); worker.stdin.flush()
                reply = json.loads(worker.stdout.readline())
                learner.stdin.write(json.dumps(reply) + "\n"); learner.stdin.flush()
            learner.stdin.close(); worker.stdin.close()
            learner.wait(timeout=120); worker.wait(timeout=120)
            targets.append({"name": name, "states": states, "alphabet": alphabet,
                            "transitions": transitions, "learner_result": result,
                            "queries_relayed": queries, "learner_returncode": learner.returncode,
                            "worker_returncode": worker.returncode, "learner_stderr": learner.stderr.read()})
    (OUT / "RESULT.json").write_text(json.dumps({"schema": "kairo.g1.generated.mealy.large.v1", "query_budget": 750000,
        "targets": targets, "private_target_not_loaded_by_learner": True, "learner_isolated_mode": True,
        "vendored_public_engine": True, "promotion_authorized": False}, indent=2) + "\n")
    print(json.dumps({"targets": len(targets), "models_present": sum(x["learner_result"].get("model") is not None for x in targets), "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__":
    main()
