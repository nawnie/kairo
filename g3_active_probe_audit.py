"""Independent scorer for the frozen G3 active probe selection run."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_active_probe_20260923"
PUBLIC = RUN / "public"
PRIVATE = RUN / "private" / "CAUSE_KEY.private.json"
RECEIPT = ROOT / "verification" / "AUDIT_G3_ACTIVE_PROBE_20260923.json"
REPORT = ROOT / "G3_ACTIVE_PROBE_REPORT_2026-09-23.md"
PROTOCOL_PATH = ROOT / "G3_ACTIVE_PROBE_PROTOCOL.md"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    global RUN, PUBLIC, PRIVATE, RECEIPT, REPORT, PROTOCOL_PATH
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default="20260923")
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
    RUN = ROOT / "results" / f"g3_active_probe_{args.run_id}"
    PUBLIC = RUN / "public"
    PRIVATE = RUN / "private" / "CAUSE_KEY.private.json"
    RECEIPT = ROOT / "verification" / f"AUDIT_G3_ACTIVE_PROBE_{args.run_id.upper()}.json"
    REPORT = ROOT / f"G3_ACTIVE_PROBE_REPORT_{args.run_id.upper()}.md"
    if RECEIPT.exists() or REPORT.exists():
        raise SystemExit("Refusing to overwrite an existing active-probe receipt or report")
    calibration = json.loads((PUBLIC / "CALIBRATION.json").read_text(encoding="utf-8"))["rows"]
    run = json.loads((PUBLIC / "PUBLIC_RUN.json").read_text(encoding="utf-8"))
    private_key = json.loads(PRIVATE.read_text(encoding="utf-8"))
    labels = {case_id: row["label"] for case_id, row in private_key.items()}
    by_policy: dict[str, list[dict[str, object]]] = {}
    for row in run["policy_results"]:
        by_policy.setdefault(str(row["policy"]), []).append(row)

    metrics = {}
    for policy, rows in sorted(by_policy.items()):
        correct = sum(row["prediction"] == labels[row["case_id"]] for row in rows)
        known = [row for row in rows if labels[row["case_id"]] != "novel_delayed_cross_channel"]
        novel = [row for row in rows if labels[row["case_id"]] == "novel_delayed_cross_channel"]
        exact_known = sum(row["prediction"] == labels[row["case_id"]] for row in known)
        false_support_novel = sum(row["prediction"] != "unknown" for row in novel)
        metrics[policy] = {
            "total_cases": len(rows),
            "correct_total": correct,
            "known_cases": len(known),
            "known_exact": exact_known,
            "known_accuracy": exact_known / len(known) if known else 0.0,
            "novel_cases": len(novel),
            "novel_abstentions": len(novel) - false_support_novel,
            "novel_false_supports": false_support_novel,
            "query_count": sum(int(row["queries"]) for row in rows),
            "mean_queries": sum(int(row["queries"]) for row in rows) / len(rows) if rows else 0.0,
        }

    invocations = run["learner_invocations"]
    private_path = str(PRIVATE.resolve()).lower()
    argv_private_hits = sum(private_path in " ".join(x.get("argv", [])).lower() for x in invocations)
    no_private_labels_public = all("label" not in row for row in run["heldout_initial_observations"].values())
    results_by_case_policy = {
        (str(row["case_id"]), str(row["policy"])): row
        for row in run["policy_results"]
    }
    request_paths_public = True
    request_hashes_match = True
    heldout_inputs_scoped = True
    for invocation in invocations:
        request_path = (RUN / str(invocation["request_path"])).resolve()
        try:
            request_path.relative_to(PUBLIC.resolve())
        except ValueError:
            request_paths_public = False
        if not request_path.is_file() or sha256(request_path) != invocation["input_sha256"]:
            request_hashes_match = False
            continue
        request = json.loads(request_path.read_text(encoding="utf-8"))
        test_case = request["test_case"]
        observed_keys = set(test_case["observed"])
        result = results_by_case_policy[(str(invocation["case_id"]), str(invocation["policy"]))]
        if invocation["stage"] == "select":
            heldout_inputs_scoped = heldout_inputs_scoped and observed_keys == {"q0"}
        else:
            expected_keys = {"q0"}
            if result["selected_probe"] is not None:
                expected_keys.add(str(result["selected_probe"]))
            heldout_inputs_scoped = heldout_inputs_scoped and observed_keys == expected_keys
        if set(test_case) != {"case_id", "baseline", "observed"}:
            heldout_inputs_scoped = False
        if private_path in request_path.read_text(encoding="utf-8").lower():
            heldout_inputs_scoped = False
    adaptive = metrics["adaptive"]
    fixed = metrics["fixed"]
    random = metrics["random"]
    expected_runner_hashes = {
        "g3_active_probe_runner.py": sha256(ROOT / "g3_active_probe_runner.py"),
        "g3_active_probe_learner.py": sha256(ROOT / "g3_active_probe_learner.py"),
        PROTOCOL_PATH.name: sha256(PROTOCOL_PATH),
    }
    source_hashes_match = run["source_hashes"] == expected_runner_hashes
    gates = {
        "adaptive_known_exact_24_of_24": adaptive["known_exact"] == 24,
        "adaptive_novel_abstains_6_of_6": adaptive["novel_abstentions"] == 6,
        "adaptive_beats_fixed_known_accuracy": adaptive["known_exact"] > fixed["known_exact"],
        "adaptive_beats_random_known_accuracy": adaptive["known_exact"] > random["known_exact"],
        "adaptive_one_query_per_heldout": adaptive["query_count"] == 30,
        "heldout_labels_not_in_initial_public_input": no_private_labels_public,
        "learner_inputs_are_public_and_scoped": request_paths_public and request_hashes_match and heldout_inputs_scoped,
        "no_private_key_path_in_learner_argv": argv_private_hits == 0,
        "all_learner_calls_report_private_key_false": all(not x.get("private_key_loaded", True) for x in invocations),
        "runner_source_hashes_match": source_hashes_match,
    }
    receipt = {
        "schema": "kairo.g3.active_probe.audit.v1",
        "run": RUN.name,
        "protocol": PROTOCOL_PATH.name,
        "calibration_cases": len(calibration),
        "heldout_cases": len(private_key),
        "policies": metrics,
        "gates": gates,
        "all_gates_pass": all(gates.values()),
        "source_hashes": {name: sha256(ROOT / name) for name in ("g3_active_probe_runner.py", "g3_active_probe_learner.py", "g3_active_probe_audit.py", PROTOCOL_PATH.name)},
        "public_hashes": {name: sha256(PUBLIC / name) for name in ("CALIBRATION.json", "PUBLIC_RUN.json")},
        "private_key_sha256": sha256(PRIVATE),
        "public_private_separation": no_private_labels_public and request_paths_public and request_hashes_match and heldout_inputs_scoped and argv_private_hits == 0,
        "isolation_claim": "separate learner subprocess with public-only JSON inputs; not OS sandbox isolation",
        "promotion_eligible": False,
        "goal_achieved": False,
        "finding": "This tests a bounded synthetic active-probe rule on alternate implementations of four known causal classes and one unknown-mechanism control. It does not show transfer to new cause semantics or broad causal reasoning.",
        "auditor_python": sys.version.split()[0],
    }
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    report = [
        "# G3 active probe selection report",
        "",
        "Date: 2026-09-23. This is a bounded CPU-only symbolic experiment, not neural training.",
        "",
        f"Frozen protocol: `{PROTOCOL_PATH.name}`. Held-out cases: {len(private_key)}; calibration cases: {len(calibration)}.",
        "",
        "| Policy | Known exact | Novel abstentions | Novel false supports | Probe queries |",
        "|---|---:|---:|---:|---:|",
    ]
    for policy in ("adaptive", "fixed", "random", "none"):
        m = metrics[policy]
        report.append(f"| {policy} | {m['known_exact']}/{m['known_cases']} | {m['novel_abstentions']}/{m['novel_cases']} | {m['novel_false_supports']} | {m['query_count']} |")
    report.extend([
        "",
        f"All predeclared gates passed: `{receipt['all_gates_pass']}`.",
        "",
        "The adaptive policy selects one follow-up from public calibration evidence. This supports only the tested synthetic interface and alternate implementations of known classes. It does not establish unseen cause semantics, broad causal reasoning, intelligence, OS isolation, or promotion.",
        "",
        "Independent receipt: `verification/AUDIT_G3_ACTIVE_PROBE_20260923.json`.",
    ])
    REPORT.write_text("\n".join(report) + "\n", encoding="utf-8")
    print(json.dumps({"all_gates_pass": receipt["all_gates_pass"], "gates": gates, "receipt": str(RECEIPT), "report": str(REPORT)}, sort_keys=True))
    return 0 if receipt["all_gates_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
