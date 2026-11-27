"""N1 fixed-config replication with independently renamed donor alphabets."""
from __future__ import annotations
import hashlib, json, random
from pathlib import Path
from kairo_n0.structured import PatternHead
from kairo_r44.backprop import TraceHead

ROOT = Path(__file__).resolve().parent


def words(symbols):
    x, y, z, w = symbols
    return [([x], "new"), ([x, x], "repeat"), ([x, y, x], "return"),
            ([x, y, z], "all_new3"), ([x, y, z, x], "revisit4"), ([x, y, z, w], "all_new4")]


def main():
    rows = []
    for family_seed in range(52001, 52021):
        rng = random.Random(family_seed)
        donor_symbols = rng.sample(list("abcdefghijklmno"), 4)
        heldout_symbols = rng.sample([x for x in "pqrstuvwxyzABCDE"], 4)
        dx, dy, dz, dw = donor_symbols
        donor = [([], "start"), ([dx], "new"), ([dx, dx], "repeat"), ([dx, dy], "new"),
                 ([dx, dy, dx], "return"), ([dx, dy, dz], "all_new3"),
                 ([dx, dy, dz, dx], "revisit4"), ([dx, dy, dz, dw], "all_new4")]
        heldout = words(heldout_symbols)
        alphabet = list("abcdefghijklmnopqrstuvwxyzABCDE")
        for optimizer_seed in range(8):
            seed = optimizer_seed + 8700
            raw = TraceHead(alphabet, history=4, hidden_size=16, seed=seed); raw.fit(donor, epochs=12, learning_rate=0.05)
            structured = PatternHead(history=4, hidden_size=16, seed=seed); structured.fit(donor, epochs=12, learning_rate=0.05)
            rows.append({"family_seed": family_seed, "optimizer_seed": optimizer_seed,
                         "donor_words": [w for w, _ in donor], "heldout_words": [w for w, _ in heldout],
                         "expected": [y for _, y in heldout], "raw_predictions": [raw.predict(w)["label"] for w, _ in heldout],
                         "structured_predictions": [structured.predict(w)["label"] for w, _ in heldout],
                         "raw_accuracy": sum(raw.predict(w)["label"] == y for w, y in heldout) / len(heldout),
                         "structured_accuracy": sum(structured.predict(w)["label"] == y for w, y in heldout) / len(heldout)})
    out = {"schema": "kairo.n1.donor.renamed.v1", "protocol": "N1_DONOR_RENAMED_PROTOCOL.md",
           "configuration": {"history": 4, "hidden_size": 16, "epochs": 12, "learning_rate": 0.05,
                              "optimizer_seeds": list(range(8)), "family_seeds": list(range(52001, 52021))},
           "rows": rows, "paired_runs": len(rows), "raw_mean": sum(r["raw_accuracy"] for r in rows) / len(rows),
           "structured_mean": sum(r["structured_accuracy"] for r in rows) / len(rows),
           "structured_wins": sum(r["structured_accuracy"] > r["raw_accuracy"] for r in rows),
           "structured_losses": sum(r["structured_accuracy"] < r["raw_accuracy"] for r in rows),
           "ties": sum(r["structured_accuracy"] == r["raw_accuracy"] for r in rows), "promotion_authorized": False,
           "source_sha256": {"script": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                             "structured": hashlib.sha256((ROOT / "kairo_n0" / "structured.py").read_bytes()).hexdigest(),
                             "backprop": hashlib.sha256((ROOT / "kairo_r44" / "backprop.py").read_bytes()).hexdigest()}}
    (ROOT / "verification" / "AUDIT_N1_DONOR_RENAMED.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("paired_runs", "raw_mean", "structured_mean", "structured_wins", "structured_losses", "ties", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__": main()
