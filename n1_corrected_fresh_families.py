"""Development run for corrected-optimizer N1 transfer on fresh renamings.

The configuration is frozen before this fresh-family run, but was selected
from the earlier pilot sweep; this receipt is therefore development evidence,
not confirmatory promotion evidence.
"""
from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

from kairo_n0.structured import PatternHead
from kairo_r44.backprop import TraceHead


ROOT = Path(__file__).resolve().parent
DONOR = [
    ([], "start"), (['a'], "new"), (['a', 'a'], "repeat"),
    (['a', 'b'], "new"), (['b', 'a'], "new"), (['b', 'b'], "repeat"),
    (['a', 'b', 'a'], "return"), (['a', 'b', 'c'], "all_new"),
]
SEEDS = tuple(range(10))
FAMILY_SEEDS = tuple(12001 + i for i in range(12))
EPOCHS = 20
LEARNING_RATE = 0.08


def make_family(seed: int) -> list[tuple[list[str], str]]:
    rng = random.Random(seed)
    symbols = rng.sample(list("defgh"), 3)
    x, y, z = symbols
    return [([x], "new"), ([x, x], "repeat"), ([x, y], "new"),
            ([y, x, y], "return"), ([x, y, z], "all_new"), ([z, z, z], "repeat")]


def score(head, rows: list[tuple[list[str], str]]) -> float:
    return sum(head.predict(word)["label"] == label for word, label in rows) / len(rows)


def main() -> None:
    rows = []
    for family_seed in FAMILY_SEEDS:
        heldout = make_family(family_seed)
        for seed in SEEDS:
            raw = TraceHead(list("abcdefgh"), history=3, hidden_size=16, seed=9100 + seed)
            raw.fit(DONOR, epochs=EPOCHS, learning_rate=LEARNING_RATE)
            structured = PatternHead(history=3, hidden_size=16, seed=9100 + seed)
            structured.fit(DONOR, epochs=EPOCHS, learning_rate=LEARNING_RATE)
            raw_accuracy = score(raw, heldout)
            structured_accuracy = score(structured, heldout)
            rows.append({"family_seed": family_seed, "seed": seed,
                         "raw_accuracy": raw_accuracy,
                         "structured_accuracy": structured_accuracy,
                         "heldout_words": [word for word, _ in heldout],
                         "expected": [label for _, label in heldout],
                         "raw_predictions": [raw.predict(word)["label"] for word, _ in heldout],
                         "structured_predictions": [structured.predict(word)["label"] for word, _ in heldout]})
    audit = {
        "schema": "kairo.n1.corrected.fresh.families.v1",
        "date": "2026-09-12",
        "source_sha256": {
            "n1_corrected_fresh_families.py": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "kairo_n0/structured.py": hashlib.sha256((ROOT / "kairo_n0" / "structured.py").read_bytes()).hexdigest(),
            "kairo_r44/backprop.py": hashlib.sha256((ROOT / "kairo_r44" / "backprop.py").read_bytes()).hexdigest(),
        },
        "configuration": {"epochs": EPOCHS, "learning_rate": LEARNING_RATE,
                           "seeds": list(SEEDS), "family_seeds": list(FAMILY_SEEDS),
                           "pilot_informed": True},
        "donor_rows": len(DONOR), "heldout_rows_per_family": 6,
        "families": len(FAMILY_SEEDS), "paired_runs": len(rows), "rows": rows,
        "raw_mean": sum(r["raw_accuracy"] for r in rows) / len(rows),
        "structured_mean": sum(r["structured_accuracy"] for r in rows) / len(rows),
        "structured_wins": sum(r["structured_accuracy"] > r["raw_accuracy"] for r in rows),
        "ties": sum(r["structured_accuracy"] == r["raw_accuracy"] for r in rows),
        "promotion_authorized": False,
        "interpretation": "Fresh renamed-family development evidence only; pilot-informed configuration, authored abstract rule, no independent replay yet.",
    }
    out = ROOT / "verification" / "AUDIT_N1_CORRECTED_FRESH_FAMILIES.json"
    out.write_text(json.dumps(audit, indent=2) + "\n")
    print(json.dumps({k: audit[k] for k in ("families", "paired_runs", "raw_mean", "structured_mean", "structured_wins", "ties", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
