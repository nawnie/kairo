"""Independent scorer for the frozen N1 tuning receipt."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "verification" / "AUDIT_N1_PREREGISTERED_TUNING.json"
OUT = ROOT / "verification" / "AUDIT_N1_PREREGISTERED_TUNING_INDEPENDENT.json"


def order(row):
    return (row["mean_ce"], row["hidden"], row["epochs"], row["learning_rate"])


def main():
    data = json.loads(SRC.read_text())
    chosen = min(data["tuning"], key=order)
    cfg = data["selected_configuration"]
    selection_match = (chosen["hidden"], chosen["epochs"], chosen["learning_rate"]) == (
        cfg["hidden"], cfg["epochs"], cfg["learning_rate"])
    checks = []
    for row in data["rows"]:
        raw = sum(a == b for a, b in zip(row["raw_predictions"], row["expected"])) / len(row["expected"])
        structured = sum(a == b for a, b in zip(row["structured_predictions"], row["expected"])) / len(row["expected"])
        checks.append({
            "lengths_match": len(row["raw_predictions"]) == len(row["expected"]) == len(row["structured_predictions"]),
            "raw_accuracy_match": row["raw_accuracy"] == raw,
            "structured_accuracy_match": row["structured_accuracy"] == structured,
            "win_match": (row["structured_accuracy"] > row["raw_accuracy"]) == (structured > raw),
        })
    out = {
        "schema": "kairo.n1.preregistered.tuning.independent.audit.v1",
        "source_receipt_sha256": hashlib.sha256(SRC.read_bytes()).hexdigest(),
        "grid_count": len(data["tuning"]),
        "selection_rule_recomputed": selection_match,
        "selection": cfg,
        "rows": len(checks),
        "all_lengths_match": all(x["lengths_match"] for x in checks),
        "all_raw_accuracies_recomputed": all(x["raw_accuracy_match"] for x in checks),
        "all_structured_accuracies_recomputed": all(x["structured_accuracy_match"] for x in checks),
        "wins_recomputed": sum(x["win_match"] for x in checks),
        "structured_mean": data["structured_mean"],
        "raw_mean": data["raw_mean"],
        "heldout_used_for_selection": data["heldout_used_for_selection"],
        "independent_implementation": True,
        "promotion_authorized": False,
    }
    OUT.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("grid_count", "selection_rule_recomputed", "rows", "all_lengths_match", "all_raw_accuracies_recomputed", "all_structured_accuracies_recomputed", "wins_recomputed", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
