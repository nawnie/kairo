"""Run a bounded G3 history-dependent novel-mechanism stress test."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RUN_ID = "20260923"
SEED = 2026092323
RESULTS = ROOT / "results" / f"g3_novel_mechanism_{RUN_ID}"
PUBLIC = RESULTS / "public"
PRIVATE = RESULTS / "private"
LEARNER = ROOT / "g3_active_probe_learner.py"
PROTOCOL = ROOT / "G3_NOVEL_MECHANISM_STRESS_PROTOCOL_2026-09-23.md"
AUDITOR = ROOT / "g3_novel_mechanism_audit.py"
PROBES = ("q0", "q1", "q2", "q3")
LABELS = ("output_transform", "observation_alias", "persistence_write_loss", "no_effect")
POLICIES = ("adaptive", "fixed", "random", "none")

KNOWN = {
    "output_transform": {"q0": (True, False), "q1": (True, False), "q2": (True, False), "q3": (True, False)},
    "observation_alias": {"q0": (True, False), "q1": (False, False), "q2": (True, False), "q3": (False, False)},
    "persistence_write_loss": {"q0": (False, False), "q1": (False, False), "q2": (False, True), "q3": (False, True)},
    "no_effect": {"q0": (False, False), "q1": (False, False), "q2": (False, False), "q3": (False, False)},
}

# Each program starts after q0 has set hidden state. Its q1-q3 transitions are
# intentionally unlike the calibrated mechanism definitions above.
NOVEL = [
    {"name": "deferred_commit", "q1": (True, False), "q2": (False, True), "q3": (False, False), "rule": "q0 stages a transformed view; q1 rereads it, q2 commits the pending write, q3 reads the committed state"},
    {"name": "hysteretic_output_latch", "q1": (True, False), "q2": (True, True), "q3": (False, False), "rule": "q0 arms an output latch; q1 retains it, q2 couples it to persistence, q3 resets it"},
    {"name": "retry_replay", "q1": (True, False), "q2": (False, False), "q3": (False, True), "rule": "q0 queues an output replay; q1 repeats it, q2 consumes it, q3 commits its receipt"},
    {"name": "context_alias_restore", "q1": (False, False), "q2": (True, False), "q3": (False, True), "rule": "q0 enters an aliased read context; q1 restores the source view, q2 aliases it again, q3 persists the repaired mapping"},
    {"name": "stale_cache_invalidation", "q1": (False, False), "q2": (False, True), "q3": (True, False), "rule": "q0 marks a cache stale; q1 evicts it, q2 persists the eviction, q3 rebuilds a transformed read"},
    {"name": "speculative_read_rollback", "q1": (False, False), "q2": (True, True), "q3": (False, False), "rule": "q0 opens a speculative read; q1 rolls it back, q2 publishes a changed read and commit, q3 clears the transaction"},
    {"name": "transaction_cross_channel", "q1": (True, True), "q2": (False, False), "q3": (True, False), "rule": "q0 opens a transaction; q1 exposes both channels, q2 rolls back, q3 replays only the output channel"},
    {"name": "coupled_state_race", "q1": (False, True), "q2": (True, False), "q3": (False, False), "rule": "q0 races a read against a write; q1 persists the race, q2 exposes its transformed state, q3 converges to baseline"},
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def opaque(seed: int, *parts: object) -> str:
    raw = "|".join([str(seed), *(str(x) for x in parts)]).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def token(seed: int, case_id: str, channel: str, query: str, index: int, state: str) -> str:
    return "v_" + opaque(seed, case_id, channel, query, index, state)


def make_baseline(case_id: str, ordinal: int) -> dict[str, object]:
    size = 7 + ordinal % 5
    return {
        "outputs": [token(SEED, case_id, "output", "base", i, "stable") for i in range(size)],
        "artifact": token(SEED, case_id, "artifact", "base", 0, "stable"),
    }


def make_response(case_id: str, baseline: dict[str, object], probe: str, signature: tuple[bool, bool], ordinal: int) -> dict[str, object]:
    outputs = list(baseline["outputs"])
    if signature[0]:
        size = len(outputs)
        indices = {(ordinal * 5 + int(probe[1:]) * 3 + 1) % size}
        if ordinal % 2:
            indices.add((next(iter(indices)) + 3) % size)
        for index in indices:
            outputs[index] = token(SEED, case_id, "output", probe, index, "changed")
    artifact = token(SEED, case_id, "artifact", probe, 0, "changed") if signature[1] else baseline["artifact"]
    return {"outputs": outputs, "artifact": artifact}


def make_case(case_id: str, label: str, ordinal: int, novel_rule: dict[str, object] | None = None) -> dict[str, object]:
    baseline = make_baseline(case_id, ordinal)
    responses = {}
    for probe in PROBES:
        if novel_rule is None:
            signature = KNOWN[label][probe]
        elif probe == "q0":
            signature = (True, False)
        else:
            signature = novel_rule[probe]
        responses[probe] = make_response(case_id, baseline, probe, signature, ordinal + PROBES.index(probe))
    return {"case_id": case_id, "label": label, "baseline": baseline, "responses": responses}


def invoke(request: dict[str, object]) -> dict[str, object]:
    case_id = request["test_case"]["case_id"]
    path = PUBLIC / "requests" / f"{case_id}_{request['policy']}_{request['stage']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(request, sort_keys=True) + "\n", encoding="utf-8")
    argv = [sys.executable, str(LEARNER), str(path)]
    env = {k: v for k, v in os.environ.items() if k not in {"KAIRO_PRIVATE_ROOT", "KAIRO_CAUSE_KEY"}}
    proc = subprocess.run(argv, cwd=PUBLIC, env=env, text=True, capture_output=True, check=False)
    if proc.returncode:
        raise RuntimeError(f"learner failed ({proc.returncode}): {proc.stderr[-1000:]}")
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    result.update({
        "argv": argv,
        "returncode": proc.returncode,
        "stdout_sha256": hashlib.sha256(proc.stdout.encode("utf-8")).hexdigest(),
        "input_sha256": sha(path),
        "request_path": str(path.relative_to(RESULTS)),
        "stage": request["stage"],
        "case_id": case_id,
        "policy": request["policy"],
        "observed_keys": sorted(request["test_case"]["observed"]),
    })
    return result


def main() -> int:
    global RESULTS, PUBLIC, PRIVATE, RUN_ID, SEED, PROTOCOL
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default=RUN_ID)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id):
        raise SystemExit("run-id may contain only ASCII letters, digits, underscore, and hyphen")
    RUN_ID, SEED = args.run_id, args.seed
    RESULTS = ROOT / "results" / f"g3_novel_mechanism_{RUN_ID}"
    PUBLIC, PRIVATE = RESULTS / "public", RESULTS / "private"
    receipt = ROOT / "verification" / f"AUDIT_G3_NOVEL_MECHANISM_{RUN_ID.upper()}.json"
    if RESULTS.exists() or receipt.exists():
        raise SystemExit("Refusing to overwrite an existing result folder or audit receipt")

    calibration = []
    heldout = []
    for li, label in enumerate(LABELS):
        for i in range(8):
            calibration.append(make_case(f"CAL_{li}_{i:02d}", label, li * 11 + i))
        for i in range(6):
            heldout.append(make_case("H_" + opaque(SEED, "known", li, i), label, li * 17 + i))
    for i, model in enumerate(NOVEL):
        row = make_case("H_" + opaque(SEED, "novel", i), "unknown", 101 + i, model)
        row["mechanism"] = model["name"]
        row["mechanism_rule"] = model["rule"]
        heldout.append(row)

    PUBLIC.mkdir(parents=True)
    PRIVATE.mkdir(parents=True)
    (PUBLIC / "CALIBRATION.json").write_text(json.dumps({"schema": "kairo.g3.active_probe.calibration.v1", "rows": calibration}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    private = {r["case_id"]: {k: r[k] for k in ("label", "baseline", "responses", "mechanism", "mechanism_rule") if k in r} for r in heldout}
    (PRIVATE / "CAUSE_KEY.private.json").write_text(json.dumps(private, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    results, invocations = [], []
    for case in heldout:
        public_case = {"case_id": case["case_id"], "baseline": case["baseline"], "observed": {"q0": case["responses"]["q0"]}}
        for policy in POLICIES:
            first = invoke({"stage": "select", "policy": policy, "seed": SEED, "calibration": calibration, "test_case": public_case})
            invocations.append(first)
            selected = first["next_probe"]
            observed = dict(public_case["observed"])
            if selected is not None:
                observed[selected] = case["responses"][selected]
            final = invoke({"stage": "predict", "policy": policy, "seed": SEED, "calibration": calibration, "test_case": {"case_id": case["case_id"], "baseline": case["baseline"], "observed": observed}})
            invocations.append(final)
            results.append({"case_id": case["case_id"], "policy": policy, "prediction": final["prediction"], "selected_probe": selected, "queries": int(selected is not None), "private_key_loaded": final["private_key_loaded"]})

    public_run = {
        "schema": "kairo.g3.novel_mechanism.public_run.v1",
        "run_id": RUN_ID,
        "seed": SEED,
        "calibration": "CALIBRATION.json",
        "heldout_case_ids": [r["case_id"] for r in heldout],
        "heldout_initial_observations": {r["case_id"]: {"baseline": r["baseline"], "q0": r["responses"]["q0"]} for r in heldout},
        "policy_results": results,
        "learner_invocations": invocations,
        "source_hashes": {p.name: sha(p) for p in (Path(__file__), LEARNER, AUDITOR, PROTOCOL)},
        "runtime": {"python": sys.version.split()[0], "platform": sys.platform},
        "isolation_claim": "separate learner subprocess with public-only JSON inputs; not OS sandbox isolation",
    }
    (PUBLIC / "PUBLIC_RUN.json").write_text(json.dumps(public_run, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"result_dir": str(RESULTS), "calibration_cases": len(calibration), "heldout_cases": len(heldout), "policies": len(POLICIES), "learner_invocations": len(invocations), "private_key_loaded_by_learner": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
