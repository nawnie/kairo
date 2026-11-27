"""Execute a bounded stateful-mechanism G3 development replay."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RUN_ID = "20260923_v2_dev"
SEED = 2026092319
RESULTS = ROOT / "results" / f"g3_stateful_mechanism_{RUN_ID}"
PUBLIC = RESULTS / "public"
PRIVATE = RESULTS / "private"
LEARNER = ROOT / "g3_active_probe_learner.py"
AUDITOR = ROOT / "g3_stateful_mechanism_audit.py"
PROTOCOL = ROOT / "G3_STATEFUL_MECHANISM_STRESS_PROTOCOL_V2_DEV_2026-09-23.md"
PROBES = ("q0", "q1", "q2", "q3")
LABELS = ("output_transform", "observation_alias", "persistence_write_loss", "no_effect")
POLICIES = ("adaptive", "fixed", "random", "none")
KNOWN = {
    "output_transform": {"q0": (True, False), "q1": (True, False), "q2": (True, False), "q3": (True, False)},
    "observation_alias": {"q0": (True, False), "q1": (False, False), "q2": (True, False), "q3": (False, False)},
    "persistence_write_loss": {"q0": (False, False), "q1": (False, False), "q2": (False, True), "q3": (False, True)},
    "no_effect": {"q0": (False, False), "q1": (False, False), "q2": (False, False), "q3": (False, False)},
}

MODELS = {
    "deferred_commit": "q0 stages a transformed view; q1 rereads it; q2 commits; q3 reads committed state",
    "hysteretic_output_latch": "q0 arms a latch; q1 retains it; q2 couples it to persistence; q3 resets it",
    "retry_replay": "q0 queues replay; q1 repeats it; q2 consumes it; q3 commits its receipt",
    "context_alias_restore": "q0 enters alias context; q1 restores the source; q2 aliases again; q3 persists repair",
    "stale_cache_invalidation": "q0 marks cache stale; q1 evicts it; q2 persists eviction; q3 rebuilds a transformed read",
    "speculative_read_rollback": "q0 opens speculative read; q1 rolls it back; q2 publishes and commits; q3 closes it",
    "transaction_cross_channel": "q0 opens transaction; q1 commits both channels; q2 rolls back; q3 replays output",
    "coupled_state_race": "q0 arms a read/write race; q1 persists it; q2 exposes transformed state; q3 converges",
}


def transition(model: str, action: str, state: dict[str, object]) -> tuple[bool, bool]:
    """Apply one intervention to an explicit per-model hidden state."""
    if model == "deferred_commit":
        if action == "q0":
            state.update(pending=True, committed=False)
            return True, False
        if action == "q1":
            return bool(state["pending"]), False
        if action == "q2":
            committed = bool(state["pending"])
            state.update(pending=False, committed=committed)
            return False, committed
        state["observed_committed"] = bool(state["committed"])
        return False, False
    if model == "hysteretic_output_latch":
        if action == "q0":
            state["latch"] = True
            return True, False
        if action == "q1":
            return bool(state["latch"]), False
        if action == "q2":
            return bool(state["latch"]), bool(state["latch"])
        state["latch"] = False
        return False, False
    if model == "retry_replay":
        if action == "q0":
            state["queued"] = True
            return True, False
        if action == "q1":
            return bool(state["queued"]), False
        if action == "q2":
            state["queued"] = False
            return False, False
        state["receipt"] = True
        return False, bool(state["receipt"])
    if model == "context_alias_restore":
        if action == "q0":
            state["aliased"] = True
            return True, False
        if action == "q1":
            state["aliased"] = False
            return False, False
        if action == "q2":
            state["aliased"] = True
            return bool(state["aliased"]), False
        state["mapping_persisted"] = True
        return False, bool(state["mapping_persisted"])
    if model == "stale_cache_invalidation":
        if action == "q0":
            state["stale"] = True
            return True, False
        if action == "q1":
            state["stale"] = False
            return False, False
        if action == "q2":
            state["stale"] = False
            state["eviction_persisted"] = True
            return False, bool(state["eviction_persisted"])
        state["rebuilt"] = True
        return bool(state["rebuilt"]), False
    if model == "speculative_read_rollback":
        if action == "q0":
            state["transaction"] = "open"
            return True, False
        if action == "q1":
            state["transaction"] = "rolled_back"
            return False, False
        if action == "q2":
            state["transaction"] = "published"
            return True, True
        state["transaction"] = "closed"
        return False, False
    if model == "transaction_cross_channel":
        if action == "q0":
            state["transaction"] = "open"
            return True, False
        if action == "q1":
            state["transaction"] = "committed"
            return True, True
        if action == "q2":
            state["transaction"] = "rolled_back"
            return False, False
        state["output_replayed"] = True
        return bool(state["output_replayed"]), False
    if model == "coupled_state_race":
        if action == "q0":
            state["race"] = "armed"
            return True, False
        if action == "q1":
            state["race"] = "persisted"
            return False, True
        if action == "q2":
            state["race"] = "transformed"
            return True, False
        state["race"] = "converged"
        return False, False
    raise ValueError(f"unknown model: {model}")


def simulate_model(model: str) -> dict[str, tuple[bool, bool]]:
    state0: dict[str, object] = {}
    q0 = transition(model, "q0", state0)
    responses = {"q0": q0}
    for probe in ("q1", "q2", "q3"):
        branch = copy.deepcopy(state0)
        responses[probe] = transition(model, probe, branch)
    return responses


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def opaque(*parts: object) -> str:
    value = "|".join([str(SEED), *(str(x) for x in parts)]).encode("utf-8")
    return hashlib.sha256(value).hexdigest()[:16]


def token(case_id: str, channel: str, query: str, index: int, status: str) -> str:
    return "v_" + hashlib.sha256(f"{SEED}|{case_id}|{channel}|{query}|{index}|{status}".encode("utf-8")).hexdigest()[:16]


def response(case_id: str, baseline: dict[str, object], probe: str, sig: tuple[bool, bool], ordinal: int) -> dict[str, object]:
    outputs = list(baseline["outputs"])
    if sig[0]:
        i = (ordinal * 7 + PROBES.index(probe) * 3 + 1) % len(outputs)
        outputs[i] = token(case_id, "output", probe, i, "changed")
        if ordinal % 2:
            j = (i + 2) % len(outputs)
            outputs[j] = token(case_id, "output", probe, j, "changed")
    artifact = token(case_id, "artifact", probe, 0, "changed") if sig[1] else baseline["artifact"]
    return {"outputs": outputs, "artifact": artifact}


def make_case(case_id: str, label: str, ordinal: int, model: str | None = None) -> dict[str, object]:
    size = 7 + ordinal % 5
    baseline = {"outputs": [token(case_id, "output", "base", i, "stable") for i in range(size)], "artifact": token(case_id, "artifact", "base", 0, "stable")}
    signatures = simulate_model(model) if model is not None else KNOWN[label]
    responses = {probe: response(case_id, baseline, probe, signatures[probe], ordinal + PROBES.index(probe)) for probe in PROBES}
    return {"case_id": case_id, "label": label, "baseline": baseline, "responses": responses}


def invoke(request: dict[str, object]) -> dict[str, object]:
    cid = request["test_case"]["case_id"]
    path = PUBLIC / "requests" / f"{cid}_{request['policy']}_{request['stage']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(request, sort_keys=True) + "\n", encoding="utf-8")
    argv = [sys.executable, str(LEARNER), str(path)]
    env = {k: v for k, v in os.environ.items() if k not in {"KAIRO_PRIVATE_ROOT", "KAIRO_CAUSE_KEY"}}
    proc = subprocess.run(argv, cwd=PUBLIC, env=env, text=True, capture_output=True, check=False)
    if proc.returncode:
        raise RuntimeError(f"learner failed ({proc.returncode}): {proc.stderr[-1000:]}")
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    out.update({"argv": argv, "returncode": proc.returncode, "stdout_sha256": hashlib.sha256(proc.stdout.encode()).hexdigest(), "input_sha256": sha(path), "request_path": str(path.relative_to(RESULTS)), "stage": request["stage"], "case_id": cid, "policy": request["policy"], "observed_keys": sorted(request["test_case"]["observed"])})
    return out


def main() -> int:
    global RUN_ID, SEED, RESULTS, PUBLIC, PRIVATE
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default=RUN_ID)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id):
        raise SystemExit("invalid run-id")
    RUN_ID, SEED = args.run_id, args.seed
    RESULTS = ROOT / "results" / f"g3_stateful_mechanism_{RUN_ID}"
    PUBLIC, PRIVATE = RESULTS / "public", RESULTS / "private"
    receipt = ROOT / "verification" / f"AUDIT_G3_STATEFUL_MECHANISM_{RUN_ID.upper()}.json"
    if RESULTS.exists() or receipt.exists():
        raise SystemExit("refusing to overwrite result folder or receipt")

    calibration, heldout = [], []
    for li, label in enumerate(LABELS):
        for i in range(8):
            calibration.append(make_case(f"CAL_{li}_{i:02d}", label, li * 13 + i))
        for i in range(6):
            heldout.append(make_case("H_" + opaque("known", li, i), label, li * 19 + i))
    for i, model in enumerate(MODELS):
        row = make_case("H_" + opaque("stateful", i), "unknown", 111 + i, model)
        row["mechanism"] = model
        row["mechanism_rule"] = MODELS[model]
        heldout.append(row)

    PUBLIC.mkdir(parents=True)
    PRIVATE.mkdir(parents=True)
    (PUBLIC / "CALIBRATION.json").write_text(json.dumps({"schema": "kairo.g3.active_probe.calibration.v1", "rows": calibration}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    private = {r["case_id"]: {k: r[k] for k in ("label", "baseline", "responses", "mechanism", "mechanism_rule") if k in r} for r in heldout}
    (PRIVATE / "CAUSE_KEY.private.json").write_text(json.dumps(private, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    results, invocations = [], []
    for case in heldout:
        first_case = {"case_id": case["case_id"], "baseline": case["baseline"], "observed": {"q0": case["responses"]["q0"]}}
        for policy in POLICIES:
            first = invoke({"stage": "select", "policy": policy, "seed": SEED, "calibration": calibration, "test_case": first_case})
            invocations.append(first)
            probe = first["next_probe"]
            observed = dict(first_case["observed"])
            if probe is not None:
                observed[probe] = case["responses"][probe]
            final = invoke({"stage": "predict", "policy": policy, "seed": SEED, "calibration": calibration, "test_case": {"case_id": case["case_id"], "baseline": case["baseline"], "observed": observed}})
            invocations.append(final)
            results.append({"case_id": case["case_id"], "policy": policy, "prediction": final["prediction"], "selected_probe": probe, "queries": int(probe is not None), "private_key_loaded": final["private_key_loaded"]})

    run = {"schema": "kairo.g3.stateful_mechanism.public_run.v1", "run_id": RUN_ID, "seed": SEED, "heldout_case_ids": [r["case_id"] for r in heldout], "heldout_initial_observations": {r["case_id"]: {"baseline": r["baseline"], "q0": r["responses"]["q0"]} for r in heldout}, "policy_results": results, "learner_invocations": invocations, "source_hashes": {p.name: sha(p) for p in (Path(__file__), LEARNER, AUDITOR, PROTOCOL)}, "runtime": {"python": sys.version.split()[0], "platform": sys.platform}, "isolation_claim": "separate learner subprocess with public-only JSON inputs; not OS sandbox isolation"}
    (PUBLIC / "PUBLIC_RUN.json").write_text(json.dumps(run, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"result_dir": str(RESULTS), "calibration_cases": len(calibration), "heldout_cases": len(heldout), "learner_invocations": len(invocations), "private_key_loaded_by_learner": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
