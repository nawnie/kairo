"""Replay a post-hoc selective verification schedule on completed v2 cases."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RUN_ID = "20260923_v2_dev"
BASE_ID = "20260923_v2_dev"
BASE = ROOT / "results" / f"g3_stateful_mechanism_{BASE_ID}"
RESULTS = ROOT / "results" / f"g3_stateful_verification_{RUN_ID}"
PUBLIC = RESULTS / "public"
LEARNER = ROOT / "g3_active_probe_learner.py"
AUDITOR = ROOT / "g3_stateful_verification_policy_audit.py"
PROTOCOL = ROOT / "G3_STATEFUL_VERIFICATION_POLICY_PROTOCOL_V2_DEV_2026-09-23.md"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def invoke(request: dict[str, object]) -> dict[str, object]:
    cid = request["test_case"]["case_id"]
    path = PUBLIC / "requests" / f"{cid}_{request['stage']}_{len(request['test_case']['observed'])}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(request, sort_keys=True) + "\n", encoding="utf-8")
    argv = [sys.executable, str(LEARNER), str(path)]
    env = {k: v for k, v in os.environ.items() if k not in {"KAIRO_PRIVATE_ROOT", "KAIRO_CAUSE_KEY"}}
    proc = subprocess.run(argv, cwd=PUBLIC, env=env, text=True, capture_output=True, check=False)
    if proc.returncode:
        raise RuntimeError(f"learner failed ({proc.returncode}): {proc.stderr[-1000:]}")
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    out.update({"argv": argv, "returncode": proc.returncode, "stdout_sha256": hashlib.sha256(proc.stdout.encode()).hexdigest(), "input_sha256": sha(path), "request_path": str(path.relative_to(RESULTS)), "stage": request["stage"], "case_id": cid, "observed_keys": sorted(request["test_case"]["observed"])})
    return out


def verification_probe(prediction: str, observed: dict[str, object]) -> str | None:
    if prediction == "output_transform" and "q2" not in observed:
        return "q2"
    if prediction == "observation_alias":
        if "q2" not in observed:
            return "q2"
        if "q3" not in observed:
            return "q3"
    return None


def main() -> int:
    global RUN_ID, RESULTS, PUBLIC
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default=RUN_ID)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id):
        raise SystemExit("invalid run-id")
    RUN_ID = args.run_id
    RESULTS = ROOT / "results" / f"g3_stateful_verification_{RUN_ID}"
    PUBLIC = RESULTS / "public"
    receipt = ROOT / "verification" / f"AUDIT_G3_STATEFUL_VERIFICATION_{RUN_ID.upper()}.json"
    if RESULTS.exists() or receipt.exists():
        raise SystemExit("refusing to overwrite result folder or receipt")

    base_public = json.loads((BASE / "public" / "PUBLIC_RUN.json").read_text(encoding="utf-8"))
    calibration_bytes = (BASE / "public" / "CALIBRATION.json").read_bytes()
    calibration = json.loads(calibration_bytes)["rows"]
    private_path = BASE / "private" / "CAUSE_KEY.private.json"
    private = json.loads(private_path.read_text(encoding="utf-8"))
    PUBLIC.mkdir(parents=True)
    (PUBLIC / "CALIBRATION.json").write_bytes(calibration_bytes)

    all_calls, results = [], []
    first_decisions = {r["case_id"]: r for r in base_public["policy_results"] if r["policy"] == "adaptive"}
    for case_id in base_public["heldout_case_ids"]:
        case = private[case_id]
        observed = {"q0": case["responses"]["q0"]}
        test_case = {"case_id": case_id, "baseline": case["baseline"], "observed": observed}
        select = invoke({"stage": "select", "policy": "adaptive", "seed": base_public["seed"], "calibration": calibration, "test_case": test_case})
        all_calls.append(select)
        selected = select["next_probe"]
        if selected is not None:
            observed[selected] = case["responses"][selected]
        current = invoke({"stage": "predict", "policy": "adaptive", "seed": base_public["seed"], "calibration": calibration, "test_case": {"case_id": case_id, "baseline": case["baseline"], "observed": dict(observed)}})
        all_calls.append(current)
        policy_probes = [selected] if selected is not None else []

        while True:
            probe = verification_probe(current["prediction"], observed)
            if probe is None:
                break
            observed[probe] = case["responses"][probe]
            policy_probes.append(probe)
            current = invoke({"stage": "predict", "policy": "adaptive", "seed": base_public["seed"], "calibration": calibration, "test_case": {"case_id": case_id, "baseline": case["baseline"], "observed": dict(observed)}})
            all_calls.append(current)

        results.append({"case_id": case_id, "prediction": current["prediction"], "candidate_labels": current["candidate_labels"], "selected_probes": policy_probes, "queries": len(policy_probes), "private_key_loaded": current["private_key_loaded"], "baseline_one_probe_prediction": first_decisions[case_id]["prediction"]})

    run = {
        "schema": "kairo.g3.stateful_verification.public_run.v1",
        "run_id": RUN_ID,
        "base_run_id": BASE_ID,
        "policy_results": results,
        "learner_invocations": all_calls,
        "source_case_hashes": {"CALIBRATION.json": sha(BASE / "public" / "CALIBRATION.json"), "PUBLIC_RUN.json": sha(BASE / "public" / "PUBLIC_RUN.json"), "CAUSE_KEY.private.json": sha(private_path)},
        "source_hashes": {p.name: sha(p) for p in (Path(__file__), LEARNER, AUDITOR, PROTOCOL)},
        "isolation_claim": "separate learner subprocess receives only requested public inputs; controller harness reads sealed responses to simulate the environment; not OS sandbox isolation",
        "runtime": {"python": sys.version.split()[0], "platform": sys.platform},
    }
    (PUBLIC / "PUBLIC_RUN.json").write_text(json.dumps(run, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"result_dir": str(RESULTS), "cases": len(results), "learner_invocations": len(all_calls), "total_followup_queries": sum(r["queries"] for r in results), "private_key_path_in_learner_argv": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
