"""Public-only exact-profile learner for the G3 multicontext dev experiment."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


def output_class(value: str) -> str:
    if value in ("left_taken", "right_taken"):
        return "branch"
    if value in ("path_verified", "path_unverified"):
        return "inspect"
    if value in ("merged", "merge_rejected"):
        return "merge"
    if value in ("committed", "commit_rejected"):
        return "commit"
    return "other"


def context_signature(row: dict) -> str:
    base = row["baseline"]
    altered = row["altered"]
    before, after = base["outputs"], altered["outputs"]
    changed_events = set()
    if len(before) != len(after):
        changed_events.add("length")
    for left, right in zip(before, after):
        if left != right:
            changed_events.add(output_class(left))
    base_artifact, changed_artifact = base["artifact"], altered["artifact"]
    changed_fields = sorted(
        key for key in set(base_artifact) | set(changed_artifact)
        if base_artifact.get(key) != changed_artifact.get(key)
    )
    return json.dumps([sorted(changed_events), changed_fields], separators=(",", ":"))


def profile(rows: list[dict]) -> list[list[object]]:
    counts = Counter(context_signature(row) for row in rows)
    return [[json.loads(sig), count] for sig, count in sorted(counts.items())]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--public", type=Path, required=True)
    parser.add_argument("--calibration", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    public = json.loads(args.public.read_text(encoding="utf-8"))
    labels = json.loads(args.calibration.read_text(encoding="utf-8"))
    groups: dict[str, list[dict]] = {}
    for row in public["rows"]:
        groups.setdefault(row["group"], []).append(row)

    prototypes = {}
    for group, label in labels.items():
        if group not in groups:
            raise ValueError(f"Calibration group absent from public input: {group}")
        key = json.dumps(profile(groups[group]), sort_keys=True)
        prototypes.setdefault(key, set()).add(label)

    predictions = []
    for group, rows in sorted(groups.items()):
        if rows[0]["split"] != "heldout":
            continue
        observed = profile(rows)
        matches = prototypes.get(json.dumps(observed, sort_keys=True), set())
        diagnosis = next(iter(matches)) if len(matches) == 1 else "unknown"
        predictions.append({"group": group, "diagnosis": diagnosis,
                            "context_count": len(rows), "profile": observed})

    args.output.write_text(json.dumps({
        "schema": "kairo.g3.counterfactual_context.learner.v1",
        "private_key_loaded": False,
        "private_key_path_requested": False,
        "representation": "exact multiset match of changed output classes and artifact fields across contexts",
        "prototype_count": len(prototypes),
        "predictions": predictions,
    }, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"predictions": len(predictions), "private_key_loaded": False}, sort_keys=True))


if __name__ == "__main__":
    main()
