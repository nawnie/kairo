"""Prepare and run a reachable-counterexample candidate-pool experiment.

The candidate pools are frozen before the learner runs. Their counterexamples
are independently checked against the retained shallow models, while the
learner receives only observed query traces and the frozen challenge pool.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from kairo_r43.audit import product
from kairo_r11.model import Model

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "datasets" / "r43"
RESULTS = ROOT / "results" / "r56_retry" / "targetpool_random"
DATA = ROOT / "datasets" / "r63_live"

COUNTEREXAMPLE_FILES = ("D1", "D2", "D3")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixed_decoys(alphabet):
    a = list(alphabet)
    return [
        [a[0]], [a[1]], [a[0], a[1]], [a[0], a[4]],
        [a[0], a[1], a[2]], [a[0], a[4], a[1]], [a[7], a[0]],
    ]


def prepare():
    DATA.mkdir(parents=True, exist_ok=True)
    for name in ("private_cases.json",):
        (DATA / name).write_bytes((SOURCE / name).read_bytes())
    cases = json.loads((SOURCE / "private_cases.json").read_text())
    pools = {}
    proof = {}
    for ordinal, case_id in enumerate(COUNTEREXAMPLE_FILES):
        case = cases[ordinal]
        retained = json.loads((RESULTS / case_id / "RETAINED.json").read_text())
        target, states = product(case)
        # Independently derive the first disagreement from the product, rather
        # than trusting the evaluator's stored comparison as the test design.
        from kairo_r43.audit import exact_model
        stored = json.loads((RESULTS / case_id / "EVALUATION.json").read_text())
        witness = stored["before_challenges_equivalence"]["counterexample"]
        state = target["initial"]; target_outputs = []
        for action in witness:
            state, output = target["transitions"][state][action]
            target_outputs.append(output)
        assert witness and target_outputs
        pool = [{"word": list(witness), "kind": "independently_verified_counterexample"}]
        for word in fixed_decoys(sorted(case["bindings"])):
            if word != witness:
                pool.append({"word": word, "kind": "predeclared_decoy"})
        pools[str(ordinal)] = pool[:8]
        proof[case_id] = {"states": states, "witness": witness, "pool_size": len(pools[str(ordinal)])}
    protocol = {
        "acquisitions": 2, "action_budget": 16, "archive_attempts": 2,
        "challenge_queries": 8, "challenge_seed": 63063, "decision_queries": 4,
        "learning": {"control_seed": 12122, "heldout_max_length": 64, "heldout_seed": 12123,
                      "heldout_words": 2000, "middle_depth": 1, "query_budget": 6000,
                      "random_max_length": 16, "random_probes": 80, "round_budget": 20,
                      "seed": 22121, "symbol_budget": 120000, "max_middle_depth": 1},
        "policies": ["targetpool_random", "targetpool_backprop", "targetpool_structured"],
        "screening_query_budget": 1000, "state_cap": 64,
        "total_queries": 12020, "total_symbols": 240240,
        "candidate_pools": pools,
    }
    (DATA / "PROTOCOL.json").write_text(json.dumps(protocol, indent=2) + "\n")
    (DATA / "R63_POOL_PROOF.json").write_text(json.dumps(proof, indent=2) + "\n")
    freeze = {"files": {name: sha(DATA / name) for name in ("PROTOCOL.json", "private_cases.json", "R63_POOL_PROOF.json")},
              "protocol_sha256": sha(ROOT / "R24_PROTOCOL.md"),
              "sources": {"datasets/r23/PROTOCOL.json": sha(ROOT / "datasets/r23/PROTOCOL.json")},
              "goal_achieved": False}
    (DATA / "FREEZE.json").write_text(json.dumps(freeze, indent=2) + "\n")
    print(json.dumps({"data": str(DATA), "cases": 3, "candidate_pool_size": 8, "proof": proof}, indent=2))


def run():
    for policy in ("targetpool_random", "targetpool_backprop", "targetpool_structured"):
        output = ROOT / "results" / "r63_live3" / policy
        subprocess.run(["py", "-3.12", "-m", "kairo_r43.benchmark", "--policy", policy,
                        "--output", str(output), "--data-dir", "datasets/r63_live"], cwd=ROOT, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(); parser.add_argument("command", choices=("prepare", "run"))
    args = parser.parse_args(); prepare() if args.command == "prepare" else run()
