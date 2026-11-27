"""Retrospectively measure probe-set coverage on the completed v2 sealed cases."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent
PROBES = ("q1", "q2", "q3")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def signature(baseline: dict[str, object], response: dict[str, object]) -> tuple[bool, bool]:
    return baseline["outputs"] != response["outputs"], baseline["artifact"] != response["artifact"]


def predict(calibration: list[dict[str, object]], case: dict[str, object], probes: tuple[str, ...]) -> tuple[str, list[str]]:
    observed_probes = ("q0", *probes)
    candidates = sorted({
        str(row["label"])
        for row in calibration
        if all(
            signature(row["baseline"], row["responses"][probe])
            == signature(case["baseline"], case["responses"][probe])
            for probe in observed_probes
        )
    })
    return (candidates[0] if len(candidates) == 1 else "unknown", candidates)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default="20260923_v2_dev")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.run_id):
        raise SystemExit("invalid run-id")
    run_dir = ROOT / "results" / f"g3_stateful_mechanism_{args.run_id}"
    public_dir, private_dir = run_dir / "public", run_dir / "private"
    public = json.loads((public_dir / "PUBLIC_RUN.json").read_text(encoding="utf-8"))
    calibration = json.loads((public_dir / "CALIBRATION.json").read_text(encoding="utf-8"))["rows"]
    private = json.loads((private_dir / "CAUSE_KEY.private.json").read_text(encoding="utf-8"))
    audit_path = ROOT / "verification" / f"AUDIT_G3_STATEFUL_MECHANISM_{args.run_id.upper()}.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8"))

    rows = []
    for count in range(4):
        for probes in itertools.combinations(PROBES, count):
            by_label = []
            for case_id, case in private.items():
                prediction, candidates = predict(calibration, case, probes)
                expected = case["label"]
                by_label.append({"case_id": case_id, "expected": expected, "prediction": prediction, "candidate_labels": candidates, "correct_known": expected != "unknown" and prediction == expected, "false_support": expected == "unknown" and prediction != "unknown"})
            known = [r for r in by_label if r["expected"] != "unknown"]
            novel = [r for r in by_label if r["expected"] == "unknown"]
            rows.append({
                "followup_probes": list(probes),
                "followup_count_per_case": len(probes),
                "total_followup_queries": len(probes) * len(by_label),
                "known_exact": sum(r["correct_known"] for r in known),
                "known_total": len(known),
                "novel_abstentions": sum(r["prediction"] == "unknown" for r in novel),
                "novel_false_supports": sum(r["false_support"] for r in novel),
                "novel_total": len(novel),
                "rows": by_label,
            })

    passing = [r for r in rows if r["known_exact"] == r["known_total"] and r["novel_false_supports"] == 0]
    min_cost = min((r["total_followup_queries"] for r in passing), default=None)
    out = {
        "schema": "kairo.g3.stateful_probe_coverage.v1",
        "run_id": args.run_id,
        "analysis_type": "retrospective scorer-side probe-set coverage; no new learner calls",
        "adaptive_one_followup_reference": {k: audit["policies"]["adaptive"][k] for k in ("known_exact", "known_total", "novel_abstentions", "novel_false_supports", "novel_total", "queries")},
        "probe_sets": rows,
        "sets_meeting_known_exact_and_zero_novel_false_support": [r["followup_probes"] for r in passing],
        "minimum_uniform_query_count": min_cost,
        "minimum_uniform_sets": [r["followup_probes"] for r in passing if r["total_followup_queries"] == min_cost] if min_cost is not None else [],
        "uses_sealed_responses_for_scoring_only": True,
        "learner_calls_added": 0,
        "promotion_eligible": False,
        "interpretation": "This enumerates how already-scored counterfactual response signatures match public calibration under each uniform probe subset. It is not a controller run, not independent confirmation, and does not establish a deployable query policy.",
        "input_hashes": {"CALIBRATION.json": sha(public_dir / "CALIBRATION.json"), "PUBLIC_RUN.json": sha(public_dir / "PUBLIC_RUN.json"), "CAUSE_KEY.private.json": sha(private_dir / "CAUSE_KEY.private.json"), "v2_audit": sha(audit_path)},
        "source_hash": sha(Path(__file__),),
    }
    receipt = ROOT / "verification" / f"AUDIT_G3_STATEFUL_PROBE_COVERAGE_{args.run_id.upper()}.json"
    if receipt.exists():
        raise SystemExit(f"refusing to overwrite {receipt}")
    receipt.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = [{k: row[k] for k in ("followup_probes", "total_followup_queries", "known_exact", "novel_abstentions", "novel_false_supports")} for row in rows]
    print(json.dumps({"minimum_uniform_query_count": min_cost, "minimum_uniform_sets": out["minimum_uniform_sets"], "probe_sets": compact, "receipt": str(receipt)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
