"""Independently score the G3 stateful-mechanism development replay."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent
LABELS = ("output_transform", "observation_alias", "persistence_write_loss", "no_effect")
POLICIES = ("adaptive", "fixed", "random", "none")
REFERENCE = {
    "deferred_commit": {"q0": (True, False), "q1": (True, False), "q2": (False, True), "q3": (False, False)},
    "hysteretic_output_latch": {"q0": (True, False), "q1": (True, False), "q2": (True, True), "q3": (False, False)},
    "retry_replay": {"q0": (True, False), "q1": (True, False), "q2": (False, False), "q3": (False, True)},
    "context_alias_restore": {"q0": (True, False), "q1": (False, False), "q2": (True, False), "q3": (False, True)},
    "stale_cache_invalidation": {"q0": (True, False), "q1": (False, False), "q2": (False, True), "q3": (True, False)},
    "speculative_read_rollback": {"q0": (True, False), "q1": (False, False), "q2": (True, True), "q3": (False, False)},
    "transaction_cross_channel": {"q0": (True, False), "q1": (True, True), "q2": (False, False), "q3": (True, False)},
    "coupled_state_race": {"q0": (True, False), "q1": (False, True), "q2": (True, False), "q3": (False, False)},
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def signature(baseline: dict[str, object], result: dict[str, object]) -> tuple[bool, bool]:
    return baseline["outputs"] != result["outputs"], baseline["artifact"] != result["artifact"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default="20260923_v2_dev")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id):
        raise SystemExit("invalid run-id")
    run_dir = ROOT / "results" / f"g3_stateful_mechanism_{args.run_id}"
    public_dir, private_dir = run_dir / "public", run_dir / "private"
    run = json.loads((public_dir / "PUBLIC_RUN.json").read_text(encoding="utf-8"))
    calibration = json.loads((public_dir / "CALIBRATION.json").read_text(encoding="utf-8"))["rows"]
    key = json.loads((private_dir / "CAUSE_KEY.private.json").read_text(encoding="utf-8"))

    counts = {label: sum(row["label"] == label for row in calibration) for label in LABELS}
    by_policy = {p: [] for p in POLICIES}
    for item in run["policy_results"]:
        expected = key[item["case_id"]]["label"]
        by_policy[item["policy"]].append({"case_id": item["case_id"], "expected": expected, "prediction": item["prediction"], "selected_probe": item["selected_probe"], "queries": item["queries"], "correct": item["prediction"] == expected})

    policies = {}
    known_exact = {}
    for policy, rows in by_policy.items():
        known = [r for r in rows if r["expected"] != "unknown"]
        novel = [r for r in rows if r["expected"] == "unknown"]
        exact = sum(r["correct"] for r in known)
        false_supports = sum(r["prediction"] != "unknown" for r in novel)
        policies[policy] = {"known_exact": exact, "known_total": len(known), "known_accuracy": exact / len(known), "novel_abstentions": len(novel) - false_supports, "novel_total": len(novel), "novel_false_supports": false_supports, "queries": sum(r["queries"] for r in rows), "rows": rows}
        known_exact[policy] = exact

    request_checks = []
    for call in run["learner_invocations"]:
        path = run_dir / call["request_path"]
        raw = path.read_text(encoding="utf-8")
        request = json.loads(raw)
        request_checks.append(
            call.get("returncode") == 0
            and call.get("private_key_loaded") is False
            and call.get("input_sha256") == sha(path)
            and request.get("stage") == call.get("stage")
            and request.get("test_case", {}).get("case_id") == call.get("case_id")
            and "CAUSE_KEY.private.json" not in " ".join(call.get("argv", []))
            and "CAUSE_KEY.private.json" not in raw
            and "mechanism_rule" not in raw
            and "mechanism" not in request.get("test_case", {})
            and "label" not in request.get("test_case", {})
        )

    source_paths = {
        "g3_stateful_mechanism_runner.py": ROOT / "g3_stateful_mechanism_runner.py",
        "g3_stateful_mechanism_audit.py": ROOT / "g3_stateful_mechanism_audit.py",
        "g3_active_probe_learner.py": ROOT / "g3_active_probe_learner.py",
        "G3_STATEFUL_MECHANISM_STRESS_PROTOCOL_V2_DEV_2026-09-23.md": ROOT / "G3_STATEFUL_MECHANISM_STRESS_PROTOCOL_V2_DEV_2026-09-23.md",
    }
    sources_match = all(run["source_hashes"].get(name) == sha(path) for name, path in source_paths.items())
    novel_ids = [cid for cid, row in key.items() if row["label"] == "unknown"]
    known_q0 = {signature(row["baseline"], row["responses"]["q0"]) for row in calibration}
    novel_q0_collision = all(signature(key[cid]["baseline"], key[cid]["responses"]["q0"]) in known_q0 for cid in novel_ids)
    novel_programs = {key[cid].get("mechanism") for cid in novel_ids}
    mechanism_checks = all(
        len(novel_programs) == len(REFERENCE)
        and key[cid].get("mechanism") in REFERENCE
        and {probe: signature(key[cid]["baseline"], key[cid]["responses"][probe]) for probe in REFERENCE[key[cid]["mechanism"]]}
        == REFERENCE[key[cid]["mechanism"]]
        and isinstance(key[cid].get("mechanism_rule"), str)
        for cid in novel_ids
    )
    adaptive = policies["adaptive"]
    gates = {
        "calibration_eight_per_known_label": all(counts[label] == 8 for label in LABELS),
        "24_known_cases": adaptive["known_total"] == 24,
        "8_novel_stateful_programs": adaptive["novel_total"] == 8 and len(novel_programs) == 8,
        "adaptive_exact_known_24_of_24": adaptive["known_exact"] == 24,
        "adaptive_beats_fixed_known": known_exact["adaptive"] > known_exact["fixed"],
        "adaptive_beats_random_known": known_exact["adaptive"] > known_exact["random"],
        "adaptive_zero_novel_false_support": adaptive["novel_false_supports"] == 0,
        "novel_q0_collides_with_calibration": novel_q0_collision,
        "transition_outputs_match_independent_reference": mechanism_checks,
        "all_learner_inputs_public_and_hashed": bool(request_checks) and all(request_checks),
        "runner_learner_auditor_protocol_hashes_match": sources_match,
        "one_followup_maximum": all(row["queries"] <= 1 for rows in by_policy.values() for row in rows),
    }
    out = {
        "schema": "kairo.g3.stateful_mechanism.audit.v1",
        "run_id": args.run_id,
        "calibration_cases": len(calibration),
        "heldout_cases": len(key),
        "calibration_label_counts": counts,
        "policies": policies,
        "gates": gates,
        "all_gates_pass": all(gates.values()),
        "goal_achieved": False,
        "promotion_eligible": False,
        "public_private_separation": bool(request_checks) and all(request_checks),
        "learner_invocations": len(run["learner_invocations"]),
        "novel_mechanism_signatures": {cid: {probe: list(signature(key[cid]["baseline"], key[cid]["responses"][probe])) for probe in ("q0", "q1", "q2", "q3")} for cid in novel_ids},
        "private_key_sha256": sha(private_dir / "CAUSE_KEY.private.json"),
        "public_hashes": {"CALIBRATION.json": sha(public_dir / "CALIBRATION.json"), "PUBLIC_RUN.json": sha(public_dir / "PUBLIC_RUN.json")},
        "source_hashes": {name: sha(path) for name, path in source_paths.items()},
        "isolation_claim": run["isolation_claim"],
        "interpretation": "A development replay using hand-authored executable state-transition controls through a coarse synthetic interface. It is post-v1 inspection, not independent confirmation. False support is a negative result. Separate processes are not OS sandbox isolation; this does not close G3 or establish broad transfer.",
    }
    receipt = ROOT / "verification" / f"AUDIT_G3_STATEFUL_MECHANISM_{args.run_id.upper()}.json"
    if receipt.exists():
        raise SystemExit(f"refusing to overwrite {receipt}")
    receipt.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"all_gates_pass": out["all_gates_pass"], "gates": gates, "policies": {p: {k: v for k, v in m.items() if k != "rows"} for p, m in policies.items()}, "receipt": str(receipt)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
