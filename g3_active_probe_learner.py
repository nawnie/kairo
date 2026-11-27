"""Public-only learner for the G3 active probe selection prototype."""

from __future__ import annotations

import hashlib
import json
import math
import random
import sys
from pathlib import Path


def signature(baseline: dict[str, object], response: dict[str, object]) -> tuple[bool, bool]:
    left = baseline["outputs"]
    right = response["outputs"]
    output_delta = left != right
    artifact_delta = baseline["artifact"] != response["artifact"]
    return bool(output_delta), bool(artifact_delta)


def label_rows(
    calibration: list[dict[str, object]],
    observed: dict[str, object],
    test_baseline: dict[str, object],
) -> list[str]:
    candidates = []
    for row in calibration:
        if all(
            signature(row["baseline"], row["responses"][probe])
            == signature(test_baseline, test_response)
            for probe, test_response in observed.items()
        ):
            candidates.append(str(row["label"]))
    return candidates


def entropy(counts: list[int]) -> float:
    total = sum(counts)
    if not total:
        return 0.0
    return -sum((n / total) * math.log2(n / total) for n in counts if n)


def choose_probe(
    policy: str,
    calibration: list[dict[str, object]],
    observed: dict[str, object],
    test_baseline: dict[str, object],
    case_id: str,
    seed: int,
) -> str | None:
    probes = [f"q{i}" for i in range(1, 4) if f"q{i}" not in observed]
    if policy == "none":
        return None
    if not probes:
        return None
    if policy == "fixed":
        return probes[0]
    if policy == "random":
        stable = int(hashlib.sha256(case_id.encode("utf-8")).hexdigest()[:8], 16)
        return random.Random(seed ^ stable).choice(probes)

    candidate_labels = set(label_rows(calibration, observed, test_baseline))
    if len(candidate_labels) <= 1:
        return None
    scored = []
    for probe in probes:
        buckets: dict[tuple[bool, bool], dict[str, int]] = {}
        for row in calibration:
            label = str(row["label"])
            if label not in candidate_labels:
                continue
            outcome = signature(row["baseline"], row["responses"][probe])
            label_counts = buckets.setdefault(outcome, {})
            label_counts[label] = label_counts.get(label, 0) + 1
        # Expected remaining label uncertainty after revealing this probe.
        total = sum(sum(label_counts.values()) for label_counts in buckets.values())
        remaining = 0.0
        for label_counts in buckets.values():
            weight = sum(label_counts.values())
            if total:
                remaining += (weight / total) * entropy(list(label_counts.values()))
        scored.append((remaining, probe))
    return min(scored)[1]


def main() -> int:
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    calibration = request["calibration"]
    test_case = request["test_case"]
    observed = test_case["observed"]
    test_baseline = test_case["baseline"]
    policy = request["policy"]
    case_id = test_case["case_id"]
    seed = int(request["seed"])

    if request["stage"] == "select":
        next_probe = choose_probe(policy, calibration, observed, test_baseline, case_id, seed)
        print(json.dumps({"next_probe": next_probe, "private_key_loaded": False}, sort_keys=True))
        return 0

    candidates = sorted(set(label_rows(calibration, observed, test_baseline)))
    prediction = candidates[0] if len(candidates) == 1 else "unknown"
    print(json.dumps({
        "case_id": case_id,
        "policy": policy,
        "prediction": prediction,
        "candidate_labels": candidates,
        "selected_probes": sorted(probe for probe in observed if probe != "q0"),
        "private_key_loaded": False,
        "public_calibration_only": True,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
