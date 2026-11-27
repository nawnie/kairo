"""Independent label/prediction replay audit for donor-renamed N1."""
from __future__ import annotations
import hashlib, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent


def label(word):
    if len(word) == 1: return "new"
    if len(word) == 2 and len(set(word)) == 1: return "repeat"
    if len(word) == 3 and word[0] == word[2]: return "return"
    if len(word) == 3 and len(set(word)) == 3: return "all_new3"
    if len(word) == 4 and word[0] == word[3]: return "revisit4"
    if len(word) == 4 and len(set(word)) == 4: return "all_new4"
    return "new"


def main():
    path = ROOT / "verification" / "AUDIT_N1_DONOR_RENAMED.json"; src = json.loads(path.read_text()); checks = []
    for row in src["rows"]:
        expected = [label(w) for w in row["heldout_words"]]
        raw = sum(a == b for a, b in zip(row["raw_predictions"], expected)) / len(expected)
        structured = sum(a == b for a, b in zip(row["structured_predictions"], expected)) / len(expected)
        checks.append({"expected_match": expected == row["expected"], "raw_match": raw == row["raw_accuracy"], "structured_match": structured == row["structured_accuracy"], "win_match": (structured > raw) == (row["structured_accuracy"] > row["raw_accuracy"])})
    out = {"schema": "kairo.n1.donor.renamed.audit.v1", "source_receipt_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "rows": len(checks), "expected_reconstructed": all(x["expected_match"] for x in checks), "predictions_replayed": all(x["raw_match"] and x["structured_match"] for x in checks), "wins_replayed": all(x["win_match"] for x in checks), "independent_implementation": True, "promotion_authorized": False, "finding": "Fresh donor- and heldout-renamed fixed N1 replication; audit replays stored predictions and does not rerun optimization."}
    (ROOT / "verification" / "AUDIT_N1_DONOR_RENAMED_INDEPENDENT.json").write_text(json.dumps(out, indent=2) + "\n"); print(json.dumps(out, sort_keys=True))


if __name__ == "__main__": main()
