"""Run the frozen, CPU-only G3 active probe selection experiment."""

from __future__ import annotations

import hashlib
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results" / "g3_active_probe_20260923"
PRIVATE = RESULTS / "private"
PUBLIC = RESULTS / "public"
LEARNER = ROOT / "g3_active_probe_learner.py"
SEED = 20260923
PROTOCOL_PATH = ROOT / "G3_ACTIVE_PROBE_PROTOCOL.md"
PROBES = ("q0", "q1", "q2", "q3")
LABELS = ("output_transform", "observation_alias", "persistence_write_loss", "no_effect")
POLICIES = ("adaptive", "fixed", "random", "none")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def signature_for(label: str, probe: str) -> tuple[bool, bool]:
    patterns = {
        "output_transform": {"q0": (True, False), "q1": (True, False), "q2": (True, False), "q3": (True, False)},
        "observation_alias": {"q0": (True, False), "q1": (False, False), "q2": (True, False), "q3": (False, False)},
        "persistence_write_loss": {"q0": (False, False), "q1": (False, False), "q2": (False, True), "q3": (False, True)},
        "no_effect": {"q0": (False, False), "q1": (False, False), "q2": (False, False), "q3": (False, False)},
        "novel_delayed_cross_channel": {"q0": (True, False), "q1": (True, True), "q2": (False, False), "q3": (True, False)},
    }
    return patterns[label][probe]


def token(seed: int, case_id: str, probe: str, index: int, salt: str) -> str:
    raw = f"{seed}|{case_id}|{probe}|{index}|{salt}".encode("utf-8")
    return "v_" + hashlib.sha256(raw).hexdigest()[:16]


def make_response(case_id: str, probe: str, label: str, variant: str, ordinal: int) -> tuple[dict[str, object], dict[str, object]]:
    length = 4 + (ordinal % 5) if variant == "calibration" else 6 + (ordinal % 7)
    baseline = {
        "outputs": [token(SEED, case_id, "base", i, "stable") for i in range(length)],
        "artifact": token(SEED, case_id, "artifact", 0, "before"),
    }
    output_delta, artifact_delta = signature_for(label, probe)
    outputs = list(baseline["outputs"])
    if output_delta:
        if variant == "calibration":
            indices = [ordinal % length]
        else:
            # Alternate held-out implementations change a shifted, sometimes
            # noncontiguous event set rather than the calibration position.
            first = (ordinal * 3 + int(probe[1:]) + 1) % length
            indices = sorted({first, (first + 2) % length})
        for index in indices:
            outputs[index] = token(SEED, case_id, probe, index, "changed")
    response = {
        "outputs": outputs,
        "artifact": token(SEED, case_id, "artifact", 0, "after") if artifact_delta else baseline["artifact"],
    }
    return baseline, response


def run_learner(request: dict[str, object]) -> dict[str, object]:
    test_case = request["test_case"]
    request_path = PUBLIC / "requests" / f"{test_case['case_id']}_{request['policy']}_{request['stage']}.json"
    request_path.parent.mkdir(parents=True, exist_ok=True)
    request_path.write_text(json.dumps(request, sort_keys=True), encoding="utf-8")
    command = [sys.executable, str(LEARNER), str(request_path)]
    env = {k: v for k, v in os.environ.items() if k not in {"KAIRO_PRIVATE_ROOT", "KAIRO_CAUSE_KEY"}}
    proc = subprocess.run(command, cwd=PUBLIC, env=env, text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"learner failed rc={proc.returncode}: {proc.stderr[-1000:]}")
    try:
        result = json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"learner returned invalid JSON: {proc.stdout[-1000:]}") from exc
    result["argv"] = command
    result["returncode"] = proc.returncode
    result["stdout_sha256"] = hashlib.sha256(proc.stdout.encode("utf-8")).hexdigest()
    result["input_sha256"] = digest(request_path)
    result["request_path"] = str(request_path.relative_to(RESULTS))
    result["observed_keys"] = sorted(test_case["observed"])
    result["stage"] = request["stage"]
    result["case_id"] = test_case["case_id"]
    result["policy"] = request["policy"]
    return result


def opaque_case_id(index: int) -> str:
    return "C_" + hashlib.sha256(f"{SEED}|heldout|{index}".encode("utf-8")).hexdigest()[:12]


