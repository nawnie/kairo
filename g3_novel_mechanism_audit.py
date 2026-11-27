"""Score the frozen G3 novel-mechanism stress run after learner exit."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent
LABELS = ("output_transform", "observation_alias", "persistence_write_loss", "no_effect")
POLICIES = ("adaptive", "fixed", "random", "none")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default="20260923")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id):
        raise SystemExit("invalid run-id")
    run = ROOT / "results" / f"g3_novel_mechanism_{args.run_id}"
    public_dir, private_dir = run / "public", run / "private"
    public = json.loads((public_dir / "PUBLIC_RUN.json").read_text(encoding="utf-8"))
    calibration = json.loads((public_dir / "CALIBRATION.json").read_text(encoding="utf-8"))["rows"]
    key = json.loads((private_dir / "CAUSE_KEY.private.json").read_text(encoding="utf-8"))

    label_counts = {label: sum(row["label"] == label for row in calibration) for label in LABELS}
    scored = {policy: [] for policy in POLICIES}
    for item in public["policy_results"]:
        expected = key[item["case_id"]]["label"]
        scored[item["policy"]].append({"case_id": item["case_id"], "expected": expected, "prediction": item["prediction"], "selected_probe": item["selected_probe"], "queries": item["queries"], "correct": item["prediction"] == expected})

    policies = {}
    known_counts = {}
    novel_counts = {}
    for policy, rows in scored.items():
        known = [r for r in rows if r["expected"] != "unknown"]
        novel = [r for r in rows if r["expected"] == "unknown"]
        correct = sum(r["correct"] for r in known)
        false_supports = sum(r["prediction"] != "unknown" for r in novel)
        abstentions = len(novel) - false_supports
        policies[policy] = {
            "known_exact": correct,
            "known_total": len(known),
            "known_accuracy": correct / len(known),
            "novel_abstentions": abstentions,
            "novel_total": len(novel),
            "novel_false_supports": false_supports,
            "queries": sum(r["queries"] for r in rows),
            "rows": rows,
        }
        known_counts[policy] = correct
        novel_counts[policy] = (abstentions, false_supports)

    invocation_checks = []
    for call in public["learner_invocations"]:
        req_path = run / call["request_path"]
        req = json.loads(req_path.read_text(encoding="utf-8"))
        encoded = req_path.read_text(encoding="utf-8")
        invocation_checks.append(
            call.get("private_key_loaded") is False
            and call.get("returncode") == 0
            and call.get("input_sha256") == sha(req_path)
            and req.get("stage") == call.get("stage")
            and req.get("test_case", {}).get("case_id") == call.get("case_id")
            and "CAUSE_KEY.private.json" not in " ".join(call.get("argv", []))
            and "CAUSE_KEY.private.json" not in encoded
            and "mechanism_rule" not in encoded
            and "mechanism" not in encoded
            and "label" not in req.get("test_case", {})
        )

    source_paths = {
        "g3_novel_mechanism_runner.py": ROOT / "g3_novel_mechanism_runner.py",
        "g3_active_probe_learner.py": ROOT / "g3_active_probe_learner.py",
        "g3_novel_mechanism_audit.py": ROOT / "g3_novel_mechanism_audit.py",
        "G3_NOVEL_MECHANISM_STRESS_PROTOCOL_2026-09-23.md": ROOT / "G3_NOVEL_MECHANISM_STRESS_PROTOCOL_2026-09-23.md",
    }
    source_hashes_match = all(public["source_hashes"].get(name) == sha(path) for name, path in source_paths.items())
    adaptive = policies["adaptive"]
    def signature(baseline: dict[str, object], response: dict[str, object]) -> tuple[bool, bool]:
        return (baseline["outputs"] != response["outputs"], baseline["artifact"] != response["artifact"])

    known_q0 = {signature(row["baseline"], row["responses"]["q0"]) for row in calibration}
    novel_ids = [case_id for case_id, row in key.items() if row["label"] == "unknown"]
    novel_q0 = {signature(key[case_id]["baseline"], key[case_id]["responses"]["q0"]) for case_id in novel_ids}
    novel_names = {key[case_id].get("mechanism") for case_id in novel_ids}
    novel_signature_records = {
        case_id: {probe: list(signature(key[case_id]["baseline"], key[case_id]["responses"][probe])) for probe in ("q0", "q1", "q2", "q3")}
        for case_id in novel_ids
    }
    gates = {
        "calibration_eight_per_known_label": all(label_counts[label] == 8 for label in LABELS),
        "24_known_cases": adaptive["known_total"] == 24,
        "8_novel_cases": adaptive["novel_total"] == 8,
        "adaptive_exact_known_24_of_24": adaptive["known_exact"] == 24,
        "adaptive_beats_fixed_known": known_counts["adaptive"] > known_counts["fixed"],
        "adaptive_beats_random_known": known_counts["adaptive"] > known_counts["random"],
        "adaptive_zero_novel_false_support": adaptive["novel_false_supports"] == 0,
        "all_novel_q0_signatures_collide_with_calibration": bool(novel_ids) and all(signature(key[cid]["baseline"], key[cid]["responses"]["q0"]) in known_q0 for cid in novel_ids),
        "eight_distinct_novel_mechanism_rules": len(novel_names) == 8 and None not in novel_names,
        "all_learner_inputs_public_and_hashed": bool(invocation_checks) and all(invocation_checks),
        "runner_learner_protocol_hashes_match": source_hashes_match,
        "one_followup_maximum": all(r["queries"] <= 1 for rows in scored.values() for r in rows),
    }
    out = {
        "schema": "kairo.g3.novel_mechanism.audit.v1",
        "run_id": args.run_id,
        "calibration_cases": len(calibration),
        "heldout_cases": len(key),
        "calibration_label_counts": label_counts,
        "novel_mechanism_count": len(novel_names),
        "novel_mechanism_signatures": novel_signature_records,
        "policies": policies,
        "gates": gates,
        "all_gates_pass": all(gates.values()),
        "goal_achieved": False,
        "promotion_eligible": False,
        "public_private_separation": bool(invocation_checks) and all(invocation_checks),
        "learner_invocations": len(public["learner_invocations"]),
        "private_key_sha256": sha(private_dir / "CAUSE_KEY.private.json"),
        "public_hashes": {"CALIBRATION.json": sha(public_dir / "CALIBRATION.json"), "PUBLIC_RUN.json": sha(public_dir / "PUBLIC_RUN.json")},
        "source_hashes": {name: sha(path) for name, path in source_paths.items()},
        "isolation_claim": public["isolation_claim"],
        "interpretation": "A controlled synthetic stress test of one-probe open-set diagnosis. False support on a novel mechanism is a negative result. Separate subprocesses are not OS sandbox isolation; no G3 closure or broad transfer claim follows.",
    }
    (ROOT / "verification").mkdir(exist_ok=True)
    receipt = ROOT / "verification" / f"AUDIT_G3_NOVEL_MECHANISM_{args.run_id.upper()}.json"
    if receipt.exists():
        raise SystemExit(f"refusing to overwrite {receipt}")
    receipt.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"all_gates_pass": out["all_gates_pass"], "gates": gates, "policies": {p: {k: v for k, v in m.items() if k != "rows"} for p, m in policies.items()}, "receipt": str(receipt)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
