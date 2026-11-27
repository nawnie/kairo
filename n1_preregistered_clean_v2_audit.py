"""Independent scorer for the frozen clean N1 v2 receipt."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "verification" / "AUDIT_N1_PREREGISTERED_CLEAN_V2.json"
OUT = ROOT / "verification" / "AUDIT_N1_PREREGISTERED_CLEAN_V2_INDEPENDENT.json"


def label(word):
    if len(word) == 1: return "new"
    if len(set(word)) == 1: return "repeat"
    if len(word) == 3 and word[0] == word[2]: return "return"
    if len(word) == 3 and len(set(word)) == 3: return "all_new3"
    if len(word) == 4 and word[0] == word[3]: return "revisit4"
    if len(word) == 4 and len(set(word)) == 4: return "all_new4"
    return "new"


def main():
    src = json.loads(SRC.read_text())
    checks = []
    for row in src["rows"]:
        truth = [label(word) for word in row["heldout_words"]]
        raw = sum(a == b for a, b in zip(row["raw_predictions"], truth)) / len(truth)
        structured = sum(a == b for a, b in zip(row["structured_predictions"], truth)) / len(truth)
        checks.append({"expected_match": truth == row["expected"], "raw_match": raw == row["raw_accuracy"], "structured_match": structured == row["structured_accuracy"], "win_match": (structured > raw) == (row["structured_accuracy"] > row["raw_accuracy"])})
    out = {"schema": "kairo.n1.preregistered.clean_v2.independent.audit.v1", "source_receipt_sha256": hashlib.sha256(SRC.read_bytes()).hexdigest(), "rows": len(checks), "expected_reconstructed": all(x["expected_match"] for x in checks), "predictions_replayed": all(x["raw_match"] and x["structured_match"] for x in checks), "wins_replayed": all(x["win_match"] for x in checks), "independent_implementation": True, "promotion_authorized": False, "finding": "Frozen 8-epoch fresh-family rerun; independent scorer validates stored predictions but does not select or tune the configuration."}
    OUT.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, sort_keys=True))


if __name__ == "__main__": main()