def build_cases() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    calibration = []
    heldout_private = []
    for label_index, label in enumerate(LABELS):
        for i in range(8):
            case_id = f"CAL_{label_index}_{i:02d}"
            baseline = None
            responses = {}
            for probe in PROBES:
                candidate_baseline, response = make_response(case_id, probe, label, "calibration", i + label_index)
                baseline = candidate_baseline
                responses[probe] = response
            calibration.append({"case_id": case_id, "label": label, "baseline": baseline, "responses": responses})

        for i in range(6):
            case_id = opaque_case_id(label_index * 6 + i)
            responses = {}
            baseline = None
            for probe in PROBES:
                candidate_baseline, response = make_response(case_id, probe, label, "heldout", i + label_index * 7)
                baseline = candidate_baseline
                responses[probe] = response
            heldout_private.append({"case_id": case_id, "label": label, "variant": "heldout_mechanism_v2", "baseline": baseline, "responses": responses})

    for i in range(6):
        case_id = opaque_case_id(24 + i)
        responses = {}
        baseline = None
        for probe in PROBES:
            candidate_baseline, response = make_response(case_id, probe, "novel_delayed_cross_channel", "heldout", i + 41)
            baseline = candidate_baseline
            responses[probe] = response
        heldout_private.append({"case_id": case_id, "label": "novel_delayed_cross_channel", "variant": "novel_mechanism_control", "baseline": baseline, "responses": responses})
    return calibration, heldout_private


def main() -> int:
    global RESULTS, PRIVATE, PUBLIC, SEED, PROTOCOL_PATH
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default="20260923")
    parser.add_argument("--seed", type=int, default=20260923)
    parser.add_argument("--protocol", default="G3_ACTIVE_PROBE_PROTOCOL.md")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id):
        raise SystemExit("run-id may contain only ASCII letters, digits, underscore, and hyphen")
    PROTOCOL_PATH = (ROOT / args.protocol).resolve()
    try:
        PROTOCOL_PATH.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise SystemExit("protocol must stay inside the Kairo checkout") from exc
    if not PROTOCOL_PATH.is_file():
        raise SystemExit(f"Protocol does not exist: {PROTOCOL_PATH}")
    SEED = args.seed
    RESULTS = ROOT / "results" / f"g3_active_probe_{args.run_id}"
    PRIVATE = RESULTS / "private"
    PUBLIC = RESULTS / "public"
    if RESULTS.exists():
        raise SystemExit(f"Refusing to overwrite existing result folder: {RESULTS}")
    if (ROOT / "verification" / f"AUDIT_G3_ACTIVE_PROBE_{args.run_id.upper()}.json").exists():
        raise SystemExit("Refusing to overwrite existing active-probe receipt")
    PUBLIC.mkdir(parents=True)
    PRIVATE.mkdir(parents=True)
    calibration, heldout_private = build_cases()
    public_calibration = [{k: row[k] for k in ("case_id", "label", "baseline", "responses")} for row in calibration]
    (PUBLIC / "CALIBRATION.json").write_text(json.dumps({"schema": "kairo.g3.active_probe.calibration.v1", "rows": public_calibration}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    private_key = {row["case_id"]: {"label": row["label"], "variant": row["variant"], "baseline": row["baseline"], "responses": row["responses"]} for row in heldout_private}
    (PRIVATE / "CAUSE_KEY.private.json").write_text(json.dumps(private_key, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    scored = []
    learner_invocations = []
    for case in heldout_private:
        public_case = {"case_id": case["case_id"], "baseline": case["baseline"], "observed": {"q0": case["responses"]["q0"]}}
        for policy in POLICIES:
            request = {"stage": "select", "policy": policy, "seed": SEED, "calibration": public_calibration, "test_case": public_case}
            selection = run_learner(request)
            learner_invocations.append(selection)
            next_probe = selection["next_probe"]
            observed = dict(public_case["observed"])
            if next_probe is not None:
                # The controller reveals only the requested response, not the
                # held-out label or any other unqueried response.
                observed[next_probe] = case["responses"][next_probe]
            decision_case = {"case_id": case["case_id"], "baseline": case["baseline"], "observed": observed}
            decision_request = {"stage": "predict", "policy": policy, "seed": SEED, "calibration": public_calibration, "test_case": decision_case}
            decision = run_learner(decision_request)
            learner_invocations.append(decision)
            scored.append({"case_id": case["case_id"], "policy": policy, "prediction": decision["prediction"], "selected_probe": next_probe, "queries": int(next_probe is not None), "private_key_loaded": decision["private_key_loaded"]})

    public_record = {
        "schema": "kairo.g3.active_probe.public_run.v1",
        "seed": SEED,
        "calibration": "CALIBRATION.json",
        "heldout_case_ids": [row["case_id"] for row in heldout_private],
        "heldout_initial_observations": {row["case_id"]: {"baseline": row["baseline"], "q0": row["responses"]["q0"]} for row in heldout_private},
        "policy_results": scored,
        "learner_invocations": learner_invocations,
        "source_hashes": {name: digest(ROOT / name) for name in ("g3_active_probe_runner.py", "g3_active_probe_learner.py", PROTOCOL_PATH.name)},
        "runtime": {"python": sys.version.split()[0], "platform": sys.platform},
        "isolation_claim": "separate learner subprocess with public-only JSON inputs; not OS sandbox isolation",
    }
    (PUBLIC / "PUBLIC_RUN.json").write_text(json.dumps(public_record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"result_dir": str(RESULTS), "calibration_cases": len(calibration), "heldout_cases": len(heldout_private), "policies": len(POLICIES), "learner_invocations": len(learner_invocations), "private_key_loaded_by_learner": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
