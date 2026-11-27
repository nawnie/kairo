"""Fresh fixed-configuration N1 replication, declared before execution."""
from __future__ import annotations
import hashlib, json, random
from pathlib import Path
from kairo_n0.structured import PatternHead
from kairo_r44.backprop import TraceHead

ROOT = Path(__file__).resolve().parent
DONOR = [([], "start"), (["a"], "new"), (["a", "a"], "repeat"), (["a", "b"], "new"),
         (["a", "b", "a"], "return"), (["a", "b", "c"], "all_new3"),
         (["a", "b", "c", "a"], "revisit4"), (["a", "b", "c", "d"], "all_new4")]


def family(seed: int):
    chosen = random.Random(seed).sample(list("qrstuvwxyzABCDE"), 4)
    x, y, z, w = chosen
    return [([x], "new"), ([x, x], "repeat"), ([x, y, x], "return"),
            ([x, y, z], "all_new3"), ([x, y, z, x], "revisit4"),
            ([x, y, z, w], "all_new4")]


def score(head, rows):
    return sum(head.predict(word)["label"] == label for word, label in rows) / len(rows)


def main() -> None:
    rows = []
    for family_seed in range(51001, 51021):
        heldout = family(family_seed)
        for optimizer_seed in range(8):
            seed = optimizer_seed + 8600
            raw = TraceHead(list("abcdefghijklmnopqrstuvwxyzABCDE"), history=4, hidden_size=16, seed=seed)
            raw.fit(DONOR, epochs=12, learning_rate=0.05)
            structured = PatternHead(history=4, hidden_size=16, seed=seed)
            structured.fit(DONOR, epochs=12, learning_rate=0.05)
            rows.append({"family_seed": family_seed, "optimizer_seed": optimizer_seed,
                         "heldout_words": [w for w, _ in heldout], "expected": [y for _, y in heldout],
                         "raw_predictions": [raw.predict(w)["label"] for w, _ in heldout],
                         "structured_predictions": [structured.predict(w)["label"] for w, _ in heldout],
                         "raw_accuracy": score(raw, heldout), "structured_accuracy": score(structured, heldout)})
    out = {"schema": "kairo.n1.fresh.fixed.v1", "protocol": "N1_FRESH_FIXED_PROTOCOL.md",
           "configuration": {"history": 4, "hidden_size": 16, "epochs": 12, "learning_rate": 0.05,
                              "optimizer_seeds": list(range(8)), "family_seeds": list(range(51001, 51021))},
           "rows": rows, "paired_runs": len(rows),
           "raw_mean": sum(r["raw_accuracy"] for r in rows) / len(rows),
           "structured_mean": sum(r["structured_accuracy"] for r in rows) / len(rows),
           "structured_wins": sum(r["structured_accuracy"] > r["raw_accuracy"] for r in rows),
           "structured_losses": sum(r["structured_accuracy"] < r["raw_accuracy"] for r in rows),
           "ties": sum(r["structured_accuracy"] == r["raw_accuracy"] for r in rows),
           "promotion_authorized": False,
           "source_sha256": {"script": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                             "structured": hashlib.sha256((ROOT / "kairo_n0" / "structured.py").read_bytes()).hexdigest(),
                             "backprop": hashlib.sha256((ROOT / "kairo_r44" / "backprop.py").read_bytes()).hexdigest()}}
    (ROOT / "verification" / "AUDIT_N1_FRESH_FIXED.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("paired_runs", "raw_mean", "structured_mean", "structured_wins", "structured_losses", "ties", "promotion_authorized")}, sort_keys=True))


def label(word):
    if len(word) == 1: return "new"
    if len(word) == 2 and len(set(word)) == 1: return "repeat"
    if len(word) == 3 and word[0] == word[2]: return "return"
    if len(word) == 3 and len(set(word)) == 3: return "all_new3"
    if len(word) == 4 and word[0] == word[3]: return "revisit4"
    if len(word) == 4 and len(set(word)) == 4: return "all_new4"
    return "new"


if __name__ == "__main__": main()
