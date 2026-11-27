"""Independent replay/audit for the corrected fresh-family receipt.

This file does not import the learner heads or the experiment's scorer. It
reconstructs the public equality-pattern labels and checks the recorded
predictions and aggregates.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RECEIPT = ROOT / "verification" / "AUDIT_N1_CORRECTED_FRESH_FAMILIES.json"


def independent_label(word: list[str]) -> str:
    if not word:
        return "start"
    if len(word) == 1:
        return "new"
    if len(set(word)) == 1:
        return "repeat"
    if len(word) == 3 and word[0] == word[2] and word[0] != word[1]:
        return "return"
    if len(word) == 3 and len(set(word)) == 3:
        return "all_new"
    return "new"


def main() -> None:
    source = json.loads(RECEIPT.read_text())
    checks = []
    for row in source["rows"]:
        expected = [independent_label(word) for word in row["heldout_words"]]
        raw_matches = sum(a == b for a, b in zip(row["raw_predictions"], expected))
        structured_matches = sum(a == b for a, b in zip(row["structured_predictions"], expected))
        checks.append({
            "family_seed": row["family_seed"], "seed": row["seed"],
            "expected_reconstructed": expected == row["expected"],
            "raw_matches": raw_matches, "structured_matches": structured_matches,
            "raw_accuracy_matches_receipt": raw_matches / len(expected) == row["raw_accuracy"],
            "structured_accuracy_matches_receipt": structured_matches / len(expected) == row["structured_accuracy"],
        })
    out = {
        "schema": "kairo.n1.corrected.fresh.independent.audit.v1",
        "date": "2026-09-12",
        "source_receipt": "verification/AUDIT_N1_CORRECTED_FRESH_FAMILIES.json",
        "source_receipt_sha256": hashlib.sha256(RECEIPT.read_bytes()).hexdigest(),
        "rows": len(checks),
        "expected_reconstructed": all(x["expected_reconstructed"] for x in checks),
        "raw_aggregate_replayed": all(x["raw_accuracy_matches_receipt"] for x in checks),
        "structured_aggregate_replayed": all(x["structured_accuracy_matches_receipt"] for x in checks),
        "structured_wins_replayed": all(x["structured_matches"] > x["raw_matches"] for x in checks),
        "independent_implementation": True,
        "promotion_authorized": False,
        "checks": checks,
    }
    path = ROOT / "verification" / "AUDIT_N1_CORRECTED_FRESH_INDEPENDENT.json"
    path.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("rows", "expected_reconstructed", "raw_aggregate_replayed", "structured_aggregate_replayed", "structured_wins_replayed", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
