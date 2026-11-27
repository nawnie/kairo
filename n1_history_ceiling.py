"""Controlled representation-ceiling test: history 3 versus history 4."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from kairo_n0.structured import PatternHead


ROOT = Path(__file__).resolve().parent
DONOR = [
    ([], "start"), (['a'], "new"), (['a', 'a'], "repeat"),
    (['a', 'b'], "new"), (['a', 'b', 'a'], "return"),
    (['a', 'b', 'c'], "all_new3"), (['a', 'b', 'c', 'a'], "revisit4"),
    (['a', 'b', 'c', 'd'], "all_new4"),
]
HELDOUT = [
    (['e'], "new"), (['e', 'e'], "repeat"), (['e', 'f'], "new"),
    (['e', 'f', 'e'], "return"), (['e', 'f', 'g'], "all_new3"),
    (['e', 'f', 'g', 'e'], "revisit4"), (['e', 'f', 'g', 'h'], "all_new4"),
]


def run(history: int) -> list[dict]:
    rows = []
    for seed in range(10):
        head = PatternHead(history=history, hidden_size=24, seed=13000 + seed)
        head.fit(DONOR, epochs=40, learning_rate=0.08)
        predictions = [head.predict(word)["label"] for word, _ in HELDOUT]
        expected = [label for _, label in HELDOUT]
        rows.append({"history": history, "seed": seed, "expected": expected,
                     "predictions": predictions,
                     "accuracy": sum(a == b for a, b in zip(predictions, expected)) / len(expected)})
    return rows


def main() -> None:
    rows = run(3) + run(4)
    out = {
        "schema": "kairo.n1.history.ceiling.v1", "date": "2026-09-12",
        "donor_rows": len(DONOR), "heldout_rows": len(HELDOUT), "rows": rows,
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "history3_mean": sum(x["accuracy"] for x in rows if x["history"] == 3) / 10,
        "history4_mean": sum(x["accuracy"] for x in rows if x["history"] == 4) / 10,
        "history3_exact": all(x["accuracy"] == 1.0 for x in rows if x["history"] == 3),
        "history4_exact": all(x["accuracy"] == 1.0 for x in rows if x["history"] == 4),
        "promotion_authorized": False,
        "interpretation": "History 3 aliases the fourth-position revisit and all-new cases; history 4 repairs this authored mechanism-family limitation."
    }
    path = ROOT / "verification" / "AUDIT_N1_HISTORY_CEILING.json"
    path.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("history3_mean", "history4_mean", "history3_exact", "history4_exact", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__": main()
