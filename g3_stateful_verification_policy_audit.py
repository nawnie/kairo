"""Score the selective stateful verification-policy replay."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent
BASE_ID = "20260923_v2_dev"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected_verification_probe(prediction: str, observed: set[str]) -> str | None:
    if prediction == "output_transform" and "q2" not in observed:
        return "q2"
    if prediction == "observation_alias":
        if "q2" not in observed:
            return "q2"
        if "q3" not in observed:
            return "q3"
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default="20260923_v2_dev")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id):
        raise SystemExit("invalid run-id")
    run_dir = ROOT / "results" / f"g3_stateful_verification_{args.run_id}"
    public_dir = run_dir / "public"
    run = json.loads((public_dir / "PUBLIC_RUN.json").read_text(encoding="utf-8"))
    calibration = json.loads((public_dir / "CALIBRATION.json").read_text(encoding="utf-8"))["rows"]
    private_path = ROOT / "results" / f"g3_stateful_mechanism_{BASE_ID}" / "private" / "CAUSE_KEY.private.json"
    private = json.loads(private_path.read_text(encoding="utf-8"))
    base_audit_path = ROOT / "verification" / f"AUDIT_G3_STATEFUL_MECHANISM_{BASE_ID.upper()}.json"
    base_audit = json.loads(base_audit_path.read_text(encoding="utf-8"))

    scored = []
    for row in run["policy_results"]:
        expected = private[row["case_id"]]["label"]
        scored.append({**row, "expected": expected, "correct": row["prediction"] == expected})
    known = [r for r in scored if r["expected"] != "unknown"]
    novel = [r for r in scored if r["expected"] == "unknown"]
    known_exact = sum(r["correct"] for r in known)
    false_supports = sum(r["prediction"] != "unknown" for r in novel)
    query_total = sum(r["queries"] for r in scored)

    requests_ok = []
    calls_by_case = {}
    for call in run["learner_invocations"]:
        calls_by_case.setdefault(call["case_id"], []).append(call)
        path = run_dir / call["request_path"]
        raw = path.read_text(encoding="utf-8")
        request = json.loads(raw)
        requests_ok.append(
            call.get("returncode") == 0
            and call.get("private_key_loaded") is False
            and call.get("input_sha256") == sha(path)
            and "CAUSE_KEY.private.json" not in " ".join(call.get("argv", []))
            and "CAUSE_KEY.private.json" not in raw
            and "mechanism_rule" not in raw
            and "mechanism" not in request.get("test_case", {})
            and "label" not in request.get("test_case", {})
        )

    controller_ok = True
    for result in run["policy_results"]:
        calls = calls_by_case.get(result["case_id"], [])
        if len(calls) < 2 or calls[0].get("stage") != "select" or calls[1].get("stage") != "predict":
            controller_ok = False
            continue
        selected = calls[0].get("next_probe")
        probe_sequence = [selected] if selected is not None else []
        observed = {"q0"}
        if selected is not None:
            observed.add(selected)
        decisions = calls[1:]
        for i, call in enumerate(decisions):
            path = run_dir / call["request_path"]
            request = json.loads(path.read_text(encoding="utf-8"))
            if set(request["test_case"]["observed"]) != observed:
                controller_ok = False
            next_probe = expected_verification_probe(call["prediction"], observed)
            if i + 1 < len(decisions):
                next_path = run_dir / decisions[i + 1]["request_path"]
                next_request = json.loads(next_path.read_text(encoding="utf-8"))
                new_keys = set(next_request["test_case"]["observed"]) - observed
                if next_probe is None or new_keys != {next_probe}:
                    controller_ok = False
                else:
                    observed.add(next_probe)
                    probe_sequence.append(next_probe)
            elif next_probe is not None:
                controller_ok = False
        if probe_sequence != result["selected_probes"] or (decisions and decisions[-1].get("prediction") != result["prediction"]):
            controller_ok = False

    source_paths = {
        "g3_stateful_verification_policy_runner.py": ROOT / "g3_stateful_verification_policy_runner.py",
        "g3_stateful_verification_policy_audit.py": ROOT / "g3_stateful_verification_policy_audit.py",
        "g3_active_probe_learner.py": ROOT / "g3_active_probe_learner.py",
        "G3_STATEFUL_VERIFICATION_POLICY_PROTOCOL_V2_DEV_2026-09-23.md": ROOT / "G3_STATEFUL_VERIFICATION_POLICY_PROTOCOL_V2_DEV_2026-09-23.md",
    }
    source_matches = all(run["source_hashes"].get(name) == sha(path) for name, path in source_paths.items())
    base_calibration_path = ROOT / "results" / f"g3_stateful_mechanism_{BASE_ID}" / "public" / "CALIBRATION.json"
    base_public_path = ROOT / "results" / f"g3_stateful_mechanism_{BASE_ID}" / "public" / "PUBLIC_RUN.json"
    gates = {
        "24_known_exact": known_exact == 24 and len(known) == 24,
        "zero_novel_false_supports": false_supports == 0 and len(novel) == 8,
        "beats_one_probe_adaptive_safety": false_supports < base_audit["policies"]["adaptive"]["novel_false_supports"],
        "fewer_than_96_uniform_queries": query_total < 96,
        "public_inputs_and_hashes_pass": bool(requests_ok) and all(requests_ok),
        "sources_and_base_case_hashes_match": source_matches and run["source_case_hashes"]["CAUSE_KEY.private.json"] == sha(private_path) and run["source_case_hashes"]["CALIBRATION.json"] == sha(base_calibration_path) and run["source_case_hashes"]["PUBLIC_RUN.json"] == sha(base_public_path),
        "verification_queries_follow_frozen_rule": controller_ok and all(len(r["selected_probes"]) <= 3 and len(set(r["selected_probes"])) == len(r["selected_probes"]) for r in run["policy_results"]),
    }
    out = {
        "schema": "kairo.g3.stateful_verification.audit.v1",
        "run_id": args.run_id,
        "base_run_id": BASE_ID,
        "known_exact": known_exact,
        "known_total": len(known),
        "novel_abstentions": sum(r["prediction"] == "unknown" for r in novel),
        "novel_false_supports": false_supports,
        "novel_total": len(novel),
        "total_followup_queries": query_total,
        "mean_followup_queries": query_total / len(scored),
        "per_case": scored,
        "gates": gates,
        "all_gates_pass": all(gates.values()),
        "promotion_eligible": False,
        "goal_achieved": False,
        "learner_invocations": len(run["learner_invocations"]),
        "public_private_separation": bool(requests_ok) and all(requests_ok),
        "private_key_sha256": sha(private_path),
        "source_hashes": {name: sha(path) for name, path in source_paths.items()},
        "isolation_claim": run["isolation_claim"],
        "interpretation": "Post-hoc controller replay on the already inspected v2 cases. The harness uses sealed responses only to answer requested probes and the scorer uses labels after execution. This does not provide independent confirmation, OS isolation, broad transfer, or G3 closure.",
    }
    receipt = ROOT / "verification" / f"AUDIT_G3_STATEFUL_VERIFICATION_{args.run_id.upper()}.json"
    if receipt.exists():
        raise SystemExit(f"refusing to overwrite {receipt}")
    receipt.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"all_gates_pass": out["all_gates_pass"], "gates": gates, "known_exact": known_exact, "novel_abstentions": out["novel_abstentions"], "novel_false_supports": false_supports, "total_followup_queries": query_total, "receipt": str(receipt)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
